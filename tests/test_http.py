"""Local HTTP smoke test using the same device loop as the desktop client."""
import secrets
import socket
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx
import uvicorn

from client.execution.agent import serve
from client.execution.outbox import Outbox
from core.catalog import Catalog
from tests.auth_support import application, login, new_device


class HttpTest(unittest.TestCase):
    @patch.dict("os.environ")
    def test_real_device_round_trip(self):
        import os
        os.environ.pop("SSLKEYLOGFILE", None)
        key = secrets.token_urlsafe()
        with tempfile.TemporaryDirectory() as folder, socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            url = f"http://127.0.0.1:{sock.getsockname()[1]}"
            app = application(f"sqlite:///{folder}/test.db",scheduler=True)
            server = uvicorn.Server(uvicorn.Config(app, log_level="error", ws="none"))
            server_thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
            server_thread.start()
            try:
                for _ in range(100):
                    if server.started:
                        break
                    time.sleep(.05)
                self.assertTrue(server.started)
                with httpx.Client(base_url=url) as admin:
                    admin.headers.update(login(admin))
                    ident,header=new_device(admin,"local")
                    device={"id":ident}
                    account = admin.post("/api/accounts", json={
                        "device_id": device["id"], "platform":"pdd", "name":"store", "external_id":"1"
                    }).raise_for_status().json()
                    catalog = Catalog.scan()
                    task = admin.post("/api/tasks", json={
                        "name":"check", "workflow":"pdd.orders", "revision":catalog.capabilities["pdd.orders"],
                        "params":{"lines":"A,100"}, "accounts":[account["id"]]
                    }).raise_for_status().json()
                    admin.post(f"/api/tasks/{task['id']}/run").raise_for_status()
                    with httpx.Client(base_url=url, headers=header) as client:
                        stop = threading.Event()
                        outbox = Outbox(Path(folder)/"desktop.db",url,device["id"])
                        worker = threading.Thread(target=serve, args=(client,catalog,outbox,stop), daemon=True)
                        worker.start()
                        try:
                            for _ in range(100):
                                records = admin.get("/api/records/pdd.orders").raise_for_status().json()
                                if records:
                                    break
                                time.sleep(.1)
                            self.assertEqual(len(records), 1)
                        finally:
                            stop.set()
                            worker.join(5)
                        self.assertIsNone(outbox.pending())
            finally:
                server.should_exit = True
                server_thread.join(5)
