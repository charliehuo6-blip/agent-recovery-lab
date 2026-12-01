"""Check the frozen boundary evidence using only the Python standard library."""

import argparse
import hashlib
import json
from pathlib import Path

SCENARIOS = (
    "normal",
    "during_capture",
    "after_capture",
    "mid_gzip",
    "before_bookmark",
    "after_commit",
    "task_return",
    "failed_retry",
    "killed_retry",
)


def audit(folder):
    manifest = folder / "manifest.json"
    if manifest.exists():
        root = folder.resolve().parents[1]
        for name, digest in json.loads(manifest.read_text())["files"].items():
            file = (root / name).resolve()
            assert file.is_relative_to(root)
            assert hashlib.sha256(file.read_bytes().replace(b"\r\n", b"\n")).hexdigest() == digest
    result = folder / "consumer-results.json"
    data = json.loads((result if result.exists() else folder / "results.json").read_text())
    count = data["repeats"]
    assert count >= 2
    indexed = {c["case"]: c for c in data["cases"]}
    expected = {
        f"{v}_{s}_{r}"
        for v in ("combined", "checked")
        for s in SCENARIOS
        for r in range(1, count + 1)
    }
    assert set(indexed) == expected and len(data["cases"]) == len(expected)
    sources = data["sources"]
    assert sources["combined"]["assets.py"] == sources["checked"]["assets.py"]
    assert sources["combined"]["tasks.py"] == sources["checked"]["tasks.py"]
    assert sources["combined"]["singlefile.py"] != sources["checked"]["singlefile.py"]
    for label, case in indexed.items():
        scenario, variant = case["scenario"], case["variant"]
        assert label == f"{variant}_{scenario}_{case['repeat']}"
        assert case["expectations_passed"] and case["consumer_completion_seconds"] > 0
        before, after = case["before"], case["after"]
        for state in (before, after):
            assert state["database_vendor"] == "postgresql"
            assert state["database_read_check"] == "ok"
            assert len(state["assets"]) == 1
            files = {f["name"]: f for f in state["stored_files"]}
            assert len(files) == len(state["stored_files"]) == state["gzip_count"]
            for file in files.values():
                if not file["valid_gzip"]:
                    assert state is before and scenario == "mid_gzip"
                    continue
                assert hashlib.sha256(file["payload"].encode()).hexdigest() == file["sha256"]
                assert "Snapshot revision 1" in file["payload"]
                assert "data:image/png;base64," in file["payload"]
                view = file["rendered"]
                assert view["marker"] == "Snapshot revision 1"
                assert view["body"] == "A local page saved through linkding."
                assert view["color"] == "rgb(18, 52, 86)"
                assert view["image_width"] == 4 and view["image_embedded"]
                assert view["external_stylesheets"] == view["blocked_http_requests"] == 0
            row = state["assets"][0]
            linked = files.get(row["file"])
            correct = (
                linked is not None
                and linked["valid_gzip"]
                and (linked["rendered"]["marker"] == f"Snapshot revision {row['id']}")
            )
            assert row["content_matches_asset"] == correct
        assert after["pending"] == 0 and not after["lock_held"]
        assert after["queue_depth"] == 0 and after["workers"] == 2
        assert after["flush_locks"] and not after["periodic"]
        assert len(after["completed_tasks"]) >= 2
        terminal = scenario in ("after_commit", "task_return")
        assert len(after["events"]) == (0 if terminal else 1)
        if terminal:
            assert before["stored_files"][0]["sha256"] == after["stored_files"][0]["sha256"]
        row = after["assets"][0]
        failing = scenario in ("failed_retry", "killed_retry")
        rejected = failing and variant == "checked"
        assert row["status"] == ("failure" if rejected else "complete")
        assert after["latest_snapshot_id"] == (None if rejected else row["id"])
        assert after["gzip_count"] == (0 if rejected else 1)
        orphaned_retry = variant == "combined" and scenario in ("after_capture", "mid_gzip")
        assert len(after["temporary_files"]) == int(orphaned_retry)
        if orphaned_retry:
            assert after["temporary_files"][0].endswith(" (2).tmp")
        if scenario == "normal":
            assert case["boundary"] is None and case["killed_exit_code"] is None
        else:
            assert case["boundary"]["boundary"] == scenario
            assert case["killed_exit_code"] not in (None, 0)
            assert before["pending"] == int(not terminal)
            assert before["latest_snapshot_id"] == (row["id"] if terminal else None)
            if scenario == "before_bookmark":
                assert case["boundary"]["in_atomic_block"]
            if scenario == "mid_gzip":
                assert any(not f["valid_gzip"] for f in before["stored_files"])
        if failing:
            assert case["failure_injection"]["existing_temporary_file"]
            assert case["failure_injection"]["exit_code"] != 0
            injection = case["failure_injection"]
            if rejected:
                assert injection["temporary_sha256_after"] is None
            else:
                assert injection["temporary_sha256_before"] == injection["temporary_sha256_after"]
                assert after["stored_files"][0]["sha256"] == injection["temporary_sha256_before"]
            assert before["temporary_files"]
        requests = case["http_requests"]
        assert any(r["method"] == "HEAD" for r in requests)
        assert {"/page", "/style.css", "/picture.png"}.issubset(
            {r["path"] for r in requests if r["method"] == "GET"}
        )
    orphan_file = folder / "orphan-outputs.json"
    if orphan_file.exists():
        orphans = json.loads(orphan_file.read_text())
        expected_orphans = {
            f"combined_{s}_{r}" for s in ("after_capture", "mid_gzip") for r in range(1, count + 1)
        }
        assert {o["case"] for o in orphans} == expected_orphans
        assert len(orphans) == len(expected_orphans)
        for orphan in orphans:
            after = indexed[orphan["case"]]["after"]
            assert orphan["filename"] in after["temporary_files"]
            assert hashlib.sha256(orphan["payload"].encode()).hexdigest() == orphan["sha256"]
            assert orphan["stored_sha256"] == after["stored_files"][0]["sha256"]
            assert orphan["stored_sha256"] != orphan["sha256"]
            assert orphan["unused_capture_time"] > orphan["saved_capture_time"]
            view = orphan["rendered"]
            assert view["marker"] == "Snapshot revision 1"
            assert view["color"] == "rgb(18, 52, 86)"
            assert view["image_width"] == 4 and view["image_embedded"]
            assert view["blocked_http_requests"] == view["external_stylesheets"] == 0
    return len(indexed)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("folder", type=Path)
    print(f"PASS: {audit(parser.parse_args().folder)} boundary observations")
