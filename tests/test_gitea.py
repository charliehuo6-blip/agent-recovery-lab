import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from recovery_lab.gitea import API, Conflict, attempt, body_for, receipt
from recovery_lab.worker import save


class GiteaAdapterTests(unittest.TestCase):
    def test_loopback_only(self):
        for url in ("https://github.com", "http://example.com", "http://localhost:3000"):
            with self.subTest(url=url), self.assertRaises(ValueError):
                API(url, "user", "password")

    def test_issue_listing_is_not_paginated(self):
        api = API("http://127.0.0.1:1234", "user", "password")
        rows = [{"id": i} for i in range(4)]
        with patch.object(api, "call", return_value=rows) as call:
            self.assertEqual(api.comments("/api/v1/example/comments"), rows)
            call.assert_called_once_with("GET", "/api/v1/example/comments")

    def test_duplicate_listing_fails_closed(self):
        api = API("http://127.0.0.1:1234", "user", "password")
        with patch.object(api, "call", return_value=[{"id": 1}, {"id": 1}]):
            with self.assertRaises(Conflict):
                api.comments("/api/v1/example/comments")

    def test_receipt_requires_matching_author_payload_and_unique_marker(self):
        body = body_for("operation-1", "Expected")
        correct = {"id": 42, "body": body, "user": {"login": "bot"}}
        self.assertEqual(receipt([correct], "operation-1", body, "bot"), 42)
        for rows in (
            [correct, correct],
            [{**correct, "body": body.replace("Expected", "Wrong")}],
            [{**correct, "user": {"login": "someone-else"}}],
        ):
            with self.subTest(rows=rows), self.assertRaises(Conflict):
                receipt(rows, "operation-1", body, "bot")
        self.assertIsNone(receipt([], "operation-1", body, "bot"))

    def test_operation_marker_rejects_injection(self):
        for operation in ("bad -->", "", "a/b", "x" * 81):
            with self.subTest(operation=operation), self.assertRaises(ValueError):
                body_for(operation, "text")

    def test_changed_operation_cannot_reuse_journal(self):
        with tempfile.TemporaryDirectory() as folder:
            journal, trace = Path(folder) / "journal.json", Path(folder) / "trace.jsonl"
            save(journal, {"identity": {"operation": "old"}, "done": True, "comment_id": 1})
            config = {
                "url": "http://127.0.0.1:1234",
                "username": "bot",
                "password": "test",
                "endpoint": "/api/v1/example/comments",
                "strategy": "checkpoint",
                "operation": "new",
                "text": "message",
                "target_identity": "test-server",
            }
            with self.assertRaises(Conflict):
                attempt(config, journal, trace)

    def test_reconciliation_reuses_remote_comment_without_post(self):
        with tempfile.TemporaryDirectory() as folder:
            journal, trace = Path(folder) / "journal.json", Path(folder) / "trace.jsonl"
            config = {
                "url": "http://127.0.0.1:1234",
                "username": "bot",
                "password": "test",
                "endpoint": "/api/v1/example/comments",
                "strategy": "reconcile",
                "operation": "same",
                "text": "message",
                "target_identity": "test-server",
            }
            rows = [{"id": 7, "body": body_for("same", "message"), "user": {"login": "bot"}}]
            with (
                patch.object(API, "comments", return_value=rows),
                patch.object(API, "call") as post,
            ):
                self.assertEqual(attempt(config, journal, trace), 0)
                post.assert_not_called()
            self.assertEqual(json.loads(journal.read_text())["comment_id"], 7)


if __name__ == "__main__":
    unittest.main()
