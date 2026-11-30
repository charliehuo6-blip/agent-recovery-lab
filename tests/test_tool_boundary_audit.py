import importlib.util
import json
import shutil
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location(
    "boundary_audit", ROOT / "scripts/audit_tool_boundaries.py"
)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class BoundaryAuditTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.folder = Path(self.temp.name) / "evidence"
        shutil.copytree(ROOT / "experiments/tool-boundaries-v1", self.folder)
        # Deliberate tampering bypasses byte hashes to test semantic checks.
        (self.folder / "manifest.json").unlink(missing_ok=True)

    def test_complete_records(self):
        result = module.audit(self.folder)
        self.assertEqual(result["episodes"], 39)
        self.assertEqual(result["boundaries"]["refused_while_remote_pending"], 3)

    def test_missing_case_rejected(self):
        path = self.folder / "episodes.jsonl"
        path.write_text("\n".join(path.read_text().splitlines()[1:]) + "\n")
        with self.assertRaises(AssertionError):
            module.audit(self.folder)

    def test_forged_settlement_rejected(self):
        path = self.folder / "episodes.jsonl"
        rows = [json.loads(line) for line in path.read_text().splitlines()]
        for event in rows[0]["initial"]["events"]:
            if event["event"] == "graph_failed":
                event["sibling_settled"] = True
        path.write_text("".join(json.dumps(r) + "\n" for r in rows))
        with self.assertRaises(AssertionError):
            module.audit(self.folder)

    def test_database_disagreement_rejected(self):
        path = self.folder / "persistence.json"
        data = json.loads(path.read_text())
        data["database_comments"][0]["body"] = "different effect"
        path.write_text(json.dumps(data))
        with self.assertRaises(AssertionError):
            module.audit(self.folder)
