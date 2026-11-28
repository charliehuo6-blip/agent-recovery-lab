"""Run paired recovery strategies in isolated subprocesses and persist raw evidence."""

import argparse
import json
import os
import platform
import subprocess
import sys
import tempfile
import time
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

from . import store
from .tasks import bank, digest, expected


def grade(task, target, fault, evidence, exit_codes):
    ticket = evidence["ticket"]
    audit = evidence["audit"]
    owner = "oncall" if fault == "stale_read" else "triage"
    state_ok = ticket["status"] == expected(task)
    once = len(audit) == 1
    owner_ok = ticket["owner"] == owner
    completed = bool(exit_codes) and exit_codes[-1] == 0
    return {
        "plan_correct": target == expected(task),
        "state_correct": state_ok,
        "exactly_one_effect": once,
        "concurrent_update_preserved": owner_ok,
        "worker_completed": completed,
        "success": completed and state_ok and once and owner_ok,
        "duplicate_effects": max(0, len(audit) - 1),
        "tool_calls": sum(e["kind"] == "call" for e in evidence["trace"]),
    }


def run_case(task, target, strategy, fault, max_attempts=3):
    with tempfile.TemporaryDirectory(prefix="recovery-lab-") as folder:
        db, journal = Path(folder) / "tool.sqlite", Path(folder) / "journal.json"
        store.initialize(db, task, fault)
        operation = f"resolve:{task['id']}:v1"
        codes = []
        started = time.perf_counter()
        attempts = []
        for _ in range(max_attempts):
            before = time.perf_counter()
            process = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "recovery_lab.worker",
                    "--db",
                    str(db),
                    "--journal",
                    str(journal),
                    "--strategy",
                    strategy,
                    "--operation",
                    operation,
                    "--status",
                    target,
                ],
                capture_output=True,
                timeout=30,
                env=os.environ.copy(),
            )
            codes.append(process.returncode)
            attempts.append(
                {
                    "exit_code": process.returncode,
                    "elapsed_ms": (time.perf_counter() - before) * 1000,
                }
            )
            if process.returncode not in (0, 75, 86):
                raise RuntimeError(process.stderr.decode("utf-8", "replace"))
            if process.returncode == 0:
                break
        elapsed = (time.perf_counter() - started) * 1000
        evidence = store.snapshot(db)
        return {
            "task": task,
            "target": target,
            "strategy": strategy,
            "fault": fault,
            "operation": operation,
            "attempts": attempts,
            "elapsed_ms": elapsed,
            "evidence": evidence,
            "grade": grade(task, target, fault, evidence, codes),
        }


def summarize(episodes):
    groups = defaultdict(list)
    for row in episodes:
        groups[row["strategy"], row["fault"]].append(row)
    results = []
    for (strategy, fault), rows in sorted(groups.items()):
        results.append(
            {
                "strategy": strategy,
                "fault": fault,
                "n": len(rows),
                "successes": sum(r["grade"]["success"] for r in rows),
                "duplicate_effects": sum(r["grade"]["duplicate_effects"] for r in rows),
                "lost_updates": sum(not r["grade"]["concurrent_update_preserved"] for r in rows),
                "mean_tool_calls": sum(r["grade"]["tool_calls"] for r in rows) / len(rows),
                "mean_elapsed_ms": sum(r["elapsed_ms"] for r in rows) / len(rows),
                "restarts": sum(len(r["attempts"]) - 1 for r in rows),
            }
        )
    return results


def write(path, value):
    path.write_text(json.dumps(value, indent=2, allow_nan=False) + "\n", encoding="utf-8")


def run(output, plans_path=None):
    output.mkdir(parents=True, exist_ok=False)
    tasks = bank()
    if plans_path:
        plans = json.loads(plans_path.read_text(encoding="utf-8"))
        if plans["task_digest"] != digest(tasks):
            raise ValueError("plan/task bank mismatch")
        proposals = {p["id"]: p["parsed_status"] for p in plans["plans"]}
        if set(proposals) != {t["id"] for t in tasks}:
            raise ValueError("plan coverage mismatch")
        if any(v not in ("closed", "escalated") for v in proposals.values()):
            raise ValueError("invalid model proposal: keep it recorded; do not repair silently")
    else:
        proposals = {t["id"]: expected(t) for t in tasks}
    source = Path(__file__).parent
    protocol = {
        "schema": 1,
        "created_utc": datetime.now(timezone.utc).isoformat(),
        "kind": "frozen_local_model_plans" if plans_path else "oracle_engineering_control",
        "task_digest": digest(tasks),
        "tasks": tasks,
        "strategies": list(store.STRATEGIES),
        "faults": list(store.FAULTS),
        "max_attempts": 3,
        "sources": {
            p.name: digest(p.read_text(encoding="utf-8")) for p in sorted(source.glob("*.py"))
        },
        "python": platform.python_version(),
        "platform": platform.system(),
        "plan_digest": digest(plans) if plans_path else None,
        "execution": "one real child process per attempt; os._exit(86) at crash boundaries",
        "timing": "wall time includes subprocess startup; model inference excluded",
    }
    write(output / "protocol.json", protocol)
    if plans_path:
        write(output / "plans.json", plans)
    episodes = []
    with (output / "episodes.jsonl").open("w", encoding="utf-8") as stream:
        # Rotate strategy order to reduce a fixed first/last ordering effect on timing.
        for i, task in enumerate(tasks):
            strategies = list(store.STRATEGIES[i % 3 :] + store.STRATEGIES[: i % 3])
            for fault in store.FAULTS:
                for strategy in strategies:
                    row = run_case(task, proposals[task["id"]], strategy, fault)
                    stream.write(json.dumps(row, allow_nan=False) + "\n")
                    stream.flush()
                    episodes.append(row)
            print(f"{task['id']}: {len(episodes)} episodes", flush=True)
    write(output / "summary.json", summarize(episodes))
    write(output / "completion.json", {"episodes": len(episodes), "digest": digest(episodes)})


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--plans", type=Path)
    args = parser.parse_args()
    run(args.output, args.plans)


if __name__ == "__main__":
    main()
