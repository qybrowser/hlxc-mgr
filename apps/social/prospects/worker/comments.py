"""Read only comment lists already loaded by the current work page in Chromium."""

import base64
import json
import re
from urllib.parse import parse_qs, urlsplit

from core.browser import BrowserStop


class Comments:
    def __init__(self, page, xhs, work):
        self.page, self.xhs, self.work = page, xhs, work
        self.pending = set()
        self.ready = []

    def receive(self, event):
        p = event.get("params", {})
        request = p.get("requestId")
        if event["method"] == "Network.responseReceived":
            url = urlsplit(p["response"]["url"])
            host, path, key = (
                ("xiaohongshu.com", "/api/sns/web/v2/comment/page", "note_id")
                if self.xhs
                else ("douyin.com", "/aweme/v1/web/comment/list", "aweme_id")
            )
            if (
                url.scheme == "https"
                and (url.hostname or "").endswith("." + host)
                and url.path.rstrip("/") == path
                and parse_qs(url.query).get(key) == [self.work]
            ):
                self.pending.add(request)
        elif request in self.pending and event["method"] in (
            "Network.loadingFinished",
            "Network.loadingFailed",
        ):
            self.pending.remove(request)
            if event["method"] == "Network.loadingFinished" and p.get("encodedDataLength", 0) < 3000000:
                self.ready.append(request)

    def drain(self, limit):
        while self.ready and limit > 0:
            try:
                msg = self.page.call("Network.getResponseBody", requestId=self.ready.pop(0))
            except BrowserStop as exc:
                if "Network.getResponseBody" in str(exc):
                    continue
                raise
            try:
                raw = json.loads(
                    base64.b64decode(msg["body"]) if msg.get("base64Encoded") else msg["body"]
                )
                data = raw["data"] if self.xhs else raw
                for row in data["comments"] or []:
                    if limit <= 0:
                        return
                    user = row.get("user_info" if self.xhs else "user") or {}
                    uid = str(user.get("user_id" if self.xhs else "sec_uid") or "")
                    content = str(row.get("content" if self.xhs else "text") or "").strip()
                    if not re.fullmatch(r"[\w-]{1,150}", uid, re.ASCII) or not content:
                        continue
                    stamp = int(row.get("create_time") or 0)
                    if stamp > 9999999999:
                        stamp //= 1000
                    cid = str(row.get("id" if self.xhs else "cid") or "")
                    yield dict(
                        uid=uid,
                        cid=cid if re.fullmatch(r"[\w-]{1,120}", cid) else "",
                        name=str(user.get("nickname") or "")[:120],
                        content=content[:2500],
                        region=str(row.get("ip_location") or row.get("ip_label") or "")[:60],
                        timestamp=stamp,
                    )
                    limit -= 1
            except (ValueError, TypeError, KeyError, AttributeError):
                continue
