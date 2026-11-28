"""Reconstruct Gitea results from HTTP, process, database and restart evidence."""

import argparse
import hashlib
import itertools
import json
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def audit(folder, check_sources=True):
    protocol = read(folder / "protocol.json")
    application = read(folder / "application.json")
    assert application["binary_sha256"] == protocol["binary_sha256"]
    if (folder / "download.json").exists():
        download = read(folder / "download.json")
        assert download["sha256"] == application["binary_sha256"]
        assert download["version"] == application["version"]
    if check_sources:
        for name, value in protocol["sources"].items():
            assert (
                hashlib.sha256((ROOT / name).read_text(encoding="utf-8").encode()).hexdigest()
                == value
            )
    manifest = folder / "manifest.json"
    if manifest.exists():
        hashes = read(manifest)
        assert set(hashes) == {p.name for p in folder.iterdir() if p.is_file() and p != manifest}
        for name, value in hashes.items():
            assert hashlib.sha256((folder / name).read_bytes()).hexdigest() == value
    rows = [json.loads(line) for line in (folder / "episodes.jsonl").read_text().splitlines()]
    assert len({r["id"] for r in rows}) == len(rows)
    assert len({r["issue_id"] for r in rows}) == len(rows)
    assert read(folder / "status.json") == {"status": "completed", "episodes": len(rows)}
    sequential = [r for r in rows if r["kind"] == "sequential"]
    races = [r for r in rows if r["kind"] == "race"]
    boundaries = [r for r in rows if r["kind"] == "boundary"]
    cells = Counter((r["repeat"], r["strategy"], r["fault"]) for r in sequential)
    assert set(cells) == set(
        itertools.product(range(protocol["repeats"]), protocol["strategies"], protocol["faults"])
    )
    assert all(n == 1 for n in cells.values())
    race_cells = Counter((r["repeat"], r["mode"]) for r in races)
    assert set(race_cells) == set(
        itertools.product(range(protocol["repeats"]), protocol["race_modes"])
    )
    assert all(n == 1 for n in race_cells.values())
    assert Counter(r["mode"] for r in boundaries) == Counter(protocol["boundary_modes"])
    persistence = read(folder / "persistence.json")
    assert persistence["sqlite_integrity"] == "ok" and persistence["server_restarted"]
    assert set(persistence["after_restart"]) == {r["id"] for r in rows}
    database = persistence["database_comments"]
    assert len({c["id"] for c in database}) == len(database)
    assert {c["issue_id"] for c in database} == {r["issue_id"] for r in rows}
    evaluations = []
    for row in rows:
        snapshot = row["comments"]
        assert snapshot == persistence["after_restart"][row["id"]]
        from_db = [
            {k: c[k] for k in ("id", "body", "author")}
            for c in database
            if c["issue_id"] == row["issue_id"]
        ]
        assert sorted(snapshot, key=lambda c: c["id"]) == from_db
        assert len({c["id"] for c in snapshot}) == len(snapshot)
        body = row["text"] + "\n\n<!-- recovery-lab:" + row["operation"] + " -->"
        expected_comments = [
            c for c in snapshot if c["body"] == body and c["author"] == "recovery-lab"
        ]
        posts = [e for e in row["http_events"] if e["method"] == "POST"]
        for event in row["http_events"]:
            assert event["path"] == row["endpoint"]
            assert event["status"] == (201 if event["method"] == "POST" else 200)
        assert all(e["request_body"] == {"body": body} for e in posts)
        created_ids = {e["response_id"] for e in posts}
        assert len(created_ids) == len(posts)
        initial = row.get("initial_comments", [])
        assert created_ids == {c["id"] for c in snapshot} - {c["id"] for c in initial}
        assert {c["id"] for c in initial} <= {c["id"] for c in snapshot}
        for attempt in row["attempts"]:
            assert attempt["exit"] in (0, 74, 75, 86)
            journal = attempt["journal"]
            if journal:
                identity = journal["identity"]
                assert identity["operation"] == row["operation"]
                assert identity["endpoint"] == row["endpoint"]
                assert identity["body_sha256"] == hashlib.sha256(body.encode()).hexdigest()
                if journal.get("done"):
                    assert journal["comment_id"] in {c["id"] for c in expected_comments}
        codes = [a["exit"] for a in row["attempts"]]
        if row["kind"] == "sequential":
            fault = row["fault"]
            expected_codes = [0] if fault == "none" else [75 if fault == "drop_response" else 86, 0]
            assert codes == expected_codes
            dropped = [e for e in posts if e["response_dropped"]]
            assert len(dropped) == int(fault == "drop_response")
            if fault == "drop_response":
                first = row["attempts"][0]["events"]
                assert any(e["event"] == "post_started" for e in first)
                assert not any(e["event"] == "post_acknowledged" for e in first)
            if fault == "crash_after_commit":
                assert any(e["event"] == "post_acknowledged" for e in row["attempts"][0]["events"])
                assert not (row["attempts"][0]["journal"] or {}).get("done")
            if fault == "crash_before_post":
                assert not any(e["event"] == "post_started" for e in row["attempts"][0]["events"])
            success = codes[-1] == 0 and len(expected_comments) == len(snapshot) == 1
        elif row["kind"] == "race":
            assert codes == [0, 0]
            lookups = [
                [e["comment_id"] for e in a["events"] if e["event"] == "lookup"]
                for a in row["attempts"]
            ]
            if row["mode"] == "shared_lock":
                assert lookups[0] == [None] and lookups[1] == [snapshot[0]["id"]]
                assert row["blocked_observation"] == [{"event": "lock_attempt"}]
            else:
                assert lookups == [[None], [None]]
            success = len(expected_comments) == len(snapshot) == 1
        else:
            assert snapshot == initial and not posts
            if row["mode"] == "payload_conflict":
                assert codes == [74] and not expected_comments
            else:
                assert codes == [0] and len(snapshot) == 4 and len(expected_comments) == 1
            success = True
        evaluations.append(
            {
                "id": row["id"],
                "kind": row["kind"],
                "strategy": row["strategy"],
                "condition": row.get("fault", row.get("mode")),
                "success": success,
                "duplicate_comments": max(0, len(expected_comments) - 1),
                "comment_count": len(snapshot),
                "exit_codes": codes,
            }
        )
    summary = {
        "version": application["version"],
        "episodes": len(rows),
        "sequential_episodes": len(sequential),
        "race_episodes": len(races),
        "boundary_episodes": len(boundaries),
        "database_comment_count": len(database),
        "restart_and_database_match": True,
        "strategies": {},
        "race_modes": {},
        "evaluations": evaluations,
    }
    for strategy in protocol["strategies"]:
        selected = [
            e for e in evaluations if e["kind"] == "sequential" and e["strategy"] == strategy
        ]
        summary["strategies"][strategy] = {
            "episodes": len(selected),
            "success": sum(e["success"] for e in selected),
            "duplicates": sum(e["duplicate_comments"] for e in selected),
        }
    for mode in protocol["race_modes"]:
        selected = [e for e in evaluations if e["kind"] == "race" and e["condition"] == mode]
        summary["race_modes"][mode] = {
            "episodes": len(selected),
            "success": sum(e["success"] for e in selected),
            "duplicates": sum(e["duplicate_comments"] for e in selected),
        }
    return summary


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("folder", type=Path)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    summary = audit(args.folder)
    if args.check:
        assert summary == read(args.folder / "summary.json")
    else:
        (args.folder / "summary.json").write_text(
            json.dumps(summary, indent=2) + "\n", encoding="utf-8"
        )
    print(json.dumps({k: v for k, v in summary.items() if k != "evaluations"}, indent=2))


if __name__ == "__main__":
    main()
