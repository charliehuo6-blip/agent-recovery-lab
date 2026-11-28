"""Exercise an unmodified local Gitea binary through its HTTP API."""

import argparse
import hashlib
import json
import os
import platform
import sqlite3
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

from gitea_support import Proxy, Server

from recovery_lab.gitea import STRATEGIES

ROOT = Path(__file__).resolve().parents[1]
FAULTS = (
    "none",
    "crash_before_post",
    "drop_response",
    "crash_after_commit",
    "crash_after_checkpoint",
)


def write(path, value):
    path.write_text(json.dumps(value, indent=2) + "\n", encoding="utf-8")


def sources():
    names = [
        "src/recovery_lab/gitea.py",
        "src/recovery_lab/worker.py",
        "scripts/gitea_support.py",
        "scripts/run_gitea.py",
    ]
    return {
        n: hashlib.sha256((ROOT / n).read_text(encoding="utf-8").encode()).hexdigest()
        for n in names
    }


def events(path):
    return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []


def wait_for(predicate):
    deadline = time.monotonic() + 15
    while not predicate():
        if time.monotonic() > deadline:
            raise TimeoutError("worker synchronization timed out")
        time.sleep(0.02)


def comments(api, endpoint):
    return [
        {"id": c["id"], "body": c["body"], "author": c["user"]["login"]}
        for c in api.comments(endpoint)
    ]


