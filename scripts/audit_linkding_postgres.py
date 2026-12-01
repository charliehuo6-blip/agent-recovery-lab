"""Check archived PostgreSQL consumer observations without a database server."""

import argparse
import hashlib
import json
from pathlib import Path


def audit(folder):
    manifest_path = folder / "manifest.json"
    if manifest_path.exists():
        root = folder.resolve().parents[1]
        manifest = json.loads(manifest_path.read_text())
        for name, expected in manifest["files"].items():
            path = (root / name).resolve()
            assert path.is_relative_to(root)
            actual = hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()
            assert actual == expected, name
    result_path = folder / "consumer-results.json"
    if not result_path.exists():
        result_path = folder / "results.json"
    data = json.loads(result_path.read_text())
    cases = {c["case"]: c for c in data["cases"]}
    assert len(cases) == len(data["cases"]) == 16
    assert data["server_version"].startswith("PostgreSQL 17.12")
    variants = ("baseline", "atomic", "filename", "combined")
    scenarios = ("restart_flush", "restart_no_flush", "distinct_seconds", "same_second")
    assert set(cases) == {f"{v}_{s}" for v in variants for s in scenarios}
    for variant in variants:
        for scenario in scenarios:
            case = cases[f"{variant}_{scenario}"]
            before, after = case["before"], case["after"]
            atomic = variant in ("atomic", "combined")
            naming = variant in ("filename", "combined")
            assert case["expectations_passed"]
            for state in (before, after):
                assert state["database_vendor"] == "postgresql"
                assert state["database_read_check"] == "ok"
                files = {f["name"]: f for f in state["stored_files"]}
                assert len(files) == len(state["stored_files"]) == state["gzip_count"]
                for file in files.values():
                    assert hashlib.sha256(file["payload"].encode()).hexdigest() == file["sha256"]
                for row in state["assets"]:
                    file = files.get(row["file"])
                    matches = file is not None and file["payload"] == f"snapshot asset={row['id']}"
                    assert row["content_matches_asset"] == matches
            assert after["workers"] == 2 and not after["periodic"]
            assert len(after["completed_tasks"]) >= 2 and after["queue_depth"] == 0
            assert all(t["exception"] is None for t in after["completed_tasks"])
            rows = after["assets"]
            assert before["lock_held"]
            if scenario.startswith("restart"):
                assert case["killed_exit_code"] not in (None, 0)
                boundary = case["boundary"]
                assert boundary["boundary"] == "before_bookmark_save"
                assert boundary["writer_sees_complete"]
                assert boundary["in_atomic_block"] == atomic
                assert boundary["autocommit"] != atomic
                assert before["pending"] == int(atomic)
                assert before["latest_snapshot_id"] is None and before["gzip_count"] == 1
                assert len(before["assets"]) == len(rows) == 1
                assert before["assets"][0]["status"] == ("pending" if atomic else "complete")
                if scenario == "restart_no_flush":
                    assert not after["flush_locks"] and after["lock_held"]
                    assert after["pending"] == int(atomic)
                    assert after["latest_snapshot_id"] is None
                    assert after["events"] == []
                else:
                    assert after["flush_locks"] and not after["lock_held"]
                    assert after["pending"] == 0 and rows[0]["status"] == "complete"
                    assert rows[0]["content_matches_asset"]
                    assert after["latest_snapshot_id"] == (rows[0]["id"] if atomic else None)
                    assert len(after["events"]) == int(atomic)
            else:
                assert case["boundary"] is None and case["killed_exit_code"] is None
                assert before["pending"] == 2
                assert len(rows) == 2 and all(r["status"] == "complete" for r in rows)
                assert after["pending"] == 0 and not after["lock_held"]
                assert after["latest_snapshot_id"] == rows[-1]["id"]
                assert [e["asset_id"] for e in after["events"]] == [r["id"] for r in rows]
                preserved = naming or scenario == "distinct_seconds"
                assert after["gzip_count"] == (2 if preserved else 1)
                assert rows[0]["content_matches_asset"] == preserved
                assert rows[1]["content_matches_asset"]
    return {
        "cases": 16,
        "forced_terminations": 8,
        "normal_overlap_controls": 4,
        "scope": "Archived observations, not a live or independent reproduction",
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("folder", type=Path)
    print(json.dumps(audit(parser.parse_args().folder), indent=2))
