import importlib.util
import json
import shutil
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("gitea_auditor", ROOT / "scripts/audit_gitea.py")
auditor = importlib.util.module_from_spec(spec)
spec.loader.exec_module(auditor)
EVIDENCE = ROOT / "experiments/gitea-v1"


@unittest.skipUnless(EVIDENCE.exists(), "published application evidence not present")
class GiteaEvidenceTests(unittest.TestCase):
    def test_published_evidence(self):
        result = auditor.audit(EVIDENCE)
        self.assertEqual(result["episodes"], 71)
        self.assertEqual(result["strategies"]["locked_reconcile"]["success"], 15)
        self.assertEqual(result["race_modes"]["split_lock_domains"]["success"], 0)

    def test_semantic_audit_rejects_tampering_without_manifest(self):
        # Remove the checksum layer so the semantic checks must detect each edit.
        for change in ("database", "restart", "http", "journal", "coverage", "race"):
            with self.subTest(change=change), tempfile.TemporaryDirectory() as tmp:
                folder = Path(tmp) / "records"
                shutil.copytree(EVIDENCE, folder)
                (folder / "manifest.json").unlink(missing_ok=True)
                rows = [json.loads(x) for x in (folder / "episodes.jsonl").read_text().splitlines()]
                persistence = json.loads((folder / "persistence.json").read_text())
                if change == "database":
                    persistence["database_comments"][0]["body"] = "changed"
                elif change == "restart":
                    persistence["after_restart"][rows[0]["id"]] = []
                elif change == "http":
                    next(e for e in rows[0]["http_events"] if e["method"] == "POST")[
                        "response_id"
                    ] = -1
                elif change == "journal":
                    next(r for r in rows if r["strategy"] == "checkpoint")["attempts"][-1][
                        "journal"
                    ]["comment_id"] = -1
                elif change == "coverage":
                    rows.pop()
                else:
                    row = next(r for r in rows if r.get("mode") == "unlocked")
                    next(e for e in row["attempts"][0]["events"] if e["event"] == "lookup")[
                        "comment_id"
                    ] = 1
                (folder / "episodes.jsonl").write_text(
                    "\n".join(json.dumps(r) for r in rows) + "\n"
                )
                (folder / "persistence.json").write_text(json.dumps(persistence))
                with self.assertRaises(AssertionError):
                    auditor.audit(folder)


if __name__ == "__main__":
    unittest.main()