class Study:
    def __init__(self, server, proxy, work, output):
        self.server, self.proxy, self.work, self.output = server, proxy, work, output
        self.rows = []
        self.repo = "recovery-integration"
        server.api.call("POST", "/api/v1/user/repos", {"name": self.repo, "private": True})
        self.prefix = f"/api/v1/repos/{server.username}/{self.repo}/issues"

    def issue(self, label):
        issue = self.server.api.call("POST", self.prefix, {"title": label, "body": "Recovery case"})
        return issue, f"{self.prefix}/{issue['number']}/comments"

    def config(self, folder, endpoint, strategy, operation, text):
        config = {
            "url": self.proxy.url,
            "username": self.server.username,
            "password": self.server.password,
            "endpoint": endpoint,
            "strategy": strategy,
            "operation": operation,
            "text": text,
            "target_identity": "disposable-gitea",
            "lock": str(folder / "operation.lock"),
        }
        return config

    def launch(self, folder, config, name="worker", fault="none", barrier=None):
        cfg = folder / f"{name}-config.json"
        write(cfg, config)
        trace, journal = folder / f"{name}-trace.jsonl", folder / f"{name}-journal.json"
        command = [
            sys.executable,
            "-m",
            "recovery_lab.gitea",
            "--config",
            str(cfg),
            "--trace",
            str(trace),
            "--journal",
            str(journal),
            "--fault",
            fault,
        ]
        if barrier:
            command += ["--barrier", str(barrier)]
        env = {**os.environ, "PYTHONPATH": str(ROOT / "src"), "PYTHONDONTWRITEBYTECODE": "1"}
        log = (folder / f"{name}-private.log").open("ab")
        offset = len(events(trace))
        process = subprocess.Popen(command, env=env, stdout=log, stderr=log, **self.server.flags)
        return process, log, trace, journal, offset

    def finish(self, handle):
        process, log, trace, journal, offset = handle
        try:
            code = process.wait(timeout=40)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=5)
            raise
        finally:
            log.close()
        return {
            "exit": code,
            "events": events(trace)[offset:],
            "journal": json.loads(journal.read_text()) if journal.exists() else None,
        }

    def record(self, row, issue, endpoint, start):
        row.update(
            issue_number=issue["number"],
            issue_id=issue["id"],
            endpoint=endpoint,
            comments=comments(self.server.api, endpoint),
            http_events=self.proxy.events[start:],
        )
        self.rows.append(row)
        with (self.output / "episodes.jsonl").open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(row, sort_keys=True) + "\n")
        print(row["id"], "comments", len(row["comments"]), flush=True)

    def sequential(self, repeat, strategy, fault):
        label = f"r{repeat}-{strategy}-{fault}"
        folder = self.work / label
        folder.mkdir()
        issue, endpoint = self.issue(label)
        text = f"Recovery check {repeat}: request acknowledged for review."
        config = self.config(folder, endpoint, strategy, label, text)
        start = len(self.proxy.events)
        if fault == "drop_response":
            self.proxy.drop_path = endpoint
        attempts = []
        for attempt in range(2):
            injected = fault if attempt == 0 and fault != "drop_response" else "none"
            attempts.append(self.finish(self.launch(folder, config, fault=injected)))
            if attempts[-1]["exit"] == 0:
                break
        self.record(
            {
                "id": label,
                "kind": "sequential",
                "repeat": repeat,
                "strategy": strategy,
                "fault": fault,
                "operation": label,
                "text": text,
                "attempts": attempts,
            },
            issue,
            endpoint,
            start,
        )

    def race(self, repeat, mode):
        label = f"r{repeat}-race-{mode}"
        folder = self.work / label
        folder.mkdir()
        issue, endpoint = self.issue(label)
        strategy = "reconcile" if mode == "unlocked" else "locked_reconcile"
        text = f"Concurrent recovery check {repeat}."
        config = self.config(folder, endpoint, strategy, label, text)
        start = len(self.proxy.events)
        first = folder / "first"
        second = folder / "second"
        a = self.launch(folder, config, "a", barrier=first)
        wait_for(lambda: Path(str(first) + ".ready").exists())
        second_config = dict(config)
        if mode == "split_lock_domains":
            second_config["lock"] = str(folder / "different.lock")
        b = self.launch(
            folder, second_config, "b", barrier=None if mode == "shared_lock" else second
        )
        if mode == "shared_lock":
            wait_for(lambda: any(e["event"] == "lock_attempt" for e in events(b[2])))
            # First worker still holds the OS lock, so the second cannot inspect or post.
            blocked_observation = events(b[2])
            assert not any(e["event"] == "lock_acquired" for e in blocked_observation)
        else:
            wait_for(lambda: Path(str(second) + ".ready").exists())
            blocked_observation = None
        Path(str(first) + ".release").write_text("release")
        if mode != "shared_lock":
            Path(str(second) + ".release").write_text("release")
        attempts = [self.finish(a), self.finish(b)]
        self.record(
            {
                "id": label,
                "kind": "race",
                "repeat": repeat,
                "mode": mode,
                "strategy": strategy,
                "operation": label,
                "text": text,
                "blocked_observation": blocked_observation,
                "attempts": attempts,
            },
            issue,
            endpoint,
            start,
        )

    def boundary(self, mode):
        label = f"boundary-{mode}"
        folder = self.work / label
        folder.mkdir()
        issue, endpoint = self.issue(label)
        text = "Expected issue update."
        if mode == "marker_after_unrelated_comments":
            for i in range(3):
                self.server.api.call("POST", endpoint, {"body": f"Unrelated comment {i}"})
            body = f"{text}\n\n<!-- recovery-lab:{label} -->"
        else:
            body = f"Different payload\n\n<!-- recovery-lab:{label} -->"
        self.server.api.call("POST", endpoint, {"body": body})
        initial = comments(self.server.api, endpoint)
        config = self.config(folder, endpoint, "locked_reconcile", label, text)
        start = len(self.proxy.events)
        attempts = [self.finish(self.launch(folder, config))]
        self.record(
            {
                "id": label,
                "kind": "boundary",
                "mode": mode,
                "strategy": "locked_reconcile",
                "operation": label,
                "text": text,
                "initial_comments": initial,
                "attempts": attempts,
            },
            issue,
            endpoint,
            start,
        )

    def persistence(self):
        self.server.stop()
        connection = sqlite3.connect(self.server.db.as_uri() + "?mode=ro", uri=True)
        try:
            integrity = connection.execute("PRAGMA integrity_check").fetchone()[0]
            data = connection.execute(
                "SELECT c.id,c.issue_id,c.content,u.name FROM comment c "
                'JOIN "user" u ON c.poster_id=u.id WHERE c.type=0 ORDER BY c.id'
            ).fetchall()
        finally:
            connection.close()
        self.server.start()
        after = {r["id"]: comments(self.server.api, r["endpoint"]) for r in self.rows}
        write(
            self.output / "persistence.json",
            {
                "sqlite_integrity": integrity,
                "server_restarted": True,
                "database_comments": [
                    {"id": n, "issue_id": issue, "body": body, "author": author}
                    for n, issue, body, author in data
                ],
                "after_restart": after,
            },
        )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--binary", type=Path, required=True)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--repeats", type=int, default=3)
    args = parser.parse_args()
    args.work = args.work.resolve()
    args.output.mkdir(parents=True, exist_ok=False)
    args.work.mkdir(parents=True, exist_ok=False)
    protocol = {
        "application": "Gitea",
        "binary_sha256": hashlib.sha256(args.binary.read_bytes()).hexdigest(),
        "sources": sources(),
        "repeats": args.repeats,
        "strategies": STRATEGIES,
        "faults": FAULTS,
        "frozen_utc": datetime.now(UTC).isoformat(),
        "python": platform.python_version(),
        "platform": platform.system(),
        "scope": "comment execution; no model planning",
        "race_modes": ["unlocked", "shared_lock", "split_lock_domains"],
        "boundary_modes": ["marker_after_unrelated_comments", "payload_conflict"],
    }
    write(args.output / "protocol.json", protocol)
    server = Server(args.binary, args.work / "server")
    proxy = None
    try:
        server.initialize()
        write(
            args.output / "application.json",
            {
                "version": server.version,
                "binary_sha256": protocol["binary_sha256"],
                "unmodified_application": True,
                "endpoint": "loopback HTTP",
                "storage": "SQLite",
            },
        )
        proxy = Proxy(server)
        study = Study(server, proxy, args.work, args.output)
        for repeat in range(args.repeats):
            for fault in FAULTS:
                for strategy in STRATEGIES:
                    study.sequential(repeat, strategy, fault)
            for mode in protocol["race_modes"]:
                study.race(repeat, mode)
        for mode in protocol["boundary_modes"]:
            study.boundary(mode)
        study.persistence()
        assert protocol["sources"] == sources()
        write(args.output / "status.json", {"status": "completed", "episodes": len(study.rows)})
    finally:
        if proxy:
            proxy.close()
        server.close()


if __name__ == "__main__":
    main()
