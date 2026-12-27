import json
import time
from pathlib import Path
from urllib.parse import urlsplit

import httpx

from core.browser import Browser, BrowserStop, Page
from .comments import Comments
from .sources import ORIGINS, parse_link, sources

READ = Path(__file__).with_name("read.js").read_text("utf8").strip().strip(";")
ALIASES = {
    "最新": ["最新发布", "最新排序"],
    "一天内": ["一天以内", "最近一天"],
    "最多点赞": ["点赞最多"],
    "最多评论": ["评论最多"],
    "最多收藏": ["收藏最多"],
}


class Reader(Browser):
    def __init__(self, platform, channel, params):
        super().__init__(channel["port"], channel.get("protocol", "cdp"))
        self.platform = platform
        self.params = params
        self.xhs = platform == "xiaohongshu"

    def make_page(self, sock, url):
        page = Page(sock, ORIGINS[self.platform])
        page.work, _ = parse_link(self.platform, url)
        page.comments = Comments(page, self.xhs, page.work)
        if sock and page.work:
            page.on_event = page.comments.receive
            page.call("Network.enable")
        return page

    def read(self, page, action, option=None):
        payload = dict(
            action=action, id=page.work, xhs=self.xhs, limit=self.params["comment_limit"], option=option
        )
        data = page.evaluate("(" + READ + ")(" + json.dumps(payload) + ")")
        if data.get("halt"):
            page.manual_action(data["halt"])
        return data

    def search(self, url):
        cap = self.params["post_limit"]
        found = {}
        with self.tab(url) as page:
            for _ in range(24):
                data = self.read(page, "links")
                if data["links"] or data["empty"]:
                    break
                time.sleep(0.5)
            else:
                raise BrowserStop("未识别到搜索结果，请检查登录状态及搜索页面")
            for field in ("sort", "kind", "published", "scope", "location", "duration"):
                choice = self.params[field]
                if choice in ("不限", "综合"):
                    continue
                options = [choice, *ALIASES.get(choice, [])]
                if not self.read(page, "filter", options)["found"]:
                    time.sleep(0.6)
                    if not self.read(page, "filter", options)["found"]:
                        raise BrowserStop("未找到平台筛选项「" + choice + "」，已停止")
                time.sleep(1.5)
            idle = 0
            for _ in range(25):
                before = len(found)
                for link in self.read(page, "links")["links"]:
                    try:
                        key, href = parse_link(self.platform, link, discovered=True)
                    except ValueError:
                        continue
                    if key:
                        found.setdefault(key, href)
                    if len(found) >= cap:
                        return found
                idle = idle + 1 if before == len(found) else 0
                if idle >= 3:
                    break
                self.read(page, "more")
                time.sleep(1)
        if not found and not data["empty"]:
            raise BrowserStop("未识别到平台作品链接")
        return found

    def detail(self, url, source):
        limit = self.params["comment_limit"]
        results = {}
        with self.tab(url) as page:
            idle = 0
            for step in range(60):
                data = self.read(page, "detail")
                if data.get("invalid"):
                    if step > 5:
                        raise BrowserStop("未进入指定作品，可能已下架或链接失效")
                    time.sleep(0.5)
                    continue
                post = dict(
                    data["post"],
                    url=urlsplit(url)._replace(query="", fragment="").geturl(),
                    source=source,
                )
                old = len(results)
                for item in page.comments.drain(limit - len(results)):
                    results[item["cid"] or (item["uid"], item["content"])] = item
                for item in data["items"]:
                    if len(results) >= limit:
                        break
                    results.setdefault(item["cid"] or (item["uid"], item["content"]), item)
                if post["title"] and (results or data["empty"]):
                    idle = idle + 1 if old == len(results) else 0
                    if not post["author"] and step < 9:
                        time.sleep(0.5)
                        continue
                    if len(results) >= limit or idle >= 4 or data["end"] or data["empty"]:
                        return post, list(results.values())
                if step == 4 and not self.xhs and not results:
                    self.read(page, "open")
                if step >= 4 and (results or step == 6):
                    self.read(page, "scroll")
                if step >= 22 and (not results or not post["title"]):
                    break
                time.sleep(0.7)
        raise BrowserStop("未识别到作品正文或评论区，请检查平台页面，未将读取失败计为零评论")


def run(reader, params, send):
    seen = set()
    for i, (work, url, source) in enumerate(sources(params, reader.platform), 1):
        send(message=f"第 {i} 个来源 · 正在读取作品")
        links = {work: url} if work else reader.search(url)
        for key, href in links.items():
            if key in seen:
                continue
            seen.add(key)
            send(message=f"第 {i} 个来源 · 正在读取第 {len(seen)} 篇作品及评论")
            post, items = reader.detail(href, source)
            for start in range(0, max(1, len(items)), 20):
                send(post=post, items=items[start : start + 20])
    return []


def execute(job):
    channel = job["channel"]
    params = job["params"]
    reader = Reader(job["account"]["platform"], channel, params)
    with httpx.Client(headers={"X-Run-Key": channel["key"]}, trust_env=False, timeout=25) as http:

        def send(**payload):
            try:
                response = http.post(channel["base"] + "/collect", json=payload)
            except httpx.HTTPError:
                raise BrowserStop("拓客数据回传中断，请核对业务记录") from None
            if not response.is_success:
                raise BrowserStop(f"拓客数据保存失败（{response.status_code}），请检查服务端日志")

        return run(reader, params, send)
