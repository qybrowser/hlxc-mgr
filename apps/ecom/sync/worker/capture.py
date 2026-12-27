"""Read the JSON a platform page loads for itself, instead of calling its APIs.

Direct calls need the page's signatures and anti-bot tokens and trip rate limits; the page's own
requests carry them. Pages are opened blank first so the very first response is captured too.
"""

import json
import re
import time
from contextlib import contextmanager

import httpx

from core.browser import BrowserStop
from core.cdp_driver import Driver

PAGE_SECONDS = 40


class Capture:
    def __init__(self, page, origin, pattern):
        self.d = Driver(page, origin)
        self.page = page
        self.pattern = re.compile(pattern)
        self.requests = {}  # requestId -> post body (parsed when JSON)
        self.finished = []
        self.used = set()
        page.on_event = self.event
        page.call("Network.enable")

    def event(self, e):
        method, p = e.get("method", ""), e.get("params", {})
        if method == "Network.requestWillBeSent" and self.pattern.search(p["request"]["url"]):
            body = p["request"].get("postData") or ""
            try:
                body = json.loads(body)
            except ValueError:
                pass
            self.requests[p["requestId"]] = body
        elif method == "Network.loadingFinished" and p["requestId"] in self.requests:
            self.finished.append(p["requestId"])
        elif not method.startswith("Network."):
            self.d.events.append(e)

    def fresh(self):
        """(request body, response JSON) pairs not returned before."""
        self.d.js("1")  # pump pending events
        out = []
        for rid in self.finished:
            if rid in self.used:
                continue
            self.used.add(rid)
            try:
                text = self.page.call("Network.getResponseBody", requestId=rid).get("body", "")
                out.append((self.requests[rid], json.loads(text)))
            except (BrowserStop, ValueError):
                continue
        return out

    def next(self, accept, message, seconds=PAGE_SECONDS):
        """Wait for the next response accept(request, response) approves; a slider pauses the clock."""
        until = time.monotonic() + seconds
        while True:
            for request, response in self.fresh():
                if accept(request, response):
                    return response
            if time.monotonic() - self.d.checked > 3:
                until += self.d.verification()
            if time.monotonic() > until:
                raise BrowserStop(message)
            time.sleep(0.5)


@contextmanager
def open_page(browser, url, origin, pattern):
    with browser.tab("about:blank") as page:
        cap = Capture(page, origin, pattern)
        page.call("Page.bringToFront")  # hidden tabs throttle their timers and may never load the list
        page.call("Page.navigate", url=url)
        yield cap


class Relay:
    """The server forwards to the 电商智能客服 service; its API key never reaches this PC."""

    STEPS = {"shop": "同步店铺", "products": "同步商品", "orders": "同步订单"}

    def __init__(self, channel):
        if not channel.get("base"):
            raise BrowserStop("缺少同步回调通道，请升级客户端")
        self.base, self.key = channel["base"], channel["key"]

    def post(self, step, **payload):
        try:
            response = httpx.post(self.base + "/" + step, json=payload, headers={"X-Run-Key": self.key},
                                  timeout=100, trust_env=False)
        except httpx.HTTPError:
            raise BrowserStop(f"{self.STEPS[step]}失败：服务端连接中断") from None
        if not response.is_success:
            try:
                detail = response.json().get("detail")
            except ValueError:
                detail = None
            raise BrowserStop(f"{self.STEPS[step]}失败：{detail if isinstance(detail, str) else response.status_code}")
        return response.json()
