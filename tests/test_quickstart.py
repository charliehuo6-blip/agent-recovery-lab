"""Ensure infrastructure errors cannot masquerade as reproduced failures."""

import contextlib
import importlib.util
import io
import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

SPEC = importlib.util.spec_from_file_location(
    "quickstart", Path(__file__).resolve().parents[1] / "scripts/quickstart.py"
)
quickstart = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(quickstart)


class QuickstartFailureTests(unittest.TestCase):
    def test_unrelated_failure_skip_and_missing_results_are_rejected(self):
        for fault in ("unrelated_assertion", "skip", "setup_error", "missing_result"):
            with self.subTest(fault=fault), tempfile.TemporaryDirectory() as temporary:
                output = Path(temporary) / "result.json"

                def fake_run(command, env, fault=fault):
                    if fault != "missing_result":
                        cases = [
                            {
                                "case": "test_cancellation_waits_for_tool_cleanup[single_cancel]",
                                "phase": "call",
                                "outcome": "passed",
                                "cleanup_assertion": False,
                            },
                            {
                                "case": "test_cancellation_waits_for_tool_cleanup[double_cancel]",
                                "phase": "setup" if fault == "setup_error" else "call",
                                "outcome": "skipped" if fault == "skip" else "failed",
                                "cleanup_assertion": False,
                            },
                        ]
                        Path(command[-1]).write_text(
                            json.dumps(
                                {
                                    "pytest_exit": 1,
                                    "cases": cases,
                                    "packages": quickstart.PINS,
                                }
                            ),
                            encoding="utf-8",
                        )
                    return subprocess.CompletedProcess(command, 1)

                with (
                    patch.object(quickstart.sys, "argv", ["quickstart", "--output", str(output)]),
                    patch.object(quickstart, "run", side_effect=fake_run),
                    patch.object(
                        quickstart.importlib.metadata,
                        "version",
                        side_effect=lambda n: quickstart.PINS.get(n, "0.1.0"),
                    ),
                    contextlib.redirect_stderr(io.StringIO()),
                ):
                    self.assertEqual(quickstart.main(), 1)
                self.assertFalse(output.exists())

    def test_timeout_is_a_diagnostic_not_a_pass(self):
        with patch.object(
            quickstart.subprocess, "run", side_effect=subprocess.TimeoutExpired("test", 60)
        ):
            with self.assertRaisesRegex(RuntimeError, "TIMEOUT"):
                quickstart.run(["test"], {})

    def test_existing_result_is_preserved(self):
        with tempfile.TemporaryDirectory() as temporary:
            output = Path(temporary) / "result.json"
            output.write_text("previous result", encoding="utf-8")
            with (
                patch.object(quickstart.sys, "argv", ["quickstart", "--output", str(output)]),
                patch.object(quickstart, "run") as execute,
                contextlib.redirect_stderr(io.StringIO()),
                self.assertRaises(SystemExit) as error,
            ):
                quickstart.main()
            self.assertEqual(error.exception.code, 2)
            execute.assert_not_called()
            self.assertEqual(output.read_text(encoding="utf-8"), "previous result")
