"""Server-side SDK storage. Browser callbacks use the authenticated desktop session."""

import os
import re
import sys
import threading
import time
from functools import cached_property
from pathlib import Path

import httpx
from fastapi import HTTPException

from core.catalog import ROOT

from . import cloud_credentials
from .environment_store import EnvironmentStore

VERSION = re.compile(r"[0-9]{1,6}(?:\.[0-9]{1,6}){1,4}")


class Qiyuan:
    def __init__(self):
        self.lock = threading.RLock()
        self.manifest_lock = threading.Lock()
        self.manifest = []
        self.until = 0
        self.cloud = os.getenv("HLXC_CLOUD_URL", cloud_credentials.DEFAULT_URL).rstrip("/")
        self.credentials_path = None

    @cached_property
    def sdk(self):
        packaged = ROOT / "server" / "vendor" / "qiyuan"
        path = Path(
            os.getenv(
                "HLXC_QIYUAN_ROOT",
                packaged if packaged.exists() else ROOT.parent / "qiyuanbrowser",
            )
        ).resolve()
        if not (path / "sdk/client.py").is_file():
            raise HTTPException(503, "请在服务端配置 HLXC_QIYUAN_ROOT")
        sys.path.insert(0, str(path))
        try:
            from sdk import ChromiumClient
        finally:
            sys.path.remove(str(path))

        class ServerClient(ChromiumClient):
            # The upstream constructor opens its own SQLite store and initializes a launcher.
            # We only use the environment methods, on the current API transaction.
            def __init__(self):
                self.server_role = True
                self.local_cleanup = None
                self.remote_api_path = None
                self.storage = None

        return ServerClient()

    def invoke(self, conn, method, *args, **kwargs):
        with self.lock:
            try:
                client = self.sdk
                client.storage = EnvironmentStore(conn)
                try:
                    return getattr(client, method)(*args, **kwargs)
                finally:
                    client.storage = None
            except HTTPException:
                raise
            except Exception as exc:
                raise HTTPException(503, "启元 SDK 操作失败，请检查服务端配置及内核版本") from exc

    def artifacts(self):
        app_id, secret = (
            os.getenv("HLXC_CLOUD_APP_ID"),
            os.getenv("HLXC_CLOUD_APP_SECRET"),
        )
        if not app_id and not secret and self.credentials_path is not None:
            try:
                app_id, secret = cloud_credentials.read(self.credentials_path, self.cloud) or (None, None)
            except ValueError as exc:
                raise HTTPException(503, str(exc)) from None
        if not app_id and not secret:
            return []
        if not app_id or not secret:
            raise HTTPException(503, "请同时配置启元云开发者 ID 和密钥")
        if not self.cloud.startswith("https://"):
            raise HTTPException(503, "内核清单服务必须使用 HTTPS")
        with self.manifest_lock:
            if self.until > time.monotonic():
                return self.manifest
            self.manifest = self._fetch_manifest(app_id, secret)
            self.until = time.monotonic() + 300
            return self.manifest

    def _fetch_manifest(self, app_id, secret):
        def data(response):
            payload = response.raise_for_status().json()
            if payload.get("success") is False or payload.get("code") not in (
                None,
                0,
                200,
            ):
                raise ValueError("invalid cloud response")
            return payload.get("data", payload)

        try:
            with httpx.Client(base_url=self.cloud, timeout=20) as http:
                token = data(
                    http.post(
                        "/api/v1/developer/login",
                        json={"app_id": app_id, "app_secret": secret},
                    )
                )["access_token"]
                if not token:
                    raise ValueError("missing cloud session")
                response = http.get(
                    "/api/v1/sdk/runtime-manifest",
                    headers={"Authorization": "Bearer " + token},
                )
                result = data(response)["browser"]
            valid = []
            for item in result:
                if not isinstance(item, dict) or item.get("kernel") not in (
                    "chrome",
                    "firefox",
                ):
                    continue
                if not all(isinstance(item.get(k), str) for k in ("url", "version", "sha256")):
                    continue
                if (
                    not VERSION.fullmatch(item["version"])
                    or not item["url"].startswith("https://")
                    or not re.fullmatch("[a-fA-F0-9]{64}", item["sha256"])
                ):
                    continue
                entry = {k: item[k] for k in ("kernel", "version", "url", "sha256")}
                if type(item.get("size")) is int and item["size"] > 0:
                    entry["size"] = item["size"]
                layout = item.get("archive_layout", item.get("archiveLayout"))
                if layout in ("flat", "version-directory"):
                    entry["archive_layout"] = layout
                valid.append(entry)
            if not valid:
                raise ValueError("no usable browser")
            return valid
        except Exception as exc:
            raise HTTPException(503, "获取启元内核清单失败，请检查云授权及清单配置") from exc

    def latest(self, kernel):
        versions = [a["version"] for a in self.artifacts() if a["kernel"] == kernel]
        if not versions:
            raise HTTPException(503, "请配置启元云开发者授权并确认清单含 SHA-256")
        return max(versions, key=version_key)


def version_key(version):
    parts = tuple(map(int, version.split(".")))
    return parts + (0,) * (5 - len(parts))
