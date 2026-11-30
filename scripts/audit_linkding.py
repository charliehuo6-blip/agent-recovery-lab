"""Check archived linkding observations without installing Django or Huey."""

import argparse
import json
from pathlib import Path


def audit(folder):
    def load(name):
        return json.loads((folder / name).read_text(encoding="utf-8"))

    service = load("process-results.json")["cases"]
    consumer = load("consumer-results.json")["cases"]
    assert len(service) == 12
    assert sum(case["terminated_by_parent"] for case in service) == 8
    assert all(case["expectations_passed"] for case in service)
    expected = {
        f"{variant}_{scenario}"
        for variant in ("baseline", "patched")
        for scenario in ("restart_flush", "restart_no_flush", "distinct_seconds", "same_second")
    }
    cases = {case["case"]: case for case in consumer}
    assert len(consumer) == len(cases) == 8 and set(cases) == expected
    for name, case in cases.items():
        before, after = case["before"], case["after"]
        assert before["lock_held"] and after["database_integrity"] == "ok"
        assert case["expectations_passed"] and after["queue_depth"] == 0
        assert after["workers"] == 2 and len(after["completed_tasks"]) >= 2
        assert all(task["exception"] is None for task in after["completed_tasks"])
        rows = after["assets"]
        if "restart" in name:
            assert len(rows) == 1
            patched = name.startswith("patched")
            assert before["pending"] == int(patched)
            if name.endswith("no_flush"):
                assert not after["flush_locks"] and after["lock_held"]
                assert after["pending"] == int(patched)
                assert after["latest_snapshot_id"] is None
            else:
                assert after["flush_locks"] and not after["lock_held"]
                assert after["pending"] == 0
                assert after["latest_snapshot_id"] == (rows[0]["id"] if patched else None)
        else:
            assert len(rows) == 2 and after["pending"] == 0 and not after["lock_held"]
            assert all(row["status"] == "complete" for row in rows)
            assert [event["asset_id"] for event in after["events"]] == [r["id"] for r in rows]
            assert after["latest_snapshot_id"] == rows[-1]["id"]
            if name.endswith("same_second"):
                assert rows[0]["file"] == rows[1]["file"] and after["gzip_count"] == 1
                assert not rows[0]["content_matches_asset"] and rows[1]["content_matches_asset"]
            else:
                assert rows[0]["file"] != rows[1]["file"] and after["gzip_count"] == 2
                assert all(row["content_matches_asset"] for row in rows)
    runs = {run["name"]: run for run in load("regression-results.json")["runs"]}
    assert runs["baseline_regression"]["failures"] == 2
    assert runs["patched_related_suite"]["tests"] == 90
    assert runs["patched_related_suite"]["failures"] == 0
    assert runs["patched_related_suite"]["errors"] == 0
    return {
        "service_cases": 12,
        "consumer_cases": 8,
        "patched_tests_passed": 90,
        "unresolved": ["restart without lock flush", "same-second filename collision"],
        "scope": "saved observations only; this audit does not run the application",
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("folder", type=Path)
    print(json.dumps(audit(parser.parse_args().folder), indent=2))
