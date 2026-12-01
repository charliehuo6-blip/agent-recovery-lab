"""Run real Huey consumer loops against isolated linkding PostgreSQL fixtures."""

import argparse
import gzip
import hashlib
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path
from unittest import mock

from render import inspect_html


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
        "default": {
            "ENGINE": "django.db.backends.postgresql",
            "NAME": os.environ["LD_DB_DATABASE"],
            "HOST": os.environ["PGHOST"],
            "PORT": os.environ["PGPORT"],
            "USER": os.environ["PGUSER"],
            "PASSWORD": os.environ["PGPASSWORD"],
        }
    }
    settings.HUEY = dict(settings.HUEY, filename=str(folder / "queue.sqlite3"))
    settings.LD_ASSET_FOLDER = str(folder / "assets")
    settings.LD_ENABLE_SNAPSHOTS = True
    settings.LD_DISABLE_BACKGROUND_TASKS = False
    settings.LOGGING_CONFIG = None
    settings.LD_ALLOWED_INTERNAL_HOSTS = "127.0.0.1"
    settings.LD_SINGLEFILE_PATH = os.environ["ARL_SINGLEFILE"]
    settings.LD_SINGLEFILE_UBLOCK_OPTIONS = ""
    settings.LD_SINGLEFILE_OPTIONS = shlex.join(
        [
            "--browser-executable-path=" + os.environ["ARL_BROWSER"],
            "--browser-wait-until=load",
            "--browser-wait-until-delay=100",
        ]
    )
    import django

    django.setup()
    from datetime import timedelta

    from bookmarks.models import Bookmark, BookmarkAsset
    from bookmarks.services import assets, tasks
    from django.db import connection
    from huey.consumer import Consumer

    if args.action == "init":
        from django.contrib.auth.models import User
        from django.core.management import call_command
        from django.utils import timezone

        call_command("migrate", verbosity=0, interactive=False, no_color=True)
        user = User.objects.create_user(username="fixture")
        bookmark = Bookmark.objects.create(
            owner=user,
            url=os.environ["ARL_FIXTURE_URL"],
            date_added=timezone.now(),
            date_modified=timezone.now(),
        )
        asset = assets.create_snapshot_asset(bookmark)
        asset.save()
        write_json(folder / "ids.json", {"asset": asset.id, "bookmark": bookmark.id})
        return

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
                    "content_matches_asset": content is not None
                    and re.search(r"Snapshot revision (\d+)", content) is not None
                    and int(re.search(r"Snapshot revision (\d+)", content).group(1)) == row.id,
                }
            )
        files = []
        for path in sorted((folder / "assets").glob("*.gz")):
            try:
                with gzip.open(path, "rb") as stream:
                    payload = stream.read()
            except (EOFError, OSError):
                files.append({"name": path.name, "valid_gzip": False})
                continue
            view_folder = folder / "views"
            view_folder.mkdir(exist_ok=True)
            view_path = view_folder / (path.stem + ".html")
            view_path.write_bytes(payload)
            rendered = inspect_html(view_path, Path(os.environ["ARL_BROWSER"]))
            files.append(
                {
                    "name": path.name,
                    "valid_gzip": True,
                    "payload": payload.decode(),
                    "rendered": rendered,
                    "sha256": hashlib.sha256(payload).hexdigest(),
                }
            )
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
            assert cursor.fetchone() == (1,)
        return {
            "stored_files": files,
            "database_vendor": connection.vendor,
            "database_read_check": "ok",
            "assets": values,
            "latest_snapshot_id": bookmark.latest_snapshot_id,
            "lock_held": tasks._html_snapshot_lock.is_locked(),
            "pending": sum(row.status == BookmarkAsset.STATUS_PENDING for row in rows),
            "queue_depth": len(tasks.huey),
            "gzip_count": len(list((folder / "assets").glob("*.gz"))),
            "temporary_files": [p.name for p in (folder / "assets").glob("*.tmp")],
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
    original_snapshot = assets.singlefile.create_snapshot
    original_copy = shutil.copyfileobj

    def pause(boundary):
        if args.phase != "crash" or args.scenario != boundary:
            return
        write_json(
            folder / "boundary.json",
            {
                "boundary": boundary,
                "in_atomic_block": connection.in_atomic_block,
                "autocommit": connection.get_autocommit(),
            },
        )
        (folder / "ready").write_text("ready")
        while True:
            time.sleep(0.05)

    def copy_file(source, destination, *a, **kw):
        if args.phase == "crash" and args.scenario == "mid_gzip":
            destination.write(source.read(64))
            destination.flush()
            pause("mid_gzip")
        return original_copy(source, destination, *a, **kw)

    def helper(asset):
        state.asset_id = asset.id
        result = original_helper(asset)
        pause("after_commit")
        return result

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
        (folder / "revision.txt").write_text(str(identity))
        if args.phase == "restart" and args.scenario == "failed_retry":
            missing_browser = folder / "missing-browser.exe"
            assert not missing_browser.exists()
            settings.LD_SINGLEFILE_OPTIONS = shlex.join(
                [
                    "--browser-executable-path=" + str(missing_browser),
                ]
            )
            observation = {
                "existing_temporary_file": Path(path).is_file(),
                "temporary_sha256_before": hashlib.sha256(Path(path).read_bytes()).hexdigest(),
                "mechanism": "SingleFile with nonexistent browser executable",
            }
            popen = subprocess.Popen

            def failed_process(*a, **kw):
                process = popen(*a, **kw)
                wait = process.wait

                def record_wait(*wa, **wkw):
                    code = wait(*wa, **wkw)
                    observation["exit_code"] = code
                    observation["temporary_sha256_after"] = (
                        hashlib.sha256(Path(path).read_bytes()).hexdigest()
                        if Path(path).exists()
                        else None
                    )
                    write_json(folder / "failure-injection.json", observation)
                    return code

                process.wait = record_wait
                return process

            with mock.patch.object(subprocess, "Popen", side_effect=failed_process):
                original_snapshot(url, path)
            return
        if args.phase == "restart" and args.scenario == "killed_retry":
            # Stop the real capture process while Chrome waits for the local CSS.
            (folder / "hold-browser").touch()
            observation = {
                "existing_temporary_file": Path(path).is_file(),
                "temporary_sha256_before": hashlib.sha256(Path(path).read_bytes()).hexdigest(),
                "mechanism": "terminate SingleFile tree while Chrome awaits local CSS",
            }
            popen = subprocess.Popen

            def observed_process(*a, **kw):
                process = popen(*a, **kw)
                wait = process.wait

                def observed_wait(*wa, **wkw):
                    deadline = time.monotonic() + 90
                    while not (folder / "browser-waiting").exists():
                        if time.monotonic() > deadline:
                            raise TimeoutError("Browser did not request held CSS")
                        time.sleep(0.05)
                    if os.name == "nt":
                        killer = popen(
                            ["taskkill", "/PID", str(process.pid), "/T", "/F"],
                            stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL,
                        )
                        # A descendant may exit before taskkill reaches it. Its
                        # command status is distinct from the capture's exit.
                        observation["termination_command_exit_code"] = killer.wait(timeout=20)
                    else:
                        os.killpg(process.pid, 9)
                    code = wait(*wa, **wkw)
                    (folder / "hold-browser").unlink(missing_ok=True)
                    observation["exit_code"] = code
                    observation["temporary_sha256_after"] = (
                        hashlib.sha256(Path(path).read_bytes()).hexdigest()
                        if Path(path).exists()
                        else None
                    )
                    write_json(folder / "failure-injection.json", observation)
                    return code

                process.wait = observed_wait
                return process

            with mock.patch.object(subprocess, "Popen", side_effect=observed_process):
                original_snapshot(url, path)
            return
        original_snapshot(url, path)
        assert Path(path).is_file() and Path(path).stat().st_size > 0
        pause("after_capture")
        pause("failed_retry")
        pause("killed_retry")

    def bookmark_save(bookmark, *positional, **keywords):
        if bookmark.latest_snapshot_id == ids["asset"]:
            pause("before_bookmark")
        return original_save(bookmark, *positional, **keywords)

    @tasks.huey.post_execute()
    def record_completion(task, value, exception):
        if getattr(state, "asset_id", None) == ids["asset"]:
            pause("task_return")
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
        deadline = time.monotonic() + 240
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
        mock.patch.object(Bookmark, "save", new=bookmark_save),
        mock.patch.object(shutil, "copyfileobj", new=copy_file),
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


def wait_for(predicate, processes, seconds=240):
    deadline = time.monotonic() + seconds
    while not predicate():
        if any(process.poll() is not None for process in processes):
            raise RuntimeError("Consumer exited before the expected observation")
        if time.monotonic() > deadline:
            raise TimeoutError("Expected observation did not arrive")
        time.sleep(0.05)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    for name in ("source", "case"):
        parser.add_argument(f"--{name}", type=Path, required=True)
    for name in ("action", "phase", "scenario"):
        parser.add_argument(f"--{name}")
    parser.add_argument("--flush-locks", action="store_true")
    child(parser.parse_args())
