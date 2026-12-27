import hashlib
import io
import os
import tempfile
from pathlib import Path
from threading import Event
from unittest import TestCase, skipUnless
from unittest.mock import Mock, patch
from zipfile import ZipFile

import httpx
from fastapi.testclient import TestClient

from client.qiyuan.browsers import Desktop
from client.qiyuan.kernels import install
from server.qiyuan import cloud_credentials
from server.qiyuan.service import Qiyuan
from tests.auth_support import admin_client, application, new_device


def package():
    output = io.BytesIO()
    with ZipFile(output, "w") as archive:
        archive.writestr("200.10/chrome.exe", b"test kernel")
    return output.getvalue()


def item(data):
    return dict(
        kernel="chrome",
        version="200.10",
        sha256=hashlib.sha256(data).hexdigest(),
        size=len(data),
        url="https://cdn.example.invalid/kernel.zip",
    )


class CloudManifest(TestCase):
    @skipUnless(os.name == "nt", "Requires Windows DPAPI")
    def test_protected_server_credentials(self):
        with (
            tempfile.TemporaryDirectory() as folder,
            patch.dict(os.environ, HLXC_CLOUD_APP_ID="", HLXC_CLOUD_APP_SECRET=""),
        ):
            path = Path(folder) / "test.dpapi"
            cloud = Qiyuan()
            cloud.cloud = "https://cloud.example.invalid"
            cloud.credentials_path = path
            self.assertEqual(cloud.artifacts(), [])
            cloud_credentials.save(path, cloud.cloud, "test-id", "test-secret")
            self.assertNotIn(b"test-secret", path.read_bytes())
            with patch.object(cloud, "_fetch_manifest", return_value=[]) as fetch:
                self.assertEqual(cloud.artifacts(), [])
                fetch.assert_called_once_with("test-id", "test-secret")
            with self.assertRaises(ValueError):
                cloud_credentials.read(path, "https://other.example.invalid")
            cloud_credentials.save(path, cloud.cloud, "new-id", "new-secret")
            self.assertEqual(cloud_credentials.read(path, cloud.cloud), ("new-id", "new-secret"))

    @patch.dict(os.environ, HLXC_CLOUD_APP_ID="test", HLXC_CLOUD_APP_SECRET="fixture")
    def test_envelope_cache_and_metadata(self):
        cloud = Qiyuan()
        valid = item(package())
        with patch("server.qiyuan.service.httpx.Client") as api:
            client = api.return_value.__enter__.return_value
            client.post.return_value.raise_for_status.return_value.json.return_value = {
                "data": {"access_token": "fixture"}
            }
            client.get.return_value.raise_for_status.return_value.json.return_value = {
                "success": True,
                "code": 200,
                "data": {
                    "browser": [
                        dict(valid, archiveLayout="version-directory"),
                        dict(valid, url="http://invalid"),
                        dict(valid, sha256=""),
                        dict(valid, kernel="unknown"),
                    ],
                    "plugin": {"url": "unused"},
                },
            }
            self.assertEqual(cloud.artifacts(), [dict(valid, archive_layout="version-directory")])
            self.assertEqual(cloud.latest("chrome"), "200.10")
            client.get.assert_called_once_with(
                "/api/v1/sdk/runtime-manifest",
                headers={"Authorization": "Bearer fixture"},
            )


