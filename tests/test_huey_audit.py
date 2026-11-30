import importlib.util
import json
import shutil
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("audit_huey", ROOT / "scripts/audit_huey.py")
auditor = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(auditor)


class HueyEvidenceTests(unittest.TestCase):
    def test_published_matrix(self):
        result = auditor.audit(ROOT / "experiments/huey-v1")
        self.assertEqual(result["episodes"], 51)
        self.assertEqual(result["strategies"]["durable"]["completed_once"], 15)

    def test_semantic_checks_reject_forgery_without_manifest(self):
        for change in ("receipt", "posting", "missing_case", "fake_crash", "lost_result"):
            with self.subTest(change=change), tempfile.TemporaryDirectory() as temporary:
                folder = Path(temporary) / "evidence"
                shutil.copytree(ROOT / "experiments/huey-v1", folder)
                (folder / "manifest.json").unlink()
                path = folder / "episodes.jsonl"
                rows = [json.loads(line) for line in path.read_text().splitlines()]
                durable = next(
                    r
                    for r in rows
                    if r["strategy"] == "durable" and r["scenario"] == "after_commit"
                )
                if change == "receipt":
                    durable["snapshots"]["after_recovery"]["ledger"]["receipts"][0][1] = 99
                elif change == "posting":
                    durable["snapshots"]["reopened"]["ledger"]["postings"][0][2] = 101
                elif change == "missing_case":
                    rows.pop()
                elif change == "fake_crash":
                    durable["processes"][1]["exit"] = 0
                else:
                    snapshot = durable["snapshots"]["reopened"]["original_results"]
                    snapshot[next(iter(snapshot))] = 1
                path.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
                with self.assertRaises(AssertionError):
                    auditor.audit(folder)
