"""Render the Huey result table from independently audited evidence."""

import argparse
import json
from pathlib import Path

from audit_huey import audit

ROOT = Path(__file__).resolve().parents[1]


def render():
    folder = ROOT / "experiments/huey-v1"
    summary = audit(folder)
    protocol = json.loads((folder / "protocol.json").read_text())
    status = json.loads((folder / "status.json").read_text())
    lines = [
        "# Huey: queue loss and unsafe replay after a consumer crash",
        "",
        "A local application experiment with **unmodified SqliteHuey 3.5.4**.",
        "The task writes an integer credit to a purpose-built SQLite ledger.",
        "The queue, consumer, dequeue and result storage are actual Huey code;",
        "the ledger is a controlled local effect, not a remote service or real payment.",
        "",
        "| Strategy | Cases | Completed once with receipt | Missing posting | "
        "Extra postings | Committed but no result |",
        "| --- | ---: | ---: | ---: | ---: | ---: |",
    ]
    for strategy, title in (
        ("native", "Native restart"),
        ("replay", "Blind replay"),
        ("durable", "Durable intent + transactional receipt"),
    ):
        stats = summary["strategies"][strategy]
        lines.append(
            f"| {title} | {stats['cases']} | {stats['completed_once']} | "
            f"{stats['missing_effect']} | {stats['extra_postings']} | "
            f"{stats['committed_without_result']} |"
        )
    lines += [
        "",
        f"Each strategy covers five scenarios repeated {protocol['repeats']} times,",
        "including normal-success controls. Failures are gated fixtures, not production rates.",
        "For native/replay, a returned Huey result is the completion receipt. For the",
        "durable strategy, the application receipt is authoritative, even when the",
        "original Huey task result remains absent. That original result is not repaired.",
        "",
        f"The full study has **{summary['episodes']} cases**, "
        f"**{summary['hard_killed_consumers']} hard-killed consumers**, and "
        f"**{summary['fresh_processes']} fresh child processes** including producers, "
        "consumers and inspectors.",
        f"The {sum(summary['controls'].values())} additional controls cover concurrent "
        "duplicate delivery",
        "and conflicting operation payloads. Every ledger passes SQLite integrity checks",
        "and matches the independent fresh-process reinspection.",
        "",
        f"Recorded runtime: {protocol['platform']}, Python {protocol['python']}; "
        f"matrix execution {status['elapsed_seconds']} seconds, excluding installation.",
        "",
        "## What changed",
        "",
        "Native restart cannot redeliver a message already removed from the queue.",
        "A caller that remembers the original request can replay it, but replaying after",
        "the business commit creates a second posting. The application improvement records",
        "intent before enqueue and applies the posting plus receipt in one SQLite transaction.",
        "Recovery scans missing receipts; duplicate deliveries reuse an existing receipt.",
        "",
        "This is a tested application of established outbox/idempotency techniques, not",
        "a new delivery algorithm or an upstream Huey bug fix. Huey documents its crash",
        "behavior. The atomicity depends on the local effect and receipt sharing the same",
        "SQLite transaction. HTTP requests, separate databases and lost disks are outside it.",
        "",
        "## Reproduce and inspect",
        "",
        "- [Setup and failure diagnosis](../integrations/huey/README.md)",
        "- [Raw episodes, protocol, source hashes and manifest](../experiments/huey-v1)",
        "- [Local validation record](huey-validation.json)",
        "",
        "```sh",
        "python scripts/audit_huey.py experiments/huey-v1",
        "python scripts/report_huey.py --check",
        "```",
        "",
        "These two commands use only the Python standard library and audit saved evidence.",
        "The separate reproduction command actually starts and kills local Huey consumers.",
        "",
    ]
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    target = ROOT / "reports/huey-results.md"
    text = render()
    if args.check:
        if target.read_text(encoding="utf-8") != text:
            raise SystemExit("Huey report differs from audited evidence")
        print("Huey report verified")
    else:
        target.write_text(text, encoding="utf-8")


if __name__ == "__main__":
    main()
