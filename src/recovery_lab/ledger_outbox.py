"""Recoverable local ledger jobs; effect and receipt share one SQLite transaction.

This deliberately does not wrap HTTP effects. The queue is a delivery mechanism;
the local intent and receipt are the authority for recovery.
"""

import sqlite3
from contextlib import contextmanager


class LedgerOutbox:
    def __init__(self, path):
        self.path = str(path)
        with self.connection() as conn:
            conn.executescript(
                "CREATE TABLE IF NOT EXISTS intents ("
                "operation TEXT PRIMARY KEY, amount INTEGER NOT NULL CHECK(amount > 0));"
                "CREATE TABLE IF NOT EXISTS postings ("
                "id INTEGER PRIMARY KEY, operation TEXT NOT NULL, amount INTEGER NOT NULL);"
                "CREATE TABLE IF NOT EXISTS receipts ("
                "operation TEXT PRIMARY KEY REFERENCES intents(operation),"
                "posting INTEGER NOT NULL UNIQUE REFERENCES postings(id));"
            )

    @contextmanager
    def connection(self):
        conn = sqlite3.connect(self.path, timeout=15)
        conn.execute("PRAGMA synchronous=FULL")
        conn.execute("PRAGMA foreign_keys=ON")
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    @staticmethod
    def validate(operation, amount):
        if not isinstance(operation, str) or not operation:
            raise ValueError("operation must be a nonempty stable key")
        if type(amount) is not int or amount <= 0:
            raise ValueError("amount must be a positive integer")

    def submit(self, operation, amount):
        self.validate(operation, amount)
        with self.connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute(
                "SELECT amount FROM intents WHERE operation=?", (operation,)
            ).fetchone()
            if row is not None and row[0] != amount:
                raise ValueError("operation payload conflict")
            conn.execute("INSERT OR IGNORE INTO intents VALUES (?,?)", (operation, amount))

    def pending(self):
        with self.connection() as conn:
            return conn.execute(
                "SELECT i.operation,i.amount FROM intents i LEFT JOIN receipts r "
                "ON i.operation=r.operation WHERE r.operation IS NULL ORDER BY i.operation"
            ).fetchall()

    def receipt(self, operation):
        with self.connection() as conn:
            row = conn.execute(
                "SELECT posting FROM receipts WHERE operation=?", (operation,)
            ).fetchone()
            return row[0] if row else None

    def apply(self, operation, amount, before_commit=None):
        self.validate(operation, amount)
        with self.connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute(
                "SELECT amount FROM intents WHERE operation=?", (operation,)
            ).fetchone()
            if row is None or row[0] != amount:
                raise ValueError("missing intent or operation payload conflict")
            prior = conn.execute(
                "SELECT posting FROM receipts WHERE operation=?", (operation,)
            ).fetchone()
            if prior:
                return prior[0]
            posting = conn.execute(
                "INSERT INTO postings(operation,amount) VALUES (?,?)", (operation, amount)
            ).lastrowid
            if before_commit:
                before_commit()
            conn.execute("INSERT INTO receipts VALUES (?,?)", (operation, posting))
            return posting

    def apply_blind(self, operation, amount, before_commit=None):
        """Experimental baseline: the same write without an idempotency receipt."""
        self.validate(operation, amount)
        with self.connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            posting = conn.execute(
                "INSERT INTO postings(operation,amount) VALUES (?,?)", (operation, amount)
            ).lastrowid
            if before_commit:
                before_commit()
            return posting

    def snapshot(self):
        with self.connection() as conn:
            return {
                "integrity": conn.execute("PRAGMA integrity_check").fetchone()[0],
                "intents": [
                    list(r) for r in conn.execute("SELECT * FROM intents ORDER BY operation")
                ],
                "postings": [list(r) for r in conn.execute("SELECT * FROM postings ORDER BY id")],
                "receipts": [
                    list(r) for r in conn.execute("SELECT * FROM receipts ORDER BY operation")
                ],
            }
