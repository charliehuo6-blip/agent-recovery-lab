import copy
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "audit_boundaries", ROOT / "scripts/audit_linkding_boundaries.py"
)
auditor = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(auditor)


class BoundaryEvidenceTests(unittest.TestCase):
    def test_published_evidence(self):
        self.assertEqual(auditor.audit(ROOT / "experiments/linkding-v5"), 36)

    def test_rejects_misleading_outcomes(self):
        original = json.loads((ROOT / "experiments/linkding-v5/consumer-results.json").read_text())
        for defect in (
            "coverage",
            "exit",
            "status",
            "pointer",
            "recapture",
            "payload",
            "network",
            "orphan",
        ):
            with self.subTest(defect=defect), tempfile.TemporaryDirectory() as temporary:
                data = copy.deepcopy(original)
                failure = next(c for c in data["cases"] if c["case"] == "checked_failed_retry_1")
                committed = next(c for c in data["cases"] if c["case"] == "checked_after_commit_1")
                if defect == "coverage":
                    data["cases"].pop()
                elif defect == "exit":
                    failure["failure_injection"]["exit_code"] = 0
                elif defect == "status":
                    failure["after"]["assets"][0]["status"] = "complete"
                elif defect == "pointer":
                    failure["after"]["latest_snapshot_id"] = 1
                elif defect == "recapture":
                    committed["after"]["events"].append({"event": "writer_started", "asset_id": 1})
                elif defect == "payload":
                    committed["after"]["stored_files"][0]["payload"] += "changed"
                elif defect == "network":
                    committed["after"]["stored_files"][0]["rendered"]["blocked_http_requests"] = 1
                else:
                    orphan = next(
                        c for c in data["cases"] if c["case"] == "combined_after_capture_1"
                    )
                    orphan["after"]["temporary_files"] = []
                folder = Path(temporary)
                (folder / "consumer-results.json").write_text(json.dumps(data))
                with self.assertRaises(AssertionError):
                    auditor.audit(folder)
