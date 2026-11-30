"""Run the small local reproduction and check its expected negative controls."""

import argparse
import hashlib
import importlib.metadata
import json
import os
import platform
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PINS = {
    "langgraph": "1.2.24",
    "langgraph-prebuilt": "1.1.3",
    "langchain-core": "1.8.5",
    "pytest": "8.3.5",
    "pytest-asyncio": "0.26.0",
}


def expected_cases(mode):
    negative = mode != "contained"
    return [
        {
            "case": f"test_cancellation_waits_for_tool_cleanup[{name}]",
            "phase": "call",
            "outcome": "failed" if negative and name == "double_cancel" else "passed",
            "cleanup_assertion": negative and name == "double_cancel",
        }
        for name in ("single_cancel", "double_cancel")
    ]


def run(command, env):
    try:
        return subprocess.run(
            [sys.executable, *command],
            cwd=ROOT,
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=60,
        )
    except subprocess.TimeoutExpired:
        raise RuntimeError(
            "TIMEOUT: a local stage exceeded 60 seconds; see QUICKSTART.md"
        ) from None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "experiments/local/quickstart.json")
    args = parser.parse_args()
    if args.output.exists():
        parser.error("OUTPUT_EXISTS: use a new --output filename")
    if sys.version_info < (3, 11):
        parser.error("PYTHON_VERSION: Python 3.11 or newer is required")
    versions = {}
    for name, pin in PINS.items():
        try:
            versions[name] = importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:
            parser.error(f"DEPENDENCY: missing {name}; follow environment setup in QUICKSTART.md")
        if versions[name] != pin:
            parser.error(f"VERSION: {name} must be {pin}; use a fresh quickstart environment")
    try:
        importlib.metadata.version("agent-recovery-lab")
    except importlib.metadata.PackageNotFoundError:
        parser.error("DEPENDENCY: install this checkout with python -m pip install -e .")

    env = dict(os.environ)
    env.pop("PYTHONPATH", None)
    env.pop("PYTEST_ADDOPTS", None)
    env.update(
        LANGSMITH_TRACING="false",
        LANGCHAIN_TRACING_V2="false",
        PYTEST_DISABLE_PLUGIN_AUTOLOAD="1",
        PYTEST_PLUGINS="pytest_asyncio.plugin",
        PYTHONIOENCODING="utf-8",
    )
    start = time.perf_counter()
    records = []
    try:
        with tempfile.TemporaryDirectory(prefix="recovery-quickstart-") as temporary:
            folder = Path(temporary)
            for mode in ("upstream", "naive_drain", "contained"):
                output = folder / f"{mode}.json"
                result = run(
                    [
                        "reproducers/compare_cancellation.py",
                        "--mode",
                        mode,
                        "--output",
                        str(output),
                    ],
                    env,
                )
                if not output.is_file():
                    raise RuntimeError(f"PROCESS: {mode} produced no result; see QUICKSTART.md")
                record = json.loads(output.read_text(encoding="utf-8"))
                expected_exit = 0 if mode == "contained" else 1
                if (
                    result.returncode != expected_exit
                    or record.get("pytest_exit") != expected_exit
                    or record.get("cases") != expected_cases(mode)
                    or record.get("packages") != versions
                ):
                    raise RuntimeError(
                        f"RESULT: {mode} differed from the baseline; see QUICKSTART.md"
                    )
                records.append(record)
                double = "PASS" if mode == "contained" else "EXPECTED CLEANUP FAILURE"
                print(f"{mode}: single=PASS; double={double}", flush=True)

            junit = folder / "integration.xml"
            result = run(
                [
                    "-m",
                    "pytest",
                    "integrations/langgraph/test_settlement.py",
                    "-q",
                    "-o",
                    "asyncio_default_fixture_loop_scope=function",
                    f"--junitxml={junit}",
                ],
                env,
            )
            if result.returncode != 0 or not junit.is_file():
                raise RuntimeError("INTEGRATION: ToolNode controls failed; see QUICKSTART.md")
            cases = ET.parse(junit).findall(".//testcase")
            if len(cases) != 7 or any(list(case) for case in cases):
                raise RuntimeError("INTEGRATION: expected seven passes without skips")
            print("ToolNode integration controls: 7 passed", flush=True)

            for command in (
                ["scripts/audit_tool_boundaries.py", "experiments/tool-boundaries-v1"],
                ["scripts/report_tool_boundaries.py", "--check"],
            ):
                if run(command, env).returncode != 0:
                    raise RuntimeError("EVIDENCE: frozen evidence audit failed; see QUICKSTART.md")
            print("Archived Gitea evidence: 39 cases verified (not rerun)", flush=True)

        report = {
            "status": "verified",
            "python": platform.python_version(),
            "platform": platform.system(),
            "elapsed_seconds": round(time.perf_counter() - start, 2),
            "runs": records,
            "integration_passes": 7,
            "archived_cases_audited": 39,
            "live_gitea_rerun": False,
            "sources": {
                name: hashlib.sha256((ROOT / name).read_text(encoding="utf-8").encode()).hexdigest()
                for name in (
                    "scripts/quickstart.py",
                    "reproducers/compare_cancellation.py",
                    "reproducers/langgraph_repeated_cancel.py",
                    "integrations/langgraph/test_settlement.py",
                    "src/recovery_lab/settled_tools.py",
                )
            },
        }
        args.output.parent.mkdir(parents=True, exist_ok=True)
        with args.output.open("x", encoding="utf-8") as stream:
            json.dump(report, stream, indent=2)
            stream.write("\n")
        print("VERIFIED: expected failures reproduced; containment and controls passed.")
        return 0
    except (RuntimeError, OSError, ValueError, ET.ParseError) as error:
        # System exceptions can include machine paths; keep the shareable output portable.
        print(
            str(error)
            if isinstance(error, RuntimeError)
            else "IO_OR_FORMAT: unable to read/write a result; see QUICKSTART.md",
            file=sys.stderr,
        )
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
