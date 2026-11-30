"""Gate requests before or after Gitea commits, without changing its implementation."""

import contextlib
import http.client
import http.server
import json
import threading


class BoundaryProxy:
    def __init__(self, server):
        self.server = server
        self.events = []
        self.lock = threading.Lock()
        self.release = threading.Event()
        self.accepted = threading.Event()
        self.committed = threading.Event()
        self.finished = threading.Event()
        self.scenario = "success"
        proxy = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def respond(self, code, raw):
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def forward(self):
                if self.path == "/lab/state":
                    self.respond(
                        200,
                        json.dumps(
                            {
                                "accepted": proxy.accepted.is_set(),
                                "committed": proxy.committed.is_set(),
                            }
                        ).encode(),
                    )
                    return
                post = self.command == "POST"
                body = self.rfile.read(int(self.headers.get("Content-Length", "0")))
                if post:
                    proxy.record("accepted", path=self.path, body=json.loads(body))
                    proxy.accepted.set()
                conn = http.client.HTTPConnection("127.0.0.1", server.port, timeout=15)
                try:
                    if post and proxy.scenario == "accepted":
                        if not proxy.release.wait(30):
                            raise TimeoutError("before-commit gate expired")
                    conn.request(
                        self.command,
                        self.path,
                        body=body,
                        headers={
                            k: self.headers[k]
                            for k in ("Authorization", "Content-Type")
                            if k in self.headers
                        },
                    )
                    response = conn.getresponse()
                    raw = response.read()
                    decoded = json.loads(raw) if raw else None
                    if post:
                        proxy.record("committed", status=response.status, receipt=decoded.get("id"))
                        proxy.committed.set()
                        if proxy.scenario == "committed" and not proxy.release.wait(30):
                            raise TimeoutError("after-commit gate expired")
                    else:
                        proxy.record("lookup", ids=[c["id"] for c in decoded])
                    with contextlib.suppress(
                        BrokenPipeError, ConnectionResetError, ConnectionAbortedError
                    ):
                        self.respond(response.status, raw)
                except Exception as exc:
                    proxy.record("proxy_error", kind=type(exc).__name__)
                    self.close_connection = True
                finally:
                    conn.close()
                    if post:
                        proxy.finished.set()

            do_GET = forward
            do_POST = forward

        self.http = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.http.server_port}"
        self.thread = threading.Thread(target=self.http.serve_forever, daemon=True)
        self.thread.start()

    def record(self, event, **fields):
        with self.lock:
            self.events.append({"seq": len(self.events), "event": event, **fields})

    def reset(self, scenario):
        self.events = []
        self.scenario = scenario
        for flag in (self.release, self.accepted, self.committed, self.finished):
            flag.clear()

    def close(self):
        self.release.set()
        self.http.shutdown()
        self.http.server_close()
        self.thread.join(timeout=5)
