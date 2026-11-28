"""Disposable loopback-only application and response-loss proxy for integration tests."""

import contextlib
import hashlib
import http.client
import http.server
import json
import os
import secrets
import socket
import subprocess
import threading
import time

from recovery_lab.gitea import API


def port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class Server:
    def __init__(self, binary, work):
        self.binary = binary.resolve()
        self.work = work.resolve()
        self.work.mkdir(parents=True, exist_ok=False)
        self.username = "recovery-lab"
        self.password = secrets.token_urlsafe(30)
        self.port = port()
        self.url = f"http://127.0.0.1:{self.port}"
        self.api = API(self.url, self.username, self.password)
        self.config = self.work / "app.ini"
        self.db = self.work / "data/gitea.db"
        self.config.write_text(
            f"""APP_NAME = Recovery integration
RUN_MODE = prod
[server]
HTTP_ADDR = 127.0.0.1
HTTP_PORT = {self.port}
ROOT_URL = {self.url}/
OFFLINE_MODE = true
DISABLE_SSH = true
SSH_ROOT_PATH = {self.work.as_posix()}/ssh
SSH_CREATE_AUTHORIZED_KEYS_FILE = false
APP_DATA_PATH = {self.work.as_posix()}/data
[database]
DB_TYPE = sqlite3
PATH = {self.db.as_posix()}
[repository]
ROOT = {self.work.as_posix()}/repositories
SCRIPT_TYPE = powershell
[security]
INSTALL_LOCK = true
SECRET_KEY = {secrets.token_hex(32)}
INTERNAL_TOKEN = {secrets.token_urlsafe(64)}
[service]
DISABLE_REGISTRATION = true
REQUIRE_SIGNIN_VIEW = true
ENABLE_NOTIFY_MAIL = false
[mailer]
ENABLED = false
[actions]
ENABLED = false
[cron]
ENABLED = false
[log]
MODE = console
LEVEL = Info
""",
            encoding="utf-8",
        )
        self.command = [
            str(self.binary),
            "--work-path",
            str(self.work),
            "--config",
            str(self.config),
        ]
        self.flags = {"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {}
        self.log = (self.work / "server.log").open("ab")
        self.process = None

    def initialize(self):
        for args in (
            ["migrate"],
            [
                "admin",
                "user",
                "create",
                "--username",
                self.username,
                "--password",
                self.password,
                "--email",
                "lab@example.invalid",
                "--admin",
                "--must-change-password=false",
            ],
        ):
            process = subprocess.run(
                self.command + args, stdout=self.log, stderr=self.log, timeout=60, **self.flags
            )
            if process.returncode:
                raise RuntimeError("Gitea initialization failed; inspect private server.log")
        self.start()

    def start(self):
        self.process = subprocess.Popen(
            self.command + ["web"], stdout=self.log, stderr=self.log, **self.flags
        )
        deadline = time.monotonic() + 45
        last_error = None
        while time.monotonic() < deadline:
            if self.process.poll() is not None:
                raise RuntimeError("Gitea exited; inspect private server.log")
            try:
                self.version = self.api.call("GET", "/api/v1/version")["version"]
                return
            except (OSError, http.client.HTTPException) as error:
                last_error = type(error).__name__
                time.sleep(0.2)
        raise TimeoutError(f"Gitea startup timed out ({last_error})")

    def stop(self):
        if self.process and self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(timeout=15)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait(timeout=5)

    def close(self):
        self.stop()
        self.log.close()


class Proxy:
    def __init__(self, server):
        self.events = []
        self.drop_path = None
        self.mutex = threading.Lock()
        proxy = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def forward(self):
                body = self.rfile.read(int(self.headers.get("Content-Length", "0")))
                connection = http.client.HTTPConnection("127.0.0.1", server.port, timeout=15)
                headers = {
                    k: self.headers[k]
                    for k in ("Authorization", "Content-Type")
                    if k in self.headers
                }
                try:
                    connection.request(self.command, self.path, body=body, headers=headers)
                    response = connection.getresponse()
                    raw = response.read()
                    decoded = json.loads(raw) if raw else None
                    with proxy.mutex:
                        drop = self.command == "POST" and self.path == proxy.drop_path
                        if drop:
                            proxy.drop_path = None
                        proxy.events.append(
                            {
                                "method": self.command,
                                "path": self.path,
                                "status": response.status,
                                "response_dropped": drop,
                                "request_body": json.loads(body) if body else None,
                                "response_id": decoded.get("id")
                                if isinstance(decoded, dict)
                                else None,
                                "response_ids": [r["id"] for r in decoded]
                                if isinstance(decoded, list)
                                else None,
                                "response_sha256": hashlib.sha256(raw).hexdigest(),
                            }
                        )
                    if drop:
                        self.close_connection = True
                        with contextlib.suppress(OSError):
                            self.connection.shutdown(socket.SHUT_RDWR)
                        self.connection.close()
                        return
                    self.send_response(response.status)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(raw)))
                    self.end_headers()
                    self.wfile.write(raw)
                finally:
                    connection.close()

            do_GET = forward
            do_POST = forward

        self.http = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.http.server_port}"
        self.thread = threading.Thread(target=self.http.serve_forever, daemon=True)
        self.thread.start()

    def close(self):
        self.http.shutdown()
        self.http.server_close()
        self.thread.join(timeout=5)
