"""A conservative local journal for ambiguous non-idempotent HTTP writes.

An unresolved dispatch is never automatically retried on a negative lookup.
The journal is not atomically committed with the destination and is not a
distributed lock. Keep it on durable local storage shared by all local callers.
"""

import hashlib
import json
import sqlite3
from contextlib import contextmanager


class UnresolvedEffect(RuntimeError):
    pass


class IdentityConflict(ValueError):
    pass


class EffectJournal:
    def __init__(self, path):
        self.path = str(path)
        with self._connection() as conn:
            conn.execute(
                "CREATE TABLE IF NOT EXISTS effects ("
                "operation TEXT PRIMARY KEY, identity TEXT NOT NULL, "
                "state TEXT NOT NULL CHECK(state IN ('dispatched','completed')), "
                "receipt INTEGER)"
            )

    @contextmanager
    def _connection(self):
        conn = sqlite3.connect(self.path, timeout=10)
        try:
            conn.execute("PRAGMA synchronous=FULL")
            with conn:
                yield conn
        finally:
            conn.close()

    @staticmethod
    def identity(target, endpoint, body):
        return hashlib.sha256(
            json.dumps([target, endpoint, body], ensure_ascii=True).encode()
        ).hexdigest()

    def get(self, operation, identity):
        with self._connection() as conn:
            row = conn.execute(
                "SELECT identity,state,receipt FROM effects WHERE operation=?", (operation,)
            ).fetchone()
        if row is None:
            return None
        if row[0] != identity:
            raise IdentityConflict("operation reused with different destination or payload")
        return {"state": row[1], "receipt": row[2]}

    def claim(self, operation, identity):
        """Commit intent before dispatch; return False if it was already claimed."""
        with self._connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute(
                "SELECT identity FROM effects WHERE operation=?", (operation,)
            ).fetchone()
            if row:
                if row[0] != identity:
                    raise IdentityConflict("operation identity changed")
                return False
            conn.execute(
                "INSERT INTO effects VALUES (?,?,'dispatched',NULL)", (operation, identity)
            )
            return True

    def complete(self, operation, identity, receipt):
        if not isinstance(receipt, int) or isinstance(receipt, bool) or receipt <= 0:
            raise ValueError("invalid receipt")
        with self._connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute(
                "SELECT identity,receipt FROM effects WHERE operation=?", (operation,)
            ).fetchone()
            if row is None or row[0] != identity or row[1] not in (None, receipt):
                raise IdentityConflict("completion conflicts with durable operation")
            conn.execute(
                "UPDATE effects SET state='completed',receipt=? WHERE operation=?",
                (receipt, operation),
            )


class GuardedComment:
    """Gitea-specific marker reconciliation, with refusal on ambiguous absence."""

    def __init__(self, journal, api, target, author):
        self.journal, self.api = journal, api
        self.target, self.author = target, author

    async def run(self, operation, endpoint, text):
        from .gitea import body_for, receipt

        body = body_for(operation, text)
        identity = self.journal.identity(self.target, endpoint, body)
        state = self.journal.get(operation, identity)
        if state and state["state"] == "completed":
            return state["receipt"]
        if not self.journal.claim(operation, identity):
            rows = await self.api("GET", endpoint, None)
            found = receipt(rows, operation, body, self.author)
            if found is None:
                raise UnresolvedEffect(
                    "dispatch may still commit; negative lookup cannot permit replay"
                )
            self.journal.complete(operation, identity, found)
            return found
        response = await self.api("POST", endpoint, {"body": body})
        # Also check the acknowledged payload and author before accepting success.
        found = receipt([response], operation, body, self.author)
        if found is None:
            raise IdentityConflict("acknowledgement does not identify this operation")
        self.journal.complete(operation, identity, found)
        return found
