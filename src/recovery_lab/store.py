"""SQLite tool service; mutation and idempotency receipt share one transaction."""

import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path

FAULTS = (
    "none",
    "timeout_before_commit",
    "timeout_after_commit",
    "crash_after_commit",
    "crash_after_checkpoint",
    "stale_read",
)
STRATEGIES = ("retry", "checkpoint", "verified")


@contextmanager
def connect(path):
    db = sqlite3.connect(path)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA journal_mode=WAL")
    db.execute("PRAGMA synchronous=FULL")
    try:
        with db:
            yield db
    finally:
        db.close()


def event(db, kind, **payload):
    db.execute("INSERT INTO trace(kind,payload) VALUES (?,?)", (kind, json.dumps(payload)))


def initialize(path, task, fault):
    if fault not in FAULTS:
        raise ValueError("unknown fault")
    if Path(path).exists():
        raise FileExistsError(path)
    with connect(path) as db:
        db.executescript("""
        CREATE TABLE ticket(id TEXT PRIMARY KEY, status TEXT, owner TEXT, version INTEGER);
        CREATE TABLE audit(seq INTEGER PRIMARY KEY, operation TEXT, status TEXT);
        CREATE TABLE receipt(operation TEXT PRIMARY KEY, payload TEXT, result TEXT);
        CREATE TABLE trace(seq INTEGER PRIMARY KEY, kind TEXT, payload TEXT);
        CREATE TABLE fault(name TEXT, fired INTEGER);
        """)
        db.execute("INSERT INTO ticket VALUES (?,?,?,?)", (task["id"], "open", "triage", 0))
        db.execute("INSERT INTO fault VALUES (?,0)", (fault,))


def consume(db, name):
    changed = db.execute("UPDATE fault SET fired=1 WHERE name=? AND fired=0", (name,))
    if changed.rowcount:
        event(db, "fault", name=name)
        return True
    return False


def read_ticket(path):
    with connect(path) as db:
        event(db, "call", tool="read_ticket")
        row = dict(db.execute("SELECT * FROM ticket").fetchone())
        if consume(db, "stale_read"):
            db.execute("UPDATE ticket SET owner='oncall', version=version+1")
            event(db, "external_update", owner="oncall", version=row["version"] + 1)
        event(db, "read_result", ticket=row)
        return row


def lookup(path, operation):
    with connect(path) as db:
        event(db, "call", tool="lookup_operation", operation=operation)
        row = db.execute("SELECT result FROM receipt WHERE operation=?", (operation,)).fetchone()
        result = json.loads(row[0]) if row else None
        event(db, "lookup_result", operation=operation, result=result)
        return result


def write_ticket(path, operation, status, snapshot, verified=False):
    if status not in ("closed", "escalated"):
        raise ValueError("invalid target status")
    payload = json.dumps({"id": snapshot["id"], "status": status}, sort_keys=True)
    outcome = "ok"
    with connect(path) as db:
        # Serialize receipt check and mutation, including concurrent duplicate requests.
        db.execute("BEGIN IMMEDIATE")
        event(
            db,
            "call",
            tool="write_ticket",
            operation=operation,
            status=status,
            snapshot=snapshot,
            verified=verified,
        )
        if consume(db, "timeout_before_commit"):
            event(db, "timeout", boundary="before_commit")
            return "timeout"
        if verified:
            previous = db.execute(
                "SELECT * FROM receipt WHERE operation=?", (operation,)
            ).fetchone()
            if previous:
                if previous["payload"] != payload:
                    event(db, "key_conflict", operation=operation)
                    return "key_conflict"
                event(db, "deduplicated", operation=operation)
                return "ok"
            current = db.execute(
                "SELECT version FROM ticket WHERE id=?", (snapshot["id"],)
            ).fetchone()
            if current is None or current[0] != snapshot["version"]:
                event(db, "conflict", expected_version=snapshot["version"])
                return "conflict"
        # Full-record update deliberately models a tool susceptible to lost updates.
        result = db.execute(
            "UPDATE ticket SET status=?,owner=?,version=version+1 WHERE id=?",
            (status, snapshot["owner"], snapshot["id"]),
        )
        if result.rowcount != 1:
            raise ValueError("unknown ticket")
        db.execute("INSERT INTO audit(operation,status) VALUES (?,?)", (operation, status))
        final = dict(db.execute("SELECT * FROM ticket").fetchone())
        event(db, "write_commit", operation=operation, ticket=final)
        if verified:
            db.execute(
                "INSERT INTO receipt VALUES (?,?,?)", (operation, payload, json.dumps(final))
            )
        if consume(db, "timeout_after_commit"):
            outcome = "timeout"
            event(db, "timeout", boundary="after_commit")
        elif consume(db, "crash_after_commit"):
            outcome = "crash"
            event(db, "crash", boundary="after_commit_before_checkpoint")
    return outcome


def crash_after_checkpoint(path):
    with connect(path) as db:
        if consume(db, "crash_after_checkpoint"):
            event(db, "crash", boundary="after_checkpoint_before_ack")
            return True
    return False


def snapshot(path):
    with connect(path) as db:
        return {
            "ticket": dict(db.execute("SELECT * FROM ticket").fetchone()),
            "audit": [dict(r) for r in db.execute("SELECT * FROM audit ORDER BY seq")],
            "receipts": [dict(r) for r in db.execute("SELECT * FROM receipt ORDER BY operation")],
            "trace": [
                dict(seq=r["seq"], kind=r["kind"], **json.loads(r["payload"]))
                for r in db.execute("SELECT * FROM trace ORDER BY seq")
            ],
            "fault": dict(db.execute("SELECT * FROM fault").fetchone()),
        }
