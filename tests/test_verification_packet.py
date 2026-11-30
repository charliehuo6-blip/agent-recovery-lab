"""Collector contract tests using a reduced fixture, not an independent live run."""

import hashlib
import importlib.util
import json
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("review_collect", ROOT / "verification/v1/collect.py")
collector = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(collector)
PIN = "b51b57c088082246b8ca24d4c91791253d83eba3"


class VerificationPacketTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.folder = Path(self.temporary.name)
        self.evidence = self.folder / "evidence"
        self.evidence.mkdir()
        source = ROOT / "experiments/huey-v1"
        protocol = json.loads((source / "protocol.json").read_text())
        protocol["repeats"] = 1
        (self.evidence / "protocol.json").write_text(json.dumps(protocol), encoding="utf-8")
        rows = [json.loads(line) for line in (source / "episodes.jsonl").read_text().splitlines()]
        (self.evidence / "episodes.jsonl").write_text(
            "".join(json.dumps(row) + "\n" for row in rows if row["repeat"] == 0), encoding="utf-8"
        )
        (self.evidence / "status.json").write_text(
            json.dumps({"status": "completed", "episodes": 17, "elapsed_seconds": 0}),
            encoding="utf-8",
        )
        self.manifest()
        self.output = self.folder / "result.zip"

    def manifest(self):
        data = {
            p.name: hashlib.sha256(p.read_bytes()).hexdigest()
            for p in self.evidence.iterdir()
            if p.name != "manifest.json"
        }
        (self.evidence / "manifest.json").write_text(json.dumps(data), encoding="utf-8")

    def test_export_contains_only_named_evidence_and_no_independence_claim(self):
        (self.folder / "private.log").write_text("private diagnostic sentinel", encoding="utf-8")
        with patch.object(collector, "git", side_effect=[PIN, ""]):
            result = collector.collect(ROOT, self.evidence, self.output)
        self.assertEqual(result["summary"]["episodes"], 17)
        self.assertEqual(result["independent_execution"], "not_attested_by_collector")
        with zipfile.ZipFile(self.output) as bundle:
            self.assertEqual(
                set(bundle.namelist()),
                {"verification.json", "feedback.md"}
                | {"evidence/" + name for name in collector.FILES},
            )
            for name, digest in result["evidence_sha256"].items():
                self.assertEqual(
                    hashlib.sha256(bundle.read("evidence/" + name)).hexdigest(), digest
                )
            self.assertNotIn(str(self.folder), bundle.read("verification.json").decode())

    def test_wrong_commit_and_modified_source_are_rejected(self):
        for outputs, diagnostic in (
            (["0" * 40], "WRONG_COMMIT"),
            ([PIN, " M tracked.py"], "MODIFIED_SOURCE"),
        ):
            with (
                self.subTest(diagnostic=diagnostic),
                patch.object(collector, "git", side_effect=outputs),
            ):
                with self.assertRaisesRegex(ValueError, diagnostic):
                    collector.collect(ROOT, self.evidence, self.output)
        self.assertFalse(self.output.exists())

    def test_existing_result_is_preserved(self):
        self.output.write_bytes(b"previous artifact")
        with self.assertRaisesRegex(ValueError, "OUTPUT_EXISTS"):
            collector.collect(ROOT, self.evidence, self.output)
        self.assertEqual(self.output.read_bytes(), b"previous artifact")

    def test_missing_case_is_rejected_even_with_updated_manifest(self):
        path = self.evidence / "episodes.jsonl"
        path.write_text("\n".join(path.read_text().splitlines()[1:]) + "\n", encoding="utf-8")
        self.manifest()
        with patch.object(collector, "git", side_effect=[PIN, ""]):
            with self.assertRaises(AssertionError):
                collector.collect(ROOT, self.evidence, self.output)
        self.assertFalse(self.output.exists())

    def test_formal_archive_is_not_the_requested_one_repeat_run(self):
        with patch.object(collector, "git", side_effect=[PIN, ""]):
            with self.assertRaisesRegex(ValueError, "WRONG_MATRIX"):
                collector.collect(ROOT, ROOT / "experiments/huey-v1", self.output)

    def test_export_cannot_pollute_input_evidence(self):
        with self.assertRaisesRegex(ValueError, "OUTPUT_LOCATION"):
            collector.collect(ROOT, self.evidence, self.evidence / "result.zip")
