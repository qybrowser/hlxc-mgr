import logging
import threading
from contextlib import closing

import httpx

from core.catalog import Catalog
from core.logging_setup import log_catalog
from core.paths import app_data

from .credentials import LoginCache
from .execution.agent import serve
from .execution.outbox import Outbox
from .record_export import save_export


class DesktopLogin:
    """The window owns the worker. Only explicit logout invalidates its login."""

    def __init__(self, url):
        self._url = url.rstrip("/")
        self._lock = threading.RLock()
        self._thread = None
        self._stop = threading.Event()
        self._current = None
        self._cache = LoginCache(app_data() / "desktop.db", self._url)
        self._window = None

    def _trusted(self):
        if self._window is None:  # CLI
            return True
        current = self._window.get_current_url() or ""
        return current.split("?", 1)[0].split("#", 1)[0] == self._url + "/client"

    def restore(self):
        with self._lock:
            if not self._trusted():
                return {}
            try:
                token = self._cache.load()
                if not token:
                    return {}
                if self._thread and self._thread.is_alive():
                    # Reloading the webview must not start a second device loop.
                    if self._current == token and not self._stop.is_set():
                        return {"token": token}
                    return {"retry": True}
                if self._start(token, remember=False):
                    return {"token": token}
                self._cache.forget(token)
                return {"expired": True}
            except Exception as exc:
                logging.warning("恢复登录暂不可用，保留凭据 (%s)", type(exc).__name__)
                return {"retry": True}

    def activate(self, token):
        with self._lock:
            if not self._trusted() or (self._thread and self._thread.is_alive()):
                return False
            try:
                return self._start(token, remember=True)
            except Exception as exc:
                logging.error("桌面登录失败 (%s)", type(exc).__name__)
                return False

    def _start(self, token, remember):
        http = httpx.Client(base_url=self._url, headers={"Authorization": "Bearer " + token}, timeout=15)
        try:
            response = http.get("/api/state")
            if response.status_code == 401:
                http.close()
                return False
            state = response.raise_for_status().json()
            if not state["device"] or state["user"]["user_type"] != "client":
                http.close()
                return False
            outbox = Outbox(app_data() / "desktop.db", self._url, state["device"])
            catalog = Catalog.scan()
            log_catalog(catalog)
            if remember:
                self._cache.save(token)
            self._stop = threading.Event()
            self._current = token

            def run():
                with closing(http):
                    serve(http, catalog, outbox, self._stop, rescan=Catalog.scan)

            self._thread = threading.Thread(target=run)
            self._thread.start()
        except Exception:
            http.close()
            raise
        logging.info("设备 #%s 已上线", state["device"])
        return True

    def export_records(self, workflow):
        token = self._current

        def permitted():
            return token and self._current == token and self._window and self._trusted()

        if not permitted():
            return {"error": "请重新登录客户端"}
        try:
            return save_export(self._window, self._url, token, workflow, permitted)
        except (httpx.HTTPError, OSError, ValueError, KeyError, RuntimeError) as exc:
            logging.getLogger(__name__).warning("导出未完成 (%s)", type(exc).__name__)
            return {"error": "未能保存文件，请检查网络、磁盘空间和目录写入权限后重试"}

    def choose_folder(self):
        """Folder fields in task forms: the path is read later on this PC by the worker."""
        if not (self._window and self._trusted()):
            return {"error": "请在桌面客户端中选择文件夹"}
        try:
            from .record_export import choose_folder

            folder = choose_folder(self._window)
        except Exception as exc:  # the native dialog is optional; typing the path still works
            logging.getLogger(__name__).warning("文件夹选择不可用 (%s)", type(exc).__name__)
            return {"error": "无法打开文件夹选择框，请直接填写路径"}
        return {"cancelled": True} if folder is None else {"path": str(folder)}

    def open_data_dir(self):
        if not (self._window and self._trusted()):
            return {"error": "请在桌面客户端中打开"}
        from .diagnostics import open_folder

        try:
            return {"path": open_folder()}
        except OSError as exc:
            logging.getLogger(__name__).warning("无法打开数据目录 (%s)", type(exc).__name__)
            return {"error": "无法打开目录"}

    def export_logs(self):
        if not (self._window and self._trusted()):
            return {"error": "请在桌面客户端中导出"}
        from .diagnostics import export_logs
        from .record_export import choose_folder

        try:
            folder = choose_folder(self._window)
            if folder is None:
                return {"cancelled": True}
            return export_logs(folder)
        except OSError as exc:
            logging.getLogger(__name__).warning("日志导出失败 (%s)", type(exc).__name__)
            return {"error": "未能保存日志，请检查目录写入权限和磁盘空间"}

    def forget(self, token):
        with self._lock:
            if not self._trusted():
                return False
            try:
                self._cache.forget(token)
            finally:
                if self._current == token:
                    self.disconnect()
            return True

    def disconnect(self):
        with self._lock:
            self._stop.set()
            self._current = None
            if self._thread:
                self._thread.join(timeout=5)
            return not self._thread or not self._thread.is_alive()
