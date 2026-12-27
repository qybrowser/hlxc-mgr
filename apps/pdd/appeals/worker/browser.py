"""Merchant tabs owned by this run. Support direct links, popups and same-tab routing."""

import base64
import json
import time
from contextlib import ExitStack, contextmanager, suppress
from pathlib import Path
from urllib.parse import urlsplit

import websocket

from client.identities.pdd import ORIGIN, PROBE
from core.browser import Browser, BrowserStop, Page
from core.paths import app_data

from . import foreground

LIST = "/aftersales/customer_complain_appeal"
DETAIL = LIST + "/detail"
CHAT = "/mms-chat/search"
AFTER = "/aftersales-ssr/detail"
FORM = "/orders/appeals/negativeExperience"
POPUP_LINKS = {"first_order", "detail_after_sales", "detail_order_chat", "open_appeal"}
SCRIPTS = "\n".join(Path(__file__).with_name(f).read_text("utf8") for f in ("dom.js", "notices.js", "foreground.js", "actions.js"))


class OrderError(Exception):
    """A recoverable error on a single order before submission."""


def wait(operation, description, timeout=15, stable=0):
    end = time.monotonic() + timeout
    previous = since = None
    while time.monotonic() < end:
        value = operation()
        if value and not stable:
            return value
        if not value or previous != value:
            previous, since = value, time.monotonic()
        elif time.monotonic() - since >= stable:
            return value
        time.sleep(0.25)
    raise OrderError(description + "超时")


class MerchantPage(Page):
    def __init__(self, sock):
        super().__init__(sock, ORIGIN)
        self.destinations = set()
        self.driver = None
        self.progress = None

    def navigation(self, frame):
        path = urlsplit(frame["url"]).path.rstrip("/")
        if path in self.destinations:
            self.destinations.clear()
            self.loader = None
        super().navigation(frame)

    def location(self):
        url = self.evaluate("location.href")
        if not url or url == "about:blank":
            return ""
        if not url.startswith(ORIGIN + "/"):
            raise BrowserStop("商家页面跳转至其他站点")
        if urlsplit(url).path.startswith("/login"):
            self.manual_action("商家后台需要登录")
        return url

    def route(self):
        return urlsplit(self.location()).path.rstrip("/")

    def _open_link(self, expression):
        # The merchant's button calls window.open synchronously. Only grant activation
        # to the order-checked link click, never to form changes or submission.
        try:
            response = self.call("Runtime.evaluate", expression=expression, returnByValue=True, userGesture=True)
        except websocket.WebSocketException as exc:
            raise BrowserStop("打开关联页面时商家标签页失去连接") from exc
        if "exceptionDetails" in response:
            raise BrowserStop("商家页面内容已变化，打开关联页面失败")
        return response["result"].get("value")

    def command(self, target, action="query", **args):
        for _ in range(12):
            result = self._command(target, action, **args)
            if not result.get("notice"):
                return result
            time.sleep(.12)
        raise OrderError("右上角消息面板干扰操作，已停止")

    def _command(self, target, action, **args):
        payload = json.dumps(dict(target=target, action=action, args=args))
        expression = "(()=>{\n" + SCRIPTS + "\nreturn perform(" + payload + ")})()"
        if not self.remote and action == "click" and target in POPUP_LINKS and args.get("order"):
            result = self._open_link(expression)
        else:
            result = self.evaluate(expression)
        if not isinstance(result, dict):
            raise OrderError("无法识别商家页面")
        if result.get("stop") == "商家后台需要人工验证" and self.progress:
            self.progress("请在当前店铺窗口手动完成安全验证，最多等待 180 秒")
            deadline = time.monotonic() + 180
            while time.monotonic() < deadline:
                time.sleep(1)
                if not self.evaluate("(/拼多多安全验证|请完成安全验证|拖动滑块|访问过于频繁/).test(document.body?.innerText || '')"):
                    return {"found": False}
        if result.get("stop"):
            self.manual_action(result["stop"])
        if result.get("error"):
            raise OrderError(result["error"])
        return result

    def find(self, target, *, timeout=15, stable=0, **args):
        def locate():
            result = self.command(target, **args)
            return result if result.get("found") else None

        return wait(locate, "等待 " + target + " ", timeout, stable)

    def click(self, target, **args):
        self.find(target, **args)
        if self.driver:
            return foreground.act(self, target, args)
        if not self.command(target, "click", **args).get("found"):
            raise OrderError("点击前控件已变化 " + target)

    def fill(self, target, value):
        self.find(target)
        if self.driver:
            foreground.act(self, target, {}, text=value)
        elif not self.command(target, "fill", value=value).get("found"):
            raise OrderError("输入校验失败")
        wait(lambda: self.command(target).get("value") == value, "核对输入值", 4)

    def upload(self, image, **args):
        for attempt in range(2):
            self.find("arm_upload", **args)
            if not self.driver:
                self.command("upload_file", **args, image=image)
                return
            try:
                foreground.act(self, "upload", args, image=image)
                return
            except foreground.PickerNotSet:
                if attempt:
                    raise OrderError("文件选择框未确认凭证路径") from None
                self.progress("文件选择框未确认路径，复查附件数量后再选择一次")

    def check_shop(self, uid):
        identity = self.evaluate(PROBE)
        if not identity or identity.get("external_id") != uid:
            self.manual_action("无法确认当前店铺与任务一致")

    def capture(self, box):
        if self.remote:
            session, context = self.remote
            return session.call(
                "browsingContext.captureScreenshot",
                context=context,
                origin="document",
                format={"type": "image/jpeg", "quality": 0.9},
                clip=dict(type="box", **box),
            )["data"]
        return self.call(
            "Page.captureScreenshot",
            format="jpeg",
            quality=90,
            captureBeyondViewport=True,
            clip=dict(scale=1, **box),
        )["data"]


