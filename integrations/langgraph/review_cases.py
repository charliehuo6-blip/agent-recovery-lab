"""Three focused live Gitea controls for independent recovery review."""

import argparse
import hashlib
import importlib.metadata
import json
import platform
import sqlite3
import sys
from pathlib import Path

from run import SOURCES, BoundaryProxy, Server, Study, snapshot, write

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
from audit_review_cases import audit  # noqa: E402

CASES = {
    "pending": "accepted",
    "undispatched": "before_dispatch",
    "ambiguous": "claim_without_send",
}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path, required=True)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--case", choices=["all", *CASES], default="all")
    args = parser.parse_args()
    if sys.flags.optimize:
        parser.error("run without -O; the evidence auditor uses assertions")
    if not args.binary.is_file():
        parser.error("Gitea binary not found")
    if args.work.exists() or args.output.exists():
        parser.error("work and output directories must both be new")
    work, output = args.work.resolve(), args.output.resolve()
    if work == output or work in output.parents or output in work.parents:
        parser.error("work and output must be separate, non-nested directories")
    selected = CASES if args.case == "all" else {args.case: CASES[args.case]}
    work.mkdir(parents=True)
    output.mkdir(parents=True)
    sources = [*SOURCES, "integrations/langgraph/review_cases.py", "scripts/audit_review_cases.py"]
    write(
        output / "protocol.json",
        {
            "schema": 1,
            "cases": list(selected),
            "python": platform.python_version(),
            "platform": platform.system(),
            "packages": {
                n: importlib.metadata.version(n)
                for n in ("langgraph", "langgraph-prebuilt", "langchain-core", "httpx")
            },
            "binary_sha256": hashlib.sha256(args.binary.read_bytes()).hexdigest(),
            "sources": {
                n: hashlib.sha256((ROOT / n).read_text(encoding="utf-8").encode()).hexdigest()
                for n in sources
            },
        },
    )
    write(output / "status.json", {"status": "running"})
    server = Server(args.binary, work / "gitea")
    proxy = study = None
    rows = []
    try:
        server.initialize()
        proxy = BoundaryProxy(server)
        study = Study(server, proxy, work)
        for name, scenario in selected.items():
            row = study.case("guarded", scenario, 0)
            row["review_case"] = name
            rows.append(row)
            with (output / "episodes.jsonl").open("a", encoding="utf-8") as stream:
                stream.write(json.dumps(row) + "\n")
        server.stop()
        with sqlite3.connect(server.db) as conn:
            integrity = conn.execute("PRAGMA integrity_check").fetchone()[0]
            database = [
                {"id": r[0], "issue_id": r[1], "body": r[2]}
                for r in conn.execute(
                    "SELECT id,issue_id,content FROM comment WHERE type=0 ORDER BY id"
                )
            ]
        server.start()
        write(
            output / "persistence.json",
            {
                "server_restarted": True,
                "sqlite_integrity": integrity,
                "database_comments": database,
                "version": server.version,
                "after_restart": {r["id"]: snapshot(server.api, r["endpoint"]) for r in rows},
            },
        )
        write(output / "status.json", {"status": "completed", "episodes": len(rows)})
        write(
            output / "manifest.json",
            {
                n: hashlib.sha256((output / n).read_bytes()).hexdigest()
                for n in ("protocol.json", "status.json", "episodes.jsonl", "persistence.json")
            },
        )
        result = audit(output)
        print(json.dumps(result, indent=2))
    finally:
        if study:
            for child in study.children:
                if child.poll() is None:
                    child.kill()
                    child.wait(timeout=5)
        if proxy:
            proxy.close()
        server.close()


if __name__ == "__main__":
    main()
