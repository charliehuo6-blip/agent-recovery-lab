"""Run a local real-application comparison with fresh client processes."""

import argparse
import hashlib
import importlib.metadata
import inspect
import itertools
import json
import os
import platform
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
from boundary_proxy import BoundaryProxy  # noqa: E402
from gitea_support import Server  # noqa: E402

STRATEGIES = ["baseline", "settled", "guarded"]
SCENARIOS = ["before_dispatch", "accepted", "committed", "success"]
SOURCES = [
    "src/recovery_lab/settled_tools.py",
    "src/recovery_lab/effect_journal.py",
    "src/recovery_lab/gitea.py",
    "scripts/gitea_support.py",
    "integrations/langgraph/worker.py",
    "integrations/langgraph/boundary_proxy.py",
    "integrations/langgraph/run.py",
]


def write(path, data):
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def snapshot(api, endpoint):
    return [
        {"id": c["id"], "body": c["body"], "author": c["user"]["login"]}
        for c in api.comments(endpoint)
    ]


def wait_for(predicate, child):
    deadline = time.monotonic() + 40
    while not predicate():
        if child.poll() is not None:
            raise RuntimeError("client exited before boundary; inspect private log")
        if time.monotonic() > deadline:
            raise TimeoutError("client boundary expired")
        time.sleep(0.01)


