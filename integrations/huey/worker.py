"""Fresh producer, consumer and verifier processes for the Huey experiment."""

import argparse
import json
import os
from pathlib import Path

from application import build, consume


def write(path, value):
    path.write_text(json.dumps(value, indent=2) + "\n", encoding="utf-8")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=["prepare", "consume", "recover", "inspect", "control"])
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--phase", default="initial")
    args = parser.parse_args()
    cfg = json.loads((args.work / "config.json").read_text())
    queue, ledger, credit, probe, event = build(
        args.work, cfg["strategy"], cfg["scenario"], args.phase
    )
    operation, amount = cfg["operation"], cfg["amount"]
    if args.command == "prepare":
        if cfg["strategy"] == "durable":
            ledger.submit(operation, amount)
        event("producer_ready")
        if cfg["scenario"] == "enqueue_gap":
            event("producer_crash_before_enqueue")
            os._exit(86)
        result = credit(operation, amount)
        write(args.work / "initial-targets.json", [result.id])
    elif args.command == "consume":
        targets = json.loads((args.work / f"{args.phase}-targets.json").read_text())
        consume(queue, targets, args.work, args.phase)
    elif args.command == "recover":
        targets = []
        if cfg["strategy"] == "replay" and cfg["scenario"] != "success":
            targets.append(credit(operation, amount).id)
        elif cfg["strategy"] == "durable":
            for key, value in ledger.pending():
                targets.append(credit(key, value).id)
        # A probe after restart establishes that the new consumer is working.
        targets.append(probe().id)
        write(args.work / f"{args.phase}-targets.json", targets)
        consume(queue, targets, args.work, args.phase)
    elif args.command == "inspect":
        first = args.work / "initial-targets.json"
        original = json.loads(first.read_text()) if first.exists() else []
        results = {task_id: queue.result(task_id, preserve=True) for task_id in original}
        write(
            args.work / f"{args.phase}-snapshot.json",
            {
                "ledger": ledger.snapshot(),
                "pending": [list(r) for r in ledger.pending()],
                "queue_size": queue.pending_count(),
                "scheduled": queue.scheduled_count(),
                "original_results": results,
            },
        )
    else:
        ledger.submit(operation, amount)
        if cfg["scenario"] == "concurrent":
            targets = [credit(operation, amount).id for _ in range(2)]
            consume(queue, targets, args.work, args.phase, workers=2)
            event("concurrent_done")
        else:
            first = credit(operation, amount)
            consume(queue, [first.id], args.work, args.phase)
            rejected = []
            for name, call in (
                ("submit", lambda: ledger.submit(operation, amount + 1)),
                ("apply", lambda: ledger.apply(operation, amount + 1)),
            ):
                try:
                    call()
                except ValueError:
                    rejected.append(name)
            write(args.work / "conflicts.json", rejected)


if __name__ == "__main__":
    main()
