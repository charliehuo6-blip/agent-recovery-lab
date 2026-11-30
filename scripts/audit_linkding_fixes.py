"""Audit the four-version linkding observations, not the live application."""

import argparse
import json
from pathlib import Path


def audit(folder):
    result = json.loads((folder / "consumer-results.json").read_text())
    cases = {case["case"]: case for case in result["cases"]}
    assert len(result["cases"]) == len(cases) == 8
    for variant in ("baseline", "atomic", "filename", "combined"):
        restart = cases[f"{variant}_restart_flush"]
        after = restart["after"]
        assert restart["before"]["lock_held"]
        assert after["flush_locks"] and not after["lock_held"]
        assert after["pending"] == 0 and after["queue_depth"] == 0
        expected = after["assets"][0]["id"] if variant in ("atomic", "combined") else None
        assert after["latest_snapshot_id"] == expected
        overlap = cases[f"{variant}_same_second"]["after"]
        rows = overlap["assets"]
        assert len(rows) == 2 and all(row["status"] == "complete" for row in rows)
        assert overlap["latest_snapshot_id"] == rows[-1]["id"]
        assert [event["asset_id"] for event in overlap["events"]] == [row["id"] for row in rows]
        if variant in ("filename", "combined"):
            assert rows[0]["file"] != rows[1]["file"] and overlap["gzip_count"] == 2
            assert all(row["content_matches_asset"] for row in rows)
        else:
            assert rows[0]["file"] == rows[1]["file"] and overlap["gzip_count"] == 1
            assert not rows[0]["content_matches_asset"] and rows[1]["content_matches_asset"]
    assert all(c["expectations_passed"] for c in cases.values())
    assert all(c["after"]["database_integrity"] == "ok" for c in cases.values())
    tests = json.loads((folder / "test-results.json").read_text())
    expected_runs = {
        "baseline": (5, 3),
        "filename": (92, 0),
        "combined": (95, 0),
        "final_regressions": (8, 0),
    }
    for run in tests["runs"]:
        assert (run["tests"], run["failures"]) == expected_runs.pop(run["name"])
        assert run["errors"] == 0
    assert not expected_runs
    return {
        "cases": 8,
        "filename_tests_passed": 92,
        "combined_tests_passed": 95,
        "scope": "archived observations; not independent verification",
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("folder", type=Path)
    print(json.dumps(audit(parser.parse_args().folder), indent=2))
