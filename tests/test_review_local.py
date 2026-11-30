"""Check the launcher fails closed and never exports arbitrary evidence strings."""

import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import review_local  # noqa: E402


class LocalReviewTests(unittest.TestCase):
    def test_real_gitea_version_output_and_wrong_version(self):
        for version, accepted in (
            ("gitea version 1.26.4 built with go1.26.3", True),
            ("gitea version 1.26.40", False),
            ("gitea version 1.26.4-rc1", False),
        ):
            with (
                self.subTest(version=version),
                patch.object(review_local.sys, "version_info", (3, 13, 2)),
                patch.object(review_local.shutil, "which", return_value="git"),
                patch.object(review_local, "command", side_effect=["a" * 40, "", "", version]),
            ):
                if accepted:
                    self.assertEqual(review_local.preflight(Path(sys.executable))[0], "a" * 40)
                else:
                    with self.assertRaisesRegex(review_local.StageError, "GITEA"):
                        review_local.preflight(Path(sys.executable))

    def test_bundle_exports_only_summary_even_if_evidence_has_private_fields(self):
        with tempfile.TemporaryDirectory() as temporary:
            folder = Path(temporary)
            for name in review_local.FILES:
                (folder / name).write_bytes(
                    (ROOT / "experiments/recovery-review-v2" / name).read_bytes()
                )
            protocol = json.loads((folder / "protocol.json").read_text())
            sentinel = "PRIVATE_TEST_TOKEN_AND_MACHINE_PATH"
            protocol["unexpected_private_metadata"] = sentinel
            (folder / "protocol.json").write_text(json.dumps(protocol), encoding="utf-8")
            manifest = json.loads((folder / "manifest.json").read_text())
            manifest["protocol.json"] = hashlib.sha256(
                (folder / "protocol.json").read_bytes()
            ).hexdigest()
            (folder / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
            (folder / "private.log").write_text(sentinel)
            output = folder / "feedback.zip"
            receipt = review_local.bundle(folder, output, "a" * 40, 1.0)
            self.assertEqual(receipt["audit"]["persisted_comments"], 2)
            with zipfile.ZipFile(output) as archive:
                self.assertEqual(set(archive.namelist()), {"result.json", "feedback.txt"})
                for name in archive.namelist():
                    self.assertNotIn(sentinel, archive.read(name).decode())
                    self.assertNotIn(str(folder), archive.read(name).decode())
            original = output.read_bytes()
            with self.assertRaises(FileExistsError):
                review_local.bundle(folder, output, "a" * 40, 1.0)
            self.assertEqual(output.read_bytes(), original)

    def test_incomplete_run_cannot_get_a_bundle(self):
        with tempfile.TemporaryDirectory() as temporary:
            output = Path(temporary) / "feedback.zip"
            with self.assertRaises(review_local.StageError):
                review_local.bundle(
                    ROOT / "experiments/recovery-review-single-pending", output, "a" * 40, 1.0
                )
            self.assertFalse(output.exists())

    def test_prepared_environment_requires_every_pin(self):
        with patch.object(
            review_local, "command", return_value=json.dumps({"python": [3, 13], "packages": {}})
        ):
            with self.assertRaisesRegex(review_local.StageError, "VERSIONS"):
                review_local.prepare(Path("unused"), Path(sys.executable))

    def test_preflight_rejects_modified_checkout(self):
        with (
            patch.object(review_local.shutil, "which", return_value="git"),
            patch.object(
                review_local, "command", side_effect=["a" * 40, " M scripts/review_local.py"]
            ),
        ):
            with self.assertRaisesRegex(review_local.StageError, "PREFLIGHT"):
                review_local.preflight(None)

    def test_child_failure_does_not_print_private_stderr(self):
        result = subprocess.CompletedProcess([], 1, stdout="", stderr="PRIVATE_CREDENTIAL")
        with patch.object(review_local.subprocess, "run", return_value=result):
            with self.assertRaisesRegex(review_local.StageError, "^LIVE$"):
                review_local.command(["unused"], "LIVE")

    def test_timeout_is_failure(self):
        with patch.object(
            review_local.subprocess, "run", side_effect=subprocess.TimeoutExpired("unused", 1)
        ):
            with self.assertRaisesRegex(review_local.StageError, "SETUP"):
                review_local.command(["unused"], "SETUP")


if __name__ == "__main__":
    unittest.main()
