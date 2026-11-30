"""Probe a real process termination at linkding's HTML persistence boundary.

SingleFile and content-type lookup are local fixtures. The initial writer calls
the service helper directly, not a Huey consumer. Recovery uses the startup
hook and executes its queued Huey task in a fresh process.
"""

import argparse
import gzip
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from unittest import mock


def hold(folder):
    (folder / "ready").write_text("ready", encoding="utf-8")
    while True:
        time.sleep(0.1)


def child(args):
    sys.path.insert(0, str(args.source.resolve()))
    os.environ["DJANGO_SETTINGS_MODULE"] = "bookmarks.settings.dev"
    from django.conf import settings

    folder = args.case.resolve()
    os.chdir(args.source.resolve())
    settings.DATABASES = {
        "default": {"ENGINE": "django.db.backends.sqlite3", "NAME": str(folder / "db.sqlite3")}
    }
    settings.HUEY = dict(settings.HUEY, filename=str(folder / "queue.sqlite3"))
    settings.LD_ASSET_FOLDER = str(folder / "assets")
    settings.LD_ENABLE_SNAPSHOTS = True
    settings.LD_DISABLE_BACKGROUND_TASKS = False
    settings.LOGGING_CONFIG = None
    import django

    django.setup()
    from bookmarks.models import Bookmark, BookmarkAsset
    from bookmarks.services import assets, tasks
    from django.contrib.auth.models import User
    from django.core.management import call_command
    from django.db import connection
    from django.utils import timezone

    if args.action == "init":
        call_command("migrate", verbosity=0, interactive=False, no_color=True)
        user = User.objects.create_user(username="fixture")
        bookmark = Bookmark.objects.create(
            url="https://example.com/local-fixture",
            owner=user,
            date_added=timezone.now(),
            date_modified=timezone.now(),
        )
        old_id = None
        if args.previous:
            old = assets.create_snapshot_asset(bookmark)
            old.status = BookmarkAsset.STATUS_COMPLETE
            old.file = "previous.html.gz"
            with gzip.open(folder / "assets" / old.file, "wb") as stream:
                stream.write(b"previous snapshot")
            old.save()
            bookmark.latest_snapshot = old
            bookmark.save()
            old_id = old.id
        asset = assets.create_snapshot_asset(bookmark)
        asset.save()
        (folder / "ids.json").write_text(
            json.dumps({"asset": asset.id, "bookmark": bookmark.id, "previous": old_id}),
            encoding="utf-8",
        )
        return

    ids = json.loads((folder / "ids.json").read_text(encoding="utf-8"))
    asset = BookmarkAsset.objects.select_related("bookmark").get(pk=ids["asset"])

    def local_writer(url, path):
        assert not connection.in_atomic_block, "Browser work must stay outside transaction"
        Path(path).write_text("<html>local fixture</html>", encoding="utf-8")

    with (
        mock.patch.object(assets.singlefile, "create_snapshot", side_effect=local_writer),
        mock.patch.object(assets, "detect_content_type", return_value="text/html"),
    ):
        if args.action == "write":
            original_save = Bookmark.save

            def stop_before_save(bookmark, *positional, **keywords):
                if args.boundary == "between_saves":
                    hold(folder)
                return original_save(bookmark, *positional, **keywords)

            with mock.patch.object(Bookmark, "save", new=stop_before_save):
                assets._create_html_snapshot(asset)
            if args.boundary == "after_commit":
                hold(folder)
        elif args.action == "recover":
            tasks._process_html_snapshots_on_startup()
            queued = tasks.huey.dequeue()
            if queued is None:
                raise AssertionError("Startup did not enqueue recovery")
            tasks.huey.execute(queued)
        elif args.action != "inspect":
            raise ValueError(args.action)

    asset.refresh_from_db()
    bookmark = Bookmark.objects.get(pk=ids["bookmark"])
    pending = tasks._get_next_pending_asset()
    files = sorted((folder / "assets").glob("*.gz"))
    for path in files:
        with gzip.open(path, "rb") as stream:
            assert stream.read(), "Empty gzip"
    state = {
        "status": asset.status,
        "complete": asset.status == BookmarkAsset.STATUS_COMPLETE,
        "pending": asset.status == BookmarkAsset.STATUS_PENDING,
        "points_to_target": bookmark.latest_snapshot_id == asset.id,
        "previous_pointer_preserved": bookmark.latest_snapshot_id == ids["previous"],
        "target_selected_for_recovery": pending is not None and pending.id == asset.id,
        "gzip_count": len(files),
        "target_file_exists": bool(asset.file) and (folder / "assets" / asset.file).is_file(),
        "sqlite_integrity": connection.cursor().execute("PRAGMA integrity_check").fetchone()[0],
    }
    (folder / f"{args.action}.json").write_text(json.dumps(state), encoding="utf-8")