class Study:
    def __init__(self, server, proxy, work):
        self.server, self.proxy, self.work = server, proxy, work
        self.children = []
        server.api.call("POST", "/api/v1/user/repos", {"name": "tool-boundaries", "private": True})
        self.prefix = f"/api/v1/repos/{server.username}/tool-boundaries/issues"

    def launch(self, folder, action, label):
        log = (folder / f"{label}.log").open("wb")
        env = {
            **os.environ,
            "PYTHONPATH": str(ROOT / "src"),
            "LANGSMITH_TRACING": "false",
            "LANGCHAIN_TRACING_V2": "false",
            "PYTHONDONTWRITEBYTECODE": "1",
        }
        child = subprocess.Popen(
            [
                sys.executable,
                str(Path(__file__).with_name("worker.py")),
                "--config",
                str(folder / "config.json"),
                "--action",
                action,
                "--output",
                str(folder / f"{label}.json"),
            ],
            env=env,
            stdout=log,
            stderr=log,
            **self.server.flags,
        )
        self.children.append(child)
        return child, log

    def finish(self, handle, folder, label, expected=0):
        child, log = handle
        try:
            code = child.wait(timeout=45)
            if code != expected:
                raise RuntimeError(f"{label} exited {code}; inspect private log")
            return {"exit": code, **json.loads((folder / f"{label}.json").read_text())}
        finally:
            if child.poll() is None:
                child.kill()
                child.wait(timeout=5)
            log.close()

    def case(self, strategy, scenario, repeat):
        label = f"{scenario}-{strategy}-{repeat}"
        folder = self.work / label
        folder.mkdir()
        issue = self.server.api.call("POST", self.prefix, {"title": label})
        endpoint = f"{self.prefix}/{issue['number']}/comments"
        config = {
            "url": self.proxy.url,
            "username": self.server.username,
            "password": self.server.password,
            "operation": label,
            "endpoint": endpoint,
            "strategy": strategy,
            "scenario": scenario,
        }
        write(folder / "config.json", config)
        self.proxy.reset(scenario)
        handle = self.launch(folder, "invoke", "initial")
        before = None
        if scenario not in ("success", "claim_without_send"):
            wait_for(lambda: (folder / "returned.json").exists(), handle[0])
            before = snapshot(self.server.api, endpoint)
        row = {
            "id": label,
            "strategy": strategy,
            "scenario": scenario,
            "repeat": repeat,
            "issue_id": issue["id"],
            "endpoint": endpoint,
            "before_release": before,
        }
        if strategy == "guarded" and scenario == "accepted":
            probe = self.launch(folder, "recover", "early_recovery")
            row["early_recovery"] = self.finish(probe, folder, "early_recovery")
            row["after_early_recovery"] = snapshot(self.server.api, endpoint)
        self.proxy.release.set()
        (folder / "release").touch()
        if scenario == "claim_without_send":
            child, log = handle
            try:
                code = child.wait(timeout=30)
                assert code == 86
            finally:
                if child.poll() is None:
                    child.kill()
                    child.wait(timeout=5)
                log.close()
            row["initial"] = {
                "exit": code,
                "events": json.loads((folder / "crash.json").read_text()),
            }
        else:
            row["initial"] = self.finish(handle, folder, "initial")
        if self.proxy.accepted.is_set() and not self.proxy.finished.wait(20):
            raise TimeoutError("accepted request did not settle at proxy")
        row["before_recovery"] = snapshot(self.server.api, endpoint)
        if scenario != "success":
            recovery = self.launch(folder, "recover", "recovery")
            row["recovery"] = self.finish(recovery, folder, "recovery")
        row["comments"] = snapshot(self.server.api, endpoint)
        row["http_events"] = list(self.proxy.events)
        with sqlite3.connect(folder / "journal.db") as conn:
            row["journal"] = [
                list(r)
                for r in conn.execute(
                    "SELECT operation,identity,state,receipt FROM effects ORDER BY operation"
                )
            ]
        return row


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--binary", type=Path, required=True)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--repeats", type=int, default=3)
    args = parser.parse_args()
    if args.repeats < 1:
        raise ValueError("repeats must be positive")
    args.work.mkdir(parents=True, exist_ok=False)
    args.output.mkdir(parents=True, exist_ok=False)
    from langgraph.prebuilt import ToolNode

    protocol = {
        "strategies": STRATEGIES,
        "scenarios": SCENARIOS,
        "repeats": args.repeats,
        "upstream_issue": "https://github.com/langchain-ai/langgraph/issues/9678",
        "upstream_inspected_commit": "3e3dbd42c5329dd404669ccd923c005c814bee3a",
        "python": platform.python_version(),
        "platform": platform.system(),
        "packages": dict(
            sorted((d.metadata["Name"], d.version) for d in importlib.metadata.distributions())
        ),
        "tool_node_source_sha256": hashlib.sha256(inspect.getsource(ToolNode).encode()).hexdigest(),
        "binary_sha256": hashlib.sha256(args.binary.read_bytes()).hexdigest(),
        "sources": {
            n: hashlib.sha256((ROOT / n).read_text(encoding="utf-8").encode()).hexdigest()
            for n in SOURCES
        },
        "design": "fresh clients; event-gated requests; no model, paid API or remote runner",
    }
    write(args.output / "protocol.json", protocol)
    write(args.output / "status.json", {"status": "running"})
    server = Server(args.binary, args.work / "gitea")
    proxy = study = None
    rows = []
    try:
        server.initialize()
        proxy = BoundaryProxy(server)
        study = Study(server, proxy, args.work)
        cells = list(itertools.product(range(args.repeats), SCENARIOS, STRATEGIES))
        cells += [(r, "claim_without_send", "guarded") for r in range(args.repeats)]
        for repeat, scenario, strategy in cells:
            row = study.case(strategy, scenario, repeat)
            rows.append(row)
            with (args.output / "episodes.jsonl").open("a", encoding="utf-8") as out:
                out.write(json.dumps(row) + "\n")
            print(json.dumps({"case": row["id"], "comments": len(row["comments"])}), flush=True)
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
            args.output / "persistence.json",
            {
                "server_restarted": True,
                "sqlite_integrity": integrity,
                "database_comments": database,
                "version": server.version,
                "after_restart": {r["id"]: snapshot(server.api, r["endpoint"]) for r in rows},
            },
        )
        write(args.output / "status.json", {"status": "completed", "episodes": len(rows)})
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
