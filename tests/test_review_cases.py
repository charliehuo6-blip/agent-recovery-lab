"""Reject plausible but invalid external-review evidence, even with fresh hashes."""

import copy
import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from audit_review_cases import audit  # noqa: E402


class ReviewEvidenceTests(unittest.TestCase):
    def mutate(self, change):
        source = ROOT / "experiments/recovery-review-v2"
        with tempfile.TemporaryDirectory() as temporary:
            folder = Path(temporary)
            for path in source.iterdir():
                if path.is_file():
                    (folder / path.name).write_bytes(path.read_bytes())
            rows = [
                json.loads(line) for line in (folder / "episodes.jsonl").read_text().splitlines()
            ]
            change(rows)
            (folder / "episodes.jsonl").write_text(
                "".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8"
            )
            manifest = json.loads((folder / "manifest.json").read_text())
            manifest["episodes.jsonl"] = hashlib.sha256(
                (folder / "episodes.jsonl").read_bytes()
            ).hexdigest()
            (folder / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
            with self.assertRaises(AssertionError):
                audit(folder)

    def test_archived_run(self):
        result = audit(ROOT / "experiments/recovery-review-v2")
        self.assertEqual((result["persisted_comments"], result["client_processes"]), (2, 7))

    def test_empty_lookup_after_commit_is_not_the_pending_race(self):
        def change(rows):
            http = rows[0]["http_events"]
            lookup = next(i for i, e in enumerate(http) if e["event"] == "lookup" and not e["ids"])
            commit = next(i for i, e in enumerate(http) if e["event"] == "committed")
            http[lookup], http[commit] = http[commit], http[lookup]
            for i, event in enumerate(http):
                event["seq"] = i

        self.mutate(change)

    def test_redispatch_is_not_reconciliation(self):
        def change(rows):
            event = next(
                e for e in rows[0]["early_recovery"]["events"] if e["event"] == "http_start"
            )
            event["method"] = "POST"

        self.mutate(change)

    def test_undispatched_control_must_not_have_sent(self):
        def change(rows):
            events = rows[1]["initial"]["events"]
            events.append({"seq": len(events), "event": "http_start", "method": "POST"})

        self.mutate(change)

    def test_ambiguous_refusal_cannot_be_reported_as_completion(self):
        def change(rows):
            rows[2]["recovery"]["events"][-1]["event"] = "recovery_completed"

        self.mutate(change)

    def test_duplicate_case_is_rejected(self):
        self.mutate(lambda rows: rows.append(copy.deepcopy(rows[0])))


if __name__ == "__main__":
    unittest.main()
