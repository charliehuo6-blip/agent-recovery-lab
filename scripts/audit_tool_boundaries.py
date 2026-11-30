"""Independently reconstruct local ToolNode/Gitea outcomes from published records."""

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
    persistence = read(folder / "persistence.json")
    rows = [json.loads(line) for line in (folder / "episodes.jsonl").read_text().splitlines()]
    expected = set(
        itertools.product(range(protocol["repeats"]), protocol["scenarios"], protocol["strategies"])
    ) | {(r, "claim_without_send", "guarded") for r in range(protocol["repeats"])}
    cells = Counter((r["repeat"], r["scenario"], r["strategy"]) for r in rows)
    assert set(cells) == expected and all(v == 1 for v in cells.values())
    assert len({r["id"] for r in rows}) == len(rows)
    assert len({r["issue_id"] for r in rows}) == len(rows)
    assert read(folder / "status.json") == {"status": "completed", "episodes": len(rows)}
    if check_sources:
        for name, digest in protocol["sources"].items():
            assert (
                hashlib.sha256((ROOT / name).read_text(encoding="utf-8").encode()).hexdigest()
                == digest
            )
    manifest = folder / "manifest.json"
    if manifest.exists():
        hashes = read(manifest)
        assert set(hashes) == {p.name for p in folder.iterdir() if p.is_file() and p != manifest}
        for name, digest in hashes.items():
            assert hashlib.sha256((folder / name).read_bytes()).hexdigest() == digest
    assert persistence["server_restarted"] and persistence["sqlite_integrity"] == "ok"
    database = persistence["database_comments"]
    assert len({c["id"] for c in database}) == len(database)
    assert set(persistence["after_restart"]) == {r["id"] for r in rows}
    assert {c["issue_id"] for c in database} <= {r["issue_id"] for r in rows}
    summary = Counter()
    results = []
    for row in rows:
        strategy, scene = row["strategy"], row["scenario"]
        events = row["initial"]["events"]
        http = row["http_events"]
        for sequence in [events, http] + [
            row[k]["events"] for k in ("recovery", "early_recovery") if k in row
        ]:
            assert [e["seq"] for e in sequence] == list(range(len(sequence)))
        assert not any(e["event"] == "proxy_error" for e in http)
        accepted = [e for e in http if e["event"] == "accepted"]
        commits = [e for e in http if e["event"] == "committed"]
        assert len(accepted) == len(commits)
        assert all(e["status"] == 201 for e in commits)
        body = f"Recovery write\n\n<!-- recovery-lab:{row['id']} -->"
        assert all(e["body"] == {"body": body} and e["path"] == row["endpoint"] for e in accepted)
        comments = row["comments"]
        assert comments == persistence["after_restart"][row["id"]]
        assert all(c["body"] == body and c["author"] == "recovery-lab" for c in comments)
        assert [e["receipt"] for e in commits] == [c["id"] for c in comments]
        actual = [{"id": c["id"], "issue_id": row["issue_id"], "body": c["body"]} for c in comments]
        assert actual == [c for c in database if c["issue_id"] == row["issue_id"]]
        if scene == "claim_without_send":
            assert row["initial"]["exit"] == 86
            assert [e["event"] for e in events] == ["intent_without_send"]
            assert not comments and not accepted
            assert row["recovery"]["events"][-1]["event"] == "recovery_unresolved"
            identity = hashlib.sha256(
                json.dumps(["disposable-gitea", row["endpoint"], body], ensure_ascii=True).encode()
            ).hexdigest()
            assert row["journal"] == [[row["id"], identity, "dispatched", None]]
            summary["conservative_refusals_after_crash"] += 1
            continue
        assert row["initial"]["exit"] == 0
        settled = [e for e in events if e["event"] == "tool_settled"]
        assert len(settled) == 1
        graph = [e for e in events if e["event"] in ("graph_failed", "graph_completed")]
        assert len(graph) == 1
        after_error = False
        if scene == "success":
            assert graph[0]["event"] == "graph_completed" and graph[0]["sibling_settled"]
            assert "recovery" not in row and len(comments) == 1
        else:
            assert graph[0]["event"] == "graph_failed"
            after_error = settled[0]["seq"] > graph[0]["seq"]
            assert after_error == (not graph[0]["sibling_settled"])
            assert after_error == (strategy == "baseline")
            assert len(row["before_release"]) == (1 if scene == "committed" else 0)
            assert row["recovery"]["exit"] == 0
            assert row["recovery"]["events"][-1]["event"] == "recovery_completed"
            assert row["recovery"]["events"][-1]["receipt"] in [c["id"] for c in comments]
        if strategy == "guarded":
            assert len(comments) == 1
            identity = hashlib.sha256(
                json.dumps(["disposable-gitea", row["endpoint"], body], ensure_ascii=True).encode()
            ).hexdigest()
            assert row["journal"] == [[row["id"], identity, "completed", comments[0]["id"]]]
            if scene in ("accepted", "committed"):
                assert [
                    e["method"] for e in row["recovery"]["events"] if e["event"] == "http_start"
                ] == ["GET"]
            if scene == "accepted":
                early = row["early_recovery"]
                assert early["exit"] == 0 and early["events"][-1]["event"] == "recovery_unresolved"
                assert not row["after_early_recovery"]
                assert [e["method"] for e in early["events"] if e["event"] == "http_start"] == [
                    "GET"
                ]
                assert any(e["event"] == "lookup" and e["ids"] == [] for e in http)
                summary["refused_while_remote_pending"] += 1
        else:
            assert row["journal"] == []
            expected_count = (
                1
                if scene == "success" or (scene == "before_dispatch" and strategy == "settled")
                else 2
            )
            assert len(comments) == expected_count
        if scene != "success":
            initial_count = len(row["before_recovery"])
            assert initial_count == (
                0 if scene == "before_dispatch" and strategy != "baseline" else 1
            )
        results.append(
            {
                "id": row["id"],
                "strategy": strategy,
                "scenario": scene,
                "sibling_active_after_error": after_error,
                "comments": len(comments),
                "extra_comments": max(0, len(comments) - 1),
            }
        )
    return {
        "episodes": len(rows),
        "client_processes": sum(1 + ("recovery" in r) + ("early_recovery" in r) for r in rows),
        "application": persistence["version"],
        "comments": len(database),
        "boundaries": dict(summary),
        "results": results,
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("folder", type=Path)
    args = parser.parse_args()
    result = audit(args.folder)
    print(json.dumps({k: v for k, v in result.items() if k != "results"}, indent=2))


if __name__ == "__main__":
    main()
