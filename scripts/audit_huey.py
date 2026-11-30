"""Audit exported Huey crash evidence without installing Huey or starting workers."""

import argparse
import hashlib
import itertools
import json
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCENARIOS = ["enqueue_gap", "before_effect", "inside_transaction", "after_commit", "success"]
STRATEGIES = ["native", "replay", "durable"]
UPSTREAM_HASHES = {
    "api.py": "01981269abe2050b26287a1329a5a12fca1326ebeff0d4a96ffb03b01d3cef71",
    "storage.py": "48fc84f5b9e808063787836a6017c80882b0218409f5ed28a1d042d6175b5b88",
    "consumer.py": "45476e913f83c80772f408e8088d2afd39229053702d5a19c3ff93d0e1568916",
}


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def audit(folder, check_sources=True):
    protocol = read(folder / "protocol.json")
    rows = [
        json.loads(line)
        for line in (folder / "episodes.jsonl").read_text(encoding="utf-8").splitlines()
    ]
    assert protocol["huey_version"] == "3.5.4"
    assert protocol["upstream_sources"] == UPSTREAM_HASHES
    assert protocol["upstream_tag_commit"] == "5aba8d35a2504a35be46d39734d02eebb1471c62"
    assert protocol["strategies"] == STRATEGIES and protocol["scenarios"] == SCENARIOS
    assert protocol["controls"] == ["concurrent", "conflict"] and protocol["amount"] == 100
    repeats = protocol["repeats"]
    assert type(repeats) is int and repeats > 0
    expected = set(itertools.product(range(repeats), STRATEGIES, SCENARIOS))
    expected |= {(r, "durable", c) for r in range(repeats) for c in ("concurrent", "conflict")}
    cells = Counter((r["repeat"], r["strategy"], r["scenario"]) for r in rows)
    assert set(cells) == expected and all(count == 1 for count in cells.values())
    assert len({r["id"] for r in rows}) == len(rows)
    status = read(folder / "status.json")
    assert status["status"] == "completed" and status["episodes"] == len(rows)
    assert set(protocol["sources"]) == {
        "src/recovery_lab/ledger_outbox.py",
        "integrations/huey/application.py",
        "integrations/huey/worker.py",
        "integrations/huey/run.py",
        "integrations/huey/requirements.txt",
    }
    if check_sources:
        for name, digest in protocol["sources"].items():
            assert (
                hashlib.sha256((ROOT / name).read_text(encoding="utf-8").encode()).hexdigest()
                == digest
            )
    if (folder / "manifest.json").exists():
        manifest = read(folder / "manifest.json")
        assert set(manifest) == {
            p.name for p in folder.iterdir() if p.is_file() and p.name != "manifest.json"
        }
        for name, digest in manifest.items():
            assert hashlib.sha256((folder / name).read_bytes()).hexdigest() == digest

    totals = {strategy: Counter() for strategy in STRATEGIES}
    controls = Counter()
    process_count = 0
    killed_count = 0
    for row in rows:
        strategy, scenario, operation = row["strategy"], row["scenario"], row["operation"]
        assert row["id"] == operation == f"{row['repeat']}-{strategy}-{scenario}"
        assert row["amount"] == 100
        control = scenario in ("concurrent", "conflict")
        crashed = scenario in ("before_effect", "inside_transaction", "after_commit")
        before, after, reopened = (
            row["snapshots"][p] for p in ("before_recovery", "after_recovery", "reopened")
        )
        assert after == reopened
        processes = row["processes"]
        expected_processes = [("control", "control")] if control else [("prepare", "initial")]
        if not control and scenario != "enqueue_gap":
            expected_processes.append(("consume", "initial"))
        expected_processes += [
            ("inspect", "before_recovery"),
            ("recover", "recovery"),
            ("inspect", "after_recovery"),
            ("inspect", "reopened"),
        ]
        assert [(p["command"], p["phase"]) for p in processes] == expected_processes
        assert [p["seq"] for p in processes] == list(range(len(processes)))
        for process in processes:
            killed = process["command"] == "consume" and crashed
            assert process["hard_killed"] is killed
            assert process["boundary"] == (scenario if killed else None)
            if killed:
                assert process["exit"] != 0
                killed_count += 1
            else:
                assert process["exit"] == (
                    86 if scenario == "enqueue_gap" and process["command"] == "prepare" else 0
                )
        process_count += len(processes)

        expected_before = int(control or scenario in ("after_commit", "success"))
        expected_after = (
            expected_before
            if strategy == "native"
            else 2
            if strategy == "replay" and scenario == "after_commit"
            else 1
        )
        for snap, count in (
            (before, expected_before),
            (after, expected_after),
            (reopened, expected_after),
        ):
            ledger = snap["ledger"]
            assert ledger["integrity"] == "ok"
            assert snap["queue_size"] == snap["scheduled"] == 0
            assert ledger["postings"] == [[i + 1, operation, 100] for i in range(count)]
            durable = strategy == "durable"
            assert ledger["intents"] == ([[operation, 100]] if durable else [])
            assert ledger["receipts"] == ([[operation, 1]] if durable and count else [])
            assert snap["pending"] == ([[operation, 100]] if durable and not count else [])
            original = snap["original_results"]
            assert len(original) == (0 if scenario == "enqueue_gap" or control else 1)
            assert list(original.values()) == (
                [] if not original else [1 if scenario == "success" else None]
            )

        events = row["events"]
        initial = events.get("control" if control else "initial", [])
        starts = [e for e in initial if e["event"] == "task_started"]
        assert len(starts) == (
            2 if scenario == "concurrent" else 0 if scenario == "enqueue_gap" else 1
        )
        assert all(e["operation"] == operation and e["amount"] == 100 for e in starts)
        gates = [e for e in initial if e["event"] == "gate"]
        assert gates == ([{"event": "gate", "boundary": scenario}] if crashed else [])
        if not control:
            sequence = ["producer_ready"]
            if scenario == "enqueue_gap":
                sequence.append("producer_crash_before_enqueue")
            else:
                sequence.append("task_started")
                if scenario in ("after_commit", "success"):
                    sequence.append("effect_returned")
                if crashed:
                    sequence.append("gate")
            assert [e["event"] for e in initial] == sequence
        if scenario == "enqueue_gap":
            assert initial == [
                {"event": "producer_ready"},
                {"event": "producer_crash_before_enqueue"},
            ]
        returns = [e for e in initial if e["event"] == "effect_returned"]
        assert len(returns) == (2 if scenario == "concurrent" else expected_before)
        assert all(e["receipt"] == 1 and e["operation"] == operation for e in returns)
        recovery_starts = [e for e in events["recovery"] if e["event"] == "task_started"]
        should_replay = (strategy == "replay" and scenario != "success") or (
            strategy == "durable" and expected_before == 0
        )
        assert len(recovery_starts) == int(should_replay)
        assert all(e["operation"] == operation and e["amount"] == 100 for e in recovery_starts)
        recovery_results = list(row["results"]["recovery"].values())
        assert recovery_results.count("consumer-responsive") == 1
        assert sorted(v for v in recovery_results if type(v) is int) == (
            [expected_after] if should_replay else []
        )
        assert len(recovery_results) == 1 + int(should_replay)
        assert [e["event"] for e in events["recovery"]] == (
            ["task_started", "effect_returned", "probe_completed"]
            if should_replay
            else ["probe_completed"]
        )
        for event in events["recovery"]:
            if event["event"] == "effect_returned":
                assert event["receipt"] == expected_after and event["operation"] == operation
        if scenario == "success":
            assert list(row["results"]["initial"].values()) == [1]
        if control:
            assert sorted(row["results"]["control"].values()) == (
                [1, 1] if scenario == "concurrent" else [1]
            )
            if scenario == "conflict":
                assert row["conflicts_rejected"] == ["submit", "apply"]
            controls[scenario] += 1
        else:
            # Native crash-after-commit has a posting but no completion receipt.
            resolved = strategy != "native" or scenario == "success"
            totals[strategy]["cases"] += 1
            totals[strategy]["completed_once"] += int(expected_after == 1 and resolved)
            totals[strategy]["missing_effect"] += int(expected_after == 0)
            totals[strategy]["extra_postings"] += max(expected_after - 1, 0)
            totals[strategy]["committed_without_result"] += int(
                expected_after == 1 and not resolved
            )
    return {
        "episodes": len(rows),
        "fresh_processes": process_count,
        "hard_killed_consumers": killed_count,
        "strategies": {k: dict(v) for k, v in totals.items()},
        "controls": dict(controls),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    args = parser.parse_args()
    print(json.dumps(audit(args.folder), indent=2))


if __name__ == "__main__":
    main()
