import logging
import os
from datetime import date, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from client.execution.runner import run
from core.browser import Page, BrowserStop
from core.catalog import Catalog
from core.logging_setup import AppLog
from core.paths import app_data
from core.results import summary
from tools.modules import scaffold, pack, install


class Operations(TestCase):
    def test_log_rollover_and_redaction(self):
        with TemporaryDirectory() as root, patch.dict(os.environ, APPDATA=root):
            directory = app_data() / "logs"
            self.assertEqual(directory, Path(root) / "hlxc_mgr" / "logs")
            day = [date.today()]
            handler = AppLog(directory, "client", limit=50, today=lambda: day[0])
            logger = logging.Logger("test")
            logger.addHandler(handler)
            logger.warning("Bearer private-session https://example.invalid/?q=abc --token=example-secret")
            logger.error("password: private-password")
            logs = list(directory.glob("client*.log"))
            self.assertEqual(len(logs), 2)
            combined = "".join(f.read_text("utf8") for f in logs)
            for secret in ("example-secret", "private-session", "?q=abc", "private-password"):
                self.assertNotIn(secret, combined)
            day[0] += timedelta(days=8)
            logger.error("current")
            self.assertEqual(list(directory.glob("client*.log")), [handler.path])

    def test_historic_browser_stop(self):
        old = '已保存 4 条 · self.evaluate( ^^^^^ File "D:/core/browser.py", line 61\ncore.browser.BrowserStop: 页面跳转至登录、验证或其他站点，已停止\r\n'
        self.assertEqual(
            summary(old), "已保存 4 条 · 页面跳转，采集已停止。请在浏览器检查登录或验证提示后再运行。"
        )
        self.assertNotIn("File", summary('File "abc", line 20\nOSError'))
        page = Page(None, "https://www.zhipin.com")
        for url, expected in (
            ("https://example.invalid/path", "其他站点"),
            ("https://www.zhipin.com/login", "登录页"),
            ("https://www.zhipin.com/web/user/safe/verify", "安全验证"),
        ):
            with self.assertRaisesRegex(BrowserStop, expected):
                page.navigation({"url": url, "loaderId": "a"})

    def test_new_template_roundtrip(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            apps = root / "apps"
            key = "boss.sample"
            scaffold(key, "演示", apps)
            with self.assertRaises(FileExistsError):
                scaffold(key, "重复", apps)
            archive = pack(key, root / "output", apps)
            install(archive, root / "device", root / "backups")
            mod = Catalog.scan(root / "device").modules[key]
            self.assertEqual(mod.revision, Catalog.scan(apps).modules[key].revision)
            job = {
                "revision": mod.revision,
                "workflow": key,
                "params": mod.spec.validate_params({"keyword": "test"}),
            }
            self.assertEqual(run(mod, job), [{"keyword": "test"}])
