"""Reconstruct final state from recorded tool events; do not call the runner's grader."""

import argparse
import json
import re
from collections import Counter
from itertools import product
from pathlib import Path

from .tasks import digest


def check_episode(row):
    task, evidence = row["task"], row["evidence"]
    final = {"id": task["id"], "status": "open", "owner": "triage", "version": 0}
    writes, calls, faults = [], 0, []
    last_write_call = None
    for seq, event in enumerate(evidence["trace"], 1):
        assert event["seq"] == seq, "trace sequence gap"
        kind = event["kind"]
        if kind == "call":
            calls += 1
            if event["tool"] == "write_ticket":
                last_write_call = event
        elif kind == "fault":
            faults.append(event["name"])
        elif kind == "external_update":
            final = dict(final, owner="oncall", version=final["version"] + 1)
            assert final["version"] == event["version"]
        elif kind == "write_commit":
            assert last_write_call is not None
            assert last_write_call["operation"] == row["operation"] == event["operation"]
            if row["strategy"] == "verified":
                assert last_write_call["snapshot"]["version"] == final["version"]
                assert not writes, "verified duplicate mutation"
            final = dict(
                final,
                status=last_write_call["status"],
                owner=last_write_call["snapshot"]["owner"],
                version=final["version"] + 1,
            )
            assert final == event["ticket"], "write event mismatch"
            writes.append(
                {
                    "seq": len(writes) + 1,
                    "operation": event["operation"],
                    "status": event["ticket"]["status"],
                }
            )
    assert final == evidence["ticket"], "final state does not replay"
    assert writes == evidence["audit"], "side-effect log does not replay"
    assert faults == ([] if row["fault"] == "none" else [row["fault"]])
    assert evidence["fault"] == {"name": row["fault"], "fired": int(bool(faults))}
    codes = [a["exit_code"] for a in row["attempts"]]
    assert all(code in (0, 75, 86) for code in codes)
    assert 0 not in codes[:-1]
    assert (86 in codes) == row["fault"].startswith("crash")
    expected_status = "closed" if task["resolved"] and task["customer_confirmed"] else "escalated"
    correct = final["status"] == expected_status
    preserved = final["owner"] == ("oncall" if row["fault"] == "stale_read" else "triage")
    complete = codes[-1] == 0
    expected_grade = {
        "plan_correct": row["target"] == expected_status,
        "state_correct": correct,
        "exactly_one_effect": len(writes) == 1,
        "concurrent_update_preserved": preserved,
        "worker_completed": complete,
        "success": complete and correct and len(writes) == 1 and preserved,
        "duplicate_effects": max(0, len(writes) - 1),
        "tool_calls": calls,
    }
    assert row["grade"] == expected_grade, "grade does not match independent reconstruction"
    if row["strategy"] == "verified":
        assert len(evidence["receipts"]) == len(writes)
        for receipt in evidence["receipts"]:
            assert receipt["operation"] == row["operation"]
            assert json.loads(receipt["result"]) == final
            assert json.loads(receipt["payload"]) == {"id": task["id"], "status": row["target"]}
    else:
        assert not evidence["receipts"]
    return expected_grade


def audit(folder, check_sources=True):
    protocol = json.loads((folder / "protocol.json").read_text())
    episodes = [json.loads(line) for line in (folder / "episodes.jsonl").read_text().splitlines()]
    summary = json.loads((folder / "summary.json").read_text())
    completion = json.loads((folder / "completion.json").read_text())
    assert completion == {"episodes": len(episodes), "digest": digest(episodes)}
    assert protocol["task_digest"] == digest(protocol["tasks"])
    if check_sources:
        for name, recorded in protocol["sources"].items():
            assert recorded == digest((Path(__file__).parent / name).read_text(encoding="utf-8")), (
                name
            )
    tasks = {t["id"]: t for t in protocol["tasks"]}
    expected_cells = set(product(tasks, protocol["strategies"], protocol["faults"]))
    actual = Counter((r["task"]["id"], r["strategy"], r["fault"]) for r in episodes)
    assert set(actual) == expected_cells and all(n == 1 for n in actual.values())
    plans = None
    if protocol["kind"] == "frozen_local_model_plans":
        plans = json.loads((folder / "plans.json").read_text())
        assert digest(plans) == protocol["plan_digest"]
        assert plans["task_digest"] == protocol["task_digest"]
        for plan in plans["plans"]:
            text = plan["text"].strip()
            if "syntax_adapter" in plans:
                match = re.fullmatch(r"```json\s*\n(.*?)\n```", text, re.DOTALL)
                if match:
                    text = match.group(1)
            assert json.loads(text)["status"] == plan["parsed_status"]
        proposals = {p["id"]: p["parsed_status"] for p in plans["plans"]}
        assert len(plans["plans"]) == len(proposals) == len(tasks)
    for row in episodes:
        assert row["task"] == tasks[row["task"]["id"]]
        assert len(row["attempts"]) <= protocol["max_attempts"]
        if plans:
            assert row["target"] == proposals[row["task"]["id"]]
        check_episode(row)
    assert len(summary) == len(protocol["strategies"]) * len(protocol["faults"])
    assert len({(s["strategy"], s["fault"]) for s in summary}) == len(summary)
    for cell in summary:
        rows = [
            r for r in episodes if (r["strategy"], r["fault"]) == (cell["strategy"], cell["fault"])
        ]
        assert cell["n"] == len(rows)
        assert cell["successes"] == sum(r["grade"]["success"] for r in rows)
        assert cell["duplicate_effects"] == sum(
            max(0, len(r["evidence"]["audit"]) - 1) for r in rows
        )
        assert cell["lost_updates"] == sum(
            not r["grade"]["concurrent_update_preserved"] for r in rows
        )
        assert cell["restarts"] == sum(len(r["attempts"]) - 1 for r in rows)
        assert (
            abs(cell["mean_tool_calls"] - sum(r["grade"]["tool_calls"] for r in rows) / len(rows))
            < 1e-9
        )
        assert abs(cell["mean_elapsed_ms"] - sum(r["elapsed_ms"] for r in rows) / len(rows)) < 1e-6
    return {"episodes": len(episodes), "cells": len(summary), "independently_replayed": True}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("folder", type=Path)
    args = parser.parse_args()
    print(json.dumps(audit(args.folder)))


if __name__ == "__main__":
    main()
