import argparse
import logging
import socket
import tempfile
import threading
import time
from pathlib import Path

import httpx
import uvicorn
from fastapi.responses import HTMLResponse
from sqlalchemy import update

from client.qiyuan.browsers import Desktop
from client.qiyuan.launcher import launcher
from core.browser import Browser
from server.db import dictionary
from server.qiyuan.cloud_credentials import FILE as CLOUD_FILE
from tests.auth_support import application, login, new_device

logging.getLogger("httpx").setLevel(logging.WARNING)


def test(kernel, cloud=False):
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as temp:
        root = Path(temp)
        app = application(f"sqlite:///{root / 'test.db'}")
        q = app.state.qiyuan
        if cloud:
            q.credentials_path = CLOUD_FILE
            q.latest(kernel)
        else:
            q.artifacts = list

        # Only the optional manifest and package download use remote services.
        @app.get("/api/ip-geo")
        def offline_geo():
            return dict(
                success=True,
                ip="192.0.2.1",
                country="Singapore",
                country_code="SG",
                region="Singapore",
                city="Singapore",
                latitude=1.3,
                longitude=103.8,
                timezone=dict(id="Asia/Singapore", abbr="SGT", utc="+08:00"),
            )

        @app.middleware("http")
        async def trace(request, call_next):
            if request.url.path == "/test":
                return HTMLResponse("<title>HLXC test</title><body>Ready</body>")
            resp = await call_next(request)
            if "agent" not in request.url.path:
                print(kernel, request.method, request.url.path[:20], resp.status_code)
            return resp

        with app.state.db.begin() as conn:
            conn.execute(update(dictionary).where(dictionary.c.code == "boss").values(kernel=kernel))
        sock = socket.socket()
        sock.bind(("127.0.0.1", 0))
        base = "http://127.0.0.1:" + str(sock.getsockname()[1])
        server = uvicorn.Server(uvicorn.Config(app, log_level="warning", access_log=False))
        t = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        t.start()
        while not server.started:
            time.sleep(0.1)
        runtime = root / "runtime"
        l = launcher(runtime, base, base)
        with httpx.Client(base_url=base, trust_env=False) as http:
            http.headers.update(login(http))
            ident, header = new_device(http, "test")
            d = {"id": ident}
            http.headers.update(header)
            r = http.post("/api/browsers", json={"platform": "boss", "device_id": d["id"]})
            r.raise_for_status()
            cmd = http.get("/api/agent/browsers").raise_for_status().json()[0]
            Desktop(http, threading.Event(), runtime).ensure_runtime(cmd, None)
            updated = http.get("/api/agent/browsers").raise_for_status().json()[0]
            assert cmd["version"] == updated["version"]
            print(kernel, "installed", cmd["version"])
            env = {
                "code": cmd["code"],
                "browser_kernel": kernel,
                "browser_version": cmd["version"],
            }
            try:
                data = l.open(env, header["Authorization"][7:], extra_args=[base + "/test"], headless=True)
                b = Browser(data["debug_port"], data["debug_protocol"])
                for _ in range(8):
                    time.sleep(1)
                    value = b.inspect(base, "document.title")
                    print(kernel, "read", value)
                    if value == "HLXC test":
                        break
                assert value == "HLXC test"
                assert b.inspect(base, "document.title") == value
                assert b.inspect(base, "(async()=>({name:'test',values:[1,2]}))()") == dict(
                    name="test", values=[1, 2]
                )
                with b.tab(base + "/test") as page:
                    time.sleep(0.5)
                    assert page.evaluate("document.title") == value
                    with b.tab(base + "/test") as p2:
                        time.sleep(0.5)
                        assert p2.evaluate("document.title") == value
                print(kernel, "PASS")
            finally:
                l.close(env)
                l.clear_cache(cmd["code"])
                server.should_exit = True
                t.join(timeout=5)

                time.sleep(1)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--cloud", action="store_true", help="Use configured Qiyuan cloud manifest")
    parser.add_argument("kernels", nargs="*")
    args = parser.parse_args()
    for kernel in args.kernels or ["chrome", "firefox"]:
        if kernel not in ("chrome", "firefox"):
            raise ValueError("Unknown kernel")
        test(kernel, args.cloud)
