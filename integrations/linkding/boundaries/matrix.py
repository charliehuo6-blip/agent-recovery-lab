"""Kill owned consumers at persistence boundaries and grade durable state."""

import argparse
import hashlib
import json
import os
import subprocess
import sys
import time
import uuid
from pathlib import Path

import psycopg
from fixture import Fixture
from psycopg import sql
from worker import wait_for, write_json

SCENARIOS = (
    "normal",
    "during_capture",
    "after_capture",
    "mid_gzip",
    "before_bookmark",
    "after_commit",
    "task_return",
    "failed_retry",
    "killed_retry",
)


def kill(process):
    # Target only a process created by this harness and its descendants.
    if os.name == "nt":
        subprocess.run(
            ["taskkill", "/PID", str(process.pid), "/T", "/F"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=20,
            check=True,
        )
    else:
        os.killpg(process.pid, 9)
    process.wait(timeout=20)


def grade(case):
    scenario, variant = case["scenario"], case["variant"]
    before, after = case["before"], case["after"]
    assert after["database_read_check"] == "ok"
    assert len(after["assets"]) == 1 and after["pending"] == 0
    assert not after["lock_held"]
    orphaned_retry = variant == "combined" and scenario in ("after_capture", "mid_gzip")
    assert len(after["temporary_files"]) == int(orphaned_retry)
    row = after["assets"][0]
    rejected = scenario in ("failed_retry", "killed_retry") and variant == "checked"
    assert row["status"] == ("failure" if rejected else "complete")
    assert after["latest_snapshot_id"] == (None if rejected else row["id"])
    assert len(after["events"]) == (0 if scenario in ("after_commit", "task_return") else 1)
    if scenario != "normal":
        assert case["killed_exit_code"] != 0
        committed = scenario in ("after_commit", "task_return")
        assert before["pending"] == int(not committed)
        assert before["latest_snapshot_id"] == (row["id"] if committed else None)
        assert case["boundary"]["boundary"] == scenario
    if scenario == "mid_gzip":
        assert any(not f["valid_gzip"] for f in before["stored_files"])
    if scenario in ("failed_retry", "killed_retry"):
        assert case["failure_injection"]["existing_temporary_file"]
        assert case["failure_injection"]["exit_code"] != 0
    if rejected:
        assert after["gzip_count"] == 0
    else:
        assert after["gzip_count"] == 1 and row["content_matches_asset"]
        saved = after["stored_files"][0]
        assert saved["valid_gzip"]
        view = saved["rendered"]
        assert view["marker"] == "Snapshot revision 1"
        assert view["body"] == "A local page saved through linkding."
        assert view["color"] == "rgb(18, 52, 86)"
        assert view["image_width"] == 4 and view["image_embedded"]
        assert view["blocked_http_requests"] == 0 and view["external_stylesheets"] == 0


def run(args):
    root = args.output.resolve()
    root.mkdir(parents=True, exist_ok=False)
    assert os.environ["PGHOST"] in ("127.0.0.1", "localhost", "::1")
    assert args.repeats > 0
    cases = []
    sources = {}
    prefix = "arl_" + uuid.uuid4().hex[:12]
    script = Path(__file__).with_name("worker.py").resolve()
    with psycopg.connect(dbname="postgres", autocommit=True) as admin:
        version = admin.execute("SELECT version()").fetchone()[0]
    for variant in ("combined", "checked"):
        source = getattr(args, variant).resolve()
        sources[variant] = {
            name: hashlib.sha256(
                (source / "bookmarks/services" / name).read_bytes().replace(b"\r\n", b"\n")
            ).hexdigest()
            for name in ("assets.py", "singlefile.py", "tasks.py")
        }
        for scenario in SCENARIOS:
            for repeat in range(1, args.repeats + 1):
                label = f"{variant}_{scenario}_{repeat}"
                if args.case_filter and args.case_filter not in (f"{variant}_{scenario}", scenario):
                    continue
                folder = root / label
                (folder / "assets").mkdir(parents=True)
                database = prefix + "_" + str(len(cases))
                base = [
                    sys.executable,
                    str(script),
                    "--source",
                    str(source),
                    "--case",
                    str(folder),
                    "--scenario",
                    scenario,
                ]
                handles, processes = [], []
                with Fixture(folder) as fixture:
                    env = dict(
                        os.environ,
                        LD_DB_ENGINE="postgres",
                        LD_DB_DATABASE=database,
                        ARL_FIXTURE_URL=fixture.url,
                        NO_PROXY="127.0.0.1,localhost",
                    )
                    with psycopg.connect(dbname="postgres", autocommit=True) as admin:
                        admin.execute(
                            sql.SQL("CREATE DATABASE {}").format(sql.Identifier(database))
                        )

                    def invoke(action, folder=folder, base=base, env=env):
                        with (folder / f"{action}.log").open("w") as log:
                            subprocess.run(
                                base + ["--action", action],
                                env=env,
                                stdout=log,
                                stderr=log,
                                check=True,
                                timeout=120,
                            )

                    def inspect(invoke=invoke, folder=folder):
                        invoke("inspect")
                        return json.loads((folder / "inspection.json").read_text())

                    def start(
                        phase,
                        folder=folder,
                        handles=handles,
                        base=base,
                        env=env,
                        processes=processes,
                    ):
                        handle = (folder / f"{phase}.log").open("w")
                        handles.append(handle)
                        process = subprocess.Popen(
                            base + ["--action", "consumer", "--phase", phase, "--flush-locks"],
                            env=env,
                            stdout=handle,
                            stderr=handle,
                            start_new_session=True,
                        )
                        processes.append(process)
                        return process

                    def finished(folder=folder):
                        try:
                            progress = json.loads((folder / "progress.json").read_text())
                        except (PermissionError, FileNotFoundError):
                            return False
                        return len(progress["completed_tasks"]) >= 2

                    try:
                        invoke("init")
                        boundary, killed = None, None
                        if scenario == "normal":
                            before = inspect()
                            began = time.monotonic()
                            process = start("normal")
                        else:
                            if scenario == "during_capture":
                                (folder / "hold-browser").touch()
                            process = start("crash")
                            marker = "browser-waiting" if scenario == "during_capture" else "ready"
                            wait_for(
                                lambda folder=folder, marker=marker: (folder / marker).exists(),
                                [process],
                            )
                            boundary = (
                                {"boundary": scenario, "observed": "Chrome requested CSS"}
                                if scenario == "during_capture"
                                else json.loads((folder / "boundary.json").read_text())
                            )
                            kill(process)
                            killed = process.returncode
                            (folder / "hold-browser").unlink(missing_ok=True)
                            before = inspect()
                            (folder / "progress.json").unlink(missing_ok=True)
                            began = time.monotonic()
                            process = start("restart")
                        wait_for(finished, [process])
                        elapsed = time.monotonic() - began
                        (folder / "stop").touch()
                        assert process.wait(timeout=60) == 0
                        phase = "normal" if scenario == "normal" else "restart"
                        after = json.loads((folder / f"{phase}.json").read_text())
                        case = dict(
                            case=label,
                            variant=variant,
                            scenario=scenario,
                            repeat=repeat,
                            boundary=boundary,
                            killed_exit_code=killed,
                            before=before,
                            after=after,
                            consumer_completion_seconds=round(elapsed, 3),
                        )
                        if scenario in ("failed_retry", "killed_retry"):
                            case["failure_injection"] = json.loads(
                                (folder / "failure-injection.json").read_text()
                            )
                        grade(case)
                        with fixture.guard:
                            case["http_requests"] = list(fixture.requests)
                        case["expectations_passed"] = True
                        cases.append(case)
                        write_json(
                            root / "results.json",
                            dict(
                                server_version=version,
                                sources=sources,
                                repeats=args.repeats,
                                cases=cases,
                            ),
                        )
                        print(f"PASS {label}", flush=True)
                    finally:
                        (folder / "hold-browser").unlink(missing_ok=True)
                        for process in processes:
                            if process.poll() is None:
                                kill(process)
                        for handle in handles:
                            handle.close()
                        with psycopg.connect(dbname="postgres", autocommit=True) as admin:
                            admin.execute(
                                sql.SQL("DROP DATABASE {} WITH (FORCE)").format(
                                    sql.Identifier(database)
                                )
                            )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    for name in ("combined", "checked", "output"):
        parser.add_argument(f"--{name}", type=Path, required=True)
    parser.add_argument("--case-filter")
    parser.add_argument("--repeats", type=int, default=2)
    run(parser.parse_args())
