"""Render the application-integration report from independently audited records."""

import argparse
from pathlib import Path

from audit_gitea import audit

ROOT = Path(__file__).resolve().parents[1]


def render(summary):
    lines = [
        "# Recovery against a real Gitea application",
        "",
        f"Gitea {summary['version']}; {summary['episodes']} episodes on one Windows computer.",
        "The application binary is unmodified. Workers use its actual HTTP issue-comment API.",
        "No model is evaluated: fixed comments isolate execution failures.",
        "",
        "## Sequential recovery",
        "",
        "Success requires worker completion and exactly one correct persisted comment.",
        "Each strategy crosses five conditions and three mechanical repetitions.",
        "",
        "| Strategy | Successful episodes | Extra comments |",
        "|---|---:|---:|",
    ]
    for strategy, row in summary["strategies"].items():
        lines.append(f"| {strategy} | {row['success']}/{row['episodes']} | {row['duplicates']} |")
    lines += [
        "",
        "The conditions are no fault, abrupt exit before POST, dropped HTTP response after",
        "upstream 201, abrupt exit after the successful POST but before the client checkpoint,",
        "and abrupt exit after the checkpoint. Retry has no checkpoint and crashes at the",
        "equivalent final acknowledgement boundary. Exit 86 uses `os._exit`; the response-loss",
        "proxy actually closes the client connection after reading Gitea's committed response.",
        "",
        "## Concurrent recovery",
        "",
        "Two independent worker processes share an operation identity and have separate journals.",
        "Barriers expose the check-then-write race; these are not race-frequency estimates.",
        "",
        "| Lock arrangement | Exactly one correct comment | Extra comments |",
        "|---|---:|---:|",
    ]
    for mode, row in summary["race_modes"].items():
        lines.append(f"| {mode} | {row['success']}/{row['episodes']} | {row['duplicates']} |")
    lines += [
        "",
        "Without a shared lock, both workers observe no matching comment before either posts.",
        "With a shared OS lock, the second worker waits, then observes the first worker's comment.",
        "Different lock paths model separate coordination domains; this is not a multi-host test.",
        "A client marker is not a transactional idempotency key.",
        "",
        "## Boundary checks and persistence",
        "",
        "- A matching marker after three unrelated comments is found without another POST.",
        "- The same operation marker with a different payload causes exit 74 and no new comment.",
        f"- All {summary['database_comment_count']} comments match the HTTP snapshots and the",
        "  read-only SQLite export. Database integrity is `ok`; the snapshots match again after",
        "  stopping and restarting the Gitea process.",
        "",
        "## Evidence and scope",
        "",
        "[Protocol](../experiments/gitea-v1/protocol.json) · "
        "[Episodes](../experiments/gitea-v1/episodes.jsonl) · "
        "[Database and restart](../experiments/gitea-v1/persistence.json) · "
        "[Summary](../experiments/gitea-v1/summary.json)",
        "",
        "The independent auditor recomputes counts and checks HTTP POST IDs, worker exits,",
        "checkpoint identities, experiment coverage, database rows and post-restart state.",
        "Its checks establish internal consistency, not third-party attestation. Checksums detect",
        "accidental changes; someone controlling every record could replace the evidence.",
        "",
        "This is one application, one action and deterministic fault boundaries, repeated three",
        "times. It is not a production reliability percentage, a novel distributed algorithm or a",
        "general exactly-once guarantee. The shared-lock guarantee is limited to cooperating local",
        "processes using the same lock file. Altered markers, other writers, database rollback,",
        "power failure and cross-machine locking are outside the tested contract.",
        "A completed checkpoint is not reconciled after remote comment deletion.",
        "Existing model and synthetic-service results remain separate and unchanged.",
        "",
        "[Design, API contract and reproduction](../research/gitea-integration.md).",
        "",
    ]
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    text = render(audit(ROOT / "experiments/gitea-v1"))
    target = ROOT / "reports/gitea-results.md"
    if args.check:
        assert target.read_text(encoding="utf-8") == text
    else:
        target.write_text(text, encoding="utf-8")


if __name__ == "__main__":
    main()