class Merchant(Browser):
    page_class = MerchantPage

    def __init__(self, channel, uid):
        super().__init__(channel["port"], channel["protocol"])
        self.uid = uid
        self.driver = channel.get("humaninput")
        self.progress = lambda message: None
        self.run_id = self.current_order = None
        self.saved = set()
        self.maximized = False

    def snapshot(self, page):
        if not self.run_id or self.current_order in self.saved:
            return
        with suppress(Exception):
            if page.remote:
                session, context = page.remote
                data = session.call("browsingContext.captureScreenshot", context=context,
                                    format={"type": "image/jpeg"})["data"]
            else:
                data = page.call("Page.captureScreenshot", format="jpeg", quality=86)["data"]
            folder = app_data() / "appeal-evidence"
            folder.mkdir(parents=True, exist_ok=True)
            tail = (self.current_order or "page")[-4:]
            path = folder / f"run-{self.run_id}-{tail}-{time.time_ns()}.jpg"
            path.write_bytes(base64.b64decode(data, validate=True))
            self.saved.add(self.current_order)

    @contextmanager
    def owned(self, page):
        page.resources = ExitStack()
        page.driver = self.driver
        page.progress = self.progress
        try:
            yield page
        except (BrowserStop, OrderError):
            if not page.keep_open:
                self.snapshot(page)
            raise
        finally:
            page.resources.close()
            if page.keep_open:
                with suppress(Exception):
                    page.evaluate("window[Symbol.for('hlxc.pdd.appeals.notices')]?.stop()")

    @contextmanager
    def visit(self, path, url=None):
        url = url or ORIGIN + path
        if not url.startswith(ORIGIN + "/") or urlsplit(url).path.rstrip("/") != path:
            raise BrowserStop("申诉链接与目标页面不符")
        with self.tab(url) as page, self.owned(page):
            if self.driver and not self.maximized and not page.remote:
                window = page.call("Browser.getWindowForTarget")
                if window["bounds"].get("windowState") != "maximized":
                    page.call("Browser.setWindowBounds", windowId=window["windowId"],
                              bounds={"windowState": "maximized"})
                self.maximized = True
            wait(lambda: page.route() == path, "打开商家页面")
            yield page

    def children(self, page):
        if page.remote:
            session, parent = page.remote
            return {
                t["context"]: t["url"]
                for t in session.call("browsingContext.getTree", maxDepth=0)["contexts"]
                if t.get("originalOpener") == parent
            }
        parent = page.call("Target.getTargetInfo")["targetInfo"]["targetId"]
        return {
            t["targetId"]: t["url"]
            for t in page.call("Target.getTargets")["targetInfos"]
            if t.get("type") == "page" and t.get("openerId") == parent
        }

    @contextmanager
    def child(self, ident):
        with ExitStack() as stack:
            if self.bidi:
                page = MerchantPage(None)
                page.remote = self.bidi, ident
                self.bidi.pages[ident] = page
                self.bidi.call(
                    "session.subscribe", events=["browsingContext.navigationStarted"], contexts=[ident]
                )
            else:
                sock = websocket.create_connection(
                    f"ws://127.0.0.1:{self.port}/devtools/page/{ident}", suppress_origin=True, timeout=15
                )
                stack.callback(sock.close, timeout=1)
                page = MerchantPage(sock)
                page.call("Page.enable")
            try:
                yield page
            finally:
                if self.bidi:
                    self.bidi.pages.pop(ident, None)
                if not page.keep_open:
                    try:
                        if self.bidi:
                            self.bidi.call("browsingContext.close", context=ident)
                        else:
                            self.close_target(ident)
                    except (OSError, BrowserStop):
                        pass

    def close_target(self, ident):
        self.open(self.endpoint + "close/" + ident, timeout=4).close()

    @contextmanager
    def follow(self, page, target, path, order):
        link = page.find(target, order=order).get("href")
        if link and link.startswith(ORIGIN + "/") and urlsplit(link).path.rstrip("/") == path:
            with self.visit(path, link) as destination:
                yield destination
            return
        before = set(self.children(page))
        page.destinations.add(path)
        page.click(target, order=order)

        def arrived():
            if page.route() == path:
                return "self"
            if path == FORM and page.command("dialog").get("found"):
                return "self"
            for ident, url in self.children(page).items():
                if (
                    ident not in before
                    and url.startswith(ORIGIN + "/")
                    and urlsplit(url).path.rstrip("/") == path
                ):
                    return ident
            return None

        ident = wait(arrived, "等待关联页面", 20)
        page.destinations.clear()
        if ident == "self":
            yield page
        else:
            with self.child(ident) as destination, self.owned(destination):
                if destination.route() != path:
                    raise BrowserStop("关联页面与目标不符")
                yield destination
