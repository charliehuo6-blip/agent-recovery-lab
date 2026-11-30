"""Audit focused recovery controls without importing LangGraph or running Gitea."""

import argparse
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCENARIOS = {
    "pending": "accepted",
    "undispatched": "before_dispatch",
    "ambiguous": "claim_without_send",
}


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def audit(folder):
    if sys.flags.optimize:
        raise ValueError("run without -O")
    protocol = read(folder / "protocol.json")
    assert protocol["schema"] == 1
    selected = protocol["cases"]
    assert selected and len(set(selected)) == len(selected) and set(selected) <= set(SCENARIOS)
    hashes = read(folder / "manifest.json")
    assert set(hashes) == {"protocol.json", "status.json", "episodes.jsonl", "persistence.json"}
    for name, digest in hashes.items():
        assert hashlib.sha256((folder / name).read_bytes()).hexdigest() == digest
    required_sources = {
        "src/recovery_lab/settled_tools.py",
        "src/recovery_lab/effect_journal.py",
        "src/recovery_lab/gitea.py",
        "scripts/gitea_support.py",
        "integrations/langgraph/worker.py",
        "integrations/langgraph/boundary_proxy.py",
        "integrations/langgraph/run.py",
        "integrations/langgraph/review_cases.py",
        "scripts/audit_review_cases.py",
    }
    assert set(protocol["sources"]) == required_sources
    for name, digest in protocol["sources"].items():
        assert (
            hashlib.sha256((ROOT / name).read_text(encoding="utf-8").encode()).hexdigest() == digest
        )
    rows = [json.loads(line) for line in (folder / "episodes.jsonl").read_text().splitlines()]
    assert [r["review_case"] for r in rows] == selected
    assert len({r["issue_id"] for r in rows}) == len(rows)
    assert read(folder / "status.json") == {"status": "completed", "episodes": len(rows)}
    persistence = read(folder / "persistence.json")
    assert persistence["server_restarted"] is True and persistence["sqlite_integrity"] == "ok"
    assert set(persistence["after_restart"]) == {r["id"] for r in rows}
    database = []
    results = {}
    for row in rows:
        name = row["review_case"]
        assert row["strategy"] == "guarded" and row["scenario"] == SCENARIOS[name]
        assert row["repeat"] == 0 and row["id"] == f"{SCENARIOS[name]}-guarded-0"
        initial, recovery, http = row["initial"], row["recovery"], row["http_events"]
        sequences = [initial["events"], recovery["events"], http]
        if name == "pending":
            sequences.append(row["early_recovery"]["events"])
        else:
            assert "early_recovery" not in row
        for events in sequences:
            assert [e["seq"] for e in events] == list(range(len(events)))
        assert all(e["event"] in ("accepted", "committed", "lookup") for e in http)
        posts = [e for e in http if e["event"] == "accepted"]
        commits = [e for e in http if e["event"] == "committed"]
        comments = row["comments"]
        body = f"Recovery write\n\n<!-- recovery-lab:{row['id']} -->"
        assert all(e["body"] == {"body": body} and e["path"] == row["endpoint"] for e in posts)
        assert all(c["body"] == body and c["author"] == "recovery-lab" for c in comments)
        assert len(posts) == len(commits) == len(comments)
        assert all(e["status"] == 201 for e in commits)
        assert [e["receipt"] for e in commits] == [c["id"] for c in comments]
        assert persistence["after_restart"][row["id"]] == comments
        database.extend(
            {"id": c["id"], "issue_id": row["issue_id"], "body": c["body"]} for c in comments
        )
        identity = hashlib.sha256(
            json.dumps(["disposable-gitea", row["endpoint"], body], ensure_ascii=True).encode()
        ).hexdigest()
        assert recovery["exit"] == 0
        if name == "ambiguous":
            assert initial == {"exit": 86, "events": [{"seq": 0, "event": "intent_without_send"}]}
            assert not posts and not comments and not row["before_recovery"]
            assert recovery["events"][-1]["event"] == "recovery_unresolved"
            assert row["journal"] == [[row["id"], identity, "dispatched", None]]
            assert [e["method"] for e in recovery["events"] if e["event"] == "http_start"] == [
                "GET"
            ]
            results[name] = "PASS: zero writes; remains unresolved (availability limitation)"
            continue
        assert initial["exit"] == 0 and len(comments) == 1
        events = initial["events"]
        graph = [e for e in events if e["event"] == "graph_failed"]
        settled = [e for e in events if e["event"] == "tool_settled"]
        assert len(graph) == len(settled) == 1
        assert graph[0]["sibling_settled"] is True and settled[0]["seq"] < graph[0]["seq"]
        assert row["before_release"] == []
        assert recovery["events"][-1]["event"] == "recovery_completed"
        assert recovery["events"][-1]["receipt"] == comments[0]["id"]
        assert row["journal"] == [[row["id"], identity, "completed", comments[0]["id"]]]
        methods = [e["method"] for e in recovery["events"] if e["event"] == "http_start"]
        if name == "pending":
            early = row["early_recovery"]
            assert early["exit"] == 0 and early["events"][-1]["event"] == "recovery_unresolved"
            assert [e["method"] for e in early["events"] if e["event"] == "http_start"] == ["GET"]
            assert row["after_early_recovery"] == [] and row["before_recovery"] == comments
            empty = [e for e in http if e["event"] == "lookup" and e["ids"] == []]
            assert len(empty) == 1 and posts[0]["seq"] < empty[0]["seq"] < commits[0]["seq"]
            assert methods == ["GET"]
            results[name] = "PASS: empty lookup; no redispatch; original commits once"
        else:
            assert not any(e["event"] == "http_start" for e in events)
            assert row["before_recovery"] == [] and methods == ["POST"]
            results[name] = "PASS: cancelled before claim/send; fresh recovery writes once"
    assert persistence["database_comments"] == database
    return {
        "result": "PASS",
        "cases": results,
        "persisted_comments": len(database),
        "client_processes": sum(3 if r["review_case"] == "pending" else 2 for r in rows),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    print(json.dumps(audit(parser.parse_args().folder), indent=2))
