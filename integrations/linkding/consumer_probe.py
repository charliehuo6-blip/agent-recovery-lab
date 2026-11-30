"""Run real Huey consumer loops against isolated linkding SQLite fixtures."""

import argparse
import gzip
import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path
from unittest import mock


def write_json(path, value):
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(value, indent=2), encoding="utf-8")
    # Windows readers can briefly prevent replacement of an open file.
    deadline = time.monotonic() + 2
    while True:
        try:
            temporary.replace(path)
            return
        except PermissionError:
            if time.monotonic() >= deadline:
                raise
            time.sleep(0.01)


def child(args):
    folder = args.case.resolve()
    source = args.source.resolve()
    sys.path.insert(0, str(source))
    os.chdir(source)
    os.environ["DJANGO_SETTINGS_MODULE"] = "bookmarks.settings.dev"
    from django.conf import settings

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
    from datetime import timedelta

    from bookmarks.models import Bookmark, BookmarkAsset
    from bookmarks.services import assets, tasks
    from django.db import connection
    from huey.consumer import Consumer

    ids = json.loads((folder / "ids.json").read_text())

    def snapshot():
        rows = list(
            BookmarkAsset.objects.filter(bookmark_id=ids["bookmark"]).order_by("date_created", "id")
        )
        bookmark = Bookmark.objects.get(pk=ids["bookmark"])
        values = []
        for row in rows:
            path = folder / "assets" / row.file if row.file else None
            content = None
            if path is not None and path.is_file():
                with gzip.open(path, "rt", encoding="utf-8") as stream:
                    content = stream.read()
            values.append(
                {
                    "id": row.id,
                    "status": row.status,
                    "file": row.file,
                    "content_matches_asset": content == f"snapshot asset={row.id}",
                }
            )
        return {
            "assets": values,
            "latest_snapshot_id": bookmark.latest_snapshot_id,
            "lock_held": tasks._html_snapshot_lock.is_locked(),
            "pending": sum(row.status == BookmarkAsset.STATUS_PENDING for row in rows),
            "queue_depth": len(tasks.huey),
            "gzip_count": len(list((folder / "assets").glob("*.gz"))),
            "database_integrity": connection.cursor()
            .execute("PRAGMA integrity_check")
            .fetchone()[0],
        }

    if args.action == "inspect":
        write_json(folder / "inspection.json", snapshot())
        return
    if args.action == "enqueue":
        first = BookmarkAsset.objects.get(pk=ids["asset"])
        date = first.date_created + timedelta(seconds=0 if args.scenario == "same_second" else 2)
        bookmark = Bookmark.objects.get(pk=ids["bookmark"])
        # Fix the creation timestamp to isolate the filename boundary.
        with mock.patch.object(assets.timezone, "now", return_value=date):
            tasks.create_html_snapshot(bookmark)
        write_json(folder / "enqueue.json", snapshot())
        return

    state = threading.local()
    guard = threading.Lock()
    events = []
    completed = []
    original_helper = tasks._create_html_snapshot
    original_save = Bookmark.save

    def helper(asset):
        state.asset_id = asset.id
        return original_helper(asset)

    def writer(url, path):
        assert not connection.in_atomic_block
        identity = state.asset_id
        with guard:
            events.append({"event": "writer_started", "asset_id": identity})
        if args.phase == "concurrent" and identity == ids["asset"]:
            (folder / "ready").write_text("ready")
            deadline = time.monotonic() + 60
            while not (folder / "release").exists():
                if time.monotonic() > deadline:
                    raise TimeoutError("Second producer did not release writer")
                time.sleep(0.02)
        Path(path).write_text(f"snapshot asset={identity}", encoding="utf-8")

    def bookmark_save(bookmark, *positional, **keywords):
        if args.phase == "crash" and bookmark.latest_snapshot_id == ids["asset"]:
            (folder / "ready").write_text("ready")
            while True:
                time.sleep(0.1)
        return original_save(bookmark, *positional, **keywords)

    @tasks.huey.post_execute()
    def record_completion(task, value, exception):
        with guard:
            completed.append(
                {"task": task.name, "exception": type(exception).__name__ if exception else None}
            )

    consumer = Consumer(
        tasks.huey,
        workers=2,
        worker_type="thread",
        periodic=False,
        initial_delay=0.02,
        max_delay=0.05,
        scheduler_interval=1,
        flush_locks=args.flush_locks,
    )

    def monitor():
        deadline = time.monotonic() + 90
        while not (folder / "stop").exists() and time.monotonic() < deadline:
            with guard:
                write_json(
                    folder / "progress.json",
                    {"completed_tasks": list(completed), "events": list(events)},
                )
            time.sleep(0.05)
        consumer.stop(graceful=True)

    with (
        mock.patch.object(tasks, "_create_html_snapshot", side_effect=helper),
        mock.patch.object(assets.singlefile, "create_snapshot", side_effect=writer),
        mock.patch.object(assets, "detect_content_type", return_value="text/html"),
        mock.patch.object(Bookmark, "save", new=bookmark_save),
    ):
        watcher = threading.Thread(target=monitor, daemon=True)
        watcher.start()
        consumer.run()
        watcher.join(timeout=5)
    result = snapshot()
    result.update(
        events=events,
        completed_tasks=completed,
        workers=2,
        flush_locks=args.flush_locks,
        periodic=False,
    )
    write_json(folder / f"{args.phase}.json", result)


