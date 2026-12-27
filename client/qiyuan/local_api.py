"""The kernel checks network availability from the desktop, never from the server."""

import ipaddress
import json
import secrets
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
from urllib.parse import parse_qs, urlsplit

from .sdk import geo


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def handle_request(self):
        auth = self.headers.get("Authorization", "").encode()
        if (
            self.server.stop.is_set()
            or not self.server.active_codes
            or not secrets.compare_digest(auth, self.server.authorization)
        ):
            self.send_error(401)
            return
        url = urlsplit(self.path)
        try:
            if self.command == "GET" and url.path == "/api/ip-geo":
                ip = parse_qs(url.query).get("ip", [""])[0]
                if ip:
                    ip = str(ipaddress.ip_address(ip))
                data = geo.lookup_ip_geo(ip)
            elif self.command == "POST" and url.path == "/api/check-proxy":
                size = int(self.headers.get("Content-Length", 0))
                if not 0 < size <= 16384:
                    raise ValueError()
                data = geo.check_proxy(json.loads(self.rfile.read(size)))
            elif self.command == "POST" and url.path == "/api/browser/status":
                data = {"success": True}
            else:
                self.send_error(404)
                return
            if not data.get("success"):
                data = {"success": False, "error": "Network check failed"}
            raw = json.dumps(data).encode()
        except Exception:
            self.send_error(400)
            return
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    do_GET = do_POST = handle_request


class Callbacks(ThreadingHTTPServer):
    def __init__(self, authorization, stop):
        super().__init__(("127.0.0.1", 0), Handler)
        self.authorization = authorization.encode()
        self.stop = stop
        self.active_codes = set()
        self.url = f"http://127.0.0.1:{self.server_port}"
        Thread(target=self.serve_forever, daemon=True).start()

    def close(self):
        self.shutdown()
        self.server_close()