class RuntimeTest(TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        cache = patch.dict(os.environ, HLXC_KERNEL_CACHE=str(self.root / "cache"))
        cache.start()
        self.addCleanup(cache.stop)
        app = application("sqlite:///" + str(self.root / "db"))
        self.addCleanup(app.state.db.engine.dispose)
        self.admin = admin_client(app)
        self.qy = app.state.qiyuan
        self.qy.sdk = Mock()
        self.qy.sdk.env_create.return_value = {"code": "a" * 32}
        self.data = package()
        self.artifact = item(self.data)
        self.qy.artifacts = lambda: [
            self.artifact,
            dict(self.artifact, version="200.9"),
            dict(self.artifact, kernel="firefox", version="999.1"),
        ]
        device, headers = new_device(self.admin, "device")
        self.http = TestClient(app, headers=headers)
        self.http.post("/api/browsers", json=dict(platform="boss", device_id=device)).raise_for_status()
        self.cmd = self.http.get("/api/agent/browsers").json()[0]
        self.desktop = Desktop(self.http, Event(), self.root)
        self.desktop.launcher = Mock()
        self.desktop.callbacks = Mock(active_codes=set())

    def state(self):
        return self.http.get("/api/state").json()["browsers"][0]

    def response(self, stream):
        response = stream.return_value.__enter__.return_value
        response.has_redirect_location = False
        response.headers = {}
        response.iter_bytes.return_value = [self.data]
        return response

    @patch("client.qiyuan.kernels.httpx.stream")
    def test_first_install_upgrade_progress_and_reuse(self, stream):
        self.response(stream)
        self.assertEqual(self.admin.get("/api/v1/sdk/runtime-manifest").status_code, 403)
        self.assertTrue(self.state()["preparing"])
        test_progress = dict(
            stage="downloading",
            version="200.10",
            received=512,
            total=1024,
            generation=self.cmd["generation"],
        )
        self.http.post("/api/agent/browsers/1/runtime", json=test_progress).raise_for_status()
        self.assertIn("50%", self.state()["message"])
        self.assertNotEqual(self.state()["version"], "200.10")
        self.desktop.ensure_runtime(self.cmd, None)
        self.assertEqual(self.state()["version"], "200.10")
        self.assertEqual(self.cmd["version"], "200.10")
        self.qy.sdk.env_update.assert_called_once_with(self.cmd["code"], browser_version="200.10")
        self.assertEqual((self.root / "client/200.10/chrome.exe").read_bytes(), b"test kernel")
        self.desktop.ensure_runtime(self.cmd, None)
        self.qy.artifacts = lambda: [dict(self.artifact, version="200.9")]
        self.desktop.ensure_runtime(self.cmd, None)
        self.assertEqual(self.cmd["version"], "200.10")
        self.assertEqual(stream.call_count, 1)
        self.assertNotIn("headers", stream.call_args.kwargs)

    @patch("client.qiyuan.kernels.httpx.stream")
    def test_failed_download_keeps_old_version(self, stream):
        old = self.cmd["version"]
        folder = self.root / "client" / old
        folder.mkdir(parents=True)
        (folder / "chrome.exe").write_bytes(b"old")
        self.response(stream)
        self.artifact["sha256"] = "0" * 64
        self.desktop.sync_one(self.cmd)
        state = self.state()
        self.assertEqual(state["version"], old)
        self.assertIn("校验失败", state["message"])
        self.assertFalse(state["preparing"])
        self.assertFalse((self.root / "client/200.10").exists())
        self.assertEqual((folder / "chrome.exe").read_bytes(), b"old")
        self.qy.sdk.env_update.assert_not_called()
        self.desktop.launcher.open.assert_not_called()

    @patch("client.qiyuan.kernels.httpx.stream")
    def test_close_during_download_never_launches(self, stream):
        def chunks():
            self.http.post("/api/browsers/1/close").raise_for_status()
            yield self.data

        self.response(stream).iter_bytes.return_value = chunks()
        with self.assertRaises(httpx.HTTPStatusError):
            self.desktop.sync_one(self.cmd)
        self.assertEqual(self.state()["desired"], "close")
        self.desktop.launcher.open.assert_not_called()
        self.qy.sdk.env_update.assert_not_called()

    def test_offline_cache_and_missing_manifest(self):
        self.qy.artifacts = list
        with self.assertRaisesRegex(ValueError, "缺少内核"):
            install(self.http, self.cmd, self.root)
        cache = self.root / "cache" / self.cmd["version"]
        cache.mkdir(parents=True)
        (cache / "chrome.exe").write_bytes(b"offline")
        self.assertEqual(install(self.http, self.cmd, self.root), self.cmd["version"])
