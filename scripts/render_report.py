"""Rebuild the report from audited records, or fail if checked-in output drifts."""

import argparse
import json
from pathlib import Path

from recovery_lab.audit import audit
from recovery_lab.tasks import bank, digest, expected


def render():
    folders = [Path("experiments/oracle-v2"), Path("experiments/qwen-v1")]
    for folder in folders:
        audit(folder)
    raw = json.loads(Path("experiments/qwen-plans.json").read_text())
    adapted = json.loads(Path("experiments/qwen-adapted-plans.json").read_text())
    assert adapted["syntax_adapter"]["source_digest"] == digest(raw)
    assert adapted == json.loads((folders[1] / "plans.json").read_text())
    for original, compatible in zip(raw["plans"], adapted["plans"], strict=True):
        preserved = {
            k: v
            for k, v in compatible.items()
            if k not in ("strict_parsed_status", "parse_format", "parsed_status")
        }
        assert preserved == {k: v for k, v in original.items() if k != "parsed_status"}
        assert compatible["strict_parsed_status"] == original["parsed_status"]
    targets = {t["id"]: expected(t) for t in bank()}
    strict = sum(p["parsed_status"] is not None for p in raw["plans"])
    correct = sum(p["parsed_status"] == targets[p["id"]] for p in adapted["plans"])
    invalid = sum(p["parsed_status"] not in ("closed", "escalated") for p in adapted["plans"])
    lines = [
        "# Recorded results",
        "",
        "Generated from raw records by `scripts/render_report.py`.",
        "",
        "## Model decisions and syntax",
        "",
        f"- Strict JSON parser accepted **{strict}/24** original responses.",
        f"- Bounded compatibility parser rejected **{invalid}/24** responses.",
        f"- Adapted decisions were semantically correct on **{correct}/24** tasks.",
        "- The compatibility rule was added after observing the outputs. No model regeneration",
        "  or semantic correction was performed. These are separate parser conditions.",
        f"- Hardware: {raw['device']}; peak allocated CUDA memory: "
        f"{raw['peak_allocated_bytes'] / 1024**3:.3f} GiB.",
        f"- Torch {raw['torch']}, Transformers {raw['transformers']}, CUDA {raw['cuda']}.",
        "- Frozen greedy decisions are reused for execution comparisons. This is not adaptive",
        "  model recovery, a training experiment or an estimate of general routing competence.",
        "",
    ]
    for folder in folders:
        cells = json.loads((folder / "summary.json").read_text())
        by_key = {(c["strategy"], c["fault"]): c for c in cells}
        label = (
            "Oracle control"
            if "oracle" in folder.name
            else "Frozen Qwen decisions with syntax adapter"
        )
        lines += [
            f"## {label}",
            "",
            "Success requires correct state, exactly one side effect,",
            "preserved concurrent update and worker acknowledgement.",
            "",
            "| Condition | Retry | Checkpoint | Verified |",
            "|---|---:|---:|---:|",
        ]
        for fault in (
            "none",
            "timeout_before_commit",
            "timeout_after_commit",
            "crash_after_commit",
            "crash_after_checkpoint",
            "stale_read",
        ):
            scores = [
                f"{by_key[s, fault]['successes']}/{by_key[s, fault]['n']}"
                for s in ("retry", "checkpoint", "verified")
            ]
            lines.append(f"| {fault} | {' | '.join(scores)} |")
        lines += [
            "",
            "| Executor | Overall success | Extra side effects | Lost owner updates |",
            "|---|---:|---:|---:|",
        ]
        for strategy in ("retry", "checkpoint", "verified"):
            own = [c for c in cells if c["strategy"] == strategy]
            values = [
                sum(c[k] for c in own)
                for k in ("successes", "n", "duplicate_effects", "lost_updates")
            ]
            lines.append(f"| {strategy} | {values[0]}/{values[1]} | {values[2]} | {values[3]} |")
        lines += [
            "",
            "| Condition | Retry calls | Checkpoint calls | Verified calls |",
            "|---|---:|---:|---:|",
        ]
        for fault in (
            "none",
            "timeout_before_commit",
            "timeout_after_commit",
            "crash_after_commit",
            "crash_after_checkpoint",
            "stale_read",
        ):
            values = [
                f"{by_key[s, fault]['mean_tool_calls']:.1f}"
                for s in ("retry", "checkpoint", "verified")
            ]
            lines.append(f"| {fault} | {' | '.join(values)} |")
        lines += [
            "",
            f"Raw records: [{folder.name}](../{folder.as_posix()}/episodes.jsonl). "
            "Wall times are recorded but not interpreted as isolated performance measurements.",
            "",
        ]
    lines += [
        "## What changed, and what did not",
        "",
        "A pending client checkpoint cannot distinguish an uncommitted operation from a committed",
        "operation whose reply was lost. The verified executor reconciles a transactional server",
        "receipt, while version checks prevent stale full-record updates. Completion checkpoints",
        "alone help only when they were durably written before the crash.",
        "",
        "Recovery does not fix a wrong decision: a reliably executed incorrect closure remains",
        "a failure. The model's raw format failure is also real; the adapted experiment must not",
        "be presented as the original strict pipeline succeeding.",
        "",
        "The fixtures intentionally target these mechanisms. Repeated tasks share the same failure",
        "topology, so these counts are not independent evidence of production reliability. No",
        "statistical significance or universal exactly-once claim follows from this result.",
        "",
        "See [protocol](../research/protocol.md), [design](../research/design.md) and",
        "[reproduction](../research/reproduction.md) for assumptions and limits.",
        "",
    ]
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    content = render()
    path = Path("reports/results.md")
    if args.check:
        assert path.read_text(encoding="utf-8") == content, "report drift"
        print("Report matches audited records and parser provenance")
    else:
        path.write_text(content, encoding="utf-8")
        print(path)


if __name__ == "__main__":
    main()
