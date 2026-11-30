"""Audit one live-run evidence directory and export a portable review bundle."""

import argparse
import hashlib
import importlib.util
import json
import subprocess
import sys
import zipfile
from pathlib import Path

PACKET = Path(__file__).resolve().parent
FILES = ("episodes.jsonl", "protocol.json", "status.json", "manifest.json")


def git(repo, *args):
    return (
        subprocess.check_output(
            ["git", "-C", str(repo), *args], stderr=subprocess.DEVNULL, timeout=20
        )
        .decode()
        .strip()
    )


def collect(repo, evidence, output):
    protocol = json.loads((PACKET / "protocol.json").read_text(encoding="utf-8"))
    if not __debug__:
        raise ValueError("OPTIMIZED_PYTHON: run without -O or PYTHONOPTIMIZE")
    if output.exists():
        raise ValueError("OUTPUT_EXISTS: choose a new output filename")
    if output.resolve().is_relative_to(evidence.resolve()):
        raise ValueError("OUTPUT_LOCATION: put the bundle outside the evidence directory")
    if git(repo, "rev-parse", "HEAD") != protocol["subject_commit"]:
        raise ValueError("WRONG_COMMIT: use the pinned subject checkout")
    if git(repo, "status", "--porcelain", "--untracked-files=no"):
        raise ValueError("MODIFIED_SOURCE: use a clean subject checkout")
    if not all((evidence / name).is_file() for name in FILES):
        raise ValueError("INCOMPLETE_EVIDENCE: four evidence files are required")
    spec = importlib.util.spec_from_file_location("subject_audit", repo / "scripts/audit_huey.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    summary = module.audit(evidence)
    if summary != protocol["expected"]:
        raise ValueError("WRONG_MATRIX: expected the one-repeat 17-case matrix")
    environment = json.loads((evidence / "protocol.json").read_text(encoding="utf-8"))
    status = json.loads((evidence / "status.json").read_text(encoding="utf-8"))
    receipt = {
        "packet_version": protocol["packet_version"],
        "subject_commit": protocol["subject_commit"],
        "audit": "passed",
        "summary": summary,
        "execution_environment": {
            k: environment[k] for k in ("python", "platform", "huey_version")
        },
        "elapsed_seconds": status["elapsed_seconds"],
        "independent_execution": "not_attested_by_collector",
        "evidence_sha256": {
            name: hashlib.sha256((evidence / name).read_bytes()).hexdigest() for name in FILES
        },
        "collector_sha256": hashlib.sha256(
            Path(__file__).read_text(encoding="utf-8").encode()
        ).hexdigest(),
    }
    output.parent.mkdir(parents=True, exist_ok=True)
    # Exclusive creation preserves existing review artifacts. Raw logs and databases
    # are never selected, even if they are next to the evidence files.
    with output.open("xb") as stream, zipfile.ZipFile(stream, "w", zipfile.ZIP_DEFLATED) as bundle:
        bundle.writestr("verification.json", json.dumps(receipt, indent=2) + "\n")
        bundle.writestr("feedback.md", (PACKET / "feedback.md").read_text(encoding="utf-8"))
        for name in FILES:
            bundle.write(evidence / name, "evidence/" + name)
    return receipt


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, required=True)
    parser.add_argument("--evidence", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    try:
        receipt = collect(args.repo.resolve(), args.evidence.resolve(), args.output.resolve())
    except ValueError as error:
        print(str(error), file=sys.stderr)
        return 1
    except AssertionError:
        print(
            "AUDIT_FAILED: preserve the evidence and complete the failure feedback", file=sys.stderr
        )
        return 1
    except (OSError, subprocess.SubprocessError, KeyError, TypeError, ImportError):
        print("INPUT_ERROR: check checkout, evidence files and Git availability", file=sys.stderr)
        return 1
    print(f"VERIFIED: {receipt['summary']['episodes']} cases match the pinned baseline.")
    print("Bundle created locally. Review feedback.md and files before sharing; nothing was sent.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
