"""Start the local WPF input helper for a single foreground collection run."""

import os
import secrets
import socket
import subprocess
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path

import httpx

from core.catalog import ROOT


@contextmanager
def managed():
    exe = next(
        (
            p
            for p in (
                ROOT / "humaninput" / "HumanInputClient.exe",
                ROOT / "dist" / "humaninput" / "HumanInputClient.exe",
            )
            if p.is_file()
        ),
        None,
    )
    if exe is None or os.name != "nt":
        raise RuntimeError("未安装 HumanInput，请构建 Windows 输入组件，或取消前台滚轮选项")
    with tempfile.TemporaryDirectory() as folder:
        token = secrets.token_hex(32)
        instance = secrets.token_hex(16)
        path = Path(folder) / "access"
        path.write_text(token, encoding="ascii")
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        url = f"http://127.0.0.1:{port}"
        env = {k: v for k, v in os.environ.items() if not k.upper().startswith("HLXC_")}
        env["HUMANINPUT_MIME_URL"] = "off"
        proc = subprocess.Popen(
            [
                str(exe),
                "--managed",
                "--parent-pid",
                str(os.getpid()),
                "--token-file",
                str(path),
                "--instance-id",
                instance,
                "--port",
                str(port),
            ],
            env=env,
            cwd=exe.parent,
        )
        with httpx.Client(base_url=url, trust_env=False, timeout=2) as cli:
            try:
                for _ in range(80):
                    if proc.poll() is not None:
                        raise RuntimeError("HumanInput 启动失败，请检查 .NET 8 桌面运行时")
                    try:
                        if cli.get("/health").json().get("instance_id") == instance:
                            break
                    except httpx.HTTPError:
                        pass
                    time.sleep(0.2)
                else:
                    raise RuntimeError("HumanInput 启动超时")
                path.unlink()
                yield {"url": url, "token": token}
            finally:
                if proc.poll() is None:
                    try:
                        if cli.get("/health").json().get("instance_id") == instance:
                            cli.post("/managed/shutdown", headers={"X-Agent-Token": token}, json={})
                        proc.wait(timeout=4)
                    except (httpx.HTTPError, subprocess.TimeoutExpired):
                        proc.terminate()
                        proc.wait(timeout=4)
