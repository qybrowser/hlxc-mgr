import json
import logging
import os
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

from core.catalog import ROOT, Module
from core.live import STOP_FILE, read_progress
from core.results import summary

# After a stop request: a long-running worker gets time to finish its current step and report;
# a normal worker does not watch for stops, so it is ended soon after.
GRACE_LONG = 60
GRACE_NORMAL = 10


class Control:
    """Shared between the heartbeat thread and the runner of one job."""

    def __init__(self):
        self.stop = threading.Event()
        self.folder = None

    def progress(self):
        return read_progress(self.folder) if self.folder else None


def run(module: Module, job: dict, control: Control | None = None):
    if job["revision"] != module.revision or job["workflow"] != module.spec.id:
        raise ValueError("运行版本不匹配")
    control = control or Control()
    with tempfile.TemporaryDirectory(prefix="hlxc-") as folder:
        for name, data in module.files.items():
            target = Path(folder) / name
            target.parent.mkdir(exist_ok=True, parents=True)
            target.write_bytes(data)
        # Do not hand admin/device credentials to business code. This is fault isolation, not a sandbox.
        env = {
            k: v
            for k, v in os.environ.items()
            if not k.upper().startswith(("HLXC_", "QIYUAN_", "CHROMIUM_SDK_"))
        }
        if getattr(sys, "frozen", False):
            command = [str(Path(sys.executable).with_name("智能运营工作台-任务执行.exe"))]
        else:
            command = [sys.executable, "-I", "-B", "-X", "utf8", str(ROOT / "core" / "worker.py")]
        process = subprocess.Popen(
            command,
            cwd=folder,
            env=env,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        control.folder = folder
        output = {}

        def communicate():
            output["stdout"], output["stderr"] = process.communicate(json.dumps(job).encode())

        reader = threading.Thread(target=communicate, daemon=True)
        reader.start()
        long_running = module.spec.long_running
        deadline = None if long_running else time.monotonic() + module.spec.timeout
        grace = None
        ended = ""
        try:
            while reader.is_alive():
                reader.join(0.5)
                if not reader.is_alive():
                    break
                if control.stop.is_set() and grace is None:
                    Path(folder, STOP_FILE).touch()
                    grace = time.monotonic() + (GRACE_LONG if long_running else GRACE_NORMAL)
                if grace is not None and time.monotonic() > grace:
                    ended = "已手动停止"
                elif deadline is not None and time.monotonic() > deadline:
                    ended = f"执行超过 {module.spec.timeout} 秒，已终止"
                if ended:
                    process.kill()
                    reader.join()
                    break
        finally:
            control.folder = None
            if process.poll() is None:
                process.kill()
                reader.join()
        if ended:
            logging.getLogger(__name__).warning("任务 #%s %s %s", job.get("id"), job["workflow"], ended)
            raise RuntimeError("BrowserStop: " + ended)
        if process.returncode:
            trace = output.get("stderr", b"").decode("utf-8", "replace")
            logging.getLogger(__name__).error(
                "任务 #%s %s 子进程退出码 %s\n%s",
                job.get("id"),
                job["workflow"],
                process.returncode,
                trace[-16000:],
            )
            detail = summary(trace) if "BrowserStop:" in trace else "流程执行异常，请查看客户端日志"
            raise RuntimeError(detail)
        stdout = output.get("stdout", b"")
        if len(stdout) > 1024 * 1024:
            raise ValueError("单次输出超过 1 MB")
        result = json.loads(stdout)
        if (
            not isinstance(result, list)
            or len(result) > 500
            or not all(isinstance(row, dict) for row in result)
        ):
            raise ValueError("流程应返回最多 500 条对象记录")
        return result
