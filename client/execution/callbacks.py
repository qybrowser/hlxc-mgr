"""Forward only the current worker's callback route using the desktop's login."""

import re
import secrets
from contextlib import contextmanager
from hashlib import sha256
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread

import httpx


@contextmanager
def worker_channel(http, callback, job):
    path = f"/api/{callback}/{job['id']}"
    key = sha256(f"{callback}:{job['lease']}".encode()).hexdigest()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            # Only the publishing worker streams task-bound assets, never arbitrary URLs.
            if (
                callback != "publish"
                or not re.fullmatch(re.escape(path) + r"/[0-9a-f]{32}", self.path)
                or not secrets.compare_digest(self.headers.get("X-Run-Key", "").encode(), key.encode())
            ):
                self.send_error(403)
                return
            sent = False
            try:
                with http.stream("GET", self.path, headers={"X-Run-Key": key}, timeout=60) as res:
                    if res.status_code != 200:
                        self.send_error(res.status_code)
                        return
                    self.send_response(200)
                    for name in ("Content-Length", "X-Media-Format", "X-Media-Digest"):
                        self.send_header(name, res.headers[name])
                    self.end_headers()
                    sent = True
                    for chunk in res.iter_bytes():
                        self.wfile.write(chunk)
            except (httpx.HTTPError, KeyError, OSError):
                if not sent:
                    self.send_error(502)

        def do_POST(self):
            if not secrets.compare_digest(self.headers.get("X-Run-Key", "").encode(), key.encode()):
                self.send_error(403)
                return
            if not re.fullmatch(re.escape(path) + r"/[a-zA-Z0-9_-]+", self.path):
                self.send_error(404)
                return
            try:
                size = int(self.headers.get("Content-Length", "0"))
                if not 0 < size <= 1048576:
                    raise ValueError
                payload = self.rfile.read(size)
            except ValueError:
                self.send_error(400)
                return
            try:
                response = http.post(
                    self.path,
                    content=payload,
                    headers={"X-Run-Key": key, "Content-Type": "application/json"},
                    timeout=90,  # AI-backed callbacks can take longer than the session default
                )
            except httpx.HTTPError:
                self.send_error(502)
                return
            self.send_response(response.status_code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(response.content)))
            self.end_headers()
            self.wfile.write(response.content)

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as relay:
        thread = Thread(target=relay.serve_forever, daemon=True)
        thread.start()
        try:
            yield {"base": f"http://127.0.0.1:{relay.server_port}" + path, "key": key}
        finally:
            relay.shutdown()
            thread.join()
