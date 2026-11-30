"""Run a real SqliteHuey consumer crash matrix with fresh recovery processes."""

import argparse
import hashlib
import importlib.metadata
import json
import os
import platform
import subprocess
import sys
import time
from pathlib import Path

import huey

ROOT = Path(__file__).resolve().parents[2]
WORKER = Path(__file__).with_name("worker.py")
STRATEGIES = ("native", "replay", "durable")
SCENARIOS = ("enqueue_gap", "before_effect", "inside_transaction", "after_commit", "success")
SOURCES = (
    "src/recovery_lab/ledger_outbox.py",
    "integrations/huey/application.py",
    "integrations/huey/worker.py",
    "integrations/huey/run.py",
    "integrations/huey/requirements.txt",
)


def write(path, data):
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def execute(work, command, phase, processes, *, crash=False):
    env = dict(os.environ)
    env.pop("PYTHONPATH", None)
    env["PYTHONIOENCODING"] = "utf-8"
    log = work / f"{len(processes):02d}-{command}-{phase}.log"
    with log.open("w", encoding="utf-8") as stream:
        child = subprocess.Popen(
            [sys.executable, str(WORKER), command, "--work", str(work), "--phase", phase],
            stdout=stream,
            stderr=stream,
            env=env,
        )
        boundary = None
        try:
            if crash:
                deadline = time.monotonic() + 30
                while not (work / "gate.json").exists():
                    if child.poll() is not None or time.monotonic() > deadline:
                        raise RuntimeError(
                            "consumer exited or timed out before fault gate; inspect private logs"
                        )
                    time.sleep(0.01)
                # A complete gate file is not needed to decide the kill point: it is
                # created only after the task records the boundary event with fsync.
                boundary = read(work / "config.json")["scenario"]
                child.kill()
            code = child.wait(timeout=40)
        finally:
            if child.poll() is None:
                child.kill()
                child.wait(timeout=10)
    processes.append(
        {
            "seq": len(processes),
            "command": command,
            "phase": phase,
            "exit": code,
            "hard_killed": crash,
            "boundary": boundary,
        }
    )
    expected = (
        86
        if command == "prepare" and read(work / "config.json")["scenario"] == "enqueue_gap"
        else 0
    )
    if (crash and code == 0) or (not crash and code != expected):
        raise RuntimeError("unexpected child exit; inspect private logs")


def episode(folder, repeat, strategy, scenario):
    key = f"{repeat}-{strategy}-{scenario}"
    work = folder / key
    work.mkdir()
    config = {
        "id": key,
        "repeat": repeat,
        "strategy": strategy,
        "scenario": scenario,
        "operation": key,
        "amount": 100,
    }
    write(work / "config.json", config)
    processes = []
    if scenario in ("concurrent", "conflict"):
        execute(work, "control", "control", processes)
    else:
        execute(work, "prepare", "initial", processes)
        if scenario != "enqueue_gap":
            execute(work, "consume", "initial", processes, crash=scenario != "success")
    execute(work, "inspect", "before_recovery", processes)
    execute(work, "recover", "recovery", processes)
    execute(work, "inspect", "after_recovery", processes)
    # All earlier processes have exited. Read the databases from a new process.
    execute(work, "inspect", "reopened", processes)
    row = {
        **config,
        "processes": processes,
        "snapshots": {
            name: read(work / f"{name}-snapshot.json")
            for name in ("before_recovery", "after_recovery", "reopened")
        },
        "results": {
            p.stem.removesuffix("-results"): read(p) for p in sorted(work.glob("*-results.json"))
        },
        "events": {
            p.stem.removesuffix("-events"): [
                json.loads(line) for line in p.read_text(encoding="utf-8").splitlines()
            ]
            for p in sorted(work.glob("*-events.jsonl"))
        },
    }
    if scenario == "conflict":
        row["conflicts_rejected"] = read(work / "conflicts.json")
    return row


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--work", type=Path, required=True, help="new private work directory")
    parser.add_argument(
        "--output", type=Path, required=True, help="new shareable evidence directory"
    )
    parser.add_argument("--repeats", type=int, default=3)
    args = parser.parse_args()
    if args.repeats < 1 or args.work.exists() or args.output.exists():
        parser.error("positive repeats and two new directories are required")
    work, output = args.work.resolve(), args.output.resolve()
    if work == output or work.is_relative_to(output) or output.is_relative_to(work):
        parser.error("private work and public output must be separate directories")
    version = importlib.metadata.version("huey")
    if version != "3.5.4":
        parser.error("install the pinned Huey 3.5.4 requirements")
    work.mkdir(parents=True)
    output.mkdir(parents=True)
    write(output / "status.json", {"status": "incomplete"})
    source_root = Path(huey.__file__).parent
    protocol = {
        "huey_version": version,
        "python": platform.python_version(),
        "platform": platform.system(),
        "upstream_tag_commit": "5aba8d35a2504a35be46d39734d02eebb1471c62",
        "upstream_sources": {
            name: hashlib.sha256(
                (source_root / name).read_text(encoding="utf-8").encode()
            ).hexdigest()
            for name in ("api.py", "storage.py", "consumer.py")
        },
        "repeats": args.repeats,
        "strategies": list(STRATEGIES),
        "scenarios": list(SCENARIOS),
        "controls": ["concurrent", "conflict"],
        "amount": 100,
        "sources": {
            name: hashlib.sha256((ROOT / name).read_text(encoding="utf-8").encode()).hexdigest()
            for name in SOURCES
        },
        "fault": "consumer hard kill at event gate; producer enqueue gap uses os._exit(86)",
        "effect": "local SQLite ledger posting; not an HTTP effect or real financial transaction",
        "queue": "unmodified SqliteHuey; fsync=True; real thread consumer; task retries=1",
    }
    write(output / "protocol.json", protocol)
    start = time.perf_counter()
    rows = []
    with (output / "episodes.jsonl").open("w", encoding="utf-8") as stream:
        for repeat in range(args.repeats):
            cells = [(s, c) for s in STRATEGIES for c in SCENARIOS]
            cells += [("durable", c) for c in ("concurrent", "conflict")]
            for strategy, scenario in cells:
                row = episode(work, repeat, strategy, scenario)
                rows.append(row)
                stream.write(json.dumps(row) + "\n")
                stream.flush()
                print(f"Recorded {row['id']}", flush=True)
    write(
        output / "status.json",
        {
            "status": "completed",
            "episodes": len(rows),
            "elapsed_seconds": round(time.perf_counter() - start, 2),
        },
    )
    write(
        output / "manifest.json",
        {
            p.name: hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(output.iterdir())
            if p.name != "manifest.json"
        },
    )
    print(f"Recorded {len(rows)} cases. Run scripts/audit_huey.py to verify outcomes.")


if __name__ == "__main__":
    main()
