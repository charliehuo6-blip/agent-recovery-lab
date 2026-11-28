import copy
import unittest

from recovery_lab.audit import check_episode
from recovery_lab.experiment import run_case
from recovery_lab.tasks import bank, expected


class AuditTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        task = bank()[0]
        cls.record = run_case(task, expected(task), "verified", "crash_after_commit")

    def test_real_crash_record_replays(self):
        self.assertTrue(check_episode(self.record)["success"])

    def test_changed_final_status_is_detected(self):
        row = copy.deepcopy(self.record)
        row["evidence"]["ticket"]["status"] = "escalated"
        with self.assertRaisesRegex(AssertionError, "final state"):
            check_episode(row)

    def test_deleted_side_effect_is_detected(self):
        row = copy.deepcopy(self.record)
        row["evidence"]["audit"] = []
        with self.assertRaisesRegex(AssertionError, "side-effect"):
            check_episode(row)

    def test_forged_success_grade_is_detected(self):
        row = copy.deepcopy(self.record)
        row["grade"]["success"] = False
        with self.assertRaisesRegex(AssertionError, "grade"):
            check_episode(row)

    def test_forged_receipt_is_detected(self):
        row = copy.deepcopy(self.record)
        row["evidence"]["receipts"][0]["operation"] = "unrelated"
        with self.assertRaises(AssertionError):
            check_episode(row)


if __name__ == "__main__":
    unittest.main()
