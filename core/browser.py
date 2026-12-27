"""Loopback-only CDP and WebDriver BiDi transports for owned browser instances."""

import json
import time
import urllib.request
from contextlib import contextmanager
from urllib.parse import urlsplit

import websocket


class BrowserStop(RuntimeError):
    pass


class Page:
    def __init__(self, sock, origin=None):
        self.sock = sock
        self.seq = 0
        self.loader = None
        self.origin = origin
        self.keep_open = False

    remote = None
    on_event = None

    def call(self, method, **params):
        if self.remote:
            session, context = self.remote
            if method == "Page.bringToFront":
                return session.call("browsingContext.activate", context=context)
            raise BrowserStop("Unsupported browser operation: " + method)
        self.seq += 1
        self.sock.send(json.dumps({"id": self.seq, "method": method, "params": params}))
        while True:
            event = json.loads(self.sock.recv())
            if self.on_event and "method" in event:
                self.on_event(event)
            if event.get("method") == "Page.frameNavigated":
                frame = event["params"]["frame"]
                if not frame.get("parentId") and frame.get("url") != "about:blank":
                    self.navigation(frame)
            if event.get("id") == self.seq:
                if event.get("error"):
                    raise BrowserStop("浏览器命令失败 " + method)
                return event["result"]

    def manual_action(self, reason):
        # Only retain the affected tab. A surrounding search tab must still close.
        self.keep_open = True
        raise BrowserStop(reason + "，已停止。请在保留的标签页手动处理后再运行")

    def navigation(self, frame):
        if not self.origin:
            return
        url = urlsplit(frame["url"])
        path = url.path.lower()
        if url.scheme + "://" + url.netloc != self.origin:
            raise BrowserStop("页面跳转到其他站点，已停止，请检查平台登录状态")
        if any(x in path for x in ("/login", "/passport")):
            self.manual_action("页面跳转到登录页")
        if any(x in path for x in ("/verify","/security","/safe/")):
            self.manual_action("页面要求安全验证")
        loader = frame["loaderId"]
        if self.loader and self.loader != loader:
            raise BrowserStop("页面发生重复导航，已停止，不会自动刷新")
        self.loader = loader

    def evaluate(self, expression):
        if self.remote:
            session, context = self.remote
            return session.evaluate(context, expression)
        try:
            resp = self.call("Runtime.evaluate", expression=expression, returnByValue=True, awaitPromise=True)
        except websocket.WebSocketException as exc:
            raise BrowserStop("采集标签页失去连接，已停止") from exc
        if "exceptionDetails" in resp:
            raise BrowserStop("页面内容已变化，读取失败")
        return resp["result"].get("value")


