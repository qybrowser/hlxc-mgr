"""All process handles and loopback debug ports belong to this desktop."""

import logging
import re
import threading
import time

from client.identities import identify
from core.browser import Browser
from core.paths import app_data

from . import kernels
from .launcher import launcher


class Desktop:
    def __init__(self, http, stop, root=None):
        self.http = http
        self.stop = stop
        self.root = root or app_data()
        self.launcher = None
        self.callbacks = None
        self.running = {}
        self.finished = {}
        self.next_check = {}
        # Long-running workers prepare and poll from their own threads.
        self.lock = threading.RLock()
        # Accounts whose browser a long-running worker is using; idle polls report them as busy.
        self.reserved = set()

    def reserve(self, account_id):
        with self.lock:
            self.reserved.add(account_id)

    def release(self, account_id):
        with self.lock:
            self.reserved.discard(account_id)
            # Probe it again soon: the worker may have left it logged out.
            for code, info in self.running.items():
                self.next_check.pop(code, None)

    def send(self, cmd, status, connected=False, **identity):
        body = dict(generation=cmd["generation"], connected=connected, status=status, **identity)
        return self.http.post(f"/api/agent/browsers/{cmd['id']}/status", json=body).raise_for_status().json()

    def close(self, code):
        if code in self.running:
            self.launcher.close({"code": code})
            self.running.pop(code)
            self.callbacks.active_codes.discard(code)
            self.next_check.pop(code, None)

    def ensure_runtime(self, cmd, run):
        previous, sent = None, 0.0

        def progress(stage, version, received=0, total=0):
            nonlocal previous, sent
            if self.stop.is_set():
                raise InterruptedError("客户端已退出")
            at = time.monotonic()
            if previous == stage and at - sent < 1.5:
                return
            body = dict(
                generation=cmd["generation"],
                stage=stage,
                version=version,
                received=received,
                total=total,
                run=run,
            )
            self.http.post(
                f"/api/agent/browsers/{cmd['id']}/runtime", json=body, timeout=55
            ).raise_for_status()
            if previous != stage:
                logging.getLogger(__name__).info(
                    "环境 #%s 内核 %s %s 阶段 %s", cmd["id"], cmd["kernel"], version, stage
                )
            previous, sent = stage, at

        version = kernels.install(self.http, cmd, self.root, progress)
        progress("starting", version)
        if self.stop.is_set():
            raise InterruptedError("客户端已退出")
        cmd["version"] = version

    def sync_one(self, cmd, force=False, run=None):
        with self.lock:
            return self._sync_one(cmd, force, run)

    def _sync_one(self, cmd, force=False, run=None):
        code = cmd["code"]
        if not re.fullmatch("[a-f0-9]{32}", code):
            raise ValueError("环境编号无效")
        if self.launcher is None:
            from .local_api import Callbacks

            self.callbacks = Callbacks(self.http.headers["Authorization"], self.stop)
            self.launcher = launcher(self.root, str(self.http.base_url).rstrip("/"), self.callbacks.url)
        key = (code, cmd["generation"])
        if cmd["desired"] != "open":
            self.close(code)
            if cmd["desired"] == "delete":
                self.launcher.clear_cache(code)
            return self.send(cmd, "closed")
        # Keep a terminal result across a failed acknowledgement. Do not relaunch on every poll.
        if key in self.finished:
            return self.send(cmd, self.finished[key])
        if code in self.running and self.running[code]["generation"] != cmd["generation"]:
            self.close(code)
        if code not in self.running:
            try:
                self.ensure_runtime(cmd, run)
                env = dict(
                    code=code,
                    browser_kernel=cmd["kernel"],
                    browser_version=cmd["version"],
                )
                token = self.http.headers["Authorization"].removeprefix("Bearer ")
                self.callbacks.active_codes.add(code)
                result = self.launcher.open(env, token, extra_args=[cmd["url"]])
                self.running[code] = dict(
                    id=cmd["id"],
                    generation=cmd["generation"],
                    port=result["debug_port"],
                    protocol=result["debug_protocol"],
                )
            except InterruptedError:
                raise
            except Exception as exc:
                logging.error("Browser #%s failed to open (%s)", cmd["id"], type(exc).__name__)
                self.callbacks.active_codes.discard(code)
                reason = (
                    exc.reason
                    if isinstance(exc, kernels.InstallError)
                    else "disk"
                    if isinstance(exc, OSError)
                    else ""
                )
                self.finished[key] = "error"
                return self.send(cmd, "error", error=reason)
        if not self.launcher.is_running({"code": code}):
            self.close(code)
            self.finished[key] = "closed"
            return self.send(cmd, "closed")
        if not force and self.next_check.get(code, 0) > time.monotonic():
            return
        session = self.running[code]
        browser = Browser(session["port"], session["protocol"])
        try:
            state = identify(browser, cmd["platform"])
        except Exception as exc:
            logging.warning("Browser #%s probe unavailable (%s)", cmd["id"], type(exc).__name__)
            return self.send(cmd, "unknown")
        self.next_check[code] = time.monotonic() + (18 if state["status"] == "identified" else 4)
        return self.send(cmd, connected=True, **state)

    def poll(self, busy_account=None):
        with self.lock:
            self._poll(busy_account)

    def _poll(self, busy_account=None):
        busy = self.reserved | ({busy_account} if busy_account else set())
        commands = self.http.get("/api/agent/browsers").raise_for_status().json()
        keys = {(cmd["code"], cmd["generation"]) for cmd in commands}
        self.finished = {k: v for k, v in self.finished.items() if k in keys}
        for code in set(self.running) - {cmd["code"] for cmd in commands}:
            self.close(code)
        for cmd in commands:
            if self.stop.is_set():
                break
            if cmd["account_id"] in busy:
                live = self.running.get(cmd["code"])
                if live and self.launcher.is_running({"code": cmd["code"]}):
                    # A running Firefox worker owns the only BiDi session.
                    import socket

                    try:
                        with socket.create_connection(("127.0.0.1", live["port"]), timeout=1):
                            self.send(cmd, "busy", connected=True)
                    except OSError:
                        self.send(cmd, "unknown")
                    continue
            try:
                self.sync_one(cmd)
            except Exception as exc:
                logging.warning("Browser #%s sync failed (%s)", cmd["id"], type(exc).__name__)

    def shutdown(self):
        for code in list(self.running):
            info = self.running[code]
            self.close(code)
            try:
                self.send(info, "closed")
            except Exception:
                logging.warning("Browser close acknowledgement failed")

        if self.callbacks:
            self.callbacks.close()

    def prepare(self, account, run_id, lease):
        state = self.http.get("/api/state").raise_for_status().json()
        b = next((x for x in state["browsers"] if x["account_id"] == account["id"]), None)
        if not b:
            raise RuntimeError("请先在账号管理中绑定启元浏览器")
        self.http.post(
            f"/api/agent/browsers/{b['id']}/prepare",
            json={"run_id": run_id, "lease": lease},
        ).raise_for_status()
        deadline = time.monotonic() + 165
        while not self.stop.is_set() and time.monotonic() < deadline:
            commands = self.http.get("/api/agent/browsers").raise_for_status().json()
            cmd = next(
                (x for x in commands if x["id"] == b["id"] and x["desired"] == "open"),
                None,
            )
            if not cmd:
                raise RuntimeError("浏览器已关闭或启动失败，请在账号管理中检查")
            was_closed = cmd["code"] not in self.running
            status = self.sync_one(cmd, force=True, run=dict(run_id=run_id, lease=lease))
            if was_closed:
                deadline = time.monotonic() + 165
            if cmd["code"] not in self.running:
                raise RuntimeError("浏览器未能启动，请在账号管理中查看内核状态")
            if status["login"] == "mismatch":
                raise RuntimeError("登录账号与任务账号不一致，已停止")
            if status["login"] == "identified" and status["account_id"] == account["id"]:
                self.http.post(
                    f"/api/agent/browsers/{b['id']}/ready",
                    json={"run_id": run_id, "lease": lease},
                ).raise_for_status()
                # Recheck on the first idle poll. A detail tab can request login mid-run.
                self.next_check.pop(cmd["code"], None)
                return {k: v for k, v in self.running[cmd["code"]].items() if k in ("port", "protocol")}
            self.stop.wait(4)
        raise RuntimeError("等待登录超时，请在启元浏览器手动登录后重试")
