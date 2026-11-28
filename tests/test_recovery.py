import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from recovery_lab import store
from recovery_lab.experiment import run_case
from recovery_lab.tasks import bank, expected
from recovery_lab.worker import attempt, save


class RecoveryTests(unittest.TestCase):
    def test_fault_matrix_uses_real_process_restarts(self):
        task = bank()[0]
        for strategy in store.STRATEGIES:
            for fault in store.FAULTS:
                with self.subTest(strategy=strategy, fault=fault):
                    row = run_case(task, expected(task), strategy, fault)
                    success = (
                        strategy == "verified"
                        or fault in ("none", "timeout_before_commit")
                        or (strategy == "checkpoint" and fault == "crash_after_checkpoint")
                    )
                    self.assertEqual(row["grade"]["success"], success)
                    self.assertEqual(row["evidence"]["fault"]["fired"], int(fault != "none"))
                    if fault.startswith("crash"):
                        self.assertEqual([a["exit_code"] for a in row["attempts"]], [86, 0])

    def test_successful_execution_does_not_hide_wrong_model_decision(self):
        task = bank()[0]
        row = run_case(task, "escalated", "verified", "timeout_after_commit")
        self.assertTrue(row["grade"]["worker_completed"])
        self.assertTrue(row["grade"]["exactly_one_effect"])
        self.assertFalse(row["grade"]["state_correct"])
        self.assertFalse(row["grade"]["success"])

    def test_attempt_budget_exhaustion_is_failure(self):
        task = bank()[0]
        row = run_case(task, expected(task), "verified", "timeout_after_commit", max_attempts=1)
        self.assertTrue(row["grade"]["state_correct"])
        self.assertFalse(row["grade"]["worker_completed"])
        self.assertFalse(row["grade"]["success"])

    def test_concurrent_duplicate_requests_commit_once(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "tool.sqlite"
            store.initialize(path, bank()[0], "none")
            row = store.read_ticket(path)
            with ThreadPoolExecutor(max_workers=4) as pool:
                outputs = list(
                    pool.map(
                        lambda _: store.write_ticket(path, "same-key", "closed", row, True),
                        range(4),
                    )
                )
            self.assertEqual(outputs, ["ok"] * 4)
            evidence = store.snapshot(path)
            self.assertEqual(len(evidence["audit"]), 1)
            self.assertEqual(len(evidence["receipts"]), 1)

    def test_same_key_different_payload_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "tool.sqlite"
            store.initialize(path, bank()[0], "none")
            row = store.read_ticket(path)
            self.assertEqual(store.write_ticket(path, "key", "closed", row, True), "ok")
            self.assertEqual(
                store.write_ticket(path, "key", "escalated", row, True), "key_conflict"
            )
            self.assertEqual(store.snapshot(path)["ticket"]["status"], "closed")

    def test_stale_version_rejected_without_side_effect(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "tool.sqlite"
            store.initialize(path, bank()[0], "stale_read")
            row = store.read_ticket(path)
            self.assertEqual(store.write_ticket(path, "key", "closed", row, True), "conflict")
            evidence = store.snapshot(path)
            self.assertEqual(evidence["audit"], [])
            self.assertEqual(evidence["ticket"]["owner"], "oncall")

    def test_journal_identity_cannot_be_reused_for_another_operation(self):
        with tempfile.TemporaryDirectory() as directory:
            journal = Path(directory) / "journal.json"
            save(journal, {"identity": {"operation": "old", "status": "closed"}, "done": True})
            with self.assertRaisesRegex(ValueError, "different operation"):
                attempt(Path(directory) / "unused.sqlite", journal, "verified", "new", "closed")

    def test_invalid_strategy_and_status_fail_closed(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "tool.sqlite"
            store.initialize(path, bank()[0], "none")
            with self.assertRaises(ValueError):
                store.write_ticket(path, "key", "invented", store.read_ticket(path), True)
            self.assertEqual(store.snapshot(path)["audit"], [])


if __name__ == "__main__":
    unittest.main()
