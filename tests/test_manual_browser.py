"""Browser ownership and navigation stops without visiting a website."""

import io
import json
import unittest
from contextlib import nullcontext
from unittest.mock import Mock, patch

from apps.boss.recruitment.worker.browser import Browser, BrowserStop, Page, CHECK

ORIGIN = "https://www.zhipin.com"
SEARCH = ORIGIN + "/web/geek/jobs"
DETAIL = ORIGIN + "/job_detail/abc.html"


class ManualActionTests(unittest.TestCase):
    def test_cdp_redirect_during_open_keeps_only_login_tab(self):
        browser = Browser(1)
        closed = []
        ids = iter(["search", "detail"])

        def request(req, timeout):
            if isinstance(req, str):
                closed.append(req.rsplit("/", 1)[1])
                return io.BytesIO()
            target = next(ids)
            return io.BytesIO(json.dumps(dict(id=target, webSocketDebuggerUrl="ws://localhost/"+target)).encode())

        browser.open = request
        ok = '{"id":1,"result":{}}'
        first, second = Mock(), Mock()
        first.recv.side_effect = [ok, '{"id":2,"result":{}}']
        frame = dict(url=ORIGIN+"/login?private=1", loaderId="two")
        second.recv.side_effect = [ok, json.dumps(dict(method="Page.frameNavigated", params=dict(frame=frame)))]
        with patch("core.browser.websocket.create_connection", side_effect=[first, second]):
            with self.assertRaisesRegex(BrowserStop, "登录页") as error:
                with browser.tab(SEARCH), browser.tab(DETAIL):
                    self.fail("Unexpected retry")
        self.assertNotIn("private", str(error.exception))
        self.assertEqual(closed, ["search"])
        self.assertEqual(second.send.call_count, 2)
        second.close.assert_called_once()

    def test_bidi_verification_keeps_only_affected_page(self):
        browser = Browser(1, "webdriver-bidi")
        session = Mock(pages={})
        browser.session = lambda: nullcontext(session)
        ids = iter(["search", "detail"])
        closed = []

        def call(method, **kwargs):
            if method == "browsingContext.create":
                return {"context": next(ids)}
            if method == "browsingContext.close":
                closed.append(kwargs["context"])

        session.call.side_effect = call
        session.evaluate.return_value = {"blocked": "网站要求验证或限制访问"}
        with self.assertRaisesRegex(BrowserStop, "验证"):
            with browser.tab(SEARCH), browser.tab(DETAIL) as detail:
                detail.wait("true", "timeout")
        self.assertEqual(closed, ["search"])
        self.assertEqual(session.pages, {})
        session.evaluate.assert_called_once()

    def test_repeat_or_off_site_does_not_leave_a_tab(self):
        for target in (DETAIL, "https://example.invalid/login"):
            page = Page(None)
            page.navigation(dict(url=DETAIL, loaderId="one"))
            with self.assertRaises(BrowserStop):
                page.navigation(dict(url=target, loaderId="two"))
            self.assertFalse(page.keep_open)

    def test_site_returns_to_same_job_without_an_extra_navigation(self):
        page = Page(None, DETAIL+"?from=list", "123")
        page.navigation(dict(url=ORIGIN + CHECK + "?private=1", loaderId="check"))
        def receive(method):
            self.assertEqual(method, "Page.getFrameTree")
            page.navigation(dict(url=DETAIL + "?source=site", loaderId="job"))
        page.call = Mock(side_effect=receive)
        page.evaluate = Mock(side_effect=[{"title":"Java"}, dict(url=DETAIL, logged=True, uid="123")])
        self.assertEqual(page.wait("true","timeout"), {"title":"Java"})
        page.call.assert_called_once_with("Page.getFrameTree")
        self.assertTrue(page.returned)
        self.assertFalse(page.keep_open)
        with self.assertRaisesRegex(BrowserStop, "重复导航"):
            page.navigation(dict(url=DETAIL,loaderId="again"))

    def test_boss_verification_under_passport_is_not_login(self):
        for target in (SEARCH, DETAIL):
            for after_check in (False, True):
                page = Page(None, target, "123")
                if after_check:
                    page.navigation(dict(url=ORIGIN+CHECK, loaderId="check"))
                with self.assertRaisesRegex(BrowserStop, "手动完成安全验证") as error:
                    page.navigation(dict(url=ORIGIN+"/web/passport/zp/verify.html?private=1", loaderId="verify"))
                self.assertTrue(page.keep_open)
                self.assertNotIn("登录页", str(error.exception))
                self.assertNotIn("private", str(error.exception))

    def test_search_scroll_passive_return_checks_query_and_account(self):
        url = SEARCH + "?query=&city=101010100&position=100301"
        returned = url + "&_security_check=site"
        page = Page(None, url, "123")
        page.search_filters = {"city":"北京", "position":"测试工程师"}
        page.navigation(dict(url=url, loaderId="initial"))
        page.navigation(dict(url=ORIGIN+CHECK, loaderId="check"))
        def receive(method):
            self.assertEqual(method, "Page.getFrameTree")
            page.navigation(dict(url=returned, loaderId="list"))
        page.call = Mock(side_effect=receive)
        page.evaluate = Mock(side_effect=[{"jobs":[]}, dict(url=returned,uid="123",city="北京",position=True)])
        self.assertEqual(page.wait("true","timeout"), {"jobs":[]})
        page.call.assert_called_once_with("Page.getFrameTree")
        self.assertTrue(page.returned)
        self.assertFalse(page.keep_open)
        self.assertEqual(page.loader, "list")
        with self.assertRaisesRegex(BrowserStop, "重复导航"):
            page.navigation(dict(url=ORIGIN+CHECK, loaderId="again"))
        self.assertTrue(page.keep_open)

    def test_search_return_rejects_changed_filter_or_account(self):
        url = SEARCH + "?city=101010100&position=100301"
        for changed in (url.replace("100301","100302"),url):
            page = Page(None, url, "123")
            page.navigation(dict(url=url, loaderId="initial"))
            page.navigation(dict(url=ORIGIN+CHECK, loaderId="check"))
            page.evaluate = Mock(side_effect=[True,dict(url=url,uid="999",position=True)])
            with self.assertRaisesRegex(BrowserStop, "搜索条件变化|账号与任务不一致"):
                page.navigation(dict(url=changed,loaderId="list"))
                page.wait("true","timeout")
            self.assertTrue(page.keep_open)

    def test_security_stop_and_account_guard(self):
        for target in (ORIGIN+CHECK, ORIGIN+"/login", ORIGIN+"/job_detail/other.html", "https://example.invalid/"):
            page = Page(None, DETAIL, "123")
            page.navigation(dict(url=ORIGIN+CHECK, loaderId="check"))
            with self.assertRaises(BrowserStop):
                page.navigation(dict(url=target, loaderId="two"))
        with patch("apps.boss.recruitment.worker.browser.time.monotonic",return_value=10) as clock:
            page = Page(None, DETAIL, "123")
            page.navigation(dict(url=ORIGIN+CHECK,loaderId="check"))
            clock.return_value=17
            with self.assertRaisesRegex(BrowserStop, "安全验证"):
                page.wait("true","timeout")
            self.assertTrue(page.keep_open)
        for logged, uid in [(False,"123"), (True,"999")]:
            page = Page(None, DETAIL, "123")
            page.navigation(dict(url=ORIGIN+CHECK,loaderId="check"))
            page.navigation(dict(url=DETAIL,loaderId="job"))
            page.evaluate = Mock(side_effect=[{"title":"Java"},dict(url=DETAIL,logged=logged,uid=uid)])
            with self.assertRaisesRegex(BrowserStop, "账号"):
                page.wait("true","timeout")
            self.assertTrue(page.keep_open)
