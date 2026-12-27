"""Offline integration tests. No platform messages or live publishing."""

import hashlib
import json
import os
import time
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import tempfile
import unittest
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from server.db import browsers
from server.workflows.media import assets
from core.browser import BrowserStop
from tests.auth_support import application, admin_client, new_device


class PublishTests(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.enterContext(patch.object(assets, "ROOT", Path(root.name)))
        self.app = application("sqlite:///:memory:")
        self.db = self.app.state.db
        self.addCleanup(self.db.engine.dispose)
        self.c = admin_client(self.app)
        self.d, self.auth = new_device(self.c, "media")
        self.d2, self.other = new_device(self.c, "other")
        self.rev = self.app.state.catalog.capabilities["media.drafts"]
        self.accounts = []
        for platform in ("xiaohongshu", "douyin"):
            aid = self.post(
                "accounts",
                dict(platform=platform, external_id="test-1234", name=platform, device_id=self.d),
            )["id"]
            with self.db.begin() as conn:
                conn.execute(
                    browsers.insert().values(
                        platform=platform,
                        account_id=aid,
                        device_id=self.d,
                        kernel="chrome",
                        code=platform,
                        version="1",
                        desired="closed",
                    )
                )
            self.accounts.append(aid)
        self.raw = b"\xff\xd8\xfftest"
        self.asset = (
            self.c.post("/api/media/assets/jpg", content=self.raw).raise_for_status().json()["id"]
        )
        self.params = dict(
            online=True, submit=True, title="标题", body="正文", kind="图文", assets=[self.asset]
        )
        self.task = dict(
            workflow="media.drafts",
            name="稿件",
            revision=self.rev,
            params=self.params,
            accounts=self.accounts,
        )

    def post(self, path, body=None, headers=None, code=200):
        r = self.c.post("/api/" + path, json=body, headers=headers)
        self.assertEqual(r.status_code, code, r.text)
        if code == 200:
            return r.json()

    def claim(self):
        job = self.post("agent/claim", dict(capabilities={"media.drafts": self.rev}), self.auth)
        self.job = job
        self.headers = {
            **self.auth,
            "X-Run-Key": hashlib.sha256(("publish:" + job["lease"]).encode()).hexdigest(),
        }
        self.base = f"publish/{job['id']}/"
        return job

    def finish(self, status="", error=""):
        return self.post(
            f"agent/finish/{self.job['id']}",
            dict(lease=self.job["lease"], error=error, records=[{"状态": status}] if status else []),
            self.auth,
        )["status"]

    def test_edit_and_single_account_retry(self):
        tid = self.post("tasks", self.task)["id"]
        route = f"tasks/{tid}"
        self.post(route + "/edit", self.task, self.other, 403)
        self.post(route + "/run")
        self.post(route + "/edit", self.task, code=409)
        first = self.claim()
        self.assertEqual(self.finish(error="上传失败"), "failed")
        second = self.claim()
        self.post(self.base + "stage", dict(stage="reserve"), self.headers)
        self.assertEqual(self.finish("已提交审核"), "completed")
        self.post(f"runs/{second['id']}/retry", code=409)
        retry = f"runs/{first['id']}/retry"
        self.post(retry, headers=self.other, code=403)
        self.post(retry, headers=self.auth)
        self.post(retry, headers=self.auth, code=409)
        again = self.claim()
        self.assertEqual(again["inputs"]["source_run"], first["id"])
        self.assertEqual(again["params"], first["params"])
        self.assertEqual(again["account"], first["account"])
        self.assertEqual(self.finish(error="上传失败"), "failed")
        self.assertIsNone(
            self.post("agent/claim", dict(capabilities={"media.drafts": self.rev}), self.auth)
        )
        changed = dict(self.task, params=dict(self.params, title="改后"), accounts=[self.accounts[0]])
        self.post(route + "/edit", changed)
        self.post(f"runs/{again['id']}/retry", code=409)
        self.post(route + "/run")
        self.assertEqual(self.claim()["params"]["title"], "改后")
        rows = self.c.get("/api/records/media.drafts").json()
        self.assertEqual(len(rows), 3)
        self.assertTrue(all(r["data"]["标题"] == "标题" for r in rows))

    def test_files_and_receipt(self):
        self.assertEqual(self.c.post("/api/media/assets/jpg", content=b"bad").status_code, 422)
        tid = self.post("tasks", dict(self.task, accounts=self.accounts[:1]))["id"]
        self.post(f"tasks/{tid}/run")
        job = self.claim()
        file = "/api/" + self.base + self.asset
        self.assertEqual(self.c.get(file, headers=self.auth).status_code, 403)
        self.assertEqual(self.c.get(file, headers=self.headers).content, self.raw)
        self.assertEqual(
            self.c.get("/api/" + self.base + "b" * 32, headers=self.headers).status_code, 403
        )
        self.post(self.base + "stage", dict(stage="reserve"), self.headers)
        self.post(self.base + "stage", dict(stage="reserve"), self.headers, 409)
        self.assertEqual(self.finish(error="页面关闭"), "uncertain")
        self.post(f"runs/{job['id']}/retry", code=409)
        self.post(f"runs/{job['id']}/cancel")
        self.post(f"tasks/{tid}/run")
        self.claim()
        self.post(self.base + "stage", dict(stage="upload"), self.headers, 409)

    def test_article_and_preview(self):
        article = dict(self.params, kind="文本", assets=[], submit=False)
        self.post("tasks", dict(self.task, params=article), code=422)
        self.post("tasks", dict(self.task, params=dict(self.params, kind="视频")), code=422)
        self.post("tasks", dict(self.task, mode="interval"), code=422)
        article["assets"] = [self.asset]
        tid = self.post("tasks", dict(self.task, params=article))["id"]
        self.post(f"tasks/{tid}/run")
        self.claim()
        self.post(self.base + "stage", dict(stage="reserve"), self.headers, 403)
        self.assertEqual(self.finish("预览完成"), "completed")

    def test_shared_settings(self):
        later = (datetime.now() + timedelta(hours=3)).strftime("%Y-%m-%d %H:%M")
        draft = dict(self.params, submit=False, draft=True, scope="仅自己可见")
        self.post("tasks", dict(self.task, params=dict(draft, online=False)), code=422)
        self.post("tasks", dict(self.task, params=dict(draft, submit=True)), code=422)
        self.post("tasks", dict(self.task, params=dict(draft, schedule=later)), code=422)
        self.post("tasks", dict(self.task, params=dict(self.params, scope="所有人")), code=422)
        tid = self.post("tasks", dict(self.task, params=draft, accounts=self.accounts[:1]))["id"]
        self.post(f"tasks/{tid}/run")
        self.claim()
        self.post(self.base + "stage", dict(stage="reserve"), self.headers, 403)
        self.assertEqual(self.finish("已存草稿"), "completed")
        timed = dict(self.params, schedule=later, scope="好友可见")
        tid = self.post("tasks", dict(self.task, params=timed, accounts=self.accounts[:1]))["id"]
        self.post(f"tasks/{tid}/run")
        self.claim()
        self.post(self.base + "stage", dict(stage="reserve"), self.headers)
        self.assertEqual(self.finish("发布成功"), "completed")
        rows = {r["data"]["状态"]: r["data"] for r in self.c.get("/api/records/media.drafts").json()}
        self.assertEqual(rows["已存草稿"]["可见范围"], "仅自己可见")
        self.assertEqual(rows["发布成功"]["定时发布"], later)

    def test_schedule_window(self):
        from apps.media.drafts.worker.rules import scheduled

        now = datetime(2026, 12, 24, 10, 0)
        p = dict(submit=True, draft=False)
        self.assertIsNone(scheduled(dict(p, schedule=" "), {"douyin"}, now))
        self.assertEqual(scheduled(dict(p, schedule="2026-12-24 11:30"), {"xiaohongshu"}, now).hour, 11)
        for value, platforms in [
            ("2026-12-24 11:30", {"xiaohongshu", "douyin"}),  # douyin needs 2 hours
            ("2027-01-08 10:01", {"xiaohongshu"}),  # past 14 days
            ("2026-12-24T12:00", {"douyin"}),
            ("2026-02-30 12:00", {"douyin"}),
        ]:
            with self.assertRaises(ValueError, msg=value):
                scheduled(dict(p, schedule=value), platforms, now)
        with self.assertRaises(ValueError):
            scheduled(dict(p, draft=True, schedule="2026-12-25 12:00"), {"douyin"}, now)

    @contextmanager
    def chrome(self):
        """Headless Chrome and the fixture creator pages; yields (channel, origin, folder)."""
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            server = ThreadingHTTPServer(("127.0.0.1", 0), Creator)
            origin = "http://127.0.0.1:" + str(server.server_port)
            threading.Thread(target=server.serve_forever, daemon=True).start()
            proc = subprocess.Popen(
                [
                    os.environ["HLXC_TEST_CHROME"],
                    "--headless=new",
                    "--no-first-run",
                    "--disable-background-networking",
                    "--remote-debugging-port=0",
                    "--user-data-dir=" + folder,
                    "about:blank",
                ],
                stderr=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
            )
            try:
                address = Path(folder) / "DevToolsActivePort"
                for _ in range(120):
                    if address.exists():
                        break
                    time.sleep(0.1)
                yield dict(port=int(address.read_text().splitlines()[0])), origin, folder
            finally:
                server.shutdown()
                server.server_close()
                proc.terminate()
                proc.wait(timeout=10)

    def publish_locally(self, channel, platform, url, folder, **changes):
        from apps.media.drafts.worker import publisher
        from apps.media.drafts.worker.rules import content

        spec = self.app.state.catalog.modules["media.drafts"].spec
        photo = Path(folder) / "test.jpg"
        photo.write_bytes(self.raw)
        with (
            patch.dict(publisher.URLS, {platform: url}),
            patch.object(publisher, "identify", return_value=dict(external_id="test-1234")),
            patch.object(publisher, "listed", return_value=0),
        ):
            params = spec.validate_params(dict(self.params, **changes))
            stages = []
            receipt = publisher.publish(
                channel, dict(platform=platform, external_id="test-1234"), params, [str(photo)],
                content(params), stages.append,
            )
        return stages, receipt

    @unittest.skipUnless(os.getenv("HLXC_TEST_CHROME"), "Requires Chrome")
    def test_douyin_body_keeps_its_paragraphs(self):
        with self.chrome() as (channel, origin, folder):
            # Several paragraphs, a blank line and the topic line content() appends.
            stages, receipt = self.publish_locally(
                channel, "douyin", origin + "/post/image?dy=1", folder, body=DY_BODY, topics="通勤好物 保温杯"
            )
            self.assertEqual((stages, receipt["状态"]), (["reserve"], "已提交审核"))
            # One paragraph is typed as before.
            stages, receipt = self.publish_locally(channel, "douyin", origin + "/post/image?dy=1", folder)
            self.assertEqual(receipt["状态"], "已提交审核")
            # An editor that ignores Enter (every line run together) is stopped, never published.
            with self.assertRaisesRegex(BrowserStop, "分段"):
                self.publish_locally(
                    channel, "douyin", origin + "/post/image?dy=noenter", folder, body=DY_BODY, topics="通勤好物"
                )

    @unittest.skipUnless(os.getenv("HLXC_TEST_CHROME"), "Requires Chrome")
    def test_local_publish(self):
        with self.chrome() as (channel, origin, folder):
            spec = self.app.state.catalog.modules["media.drafts"].spec
            photo = Path(folder) / "test.jpg"
            photo.write_bytes(self.raw)
            from apps.media.drafts.worker import publisher

            for platform in ("douyin", "xiaohongshu"):
                with (
                    patch.dict(publisher.URLS, {platform: origin + "/post/image"}),
                    patch.object(publisher, "identify", return_value=dict(external_id="test-1234")),
                    patch.object(publisher, "listed", return_value=0),
                ):
                    params = spec.validate_params(self.params)
                    stages = []
                    receipt = publisher.publish(
                        channel,
                        dict(platform=platform, external_id="test-1234"),
                        params,
                        [str(photo)],
                        params["body"],
                        stages.append,
                    )
                    self.assertEqual(stages, ["reserve"])
                    self.assertEqual(receipt["状态"], "已提交审核")


DY_BODY = "保温杯怎么选？先看这4点。\n1. 看内胆：选316不锈钢。\n\n2. 看容量：通勤500ml够用。\n3. 买前多问一句。"
DY_LINES = [*DY_BODY.replace("\n\n", "\n").split("\n"), "#通勤好物 #保温杯"]

# Douyin's editor as observed 2026-12-27: .ace-line rows, "\n" in inserted text is dropped, Enter
# starts a row, and Enter while the #topic list is open picks a topic instead (Escape closes it).
DY_EDITOR = r"""<div class="editor-kit-container" contenteditable="true"><div class="ace-line"><br></div></div>
<script>
const ed = document.querySelector('.editor-kit-container'), mode = new URLSearchParams(location.search).get('dy')
let open = false
const row = () => ed.lastElementChild
// Rows come only from the Enter key itself; line breaks inside inserted text (execCommand) are dropped.
ed.addEventListener('keydown', (e) => {
  if (e.key === 'Escape') open = false
  if (e.key !== 'Enter') return
  e.preventDefault()
  if (mode === 'noenter') return
  if (open) { row().textContent = row().textContent.replace(/#[^\s#]*$/, '#已选话题'); open = false; return }
  const n = document.createElement('div'); n.className = 'ace-line'; n.innerHTML = '<br>'; ed.appendChild(n)
})
// execCommand('insertText') skips beforeinput and edits the DOM directly; the editor's model then
// rebuilds one row with the line breaks gone (run #99: one .ace-line, "…4点。1. 看内胆…").
ed.addEventListener('input', () => {
  const flat = ed.innerText.replace(/\n/g, '')
  ed.innerHTML = '<div class="ace-line"></div>'
  row().textContent = flat
  open = /#[^\s#]*$/.test(flat)
})
ed.addEventListener('beforeinput', (e) => {
  e.preventDefault()
  if (e.inputType === 'insertText' || e.inputType === 'insertCompositionText') {
    const d = (e.data || '').replace(/\n/g, '')
    if (row().querySelector('br')) row().textContent = ''
    row().textContent += d
    open = /#[^\s#]*$/.test(row().textContent)
  }
})
function wanted() {
  const rows = [...ed.querySelectorAll('.ace-line')].map((n) => n.textContent.trim()).filter(Boolean)
  return rows.length === 1 ? rows[0] === '正文' : JSON.stringify(rows) === JSON.stringify(%s)
}
</script>"""


class Creator(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        if "dy=" in self.path:
            html = """<!doctype html><meta charset="utf-8">
        <div class="tab-item">发布图文</div>
        <input type="file" accept=".jpg" multiple onchange="document.querySelector('output').textContent='已添加1张图片'"><output></output>
        <input placeholder="填写标题">""" + DY_EDITOR % json.dumps(DY_LINES, ensure_ascii=False) + """
        <label class="custom-switch-card">允许正文复制<input type="checkbox" checked></label>
        <div class="permission-card-select"><span class="d-select-description">公开可见</span></div>
        <label>公开<input type="checkbox" checked></label>
        <label>允许<input type="checkbox" checked></label>
        <label>立即发布<input type="checkbox" checked></label>
        <button onclick="if(document.querySelector('input[placeholder]').value==='标题'&&wanted())document.body.innerHTML='<h2>已提交审核</h2>'">发布</button>"""
            self.send_response(200)
            self.send_header("Content-Type", "text/html;charset=utf-8")
            self.end_headers()
            self.wfile.write(html.encode())
            return
        html = """<!doctype html><meta charset="utf-8">
        <div class="creator-tab">上传图文</div><div class="tab-item">发布图文</div>
        <input type="file" accept=".jpg" multiple onchange="document.querySelector('output').textContent='已添加1张图片 1/18'"><output></output>
        <input placeholder="填写标题">
        <div class="tiptap ProseMirror editor-kit-container" contenteditable="true"></div>
        <label class="custom-switch-card">允许正文复制<input type="checkbox" checked></label>
        <div class="permission-card-select"><span class="d-select-description">公开可见</span></div>
        <label>公开<input type="checkbox" checked></label>
        <label>允许<input type="checkbox" checked></label>
        <label>立即发布<input type="checkbox" checked></label>
        <xhs-publish-btn><button onclick="done()">发布</button></xhs-publish-btn>
        <script>function done(){
          if(document.querySelector('input[placeholder]').value==='标题'&&document.querySelector('[contenteditable]').innerText.trim()==='正文'){
           document.body.innerHTML='<h2>已提交审核</h2>'
          }
        }</script>"""
        self.send_response(200)
        self.send_header("Content-Type", "text/html;charset=utf-8")
        self.end_headers()
        self.wfile.write(html.encode())
