import json
import os
import subprocess
import tempfile
import threading
import time
import unittest
from contextlib import contextmanager
from hashlib import sha256
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch

from sqlalchemy import select

from apps.social.prospects.worker.main import Reader, run
from core.browser import BrowserStop
from apps.social.prospects.worker.sources import ORIGINS, sources
from server.db import browsers
from server.workflows.social import analysis
from server.workflows.social.storage import KEY, leads, posts
from tests.auth_support import admin_client, application, new_device


# A Xiaohongshu post with no comments (2026-12-27): only the .no-comments marker, which sits far
# beyond the first 4000 characters of page text when the post body is long.
BARE_POST = (
    '<div id="detail-title">保温杯推荐</div><div id="detail-desc">' + "正文" * 2500 + "</div>"
    '<div class="comments-el"><div class="no-comments"><span class="no-comments-text">这是一片荒地点击评论</span></div></div>'
)


class Fixture(BaseHTTPRequestHandler):
    notes = ["a" * 24]  # what the Xiaohongshu search lists
    explore = {"b" * 24: BARE_POST, "c" * 24: '<div id="detail-title">读不到评论区</div>'}

    def log_message(self, *args):
        pass

    def do_GET(self):
        note = self.path.split("?")[0].rsplit("/", 1)[-1]
        if self.path.startswith("/search_result"):
            body = "".join(
                '<section class="note-item"><a href="/explore/' + n + '?xsec_token=abc">post</a></section>'
                for n in self.notes
            )
        elif self.path.startswith("/explore/") and note in self.explore:
            body = self.explore[note]
        elif self.path.startswith("/search/"):
            body = '<div data-e2e="search-card-item"><a href="/video/12345">post</a></div>'
        elif self.path.startswith("/explore/"):
            body = '<div id="detail-title">公司注册</div><div class="comment-item"><a href="/user/profile/testuser">A</a><div class="content">多少钱</div></div>'
        else:
            body = '<h1>公司注册</h1><div data-e2e="user-info"><a href="/user/author"><img></a><a href="/user/author">作者</a></div><div data-e2e="comment-item"><a href="/user/testuser">B</a><div data-e2e="comment-content">多少钱</div></div>'
        data = ("<html><body>" + body + "</body></html>").encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


