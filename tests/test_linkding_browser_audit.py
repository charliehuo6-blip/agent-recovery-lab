import copy
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "audit_linkding_browser", ROOT / "scripts/audit_linkding_browser.py"
)
auditor = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(auditor)


class BrowserEvidenceTests(unittest.TestCase):
    def test_archived_matrix(self):
        self.assertEqual(auditor.audit(ROOT / "experiments/linkding-v4")["cases"], 12)

    def test_rejects_corrupt_evidence(self):
        original = json.loads((ROOT / "experiments/linkding-v4/consumer-results.json").read_text())
        for defect in ("missing_case", "fake_kill", "pointer", "image", "css", "network", "http"):
            with self.subTest(defect=defect), tempfile.TemporaryDirectory() as temporary:
                data = copy.deepcopy(original)
                case = next(c for c in data["cases"] if c["case"] == "combined_restart_flush")
                rendered = case["after"]["stored_files"][0]["rendered"]
                if defect == "missing_case":
                    data["cases"].pop()
                elif defect == "fake_kill":
                    case["killed_exit_code"] = 0
                elif defect == "pointer":
                    case["after"]["latest_snapshot_id"] = None
                elif defect == "image":
                    rendered["image_width"] = 0
                elif defect == "css":
                    rendered["color"] = "rgb(0, 0, 0)"
                elif defect == "network":
                    rendered["blocked_http_requests"] = 1
                else:
                    case["http_requests"] = []
                folder = Path(temporary)
                (folder / "consumer-results.json").write_text(json.dumps(data))
                with self.assertRaises(AssertionError):
                    auditor.audit(folder)
