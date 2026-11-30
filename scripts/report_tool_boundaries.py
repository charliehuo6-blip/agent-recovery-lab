"""Render the result table from independently audited application evidence."""

# Preserve readable Markdown prose/table rows in the generated report.
# ruff: noqa: E501

import argparse
import json
from pathlib import Path

from audit_tool_boundaries import audit

ROOT = Path(__file__).resolve().parents[1]


def render(result):
    lines = [
        "# Tool failure, local cancellation and remote commitment",
        "",
        "A local comparison on unmodified LangGraph 1.2.24 / prebuilt 1.1.3 and Gitea 1.26.4.",
        "The original sibling-lifetime issue is credited to [#9678](https://github.com/langchain-ai/langgraph/issues/9678).",
        "This is an application-level follow-up, not a new upstream bug discovery or an accepted upstream fix.",
        "",
        "## Observed outcomes",
        "",
        "Each cell is the total persisted comments across three repetitions of one requested comment.",
        "A total of 3 means one per case; 6 means a duplicate in every case. Success controls are not retried.",
        "",
        "| Boundary | Baseline | Local settlement | Settlement + journal |",
        "| --- | ---: | ---: | ---: |",
    ]
    for scene, label in [
        ("before_dispatch", "Before dispatch"),
        ("accepted", "Accepted, commit still pending"),
        ("committed", "Committed, response pending"),
        ("success", "No failure"),
    ]:
        counts = [
            sum(
                r["comments"]
                for r in result["results"]
                if r["strategy"] == strategy and r["scenario"] == scene
            )
            for strategy in ("baseline", "settled", "guarded")
        ]
        lines.append(f"| {label} | " + " | ".join(map(str, counts)) + " |")
    lines += [
        "",
        "| Failure-path measurement (9 cases per strategy) | Baseline | Local settlement | Settlement + journal |",
        "| --- | ---: | ---: | ---: |",
    ]
    for key, label in [
        ("sibling_active_after_error", "Sibling still active when graph error reached caller"),
        ("extra_comments", "Extra persisted comments after recovery"),
    ]:
        counts = [
            sum(
                r[key]
                for r in result["results"]
                if r["strategy"] == strategy and r["scenario"] != "success"
            )
            for strategy in ("baseline", "settled", "guarded")
        ]
        lines.append(f"| {label} | " + " | ".join(map(str, counts)) + " |")
    lines += [
        "",
        "## What the controls establish",
        "",
        f"**{result['episodes']} cases and {result['comments']} persisted comments** were checked against both",
        f"Gitea's SQLite comment table and HTTP state after restart. The runner uses {result['client_processes']} fresh",
        "client processes, including recovery and early reconciliation probes; all run locally.",
        "",
        "- In all three accepted/guarded cases, a fresh recovery process saw an empty comment list",
        "  while the original request remained pending. It refused to POST. After the proxy forwarded",
        "  the original request and Gitea committed, another fresh process recovered its exact receipt.",
        "- In all three intent-only crash controls, the client exited with code 86 after persisting",
        "  its claim but before HTTP dispatch. Recovery refused, and zero comments existed. This is",
        "  an explicit availability cost: the adapter cannot prove that sending is safe from local state alone.",
        "- All nine normal-success controls completed with one comment. The experiment does not",
        "  count conservative refusal as successful task completion.",
        "",
        "## Interpretation",
        "",
        "Local cancellation contains local coroutines. It cannot revoke a request already accepted",
        "by another execution context. The guarded adapter closes the *automatic replay* path in these",
        "cases by retaining operation identity and refusing ambiguous absence. It does not make the",
        "remote API transactional or provide distributed exactly-once execution.",
        "",
        "Fault boundaries are deliberately gated, and the client recovery action is explicit. There is",
        "no LLM, no production workload, no incident-frequency estimate and no performance comparison.",
        "A separate ToolNode test covers interrupt/resume; the application comparison does not resume",
        "a LangGraph checkpoint. Independent journals, changed operation keys, mutable/deleted markers",
        "and uncooperative background work remain outside the claimed protection.",
        "",
        "[Design and attribution](../research/tool-boundaries.md) · [Reproduction](../integrations/langgraph/README.md)",
        "· [Raw evidence](../experiments/tool-boundaries-v1) · [Development checks](../research/tool-boundaries-development.md)",
        "",
    ]
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    result = audit(ROOT / "experiments/tool-boundaries-v1")
    outputs = {
        ROOT / "reports/tool-boundaries.md": render(result),
        ROOT / "reports/tool-boundaries-summary.json": json.dumps(result, indent=2) + "\n",
    }
    for path, content in outputs.items():
        if args.check:
            assert path.read_text(encoding="utf-8") == content, path.name
        else:
            path.write_text(content, encoding="utf-8")
    print("Tool boundary report verified" if args.check else "Tool boundary report written")


if __name__ == "__main__":
    main()
