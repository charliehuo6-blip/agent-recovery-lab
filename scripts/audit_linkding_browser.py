"""Audit the saved browser study without PostgreSQL or browser dependencies."""

import argparse
import hashlib
import json
import re
from pathlib import Path


def audit(folder):
    manifest_path = folder / "manifest.json"
    if manifest_path.exists():
        root = folder.resolve().parents[1]
        for name, digest in json.loads(manifest_path.read_text())["files"].items():
            path = (root / name).resolve()
            assert path.is_relative_to(root)
            assert hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest() == digest
    path = folder / "consumer-results.json"
    data = json.loads((path if path.exists() else folder / "results.json").read_text())
    cases = {case["case"]: case for case in data["cases"]}
    variants = ("baseline", "atomic", "filename", "combined")
    scenarios = ("normal", "restart_flush", "same_second")
    assert len(data["cases"]) == len(cases) == 12
    assert set(cases) == {f"{v}_{s}" for v in variants for s in scenarios}
    for variant in variants:
        for scenario in scenarios:
            case = cases[f"{variant}_{scenario}"]
            before, after = case["before"], case["after"]
            atomic = variant in ("atomic", "combined")
            naming = variant in ("filename", "combined")
            assert case["expectations_passed"]
            requests = case["http_requests"]
            assert any(r["method"] == "HEAD" and r["path"] == "/page" for r in requests)
            assert {"/page", "/style.css", "/picture.png"}.issubset(
                {r["path"] for r in requests if r["method"] == "GET"}
            )
            if scenario == "same_second":
                assert {1, 2}.issubset(
                    {
                        r["revision"]
                        for r in requests
                        if r["path"] == "/page" and r["method"] == "GET"
                    }
                )
            for state in (before, after):
                assert state["database_vendor"] == "postgresql"
                assert state["database_read_check"] == "ok"
                files = {f["name"]: f for f in state["stored_files"]}
                assert len(files) == len(state["stored_files"]) == state["gzip_count"]
                for saved in files.values():
                    payload = saved["payload"]
                    assert hashlib.sha256(payload.encode()).hexdigest() == saved["sha256"]
                    marker = re.search(r"Snapshot revision (\d+)", payload)
                    assert marker
                    rendered = saved["rendered"]
                    assert rendered["marker"] == marker.group(0)
                    assert rendered["body"] == "A local page saved through linkding."
                    assert rendered["color"] == "rgb(18, 52, 86)"
                    assert rendered["image_width"] == 4 and rendered["image_embedded"]
                    assert "data:image/png;base64," in payload
                    assert rendered["external_stylesheets"] == 0
                    assert rendered["blocked_http_requests"] == 0
                for row in state["assets"]:
                    saved = files.get(row["file"])
                    correct = saved is not None and saved["rendered"]["marker"] == (
                        f"Snapshot revision {row['id']}"
                    )
                    assert row["content_matches_asset"] == correct
            rows = after["assets"]
            assert after["pending"] == 0 and not after["lock_held"]
            assert after["queue_depth"] == 0 and after["workers"] == 2
            assert after["flush_locks"] and not after["periodic"]
            assert len(after["completed_tasks"]) >= 2
            assert all(t["exception"] is None for t in after["completed_tasks"])
            assert all(row["status"] == "complete" for row in rows)
            if scenario == "restart_flush":
                assert case["killed_exit_code"] not in (None, 0)
                boundary = case["boundary"]
                assert boundary["boundary"] == "before_bookmark_save"
                assert boundary["in_atomic_block"] == atomic
                assert boundary["autocommit"] != atomic and boundary["writer_sees_complete"]
                assert before["lock_held"] and before["pending"] == int(atomic)
                assert before["latest_snapshot_id"] is None and before["gzip_count"] == 1
                assert before["assets"][0]["status"] == ("pending" if atomic else "complete")
                assert len(rows) == 1 and rows[0]["content_matches_asset"]
                assert after["latest_snapshot_id"] == (rows[0]["id"] if atomic else None)
                assert len(after["events"]) == int(atomic)
            elif scenario == "normal":
                assert case["killed_exit_code"] is None and case["boundary"] is None
                assert before["pending"] == 1 and before["gzip_count"] == 0
                assert len(rows) == 1 and rows[0]["content_matches_asset"]
                assert after["latest_snapshot_id"] == rows[0]["id"]
            else:
                assert case["killed_exit_code"] is None and case["boundary"] is None
                assert before["pending"] == 2 and before["lock_held"]
                assert len(rows) == 2 and after["latest_snapshot_id"] == rows[-1]["id"]
                assert after["gzip_count"] == (2 if naming else 1)
                assert rows[0]["content_matches_asset"] == naming
                assert rows[1]["content_matches_asset"]
                assert [e["asset_id"] for e in after["events"]] == [r["id"] for r in rows]
    return {
        "cases": 12,
        "normal_saves": 4,
        "forced_terminations": 4,
        "same_second_cases": 4,
        "scope": "Offline evidence audit, not a live reproduction",
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("folder", type=Path)
    print(json.dumps(audit(parser.parse_args().folder), indent=2))