def wait_for(predicate, processes, seconds=90):
    deadline = time.monotonic() + seconds
    while not predicate():
        if any(process.poll() is not None for process in processes):
            raise RuntimeError("Consumer exited before the expected observation")
        if time.monotonic() > deadline:
            raise TimeoutError("Expected observation did not arrive")
        time.sleep(0.05)


def run(args):
    root = args.output.resolve()
    root.mkdir(parents=True, exist_ok=False)
    result = []
    script = str(Path(__file__).resolve())
    for variant, source in (("baseline", args.baseline), ("patched", args.patched)):
        for scenario in ("restart_flush", "restart_no_flush", "distinct_seconds", "same_second"):
            if args.case_filter and args.case_filter != f"{variant}_{scenario}":
                continue
            folder = root / f"{variant}_{scenario}"
            (folder / "assets").mkdir(parents=True)
            base = [
                sys.executable,
                script,
                "--source",
                str(source.resolve()),
                "--case",
                str(folder),
                "--scenario",
                scenario,
            ]
            subprocess.run(
                [
                    sys.executable,
                    str(Path(script).with_name("process_probe.py")),
                    "--source",
                    str(source.resolve()),
                    "--case",
                    str(folder),
                    "--action",
                    "init",
                ],
                check=True,
                stdout=subprocess.DEVNULL,
                timeout=90,
            )

            def invoke(action, base=base):
                subprocess.run(
                    base + ["--action", action], check=True, timeout=60, stdout=subprocess.DEVNULL
                )

            handles = []
            processes = []

            def start(phase, flush, base=base, folder=folder, handles=handles, processes=processes):
                command = base + ["--action", "consumer", "--phase", phase]
                if flush:
                    command.append("--flush-locks")
                handle = (folder / f"{phase}.log").open("w", encoding="utf-8")
                handles.append(handle)
                process = subprocess.Popen(command, stdout=handle, stderr=handle)
                processes.append(process)
                return process

            def finished(folder=folder):
                path = folder / "progress.json"
                if not path.exists():
                    return False
                progress = json.loads(path.read_text())
                return len(progress["completed_tasks"]) >= 2

            try:
                crash = scenario.startswith("restart")
                process = start("crash" if crash else "concurrent", True)
                wait_for(lambda folder=folder: (folder / "ready").exists(), [process])
                if crash:
                    process.kill()
                    process.wait(timeout=10)
                    assert process.returncode != 0
                    invoke("inspect")
                    before = json.loads((folder / "inspection.json").read_text())
                    assert before["lock_held"]
                    (folder / "progress.json").unlink(missing_ok=True)
                    process = start("restart", scenario == "restart_flush")
                else:
                    invoke("enqueue")
                    before = json.loads((folder / "enqueue.json").read_text())
                    assert before["lock_held"] and before["pending"] == 2
                    (folder / "release").write_text("release")
                wait_for(finished, [process])
                (folder / "stop").write_text("stop")
                assert process.wait(timeout=20) == 0
                phase = "restart" if crash else "concurrent"
                after = json.loads((folder / f"{phase}.json").read_text())
                assert after["database_integrity"] == "ok"
                assert all(t["exception"] is None for t in after["completed_tasks"])
                if crash:
                    if scenario == "restart_no_flush":
                        assert after["lock_held"] and after["latest_snapshot_id"] is None
                        assert after["pending"] == (1 if variant == "patched" else 0)
                    elif variant == "baseline":
                        assert not after["lock_held"] and after["latest_snapshot_id"] is None
                        assert after["pending"] == 0
                    else:
                        assert not after["lock_held"] and after["pending"] == 0
                        assert after["latest_snapshot_id"] == after["assets"][0]["id"]
                        assert after["assets"][0]["content_matches_asset"]
                else:
                    assert after["pending"] == 0 and not after["lock_held"]
                    assert after["latest_snapshot_id"] == after["assets"][-1]["id"]
                    assert [event["asset_id"] for event in after["events"]] == [
                        row["id"] for row in after["assets"]
                    ]
                    if scenario == "distinct_seconds":
                        assert all(row["content_matches_asset"] for row in after["assets"])
                        assert after["gzip_count"] == 2
                    else:
                        assert after["gzip_count"] == 1
                        assert not after["assets"][0]["content_matches_asset"]
                        assert after["assets"][1]["content_matches_asset"]
                result.append(
                    {
                        "case": folder.name,
                        "before": before,
                        "after": after,
                        "expectations_passed": True,
                    }
                )
                write_json(root / "results.json", {"cases": result})
                print(f"PASS {folder.name}", flush=True)
            finally:
                for process in processes:
                    if process.poll() is None:
                        process.kill()
                        process.wait(timeout=10)
                for handle in handles:
                    handle.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    for name in ("baseline", "patched", "output", "source", "case"):
        parser.add_argument(f"--{name}", type=Path)
    for name in ("action", "phase", "scenario"):
        parser.add_argument(f"--{name}")
    parser.add_argument("--flush-locks", action="store_true")
    parser.add_argument("--case-filter", help="Run one named case for failure diagnosis")
    options = parser.parse_args()
    child(options) if options.action else run(options)
