"""Prepare and run the focused Gitea review, then create a local feedback ZIP."""

import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
import uuid
import venv
import zipfile
from pathlib import Path

from audit_review_cases import audit

ROOT = Path(__file__).resolve().parents[1]
FILES = ("protocol.json", "episodes.jsonl", "persistence.json", "status.json", "manifest.json")
STAGES = {
    "PREFLIGHT": "Use Python 3.13, Git on PATH and a clean checkout. See LOCAL_REVIEW.md.",
    "GITEA": "Supply --binary with Gitea 1.26.4, or put gitea on PATH. See LOCAL_REVIEW.md.",
    "SETUP": "Dependency setup failed. Check private/setup.log and the installation options.",
    "VERSIONS": "Use the pinned requirements in a fresh environment. See LOCAL_REVIEW.md.",
    "LIVE": "Live run failed. Keep the partial evidence; inspect private logs before sharing.",
    "AUDIT": "Evidence did not pass. Preserve it unchanged; do not report this run as PASS.",
    "BUNDLE": "Could not create the result bundle. Check output permissions and evidence.",
}


class StageError(RuntimeError):
    pass


def environment():
    env = dict(os.environ)
    for name in ("PYTHONPATH", "PYTHONHOME", "PYTHONOPTIMIZE"):
        env.pop(name, None)
    env.update(
        PYTHONPATH=str(ROOT / "src"),
        PYTHONDONTWRITEBYTECODE="1",
        PYTHONIOENCODING="utf-8",
        LANGSMITH_TRACING="false",
        LANGCHAIN_TRACING_V2="false",
    )
    return env


def command(args, stage, log=None, timeout=60):
    try:
        if log is None:
            result = subprocess.run(
                args,
                cwd=ROOT,
                env=environment(),
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout,
            )
        else:
            with log.open("ab") as stream:
                result = subprocess.run(
                    args,
                    cwd=ROOT,
                    env=environment(),
                    stdout=stream,
                    stderr=stream,
                    timeout=timeout,
                )
        if result.returncode:
            raise StageError(stage)
        return result.stdout if log is None else ""
    except (OSError, subprocess.SubprocessError):
        raise StageError(stage) from None


def preflight(binary):
    if sys.flags.optimize or sys.version_info[:2] != (3, 13) or not shutil.which("git"):
        raise StageError("PREFLIGHT")
    commit = command(["git", "rev-parse", "HEAD"], "PREFLIGHT").strip()
    if not re.fullmatch(r"[0-9a-f]{40}", commit):
        raise StageError("PREFLIGHT")
    if command(["git", "status", "--porcelain", "--untracked-files=no"], "PREFLIGHT").strip():
        raise StageError("PREFLIGHT")
    # Reject extra Python modules too: an untracked file can shadow a trusted import.
    extras = command(["git", "ls-files", "--others", "--exclude-standard"], "PREFLIGHT")
    if any(name.endswith((".py", ".pth")) for name in extras.splitlines()):
        raise StageError("PREFLIGHT")
    candidate = str(binary) if binary else shutil.which("gitea")
    if not candidate or not Path(candidate).is_file():
        raise StageError("GITEA")
    binary = Path(candidate).resolve()
    version = command([str(binary), "--version"], "GITEA")
    if not re.search(r"\bgitea version 1\.26\.4(?:\s|$)", version, re.IGNORECASE):
        raise StageError("GITEA")
    return commit, binary


def prepare(folder, prepared_python=None, uv=None, offline=False):
    if prepared_python:
        python = prepared_python.resolve()
    else:
        target = folder / "private" / "venv"
        venv.EnvBuilder(with_pip=not bool(uv)).create(target)
        python = target / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
        requirements = str(ROOT / "integrations/langgraph/requirements.txt")
        if uv:
            install = [
                str(uv.resolve()),
                "pip",
                "install",
                "--python",
                str(python),
                "-r",
                requirements,
            ]
            if offline:
                install.append("--offline")
        else:
            if offline:
                raise StageError("SETUP")
            install = [str(python), "-m", "pip", "install", "-r", requirements]
        command(install, "SETUP", folder / "private/setup.log", timeout=600)
    code = (
        "import importlib.metadata as m,json,sys; "
        "print(json.dumps({'python':list(sys.version_info[:2]),"
        "'packages':{d.metadata['Name'].lower().replace('_','-'):d.version "
        "for d in m.distributions()}}))"
    )
    try:
        installed = json.loads(command([str(python), "-c", code], "VERSIONS"))
        assert installed["python"] == [3, 13]
        for line in (ROOT / "integrations/langgraph/requirements.txt").read_text().splitlines():
            name, pin = line.split("==")
            assert installed["packages"].get(name.lower().replace("_", "-")) == pin
    except (AssertionError, KeyError, ValueError, TypeError):
        raise StageError("VERSIONS") from None
    return python


