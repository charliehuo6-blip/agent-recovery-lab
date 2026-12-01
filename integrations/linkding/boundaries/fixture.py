"""A loopback page with separately fetched CSS and PNG resources."""

import json
import struct
import threading
import time
import zlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


def png():
    def chunk(kind, data):
        return (
            struct.pack("!I", len(data))
            + kind
            + data
            + struct.pack("!I", zlib.crc32(kind + data) & 0xFFFFFFFF)
        )

    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack("!2I5B", 4, 4, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress((b"\x00" + b"\x12\x34\x56" * 4) * 4))
        + chunk(b"IEND", b"")
    )


class Fixture:
    def __init__(self, folder):
        self.folder = folder
        self.requests = []
        self.guard = threading.Lock()
        fixture = self

        class Handler(BaseHTTPRequestHandler):
            def respond(self, body=True):
                version_file = fixture.folder / "revision.txt"
                revision = int(version_file.read_text()) if version_file.exists() else 1
                if self.path == "/page":
                    content = (
                        f"<!doctype html><html><head><title>Revision {revision}</title>"
                        '<link rel="stylesheet" href="/style.css"></head><body>'
                        f'<main class="panel"><h1 id="marker">Snapshot revision {revision}</h1>'
                        '<p id="body">A local page saved through linkding.</p>'
                        '<img id="picture" src="/picture.png" alt="Local square">'
                        "</main></body></html>"
                    ).encode()
                    mime = "text/html; charset=utf-8"
                elif self.path == "/style.css":
                    content = (
                        b".panel { color: rgb(18, 52, 86); background: white; padding: 24px; }"
                    )
                    mime = "text/css"
                elif self.path == "/picture.png":
                    content, mime = png(), "image/png"
                else:
                    self.send_error(404)
                    return
                with fixture.guard:
                    fixture.requests.append(
                        {"method": self.command, "path": self.path, "revision": revision}
                    )
                if (
                    self.path == "/style.css"
                    and body
                    and (fixture.folder / "hold-browser").exists()
                ):
                    (fixture.folder / "browser-waiting").write_text("CSS request reached server")
                    deadline = time.monotonic() + 120
                    while (fixture.folder / "hold-browser").exists():
                        if time.monotonic() > deadline:
                            break
                        time.sleep(0.05)
                self.send_response(200)
                self.send_header("Content-Type", mime)
                self.send_header("Content-Length", str(len(content)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                if body:
                    try:
                        self.wfile.write(content)
                    except (ConnectionError, OSError):
                        pass

            def do_GET(self):
                self.respond()

            def do_HEAD(self):
                self.respond(False)

            def log_message(self, *args):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.url = f"http://127.0.0.1:{self.server.server_port}/page"

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *args):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)
        (self.folder / "http-requests.json").write_text(json.dumps(self.requests, indent=2))
