import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier

from recovery_lab.ledger_outbox import LedgerOutbox


class LedgerOutboxTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.path = Path(self.temporary.name) / "ledger.sqlite"
        self.ledger = LedgerOutbox(self.path)

    def test_pending_intent_survives_before_enqueue(self):
        self.ledger.submit("credit-1", 100)
        reopened = LedgerOutbox(self.path)
        self.assertEqual(reopened.pending(), [("credit-1", 100)])
        self.assertEqual(reopened.apply("credit-1", 100), 1)
        self.assertEqual(LedgerOutbox(self.path).pending(), [])

    def test_transaction_exception_rolls_back_effect_and_receipt(self):
        self.ledger.submit("credit-1", 100)

        def fail():
            raise RuntimeError("failure inside transaction")

        with self.assertRaises(RuntimeError):
            self.ledger.apply("credit-1", 100, before_commit=fail)
        self.assertEqual(self.ledger.snapshot()["postings"], [])
        self.assertIsNone(self.ledger.receipt("credit-1"))
        self.assertEqual(self.ledger.pending(), [("credit-1", 100)])

    def test_replay_after_reopen_returns_original_receipt(self):
        self.ledger.submit("credit-1", 100)
        receipt = self.ledger.apply("credit-1", 100)
        self.assertEqual(LedgerOutbox(self.path).apply("credit-1", 100), receipt)
        self.assertEqual(self.ledger.snapshot()["postings"], [[1, "credit-1", 100]])

    def test_concurrent_deliveries_share_one_transaction_receipt(self):
        self.ledger.submit("credit-1", 100)
        barrier = Barrier(2)

        def deliver(_):
            connection = LedgerOutbox(self.path)
            barrier.wait(timeout=5)
            return connection.apply("credit-1", 100)

        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertEqual(list(pool.map(deliver, range(2))), [1, 1])
        self.assertEqual(self.ledger.snapshot()["postings"], [[1, "credit-1", 100]])

    def test_missing_intent_and_changed_payload_are_rejected(self):
        with self.assertRaises(ValueError):
            self.ledger.apply("credit-1", 100)
        self.ledger.submit("credit-1", 100)
        self.ledger.apply("credit-1", 100)
        before = self.ledger.snapshot()
        with self.assertRaises(ValueError):
            self.ledger.submit("credit-1", 101)
        with self.assertRaises(ValueError):
            self.ledger.apply("credit-1", 101)
        self.assertEqual(self.ledger.snapshot(), before)

    def test_invalid_payloads_cannot_create_an_intent(self):
        for operation, amount in (("", 100), ("valid", True), ("valid", 0), ("valid", 1.5)):
            with self.subTest(operation=operation, amount=amount), self.assertRaises(ValueError):
                self.ledger.submit(operation, amount)
        self.assertEqual(self.ledger.pending(), [])
