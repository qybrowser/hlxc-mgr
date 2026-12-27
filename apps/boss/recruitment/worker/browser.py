import time
from contextlib import contextmanager
from urllib.parse import parse_qs, urlsplit

from websocket import WebSocketTimeoutException

from client.identities.boss import PROBE
from core.browser import Browser as Transport
from core.browser import BrowserStop
from core.browser import Page as BasePage

ORIGIN = "https://www.zhipin.com"
SEARCH = "/web/geek/jobs"
CHECK = "/web/passport/zp/security.html"
RETURN_TIMEOUT = 6


class DetailTimeout(BrowserStop):
    """A single stalled detail tab can be discarded without retrying navigation."""


def search_params(url):
    params = parse_qs(urlsplit(url).query, keep_blank_values=True)
    params.pop("_security_check", None)
    return params


class Page(BasePage):
    def __init__(self, sock, target="", account=""):
        super().__init__(sock, ORIGIN)
        self.target = urlsplit(target).path
        self.account = account
        self.query = search_params(target) if self.target == SEARCH else {}
        self.search_filters = {}
        self.check_until = None
        self.returned = False

    def call(self, method, **params):
        # Page.navigate can take longer than the transport's default 15 s.
        # Wait for this command once. Never send another navigate on timeout.
        slow = method == "Page.navigate" and self.sock is not None
        if slow:
            previous = self.sock.gettimeout()
            self.sock.settimeout(40)
        try:
            return super().call(method, **params)
        except WebSocketTimeoutException as exc:
            if self.check_until is not None:
                self.manual_action("安全检查期间浏览器连接超时")
            if self.target.startswith("/job_detail/") and method in ("Page.navigate", "Runtime.evaluate"):
                raise DetailTimeout("职位详情页连接超时") from exc
            raise BrowserStop(f"浏览器等待 {method} 响应超时") from exc
        finally:
            if slow:
                self.sock.settimeout(previous)

    def navigation(self, frame):
        url = urlsplit(frame["url"])
        if url.scheme + "://" + url.netloc != ORIGIN:
            return super().navigation(frame)
        # The interactive verification page also lives under /passport/.
        # Classify it before the shared login check and retain it for the user.
        if url.path.lower().startswith("/web/passport/zp/verify"):
            self.manual_action("BOSS 要求手动完成安全验证")
        if url.path == CHECK:
            # Some new tabs first commit this page. The site may replace it itself.
            # Never submit, reload or navigate away from a security prompt.
            if self.check_until is not None or self.returned or (self.loader and self.target != SEARCH):
                self.manual_action("安全检查页发生重复导航")
            if self.target != SEARCH and not self.target.startswith("/job_detail/"):
                self.manual_action("页面要求安全验证")
            if not self.account or self.remote:
                self.manual_action("页面要求安全验证")
            self.check_until = time.monotonic() + RETURN_TIMEOUT
            return
        if self.check_until is not None:
            if time.monotonic() >= self.check_until:
                self.manual_action("安全检查页未及时返回原页面")
            if url.path != self.target:
                if "/login" in url.path.lower():
                    self.manual_action("页面跳转到登录页")
                self.manual_action("安全检查后未返回原职位")
            if self.target == SEARCH:
                if search_params(frame["url"]) != self.query:
                    self.manual_action("安全检查后搜索条件变化")
                # A site-initiated return replaces the document. Permit this one loader only.
                self.loader = None
            self.check_until = None
            self.returned = True
        return super().navigation(frame)

    def confirm_search(self):
        # Recheck the rendered filters and identity, including after an in-page URL change.
        data = self.evaluate("""(() => ({
            url: location.href,
            uid: (""" + PROBE + """)?.external_id,
            city: document.querySelector('.cur-city-label')?.innerText.trim(),
            position: !!document.querySelector('.condition-position-select.is-select')
        }))()""") or {}
        url = data.get("url", "")
        if (not url.startswith(ORIGIN + SEARCH + "?") or search_params(url) != self.query):
            self.manual_action("返回的搜索地址或条件不一致")
        if data.get("uid") and data["uid"] != self.account:
            self.manual_action("返回搜索页的登录账号与任务不一致")
        filters = self.search_filters
        if filters.keys() - {"city", "position"}:
            self.manual_action("搜索页返回后无法确认额外筛选条件")
        return bool(data.get("uid") and (not filters.get("city") or data.get("city") == filters["city"])
                    and (not self.query.get("position") or data.get("position")))

    def confirm_return(self):
        identity = self.evaluate("""(() => ({
            url: location.origin + location.pathname,
            logged: window._PAGE?.isLogin === true,
            uid: String(window._PAGE?.uid || '')
        }))()""")
        if not identity or identity.get("url") != ORIGIN + self.target:
            self.manual_action("返回的职位地址不一致")
        if not identity.get("logged") or identity.get("uid") != self.account:
            self.manual_action("无法确认返回详情页的登录账号与任务一致")

    def wait(self, expression, reason, seconds=40, *, timeout_error=BrowserStop):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            if self.check_until is not None:
                if time.monotonic() >= self.check_until:
                    self.manual_action("网站需要安全验证，未自动返回原职位")
                # Only drain top-frame events. No page script or input during the wait.
                self.call("Page.getFrameTree")
                if self.check_until is not None:
                    time.sleep(0.2)
                continue
            was_returned = self.returned
            res = self.evaluate(
                """(() => {
              const path = location.pathname.toLowerCase();
              if (['/verify','/security','/safe/'].some(key => path.includes(key)))
                return {blocked:"页面要求安全验证"};
              if (['/login','/passport'].some(key => path.includes(key)))
                return {blocked:"页面跳转到登录页"};
              const body = document.body?.innerText || "";
              if (/(请完成验证|安全验证|访问异常|访问过于频繁|拖动滑块)/.test(body.slice(0,500)))
                return {blocked:"网站要求验证或限制访问"};
              if (/(请先登录|扫码登录后)/.test(body.slice(0,500)))
                return {blocked:"网站要求登录"};
              return ("""
                + expression
                + """)
            })()"""
            )
            # A frame event may have arrived during Runtime.evaluate.
            if self.check_until is not None or was_returned != self.returned:
                continue
            if isinstance(res, dict) and res.get("blocked"):
                self.manual_action(res["blocked"])
            if res:
                if self.returned and self.target == SEARCH:
                    if not self.confirm_search():
                        time.sleep(0.25)
                        continue
                elif self.returned:
                    self.confirm_return()
                return res
            time.sleep(0.5)
        if self.check_until is not None or (self.target == SEARCH and self.returned and timeout_error is BrowserStop):
            self.manual_action("未能确认原页面、登录账号与筛选条件已恢复")
        raise timeout_error(reason + "（等待超时，未刷新）")


class Browser(Transport):
    def __init__(self, port, protocol="cdp", account=""):
        super().__init__(port, protocol)
        self.account = account

    def make_page(self, sock, url):
        return Page(sock, url, self.account)

    @contextmanager
    def tab(self, url):
        if not url.startswith(ORIGIN + "/"):
            raise ValueError("Only BOSS job pages are allowed")
        with super().tab(url) as page:
            yield page
