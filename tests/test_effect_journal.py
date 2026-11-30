import asyncio
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from recovery_lab.effect_journal import (
    EffectJournal,
    GuardedComment,
    IdentityConflict,
    UnresolvedEffect,
)
from recovery_lab.gitea import Conflict, body_for


class JournalTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "effects.db"
        self.journal = EffectJournal(self.path)

    def test_claim_is_atomic_across_connections(self):
        def claim(_):
            return EffectJournal(self.path).claim("op", "identity")

        with ThreadPoolExecutor(max_workers=8) as pool:
            self.assertEqual(sum(pool.map(claim, range(24))), 1)
        self.assertEqual(self.journal.get("op", "identity")["state"], "dispatched")

    def test_payload_conflict_and_receipt_conflict(self):
        self.journal.claim("op", "a")
        with self.assertRaises(IdentityConflict):
            self.journal.claim("op", "b")
        with self.assertRaises(IdentityConflict):
            self.journal.get("op", "b")
        self.journal.complete("op", "a", 1)
        self.journal.complete("op", "a", 1)
        with self.assertRaises(IdentityConflict):
            self.journal.complete("op", "a", 2)

    def test_ambiguous_absence_refuses_then_reconciles_after_reopen(self):
        rows, posts = [], []

        async def api(method, endpoint, value):
            if method == "GET":
                return rows
            posts.append(value)
            raise TimeoutError("lost response")

        guard = GuardedComment(self.journal, api, "server", "author")
        with self.assertRaises(TimeoutError):
            asyncio.run(guard.run("op", "/comments", "text"))
        guard = GuardedComment(EffectJournal(self.path), api, "server", "author")
        with self.assertRaises(UnresolvedEffect):
            asyncio.run(guard.run("op", "/comments", "text"))
        rows.append({"id": 4, "body": body_for("op", "text"), "user": {"login": "author"}})
        self.assertEqual(asyncio.run(guard.run("op", "/comments", "text")), 4)
        self.assertEqual(asyncio.run(guard.run("op", "/comments", "text")), 4)
        self.assertEqual(len(posts), 1)

    def test_duplicate_or_foreign_markers_are_not_receipts(self):
        identity = self.journal.identity("server", "/comments", body_for("op", "text"))
        self.journal.claim("op", identity)
        row = {"id": 1, "body": body_for("op", "text"), "user": {"login": "foreign"}}

        async def api(*args):
            return [row]

        guard = GuardedComment(self.journal, api, "server", "author")
        with self.assertRaises(Conflict):
            asyncio.run(guard.run("op", "/comments", "text"))
        row["user"]["login"] = "author"

        async def duplicates(*args):
            return [row, {**row, "id": 2}]

        guard.api = duplicates
        with self.assertRaises(Conflict):
            asyncio.run(guard.run("op", "/comments", "text"))

    def test_claim_without_send_stays_unresolved(self):
        identity = self.journal.identity("server", "/comments", body_for("op", "text"))
        self.journal.claim("op", identity)

        async def api(method, *args):
            self.assertEqual(method, "GET")
            return []

        guard = GuardedComment(self.journal, api, "server", "author")
        with self.assertRaises(UnresolvedEffect):
            asyncio.run(guard.run("op", "/comments", "text"))