def bundle(evidence, output, commit, elapsed):
    """Export only constructed fields, never raw strings from logs or evidence."""
    if not re.fullmatch(r"[0-9a-f]{40}", commit):
        raise StageError("BUNDLE")
    result = audit(evidence)
    expected = {"pending", "undispatched", "ambiguous"}
    if set(result["cases"]) != expected:
        raise StageError("AUDIT")
    protocol = json.loads((evidence / "protocol.json").read_text(encoding="utf-8"))
    platform = protocol["platform"]
    python = protocol["python"]
    if platform not in ("Windows", "Linux", "Darwin") or not re.fullmatch(r"3\.13\.\d+", python):
        raise StageError("BUNDLE")
    # The auditor constructs case descriptions itself. Unknown evidence fields,
    # account names, paths, credentials and raw child output never enter the ZIP.
    receipt = {
        "schema": 1,
        "commit": commit,
        "platform": platform,
        "python": python,
        "elapsed_seconds": round(elapsed, 2),
        "audit": result,
        "live_runner_completed": True,
        "independent_execution": "reviewer must confirm; this receipt does not prove identity",
        "source_sha256": {
            name: hashlib.sha256((ROOT / name).read_bytes()).hexdigest()
            for name in ("scripts/review_local.py", "integrations/langgraph/requirements.txt")
        },
        "evidence_sha256": {
            name: hashlib.sha256((evidence / name).read_bytes()).hexdigest() for name in FILES
        },
        "privacy": "Summary and feedback template only. Raw evidence stays local.",
    }
    feedback = (
        "Did you personally execute this run?\n"
        "Does this failure boundary occur in your application?\n"
        "Setup problems or unexpected results:\n"
        "Optional public issue/repository link:\n\n"
        "Review result.json before sharing. Do not attach private/ or raw logs.\n"
        "A PASS for ambiguous means refusal was observed, not that the task completed.\n"
    )
    with output.open("xb") as stream, zipfile.ZipFile(stream, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("result.json", json.dumps(receipt, indent=2) + "\n")
        archive.writestr("feedback.txt", feedback)
    return receipt


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--prepared-python", type=Path)
    parser.add_argument("--uv", type=Path)
    parser.add_argument("--offline", action="store_true")
    parser.add_argument("--check-only", action="store_true")
    args = parser.parse_args()
    stage = "PREFLIGHT"
    try:
        if args.offline and not (args.uv or args.prepared_python):
            raise StageError("SETUP")
        commit, binary = preflight(args.binary)
        print("Preflight: Python 3.13, Git, clean checkout and Gitea 1.26.4 found.", flush=True)
        if args.check_only:
            print("No environment created or experiment run; dependencies not checked.")
            return 0
        folder = args.output or ROOT / "experiments/local" / ("review-" + uuid.uuid4().hex[:12])
        folder = folder.resolve()
        folder.mkdir(parents=True, exist_ok=False)
        (folder / "private").mkdir()
        stage = "SETUP"
        python = prepare(folder, args.prepared_python, args.uv, args.offline)
        print("Dependencies: all pinned versions verified. Running local cases...", flush=True)
        stage = "LIVE"
        started = time.monotonic()
        # No outer timeout: the underlying runner bounds each stage and owns child
        # cleanup. Killing its parent on timeout could orphan Gitea or worker processes.
        command(
            [
                str(python),
                str(ROOT / "integrations/langgraph/review_cases.py"),
                "--binary",
                str(binary),
                "--work",
                str(folder / "private/run"),
                "--output",
                str(folder / "evidence"),
            ],
            "LIVE",
            folder / "private/run.log",
            timeout=None,
        )
        stage = "AUDIT"
        receipt = bundle(
            folder / "evidence", folder / "feedback.zip", commit, time.monotonic() - started
        )
        for case, outcome in receipt["audit"]["cases"].items():
            print(f"{case}: {outcome}")
        print("Persisted comments: 2. Pending case: no redispatch. Ambiguous case: unresolved.")
        print(f"Local result bundle: {folder / 'feedback.zip'}")
        print("Review the two files before sharing. Nothing was uploaded.")
        return 0
    except (
        StageError,
        AssertionError,
        OSError,
        ValueError,
        KeyError,
        TypeError,
        subprocess.SubprocessError,
    ) as error:
        code = str(error) if isinstance(error, StageError) else stage
        print(f"{code}: {STAGES.get(code, STAGES[stage])}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
