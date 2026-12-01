"""Compare two independently applicable patches using real consumer cases."""

import argparse
import hashlib
import json
import os
import subprocess
import sys
import uuid
from pathlib import Path

import psycopg
from fixture import Fixture
from psycopg import sql
from worker import wait_for, write_json


def kill_consumer(process):
    if os.name == "nt":
        subprocess.run(
            ["taskkill", "/PID", str(process.pid), "/T", "/F"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=20,
        )
    else:
        process.kill()
    process.wait(timeout=10)


def run(args):
    root = args.output.resolve()
    root.mkdir(parents=True, exist_ok=False)
    assert os.environ.get("PGHOST") in ("127.0.0.1", "localhost", "::1"), (
        "Use a local disposable server"
    )
    result = []
    with psycopg.connect(dbname="postgres", autocommit=True) as admin:
        server_version = admin.execute("SELECT version()").fetchone()[0]
    prefix = "arl_" + uuid.uuid4().hex[:12]
    sources = {}
    script = str(Path(__file__).with_name("worker.py").resolve())
    for variant, source in (
        ("baseline", args.baseline),
        ("atomic", args.atomic),
        ("filename", args.filename),
        ("combined", args.combined),
    ):
        production = source / "bookmarks/services/assets.py"
        sources[variant] = {
            "assets_sha256": hashlib.sha256(
                production.read_bytes().replace(b"\r\n", b"\n")
            ).hexdigest()
        }
        for scenario in ("normal", "restart_flush", "same_second"):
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
            database = prefix + "_" + str(len(result))
            fixture = Fixture(folder)
            fixture.__enter__()
            environment = dict(
                os.environ,
                LD_DB_ENGINE="postgres",
                LD_DB_DATABASE=database,
                ARL_FIXTURE_URL=fixture.url,
                NO_PROXY="127.0.0.1,localhost",
            )
            with psycopg.connect(dbname="postgres", autocommit=True) as admin:
                admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(database)))

            def invoke(action, base=base, environment=environment):
                subprocess.run(
                    base + ["--action", action],
                    check=True,
                    timeout=60,
                    stdout=subprocess.DEVNULL,
                    env=environment,
                )

            handles = []
            processes = []

            def start(
                phase,
                flush,
                base=base,
                folder=folder,
                handles=handles,
                processes=processes,
                environment=environment,
            ):
                command = base + ["--action", "consumer", "--phase", phase]
                if flush:
                    command.append("--flush-locks")
                handle = (folder / f"{phase}.log").open("w", encoding="utf-8")
                handles.append(handle)
                process = subprocess.Popen(command, stdout=handle, stderr=handle, env=environment)
                processes.append(process)
                return process

            def finished(folder=folder):
                path = folder / "progress.json"
                if not path.exists():
                    return False
                try:
                    progress = json.loads(path.read_text())
                except (PermissionError, FileNotFoundError):
                    # Windows can briefly deny reads while the worker replaces this file.
                    return False
                return len(progress["completed_tasks"]) >= 2

            try:
                subprocess.run(
                    [
                        sys.executable,
                        script,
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
                    env=environment,
                )
                crash = scenario.startswith("restart")
                normal = scenario == "normal"
                if normal:
                    invoke("inspect")
                    before = json.loads((folder / "inspection.json").read_text())
                process = start("crash" if crash else "normal" if normal else "concurrent", True)
                if not normal:
                    wait_for(lambda folder=folder: (folder / "ready").exists(), [process])
                boundary = None
                killed_exit_code = None
                if crash:
                    boundary = json.loads((folder / "boundary.json").read_text())
                    kill_consumer(process)
                    assert process.returncode != 0
                    killed_exit_code = process.returncode
                    invoke("inspect")
                    before = json.loads((folder / "inspection.json").read_text())
                    assert before["lock_held"]
                    atomic = variant in ("atomic", "combined")
                    assert before["pending"] == int(atomic)
                    assert boundary["in_atomic_block"] == atomic
                    assert boundary["autocommit"] != atomic
                    assert boundary["writer_sees_complete"]
                    assert before["gzip_count"] == 1
                    assert before["latest_snapshot_id"] is None
                    (folder / "progress.json").unlink(missing_ok=True)
                    process = start("restart", scenario == "restart_flush")
                elif not normal:
                    invoke("enqueue")
                    before = json.loads((folder / "enqueue.json").read_text())
                    assert before["lock_held"] and before["pending"] == 2
                    (folder / "release").write_text("release")
                wait_for(finished, [process])
                (folder / "stop").write_text("stop")
                assert process.wait(timeout=20) == 0
                phase = "restart" if crash else "normal" if normal else "concurrent"
                after = json.loads((folder / f"{phase}.json").read_text())
                assert after["database_read_check"] == "ok"
                assert all(t["exception"] is None for t in after["completed_tasks"])
                if crash:
                    if scenario == "restart_no_flush":
                        assert after["lock_held"] and after["latest_snapshot_id"] is None
                        assert after["pending"] == (1 if variant in ("atomic", "combined") else 0)
                    elif variant in ("baseline", "filename"):
                        assert not after["lock_held"] and after["latest_snapshot_id"] is None
                        assert after["pending"] == 0
                    else:
                        assert not after["lock_held"] and after["pending"] == 0
                        assert after["latest_snapshot_id"] == after["assets"][0]["id"]
                        assert after["assets"][0]["content_matches_asset"]
                elif normal:
                    assert after["pending"] == 0 and not after["lock_held"]
                    assert len(after["assets"]) == 1
                    assert after["latest_snapshot_id"] == after["assets"][0]["id"]
                    assert after["assets"][0]["content_matches_asset"]
                else:
                    assert after["pending"] == 0 and not after["lock_held"]
                    assert after["latest_snapshot_id"] == after["assets"][-1]["id"]
                    assert [event["asset_id"] for event in after["events"]] == [
                        row["id"] for row in after["assets"]
                    ]
                    if scenario == "distinct_seconds" or variant in ("filename", "combined"):
                        assert all(row["content_matches_asset"] for row in after["assets"])
                        assert after["gzip_count"] == 2
                    else:
                        assert after["gzip_count"] == 1
                        assert not after["assets"][0]["content_matches_asset"]
                        assert after["assets"][1]["content_matches_asset"]
                for state in (before, after):
                    for saved in state["stored_files"]:
                        rendered = saved["rendered"]
                        assert rendered["body"] == "A local page saved through linkding."
                        assert rendered["color"] == "rgb(18, 52, 86)"
                        assert rendered["image_width"] == 4 and rendered["image_embedded"]
                        assert rendered["external_stylesheets"] == 0
                        assert rendered["blocked_http_requests"] == 0
                with fixture.guard:
                    http_requests = list(fixture.requests)
                assert {"/page", "/style.css", "/picture.png"}.issubset(
                    {r["path"] for r in http_requests if r["method"] == "GET"}
                )
                result.append(
                    {
                        "case": folder.name,
                        "boundary": boundary,
                        "killed_exit_code": killed_exit_code,
                        "http_requests": http_requests,
                        "before": before,
                        "after": after,
                        "expectations_passed": True,
                    }
                )
                write_json(
                    root / "results.json",
                    {"server_version": server_version, "sources": sources, "cases": result},
                )
                print(f"PASS {folder.name}", flush=True)
            finally:
                for process in processes:
                    if process.poll() is None:
                        kill_consumer(process)
                for handle in handles:
                    handle.close()
                fixture.__exit__(None, None, None)
                with psycopg.connect(dbname="postgres", autocommit=True) as admin:
                    admin.execute(
                        sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(database))
                    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    for name in ("baseline", "atomic", "filename", "combined", "output"):
        parser.add_argument(f"--{name}", type=Path, required=True)
    parser.add_argument("--case-filter")
    run(parser.parse_args())
