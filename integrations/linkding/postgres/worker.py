"""Run real Huey consumer loops against isolated linkding PostgreSQL fixtures."""

import argparse
import gzip
import hashlib
import json
import os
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
            url="https://example.com/local-fixture",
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
                    "content_matches_asset": content == f"snapshot asset={row.id}",
                }
            )
        files = []
        for path in sorted((folder / "assets").glob("*.gz")):
            with gzip.open(path, "rb") as stream:
                payload = stream.read()
            files.append(
                {
                    "name": path.name,
                    "payload": payload.decode(),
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
            write_json(
                folder / "boundary.json",
                {
                    "boundary": "before_bookmark_save",
                    "in_atomic_block": connection.in_atomic_block,
                    "autocommit": connection.get_autocommit(),
                    "writer_sees_complete": BookmarkAsset.objects.get(pk=ids["asset"]).status
                    == BookmarkAsset.STATUS_COMPLETE,
                },
            )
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


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    for name in ("source", "case"):
        parser.add_argument(f"--{name}", type=Path, required=True)
    for name in ("action", "phase", "scenario"):
        parser.add_argument(f"--{name}")
    parser.add_argument("--flush-locks", action="store_true")
    child(parser.parse_args())