class Browser:
    page_class = Page

    def __init__(self, port, protocol="cdp"):
        self.protocol = protocol
        self.port = int(port)
        self.bidi = None
        self.endpoint = f"http://127.0.0.1:{int(port)}/json/"
        self.open = urllib.request.build_opener(urllib.request.ProxyHandler({})).open

    def make_page(self, sock, url):
        """Allow a workflow to bind a tab to its destination before navigation starts."""
        return self.page_class(sock)

    @contextmanager
    def tab(self, url):
        if self.protocol == "webdriver-bidi":
            with self.session() as session:
                context = session.call("browsingContext.create", type="tab")["context"]
                page = None
                try:
                    session.call(
                        "session.subscribe", events=["browsingContext.navigationStarted"], contexts=[context]
                    )
                    session.pages[context] = page = self.make_page(None, url)
                    page.remote = (session, context)
                    session.call("browsingContext.navigate", context=context, url=url, wait="interactive")
                    yield page
                finally:
                    session.pages.pop(context, None)
                    if page is None or not page.keep_open:
                        session.call("browsingContext.close", context=context)
            return
        try:
            with self.open(
                urllib.request.Request(self.endpoint + "new?about:blank", method="PUT"), timeout=5
            ) as r:
                target = json.load(r)
        except OSError as exc:
            raise BrowserStop("无法连接本机 Chromium，请检查客户端分配的调试端口") from exc
        sock = page = None
        try:
            endpoint = urlsplit(target["webSocketDebuggerUrl"])
            sock = websocket.create_connection(
                self.endpoint.replace("http:", "ws:").split("/json/")[0] + endpoint.path,
                suppress_origin=True,
                timeout=15,
            )
            page = self.make_page(sock, url)
            page.call("Page.enable")
            nav = page.call("Page.navigate", url=url)
            if nav.get("errorText"):
                raise BrowserStop("页面打开失败 " + nav["errorText"])
            yield page
        finally:
            if sock:
                sock.close(timeout=1)
            if page is None or not page.keep_open:
                try:
                    self.open(self.endpoint + "close/" + target["id"], timeout=4).close()
                except OSError:
                    pass

    @contextmanager
    def session(self):
        if self.bidi:
            yield self.bidi
            return
        sock = websocket.create_connection(
            f"ws://127.0.0.1:{self.port}/session", suppress_origin=True, timeout=15
        )
        session = BiDi(sock)
        try:
            session.call("session.new", capabilities={"alwaysMatch": {}})
            self.bidi = session
            yield session
        finally:
            if self.bidi:
                self.bidi = None
                try:
                    session.call("session.end")
                except Exception:
                    pass
            sock.close(timeout=1)

    def inspect(self, origin, expression, *, path=None):
        """Read the most recent matching tab. Never navigate or reload during polling."""
        def matches(url):
            return url.startswith(origin + "/") and (path is None or urlsplit(url).path == path)

        if self.protocol == "webdriver-bidi":
            with self.session() as session:
                tabs = session.call("browsingContext.getTree", maxDepth=0)["contexts"]
                for tab in reversed(tabs):
                    if matches(tab["url"]):
                        return session.evaluate(tab["context"], expression) if expression else None
                return None
        with self.open(self.endpoint + "list", timeout=4) as response:
            tabs = json.load(response)
        for tab in tabs:
            if tab["type"] == "page" and matches(tab["url"]) and expression:
                path = urlsplit(tab["webSocketDebuggerUrl"]).path
                for attempt in range(2):
                    sock = websocket.create_connection(
                        f"ws://127.0.0.1:{self.port}" + path, suppress_origin=True, timeout=8
                    )
                    try:
                        return Page(sock).evaluate(expression)
                    except BrowserStop:
                        # Chromium freezes long-hidden tabs and a frozen page never answers. Activating it
                        # from the browser side wakes it; callers bring their own tab back afterwards.
                        if attempt:
                            raise
                        self.open(self.endpoint + "activate/" + tab["id"], timeout=4).close()
                        time.sleep(2)
                    finally:
                        sock.close(timeout=1)
        return None


class BiDi:
    def __init__(self, sock):
        self.sock = sock
        self.seq = 0
        self.pages = {}

    def call(self, method, **params):
        self.seq += 1
        self.sock.send(json.dumps(dict(id=self.seq, method=method, params=params)))
        while True:
            event = json.loads(self.sock.recv())
            if event.get("method") == "browsingContext.navigationStarted":
                p = event["params"]
                page = self.pages.get(p["context"])
                if page and p["url"] != "about:blank":
                    page.navigation(dict(url=p["url"], loaderId=p["navigation"]))
            if event.get("id") == self.seq:
                if event.get("error"):
                    raise BrowserStop("Firefox 命令失败 " + method + " " + event["error"])
                return event["result"]

    def evaluate(self, context, expression):
        res = self.call(
            "script.evaluate", expression=expression, target={"context": context}, awaitPromise=True
        )
        if res["type"] != "success":
            raise BrowserStop("Firefox 读取页面失败")
        return self.unpack(res["result"])

    @classmethod
    def unpack(cls, result):
        value = result.get("value")
        if result["type"] == "object":
            return {key: cls.unpack(item) for key, item in (value or []) if isinstance(key, str)}
        if result["type"] == "array":
            return [cls.unpack(item) for item in (value or [])]
        return value
