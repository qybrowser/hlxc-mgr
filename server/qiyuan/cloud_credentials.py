"""Per-Windows-user storage for the server's Qiyuan Cloud developer credentials."""

import json
import os
from getpass import getpass
from pathlib import Path
from tempfile import NamedTemporaryFile

from core.catalog import ROOT

DEFAULT_URL = "https://api.usefullc.com"
FILE = ROOT / "var" / "qiyuan.dpapi"


def read(path: Path, endpoint: str):
    if not path.exists():
        return None
    try:
        import win32crypt

        _, payload = win32crypt.CryptUnprotectData(path.read_bytes(), None, None, None, 1)
        data = json.loads(payload)
        if data["endpoint"] != endpoint or not data["app_id"] or not data["app_secret"]:
            raise ValueError
        return data["app_id"], data["app_secret"]
    except Exception:
        raise ValueError("无法读取启元云配置，请核对服务端 Windows 用户和云地址") from None


def save(path: Path, endpoint: str, app_id: str, secret: str):
    import win32crypt

    if not endpoint.startswith("https://") or not app_id or not secret:
        raise ValueError("请检查启元云地址和开发者凭据")
    payload = json.dumps({"endpoint": endpoint, "app_id": app_id, "app_secret": secret}).encode()
    blob = win32crypt.CryptProtectData(payload, "HLXC Qiyuan Cloud", None, None, None, 1)
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        tmp.write(blob)
    pending = Path(tmp.name)
    try:
        if read(pending, endpoint) != (app_id, secret):
            raise ValueError("启元云配置回读校验失败")
        pending.replace(path)
    finally:
        pending.unlink(missing_ok=True)


if __name__ == "__main__":
    endpoint = os.getenv("HLXC_CLOUD_URL", DEFAULT_URL).rstrip("/")
    print(f"Qiyuan Cloud endpoint: {endpoint}", flush=True)
    save(FILE, endpoint, getpass("App ID: ").strip(), getpass("App secret: ").strip())
    print("Encrypted configuration verified.")
