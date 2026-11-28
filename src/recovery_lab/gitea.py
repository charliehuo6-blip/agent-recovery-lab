"""Local Gitea issue-comment adapter. Reconciliation is not server-side deduplication."""

import argparse
import base64
import contextlib
import hashlib
import http.client
import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from .worker import save

STRATEGIES = ("retry", "checkpoint", "reconcile", "locked_reconcile")


class Conflict(ValueError):
    pass


class API:
    def __init__(self, url, username, password):
        parsed = urllib.parse.urlsplit(url)
        if parsed.scheme != "http" or parsed.hostname != "127.0.0.1":
            raise ValueError("this experimental adapter only accepts IPv4 loopback HTTP")
        self.url = url.rstrip("/")
        self.authorization = "Basic " + base64.b64encode(f"{username}:{password}".encode()).decode()
        self.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def call(self, method, path, value=None):
        if not path.startswith("/api/v1/") or ".." in path:
            raise ValueError("invalid API path")
        request = urllib.request.Request(
            self.url + path,
            data=json.dumps(value).encode() if value is not None else None,
            headers={"Authorization": self.authorization, "Content-Type": "application/json"},
            method=method,
        )
        with self.opener.open(request, timeout=15) as response:
            data = response.read()
            return json.loads(data) if data else None

    def comments(self, endpoint):
        # Gitea 1.26.4's issue-specific endpoint returns all comments. Its
        # repository-wide endpoint is paginated; these contracts differ.
        rows = self.call("GET", endpoint)
        if not isinstance(rows, list) or len({r["id"] for r in rows}) != len(rows):
            raise Conflict("invalid comment listing")
        return rows


def body_for(operation, text):
    if not re.fullmatch(r"[a-zA-Z0-9_-]{1,80}", operation):
        raise ValueError("invalid operation identity")
    return f"{text}\n\n<!-- recovery-lab:{operation} -->"


def receipt(comments, operation, body, author):
    marker = f"<!-- recovery-lab:{operation} -->"
    matches = [c for c in comments if marker in c["body"]]
    if not matches:
        return None
    if len(matches) != 1 or matches[0]["body"] != body:
        raise Conflict("ambiguous or conflicting operation marker")
    if matches[0]["user"]["login"] != author:
        raise Conflict("operation marker belongs to a different author")
    return matches[0]["id"]


def emit(path, event, **fields):
    with path.open("a", encoding="utf-8") as stream:
        stream.write(json.dumps({"event": event, **fields}, sort_keys=True) + "\n")
        stream.flush()
        os.fsync(stream.fileno())


@contextlib.contextmanager
def local_lock(path, trace, timeout=20):
    """OS-released lock for cooperating processes sharing this local filesystem."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a+b") as stream:
        stream.seek(0, 2)
        if stream.tell() == 0:
            stream.write(b"0")
            stream.flush()
        emit(trace, "lock_attempt")
        deadline = time.monotonic() + timeout
        while True:
            try:
                stream.seek(0)
                if os.name == "nt":
                    import msvcrt

                    msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl

                    fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError:
                if time.monotonic() >= deadline:
                    raise TimeoutError("local operation lock unavailable") from None
                time.sleep(0.02)
        emit(trace, "lock_acquired")
        try:
            yield
        finally:
            stream.seek(0)
            if os.name == "nt":
                msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(stream.fileno(), fcntl.LOCK_UN)


def attempt(config, journal, trace, fault="none", barrier=None):
    api = API(config["url"], config["username"], config["password"])
    strategy = config["strategy"]
    if strategy not in STRATEGIES:
        raise ValueError("unknown strategy")
    endpoint = config["endpoint"]
    operation = config["operation"]
    body = body_for(operation, config["text"])
    identity = {
        "target": config["target_identity"],
        "endpoint": endpoint,
        "operation": operation,
        "body_sha256": hashlib.sha256(body.encode()).hexdigest(),
    }
    persistent = strategy != "retry"
    reconcile = strategy in ("reconcile", "locked_reconcile")
    lock = (
        local_lock(Path(config["lock"]), trace)
        if strategy == "locked_reconcile"
        else contextlib.nullcontext()
    )
    with lock:
        state = json.loads(journal.read_text()) if persistent and journal.exists() else {}
        if state and state["identity"] != identity:
            raise Conflict("journal identity or payload changed")
        if state.get("done"):
            emit(trace, "checkpoint_reused", comment_id=state["comment_id"])
            return 0
        if persistent:
            save(journal, {"identity": identity, "done": False})
        if reconcile:
            found = receipt(api.comments(endpoint), operation, body, config["username"])
            emit(trace, "lookup", comment_id=found)
            if found is not None:
                save(journal, {"identity": identity, "done": True, "comment_id": found})
                emit(trace, "reconciled", comment_id=found)
                return 0
        if barrier:
            Path(str(barrier) + ".ready").write_text("ready")
            deadline = time.monotonic() + 20
            while not Path(str(barrier) + ".release").exists():
                if time.monotonic() > deadline:
                    raise TimeoutError("test barrier expired")
                time.sleep(0.02)
        if fault == "crash_before_post":
            emit(trace, "crash_before_post")
            os._exit(86)
        emit(trace, "post_started")
        response = api.call("POST", endpoint, {"body": body})
        emit(trace, "post_acknowledged", comment_id=response["id"])
        if fault == "crash_after_commit":
            os._exit(86)
        if persistent:
            save(journal, {"identity": identity, "done": True, "comment_id": response["id"]})
        emit(trace, "completion_recorded", persistent=persistent)
        if fault == "crash_after_checkpoint":
            os._exit(86)
        return 0


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--journal", type=Path, required=True)
    parser.add_argument("--trace", type=Path, required=True)
    parser.add_argument(
        "--fault",
        default="none",
        choices=("none", "crash_before_post", "crash_after_commit", "crash_after_checkpoint"),
    )
    parser.add_argument("--barrier", type=Path)
    args = parser.parse_args()
    try:
        code = attempt(
            json.loads(args.config.read_text()), args.journal, args.trace, args.fault, args.barrier
        )
    except Conflict as error:
        emit(args.trace, "conflict", reason=str(error))
        code = 74
    except (urllib.error.URLError, http.client.HTTPException, OSError):
        emit(args.trace, "transport_or_lock_error")
        code = 75
    raise SystemExit(code)


if __name__ == "__main__":
    main()