class ProspectTests(unittest.TestCase):
    def setUp(self):
        self.app = application("sqlite:///:memory:")
        self.db = self.app.state.db
        self.addCleanup(self.db.engine.dispose)
        self.http = admin_client(self.app)
        self.did, self.auth = new_device(self.http, "social")
        self.rev = self.app.state.catalog.capabilities[KEY]
        self.spec = self.app.state.catalog.modules[KEY].spec

    def test_validation(self):
        for value in [
            "https://www.douyin.com/video/123",
            "https://www.xiaohongshu.com.evil/explore/123",
            "http://localhost/",
            "https://www.xiaohongshu.com/",
        ]:
            with self.assertRaises(ValueError):
                sources(
                    self.spec.validate_params(dict(sources=value, source_type="作品链接")), "xiaohongshu"
                )
        with self.assertRaises(ValueError):
            sources(self.spec.validate_params(dict(sources="a\n" * 11)), "xiaohongshu")
        with self.assertRaises(ValueError):
            sources(self.spec.validate_params(dict(sources="公司注册")), "douyin")

    def test_screening(self):
        from server.workflows.social.storage import Comment

        params = self.spec.validate_params(dict(sources="公司注册"))
        item = Comment(uid="A", name="客户", content="多少钱")
        self.assertEqual(analysis.decide(params, item)[0], "intent")
        self.assertEqual(analysis.decide(dict(params, analysis="人工分析"), item)[0], "review")
        self.assertEqual(analysis.decide(dict(params, recent="7天内"), item)[0], "review")
        self.assertEqual(
            analysis.decide(dict(params, regions="上海"), item.model_copy(update=dict(region="江苏")))[0],
            "outside",
        )
        self.assertEqual(
            analysis.decide(params, item.model_copy(update=dict(content="接单多少钱")))[0], "excluded"
        )
        self.assertNotIn("abc", analysis.redact("微信:abc123, abc@example.com, https://abc.cn, @abc"))

    def start(self):
        aid = (
            self.http.post(
                "/api/accounts",
                json=dict(name="test", platform="douyin", device_id=self.did, external_id="MS4wLjAB-123"),
            )
            .raise_for_status()
            .json()["id"]
        )
        with self.db.begin() as conn:
            conn.execute(
                browsers.insert().values(
                    account_id=aid,
                    platform="douyin",
                    device_id=self.did,
                    code="one",
                    kernel="chrome",
                    version="1",
                    desired="closed",
                )
            )
        task = (
            self.http.post(
                "/api/tasks",
                json=dict(
                    name="test",
                    workflow=KEY,
                    revision=self.rev,
                    accounts=[aid],
                    params=dict(
                        platform="抖音",
                        sources="公司注册",
                        analysis="DeepSeek 智能分析",
                        product="工商注册",
                    ),
                ),
            )
            .raise_for_status()
            .json()
        )
        self.http.post(f"/api/tasks/{task['id']}/run").raise_for_status()
        self.job = self.http.post(
            "/api/agent/claim", headers=self.auth, json=dict(capabilities={KEY: self.rev})
        ).json()
        self.headers = {
            **self.auth,
            "X-Run-Key": sha256(("prospects:" + self.job["lease"]).encode()).hexdigest(),
        }
        self.path = f"/api/prospects/{self.job['id']}/collect"

    def test_intent(self):
        self.start()
        item = dict(uid="user-123", name="私密昵称", content="多少钱 13812345678")
        data = dict(
            post=dict(url=ORIGINS["douyin"] + "/video/123?token=xyz", title="公司注册"),
            items=[item, dict(item, content="接单"), dict(item, content="想问注册费")],
        )
        self.assertEqual(self.http.post(self.path, json=data, headers=self.auth).status_code, 403)
        response = Mock()
        answer = json.dumps(
            dict(items=[dict(i=0, intent=True, quote="多少钱"), dict(i=2, intent=True, quote="没有说过")])
        )
        response.json.return_value = dict(choices=[dict(message=dict(content=answer))])
        with (
            patch.object(analysis, "api_key", return_value="test"),
            patch.object(
                analysis.httpx.AsyncClient, "post", new=AsyncMock(return_value=response)
            ) as model,
        ):
            self.http.post(self.path, json=data, headers=self.headers).raise_for_status()
            body = str(model.call_args.kwargs["json"])
            for private in ("私密昵称", "13812345678", "user-123", "xyz"):
                self.assertNotIn(private, body)
        rows = self.http.get("/api/records/" + KEY).raise_for_status().json()
        self.assertCountEqual([r["data"]["status"] for r in rows], ["intent", "review", "excluded"])
        with self.db.begin() as conn:
            self.assertEqual(len(conn.execute(select(leads)).all()), 1)
            self.assertNotIn("?", conn.scalar(select(posts.c.data))["url"])
        first = next(r for r in rows if r["data"]["status"] == "intent")
        self.http.post(
            f"/api/prospects/{first['id']}/review", json=dict(status="excluded")
        ).raise_for_status()
        with patch.object(analysis, "api_key", return_value=None):
            self.http.post(self.path, json=data, headers=self.headers).raise_for_status()
        with self.db.begin() as conn:
            self.assertFalse(conn.scalar(select(leads.c.id)))
        rows = self.http.get("/api/records/" + KEY).json()
        self.assertEqual(len(rows), 3)
        self.assertTrue(next(r for r in rows if r["id"] == first["id"])["data"]["manual"])
        self.http.post(
            f"/api/agent/finish/{self.job['id']}",
            headers=self.auth,
            json=dict(lease=self.job["lease"], records=[], error=""),
        ).raise_for_status()
        self.assertEqual(self.http.post(self.path, json=data, headers=self.headers).status_code, 403)

    @contextmanager
    def chrome(self):
        """A headless Chrome serving the fixture pages; yields (channel, origin)."""
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            server = ThreadingHTTPServer(("127.0.0.1", 0), Fixture)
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
                yield dict(port=int(address.read_text().splitlines()[0])), origin
            finally:
                server.shutdown()
                server.server_close()
                proc.terminate()
                proc.wait(timeout=10)

    @unittest.skipUnless(os.getenv("HLXC_TEST_CHROME"), "Requires Chrome")
    def test_xiaohongshu_post_without_comments_counts_as_zero(self):
        with self.chrome() as (channel, origin), patch.dict(ORIGINS, {"xiaohongshu": origin}):
            params = self.spec.validate_params(dict(platform="小红书", sources="保温杯推荐", post_limit=2, comment_limit=5))
            out = []
            with patch.object(Fixture, "notes", ["b" * 24, "a" * 24]):
                run(Reader("xiaohongshu", channel, params), params, lambda **data: out.append(data))
            posts_read = [(d["post"]["title"], len(d["items"])) for d in out if "post" in d]
            self.assertEqual(posts_read, [("保温杯推荐", 0), ("公司注册", 1)])  # the next post is still read
            # A page that shows neither comments nor the no-comments marker is still a failure.
            with patch.object(Fixture, "notes", ["c" * 24]):
                with self.assertRaisesRegex(BrowserStop, "未将读取失败计为零评论"):
                    run(Reader("xiaohongshu", channel, params), params, lambda **data: None)

    @unittest.skipUnless(os.getenv("HLXC_TEST_CHROME"), "Requires Chrome")
    def test_two_sites(self):
        with self.chrome() as (channel, origin):
            for platform, name in [("douyin", "抖音"), ("xiaohongshu", "小红书")]:
                with patch.dict(ORIGINS, {platform: origin}):
                    params = self.spec.validate_params(
                        dict(platform=name, sources="公司注册", post_limit=1, comment_limit=1)
                    )
                    out = []
                    run(Reader(platform, channel, params), params, lambda **data: out.append(data))
                    self.assertEqual(out[-1]["post"]["title"], "公司注册")
                    self.assertEqual(out[-1]["items"][0]["content"], "多少钱")
                    self.assertNotIn("xsec_token", str(out))
                    if platform == "douyin":
                        self.assertEqual(out[-1]["post"]["author"], "作者")
