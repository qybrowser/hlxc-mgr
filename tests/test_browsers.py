import hashlib
import secrets
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from unittest import TestCase
from unittest.mock import Mock, patch
from zipfile import ZipFile

from fastapi.testclient import TestClient
from sqlalchemy import update

from client.qiyuan.browsers import Desktop
from client.qiyuan.kernels import extract, install
from server.db import browsers
from tests.auth_support import admin_client, application, new_device


class BrowserTests(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.app = application("sqlite:///" + str(self.root / "db.sqlite"))
        self.addCleanup(self.app.state.db.engine.dispose)
        self.admin = admin_client(self.app)
        self.qy = self.app.state.qiyuan
        self.qy.sdk = Mock()
        self.qy.sdk.env_create.side_effect = lambda **kw: {"code": secrets.token_hex(16)}
        self.qy.sdk.get_encrypted_fingerprint.return_value = "sealed"
        self.qy.artifacts = list
        self.d, self.other = [self.device(name) for name in ("A", "B")]

    def device(self, name):
        _, header = new_device(self.admin, name)
        return TestClient(self.app, headers=header)

    def create(self, **args):
        return (
            self.d.post("/api/browsers", json=dict(device_id=1, platform="boss", **args))
            .raise_for_status()
            .json()["id"]
        )

    def commands(self):
        return self.d.get("/api/agent/browsers").raise_for_status().json()

    def status(self, cmd, status, **extra):
        return self.d.post(
            f"/api/agent/browsers/{cmd['id']}/status",
            json=dict(
                generation=cmd["generation"],
                status=status,
                connected=status != "closed",
                **extra,
            ),
        )

    def test_dictionary_and_scoped_access(self):
        entry = dict(
            category="platform",
            code="boss",
            name="BOSS",
            value="https://www.zhipin.com/",
            kernel="firefox",
        )
        self.assertEqual(self.d.post("/api/dictionary", json=entry).status_code, 403)
        self.assertEqual(
            self.admin.post("/api/dictionary", json={**entry, "value": "https://example.org/"}).status_code,
            422,
        )
        self.admin.post("/api/dictionary", json=entry).raise_for_status()
        self.assertEqual(
            self.d.post("/api/browsers", json=dict(device_id=2, platform="boss")).status_code,
            403,
        )
        self.create(proxy="socks5://user:mysecret@localhost:1080")
        cmd = self.commands()[0]
        self.assertEqual(cmd["kernel"], "firefox")
        self.assertEqual(self.other.get("/api/agent/browsers").json(), [])
        self.assertEqual(self.other.post("/api/browsers/1/close").status_code, 404)
        self.assertEqual(
            self.other.post(
                "/api/agent/browsers/1/status",
                json={"generation": 1, "connected": True, "status": "waiting"},
            ).status_code,
            404,
        )
        state = self.admin.get("/api/state")
        for private in (
            "mysecret",
            self.d.headers["Authorization"][7:],
            cmd["code"],
            "fake-test-credential",
        ):
            self.assertNotIn(private, state.text)
        self.assertNotIn("port", cmd)
        url = "/api/v1/browser/md5/" + cmd["code"]
        self.assertNotIn("ticket", cmd)
        self.assertEqual(self.other.get(url).status_code, 403)
        self.assertEqual(self.admin.get(url).status_code, 403)
        self.assertEqual(self.d.get(url).json()["data"], "sealed")
        self.assertEqual(
            self.qy.sdk.get_encrypted_fingerprint.call_args.args[-1],
            self.d.headers["Authorization"][7:],
        )
        self.d.post("/api/browsers/1/close").raise_for_status()
        self.assertEqual(self.d.get(url).status_code, 403)
        self.assertEqual(self.status(cmd, "waiting").status_code, 409)
        self.status(self.commands()[0], "closed").raise_for_status()
        self.d.post("/api/browsers/1/update", json={"proxy": ""}).raise_for_status()
        self.qy.sdk.env_update.assert_called_once_with(cmd["code"], proxy_mode="no_proxy")
        self.d.post("/api/browsers/1/delete").raise_for_status()
        self.status(self.commands()[0], "closed").raise_for_status()
        self.qy.sdk.env_delete.assert_called_once_with(cmd["code"])
        self.assertEqual(self.commands(), [])

    def test_account_display_name(self):
        self.create()
        cmd = self.commands()[0]

        def identify(name):
            status = self.status(cmd, "identified", name=name, external_id="123").raise_for_status().json()
            self.assertEqual(status["login"], "identified")
            return status["account_id"]

        aid = identify("平台名")
        url = f"/api/accounts/{aid}/rename"
        self.assertEqual(self.other.post(url, json={"name": "跨设备"}).status_code, 404)
        for body in ({"name": " "}, {"name": "a" * 81}, {"name": "x", "external_id": "456"}, {}):
            self.assertEqual(self.d.post(url, json=body).status_code, 422)
        self.d.post(url, json={"name": "  招聘主号  "}).raise_for_status()
        self.assertEqual(identify("新平台名"), aid)
        account = self.admin.get("/api/state").json()["accounts"][0]
        self.assertEqual(account["name"], "招聘主号")
        self.assertEqual(account["platform_name"], "新平台名")
        self.assertEqual(account["external_id"], "123")
        self.admin.post(url, json={"name": None}).raise_for_status()
        self.assertEqual(self.d.get("/api/state").json()["accounts"][0]["name"], "新平台名")

    def test_no_duplicate_or_silent_rebind(self):
        self.create()
        cmd = self.commands()[0]
        self.status(cmd, "waiting").raise_for_status()
        self.assertEqual(self.d.get("/api/state").json()["accounts"], [])
        who = dict(name="example", external_id="123")
        for _ in range(2):
            self.assertEqual(self.status(cmd, "identified", **who).json()["login"], "identified")
        self.assertEqual(
            self.status(cmd, "identified", name="other", external_id="456").json()["login"],
            "mismatch",
        )
        self.create()
        self.assertEqual(
            self.status(self.commands()[1], "identified", **who).json()["login"],
            "mismatch",
        )
        with self.app.state.db.begin() as conn:
            conn.execute(update(browsers).values(seen=1))
        state = self.d.get("/api/state").json()
        self.assertFalse(state["browsers"][0]["connected"])
        self.assertEqual(len(state["accounts"]), 1)
        self.assertEqual(state["accounts"][0]["external_id"], "123")

    @patch("client.qiyuan.browsers.kernels.install")
    @patch("client.qiyuan.browsers.identify")
    def test_guard_and_manual_close(self, identify, install_kernel):
        self.create()
        cmd = self.commands()[0]
        who = dict(status="identified", name="test", external_id="321")
        aid = self.status(cmd, **who).json()["account_id"]
        self.status(cmd, "closed").raise_for_status()
        key = "boss.recruitment"
        rev = self.app.state.catalog.capabilities[key]
        task = (
            self.d.post(
                "/api/tasks",
                json=dict(workflow=key, name=key, revision=rev, params={}, accounts=[aid]),
            )
            .raise_for_status()
            .json()
        )
        self.d.post(f"/api/tasks/{task['id']}/run").raise_for_status()
        run = self.d.post("/api/agent/claim", json={"capabilities": {key: rev}}).json()
        desktop = Desktop(self.d, Event(), self.root)
        install_kernel.return_value = cmd["version"]
        desktop.launcher = Mock()
        desktop.launcher.open.return_value = {
            "debug_port": 45122,
            "debug_protocol": "cdp",
        }
        desktop.callbacks = Mock(active_codes=set())
        identify.side_effect = [
            dict(status="waiting"),
            who,
            dict(status="waiting"),
            dict(who, external_id="123"),
        ]
        desktop.stop.wait = Mock()
        args = run["account"], run["id"], run["lease"]
        self.assertEqual(desktop.prepare(*args), {"port": 45122, "protocol": "cdp"})
        # The first idle poll must notice a login prompt without waiting 18 seconds.
        desktop.poll()
        self.assertEqual(self.d.get("/api/state").json()["browsers"][0]["login"], "waiting")
        with self.assertRaisesRegex(RuntimeError, "不一致"):
            desktop.prepare(*args)
        desktop.launcher.is_running.return_value = False
        desktop.poll()
        desktop.poll()
        desktop.launcher.open.assert_called_once()
        self.assertEqual(desktop.launcher.open.call_args.args[1], self.d.headers["Authorization"][7:])
        self.assertEqual(self.commands(), [])

    def test_kernel_paths_and_hash(self):
        archive = self.root / "bad.zip"
        with ZipFile(archive, "w") as z:
            z.writestr("../escape", "oops")
        with self.assertRaises(ValueError):
            extract(archive, self.root / "bad")
        with ZipFile(archive, "w") as z:
            z.writestr("sample/QyBrowser.exe", "stub")
        data = archive.read_bytes()
        cmd = dict(id=1, kernel="firefox", version="99999.1")
        artifact = dict(cmd, url="https://example.invalid/browser.zip", sha256="0" * 64)
        http = Mock()
        http.get.return_value.json.return_value = {"data": {"browser": [artifact]}}
        with patch("client.qiyuan.kernels.httpx.stream") as stream:
            response = stream.return_value.__enter__.return_value
            response.has_redirect_location = False
            response.headers = {}
            response.iter_bytes.return_value = [data]
            with self.assertRaisesRegex(ValueError, "校验"):
                install(http, cmd, self.root)
            artifact["sha256"] = hashlib.sha256(data).hexdigest()
            install(http, cmd, self.root)
            self.assertEqual((self.root / "client/99999.1/QyBrowser.exe").read_bytes(), b"stub")

    @patch("client.execution.agent.run", return_value=[])
    def test_channel_from_template(self, run):
        from client.execution.agent import with_heartbeat

        desktop = Mock()
        desktop.prepare.return_value = {"port": 42310, "protocol": "webdriver-bidi"}
        job = dict(
            id=123,
            workflow="boss.recruitment",
            account={"id": 1},
            params={"native": False},
            lease="test-lease",
        )
        result = with_heartbeat(self.d, self.app.state.catalog, job, desktop)
        self.assertEqual(result["records"], [])
        payload = run.call_args.args[1]
        self.assertNotIn("lease", payload)
        self.assertEqual(
            payload["channel"]["key"],
            hashlib.sha256(b"recruitment:test-lease").hexdigest(),
        )
        self.assertTrue(payload["channel"]["base"].endswith("/api/recruitment/123"))
        self.assertEqual(payload["channel"]["protocol"], "webdriver-bidi")
        desktop.prepare.reset_mock()
        result = with_heartbeat(self.d, self.app.state.catalog, dict(job, workflow="pdd.orders"), desktop)
        self.assertEqual(result["records"], [])
        desktop.prepare.assert_not_called()
        self.assertNotIn("channel", run.call_args.args[1])

    def test_unbound_account_rejected_for_login_template(self):
        aid = self.admin.post(
            "/api/accounts",
            json={
                "platform": "boss",
                "external_id": "123",
                "name": "demo",
                "device_id": 1,
            },
        ).json()["id"]
        key = "boss.recruitment"
        response = self.d.post(
            "/api/tasks",
            json=dict(
                workflow=key,
                name="test",
                accounts=[aid],
                revision=self.app.state.catalog.capabilities[key],
                params={},
            ),
        )
        self.assertEqual(response.status_code, 422)

    def test_network_callback_is_authenticated(self):
        import httpx

        from client.qiyuan.local_api import Callbacks

        headers = {"Authorization": "Bearer test-client-session"}
        stop = Event()
        callbacks = Callbacks(headers["Authorization"], stop)
        self.addCleanup(callbacks.close)
        callbacks.active_codes.add("test")
        with patch("client.qiyuan.local_api.geo.lookup_ip_geo", return_value={"success": True}) as geo:
            with httpx.Client(base_url=callbacks.url, trust_env=False) as local:
                self.assertEqual(local.get("/api/ip-geo").status_code, 401)
                geo.assert_not_called()
                self.assertTrue(local.get("/api/ip-geo", headers=headers).json()["success"])
                callbacks.active_codes.clear()
                self.assertEqual(local.get("/api/ip-geo", headers=headers).status_code, 401)
                callbacks.active_codes.add("test")
                stop.set()
                self.assertEqual(local.get("/api/ip-geo", headers=headers).status_code, 401)
                geo.assert_called_once_with("")
