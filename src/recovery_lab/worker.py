"""One worker process attempt. Exit 86 is a real abrupt process termination."""

import argparse
import json
import os
from pathlib import Path

from . import store


def save(path, value):
    temporary = path.with_suffix(".pending")
    with temporary.open("w", encoding="utf-8") as stream:
        json.dump(value, stream, sort_keys=True)
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(temporary, path)


def attempt(db, journal, strategy, operation, status):
    if strategy not in store.STRATEGIES:
        raise ValueError("unknown strategy")
    persistent = strategy != "retry"
    state = json.loads(journal.read_text()) if persistent and journal.exists() else {}
    identity = {"operation": operation, "status": status}
    if state and state["identity"] != identity:
        raise ValueError("journal belongs to a different operation")
    if state.get("done"):
        return 0
    if strategy == "verified":
        receipt = store.lookup(db, operation)
        if receipt:
            if receipt["status"] != status:
                raise ValueError("receipt payload mismatch")
            save(journal, {"identity": identity, "done": True})
            return 0
    row = state.get("snapshot") or store.read_ticket(db)
    if persistent:
        save(journal, {"identity": identity, "snapshot": row, "done": False})
    outcome = store.write_ticket(db, operation, status, row, strategy == "verified")
    if outcome == "crash":
        os._exit(86)
    if outcome == "conflict":
        save(journal, {"identity": identity, "done": False})
        return 75
    if outcome == "timeout":
        return 75
    if outcome != "ok":
        raise ValueError(outcome)
    if persistent:
        save(journal, {"identity": identity, "done": True})
    if store.crash_after_checkpoint(db):
        os._exit(86)
    return 0


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--db", type=Path, required=True)
    parser.add_argument("--journal", type=Path, required=True)
    parser.add_argument("--strategy", choices=store.STRATEGIES, required=True)
    parser.add_argument("--operation", required=True)
    parser.add_argument("--status", choices=("closed", "escalated"), required=True)
    args = parser.parse_args()
    raise SystemExit(attempt(args.db, args.journal, args.strategy, args.operation, args.status))


if __name__ == "__main__":
    main()