def run(args):
    root = args.output.resolve()
    root.mkdir(parents=True, exist_ok=False)
    results = []
    for variant, source in (("baseline", args.baseline), ("patched", args.patched)):
        for previous in (False, True):
            for boundary in ("normal", "between_saves", "after_commit"):
                name = f"{variant}_{'existing' if previous else 'empty'}_{boundary}"
                folder = root / name
                (folder / "assets").mkdir(parents=True)
                command = [
                    sys.executable,
                    str(Path(__file__).resolve()),
                    "--source",
                    str(source.resolve()),
                    "--case",
                    str(folder),
                    "--boundary",
                    boundary,
                ]
                if previous:
                    command.append("--previous")

                def invoke(action, command=command):
                    subprocess.run(
                        command + ["--action", action],
                        check=True,
                        stdout=subprocess.DEVNULL,
                        timeout=90,
                    )

                invoke("init")
                killed = False
                if boundary == "normal":
                    invoke("write")
                else:
                    with (folder / "writer.log").open("w", encoding="utf-8") as log:
                        process = subprocess.Popen(
                            command + ["--action", "write"], stdout=log, stderr=log
                        )
                        try:
                            deadline = time.monotonic() + 60
                            while not (folder / "ready").exists():
                                if process.poll() is not None:
                                    raise RuntimeError(f"Writer exited early: {name}")
                                if time.monotonic() > deadline:
                                    raise TimeoutError(name)
                                time.sleep(0.02)
                            process.kill()
                            process.wait(timeout=10)
                            killed = process.returncode != 0
                            assert killed
                        finally:
                            if process.poll() is None:
                                process.kill()
                                process.wait(timeout=10)
                invoke("inspect")
                before = json.loads((folder / "inspect.json").read_text())
                invoke("recover")
                after = json.loads((folder / "recover.json").read_text())
                broken = variant == "baseline" and boundary == "between_saves"
                if broken:
                    assert before["complete"] and before["previous_pointer_preserved"]
                    assert (
                        not before["points_to_target"]
                        and not before["target_selected_for_recovery"]
                    )
                    assert not after["points_to_target"]
                elif boundary == "between_saves":
                    assert before["pending"] and before["previous_pointer_preserved"]
                    assert before["target_selected_for_recovery"]
                if not broken:
                    assert (
                        after["complete"]
                        and after["points_to_target"]
                        and after["target_file_exists"]
                    )
                assert before["sqlite_integrity"] == after["sqlite_integrity"] == "ok"
                assert after["gzip_count"] == (2 if previous else 1)
                results.append(
                    {
                        "case": name,
                        "terminated_by_parent": killed,
                        "before_recovery": before,
                        "after_recovery": after,
                        "expectations_passed": True,
                    }
                )
                print(f"PASS {name}", flush=True)
                (root / "results.json").write_text(
                    json.dumps(
                        {
                            "cases": results,
                            "scope": (
                                "service writer process termination; "
                                "startup hook and queued task recovery"
                            ),
                            "limits": [
                                "not a full Huey consumer kill",
                                "browser mocked",
                                "SQLite only",
                                "concurrent writers not tested",
                            ],
                        },
                        indent=2,
                    ),
                    encoding="utf-8",
                )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    for option in ("baseline", "patched", "output", "source", "case"):
        parser.add_argument(f"--{option}", type=Path)
    parser.add_argument("--action")
    parser.add_argument("--boundary")
    parser.add_argument("--previous", action="store_true")
    arguments = parser.parse_args()
    if arguments.action:
        child(arguments)
    else:
        run(arguments)
