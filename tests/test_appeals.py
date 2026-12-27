"""Offline end-to-end merchant workflow. No merchant or AI network requests."""

import json
import os
import subprocess
import tempfile
import threading
import time
import unittest
from hashlib import sha256
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch

import httpx
from sqlalchemy import select

from apps.pdd.appeals.worker import browser as bridge
from apps.pdd.appeals.worker import evidence
from apps.pdd.appeals.worker.main import run
from server.db import browsers
from server.workflows.pdd import draft
from server.workflows.pdd.appeals import KEY, orders
from tests.auth_support import admin_client, application, new_device

ORDER = "251221-12345678901234"
EMPTY = dict(
    evidence=dict(reasons=["其他"], chat_empty=True, chat_messages=[], compensation_reason="运费"),
    pictures=1,
)


class AppealTests(unittest.TestCase):
    def setUp(self):
        self.app = application("sqlite:///:memory:")
        self.db = self.app.state.db
        self.addCleanup(self.db.engine.dispose)
        self.http = admin_client(self.app)
        self.did, self.auth = new_device(self.http, "seller")
        self.aid = (
            self.http.post(
                "/api/accounts",
                json=dict(name="测试店", platform="pdd", device_id=self.did, external_id="1234"),
            )
            .raise_for_status()
            .json()["id"]
        )
        with self.db.begin() as conn:
            conn.execute(
                browsers.insert().values(
                    account_id=self.aid,
                    platform="pdd",
                    device_id=self.did,
                    code="one",
                    kernel="chrome",
                    version="1",
                    desired="closed",
                )
            )
        self.rev = self.app.state.catalog.capabilities[KEY]

    def start(self, mode="仅生成预览"):
        task = (
            self.http.post(
                "/api/tasks",
                json=dict(
                    name="test",
                    workflow=KEY,
                    revision=self.rev,
                    accounts=[self.aid],
                    params=dict(mode=mode, order_limit=1),
                ),
            )
            .raise_for_status()
            .json()
        )
        self.http.post(f"/api/tasks/{task['id']}/run").raise_for_status()
        self.job = self.http.post(
            "/api/agent/claim", headers=self.auth, json=dict(capabilities={KEY: self.rev})
        ).json()
        key = sha256(("pddappeals:" + self.job["lease"]).encode()).hexdigest()
        self.headers = {**self.auth, "X-Run-Key": key}
        self.base = f"/api/pddappeals/{self.job['id']}/"

    def send(self, action, **payload):
        return (
            self.http.post(self.base + action, headers=self.headers, json=payload).raise_for_status().json()
        )

    def finish(self, records=None, error=""):
        return (
            self.http.post(
                f"/api/agent/finish/{self.job['id']}",
                headers=self.auth,
                json=dict(lease=self.job["lease"], records=records or [], error=error),
            )
            .raise_for_status()
            .json()
        )

    def test_only_order_popup_clicks_request_activation(self):
        page = bridge.MerchantPage(None)
        page.call = Mock(return_value={"result": {"value": {"found": True}}})
        for target in ("first_order", "detail_after_sales", "detail_order_chat", "open_appeal"):
            page.command(target, order=ORDER)
            self.assertNotIn("userGesture", page.call.call_args.kwargs)
            page.command(target, "click", order=ORDER)
            self.assertTrue(page.call.call_args.kwargs["userGesture"])
        for target in ("submit", "confirm", "eligible", "open_reasons"):
            page.command(target, "click", order=ORDER)
            self.assertNotIn("userGesture", page.call.call_args.kwargs)

    def test_no_submission_in_preview_and_no_replay_after_disconnect(self):
        self.start()
        self.assertEqual(
            self.http.post(self.base + "begin", headers=self.auth, json=dict(order=ORDER)).status_code, 403
        )
        self.send("begin", order=ORDER)
        self.assertEqual(self.send("draft", order=ORDER, **EMPTY)["draft"]["reason"], "其他")
        self.assertEqual(
            self.http.post(self.base + "prepare", headers=self.headers, json=dict(order=ORDER)).status_code,
            409,
        )
        self.finish()
        self.start("自动提交申诉")
        self.assertTrue(self.send("begin", order=ORDER)["open"])
        self.send("draft", order=ORDER, **EMPTY)
        self.send("prepare", order=ORDER)
        self.finish(error="断线")
        self.start("自动提交申诉")
        self.assertFalse(self.send("begin", order=ORDER)["open"])
        self.finish()
        self.start("同步申诉结果")
        self.assertEqual(self.send("pending")["orders"], [ORDER])
        self.send("sync", order=ORDER, status="passed", message="申诉通过")
        self.finish()
        with self.db.begin() as conn:
            self.assertEqual(
                list(conn.scalars(select(orders.c.status).order_by(orders.c.id))), ["preview", "passed"]
            )
        _, other = new_device(self.http, "other")
        self.assertEqual(self.http.get("/api/records/" + KEY, headers=other).json(), [])

    def test_pinned_retry_and_exclusion(self):
        self.start("自动提交申诉")
        self.send("begin", order=ORDER)
        self.send("result", order=ORDER, status="failed", message="上传前失败")
        self.finish(error="上传前失败")
        retry = f"/api/pdd-appeals/retry/{self.job['id']}"
        _, other = new_device(self.http, "other")
        self.assertEqual(self.http.post(retry, headers=other).status_code, 403)
        self.http.post(retry, headers=self.auth).raise_for_status()
        self.assertEqual(self.http.post(retry, headers=self.auth).status_code, 409)
        self.job = self.http.post("/api/agent/claim", headers=self.auth,
                                  json=dict(capabilities={KEY: self.rev})).json()
        self.assertEqual(self.job["inputs"]["retry_order"], ORDER)
        self.base = f"/api/pddappeals/{self.job['id']}/"
        self.headers["X-Run-Key"] = sha256(("pddappeals:" + self.job["lease"]).encode()).hexdigest()
        self.assertEqual(self.http.post(self.base + "begin", headers=self.headers,
                        json=dict(order=ORDER[:-1] + "9")).status_code, 409)
        self.assertTrue(self.send("begin", order=ORDER)["open"])
        self.send("result", order=ORDER, status="failed")
        self.finish(error="测试")
        self.start("自动提交申诉")
        self.send("begin", order=ORDER)
        self.send("sample", order=ORDER)
        self.finish()
        self.start("自动提交申诉")
        self.assertFalse(self.send("begin", order=ORDER)["open"])

    def test_sampling_never_excludes_a_single_order(self):
        from apps.pdd.appeals.worker.main import sample_positions
        self.assertFalse(sample_positions(1))
        self.assertIn(len(sample_positions(10)), range(1, 4))

    def test_grounded_draft_and_redaction(self):
        self.start()
        self.send("begin", order=ORDER)
        evidence_payload = dict(
            reasons=["其他"], chat_messages=["尺码偏小 13912345678"], compensation_reason="运费"
        )
        response = Mock()

        def model(quote):
            content = json.dumps(dict(reason="其他", summary="请核对尺码描述", evidence=quote))
            response.json.return_value = {"choices": [{"message": {"content": content}}]}

        with (
            patch.object(draft, "api_key", return_value="mock"),
            patch.object(httpx.AsyncClient, "post", new_callable=AsyncMock, return_value=response) as post,
        ):
            model("编造的内容")
            result = self.send("draft", order=ORDER, evidence=evidence_payload, pictures=1)
            self.assertIsNone(result["draft"])
            self.assertNotIn("13912345678", str(post.call_args.kwargs["json"]))
            self.finish()
            self.start()
            self.send("begin", order=ORDER)
            model("尺码偏小")
            result = self.send("draft", order=ORDER, evidence=evidence_payload, pictures=1)
            self.assertEqual(result["draft"]["summary"], "请核对尺码描述")
        self.finish()

    def test_no_chat_does_not_prove_an_agreement(self):
        self.start()
        self.send("begin", order=ORDER)
        response = Mock()
        reason = "商品有问题，但已与消费者达成一致其他售后方案"
        result = dict(reason=reason, summary="请复核", evidence="图案不符")
        response.json.return_value = {"choices": [{"message": {"content": json.dumps(result)}}]}
        with patch.object(draft, "api_key", return_value="mock"), patch.object(
            httpx.AsyncClient, "post", new_callable=AsyncMock, return_value=response
        ) as post:
            data = dict(reasons=[reason, "其他"], chat_empty=True, chat_messages=[],
                        compensation_reason="退货退款", after_sales=dict(reason="图案不符", description="买家描述"))
            self.assertIsNone(self.send("draft", order=ORDER, evidence=data, pictures=1)["draft"])
            payload = json.loads(post.call_args.kwargs["json"]["messages"][1]["content"])
            self.assertEqual(payload["reasons"], ["其他"])

    def test_native_file_survives_picker_close(self):
        from apps.pdd.appeals.worker import foreground
        from base64 import b64encode
        browser = bridge.Merchant({"port": 6550, "protocol": "cdp", "humaninput":
                                 {"url": "http://127.0.0.1:6550", "token": "local"}}, "test")
        page = Mock(keep_open=False)
        page.evaluate.side_effect = ["Title", "", "", {}, ""]
        page.command.return_value = dict(found=True, x=10, y=10)
        with patch.object(foreground.httpx, "Client") as client, patch.object(foreground.time, "sleep"):
            post = client.return_value.__enter__.return_value.post
            ok = Mock(is_success=True)
            ok.json.return_value = {"ok": True}
            post.side_effect = [Mock(is_success=False), ok, ok, ok, ok]
            page.evaluate.side_effect = ["Title", "", "", "Late title", "", "", {}, ""]
            with browser.owned(page):
                data = bytes([255, 216, 255, 1])
                foreground.act(page, "upload", {}, image=b64encode(data))
                self.assertEqual([call.args[0].split("/")[-1] for call in post.call_args_list],
                                 ["focus", "focus", "calibrate", "move", "upload"])
                self.assertFalse(post.call_args_list[3].kwargs["json"].get("directMove"))
                path = Path(post.call_args.kwargs["json"]["text"])
                self.assertEqual(path.read_bytes(), data)
            self.assertFalse(path.exists())

    def test_chat_last_two_pages(self):
        page = Mock()
        page.find.side_effect = [
            dict(page=1, advance=2, signature="first", messages=["早"], count=1),
            dict(page=2, signature="last", messages=["晚"], count=1),
            dict(page=1, signature="first", messages=["早"], count=1),
        ]
        with patch.object(evidence, "capture", side_effect=["last", "first"]):
            messages, images, empty = evidence.chat_pages(page, ORDER, True)
        self.assertEqual((messages, images, empty), (["早", "晚"], ["last", "first"], False))
        self.assertEqual(page.click.call_count, 2)

    @unittest.skipUnless(os.getenv("HLXC_TEST_CHROME"), "Requires local Chrome")
    def test_chrome_merchant(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as temp:
            server = ThreadingHTTPServer(("127.0.0.1", 0), Fixture)
            origin = "http://127.0.0.1:" + str(server.server_port)
            threading.Thread(target=server.serve_forever, daemon=True).start()
            process = subprocess.Popen(
                [
                    os.environ["HLXC_TEST_CHROME"],
                    "--headless=new",
                    "--no-first-run",
                    "--disable-background-networking",
                    "--remote-debugging-port=0",
                    "--user-data-dir=" + temp,
                    "about:blank",
                ],
                stderr=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
            )
            try:
                address = Path(temp) / "DevToolsActivePort"
                for _ in range(120):
                    if address.exists():
                        break
                    time.sleep(0.1)
                port = int(address.read_text().splitlines()[0])
                browser = bridge.Merchant(dict(port=port, protocol="cdp"), "1234")
                with patch.multiple(
                    bridge,
                    ORIGIN=origin,
                    SCRIPTS=bridge.SCRIPTS.replace(bridge.ORIGIN, origin),
                    PROBE="({external_id:'1234'})",
                ):
                    for mode in ("仅生成预览", "自动提交申诉"):
                        self.start(mode)
                        self.finish(run(browser, self.job["params"], self.send))
                    with browser.visit(bridge.LIST) as tab:
                        self.assertEqual(tab.evaluate("localStorage.submits"), "1")
                        tab.evaluate("localStorage.removeItem('submits')")
                    with self.db.begin() as conn:
                        self.assertEqual(
                            list(conn.scalars(select(orders.c.status).order_by(orders.c.id))),
                            ["preview", "verified"],
                        )
                    second = "251222-12345678901235"
                    with (
                        patch.dict(PAGES, {bridge.DETAIL: INLINE_DETAIL, bridge.FORM: INLINE_FORM}),
                        patch(__name__ + ".ORDER", second),
                    ):
                        self.start("自动提交申诉")
                        self.finish(run(browser, self.job["params"], self.send))
                        with browser.visit(bridge.LIST) as tab:
                            self.assertEqual(tab.evaluate("localStorage.submits"), "1")
                            self.assertEqual(tab.evaluate("localStorage.closed"), "yes")
                            self.assertIsNone(tab.evaluate("localStorage.video"))
                        with self.db.begin() as conn:
                            self.assertEqual(
                                conn.scalar(select(orders.c.status).where(orders.c.order_id == second)),
                                "verified",
                            )
                    receipt = bridge.FORM + "/detail"
                    url = origin + receipt + "?ticketSn=abc&appealSubId=123&orderSn=" + ORDER
                    with patch.dict(PAGES, {receipt: RECEIPT}), browser.visit(receipt, url) as tab:
                        check = dict(ticket="abc", order=ORDER, reason="其他", summary="核实情况", count=1)
                        self.assertTrue(tab.find("receipt", **check)["found"])
                        for key, value in (("order", second), ("ticket", "other"), ("summary", "无关"), ("count", 2)):
                            self.assertFalse(tab.command("receipt", **{**check, key: value})["found"])
            finally:
                process.terminate()
                process.wait(timeout=8)
                server.shutdown()
                server.server_close()


class Fixture(BaseHTTPRequestHandler):
    def handle(self):
        try:
            super().handle()
        except ConnectionResetError:
            pass

    def log_message(self, *args):
        pass

    def do_GET(self):
        route = self.path.split("?")[0]
        html = PAGES.get(route, "")
        self.send_response(200 if html else 404)
        self.send_header("Content-Type", "text/html;charset=utf-8")
        self.end_headers()
        self.wfile.write(("<!doctype html><main>" + html.replace("ORDER_ID", ORDER) + "</main>").encode())


PAGES = {
    bridge.LIST: """
<button>查看可申诉订单</button><button>重置</button>
<form><input placeholder="请输入完整订单编号">
<div><label>处理状态</label><div role=combobox>状态</div></div>
<ul role=listbox><li>全部</li></ul><button type=button>查询</button></form>
<table><thead><tr><th>订单号</th><th>处理状态</th><th>操作</th></tr></thead>
<tbody><tr><td>ORDER_ID</td><td id=state>可申诉</td>
<td><a href="/aftersales/customer_complain_appeal/detail?ticketSn=abc">查看详情</a></td></tr></tbody></table>
<script>if(localStorage.submits)document.getElementById('state').textContent='已申诉'</script>""",
    bridge.CHAT: """
<div class=search-panel><label>按订单/违规会话编号查询</label><input placeholder="请输入订单/违规会话编号">
<button onclick="document.querySelector('.table-blank-text').textContent='暂无聊天记录'">查询</button></div>
<div class=search-order-sn-msg-table style="min-height:160px"><div class=table-blank-text></div></div>""",
    bridge.DETAIL: """
<div><span>相关订单</span><span>ORDER_ID</span></div>
<div><span>补偿原因</span><span>运费</span></div>
<button onclick="document.getElementById('modal').hidden=false">我要申诉</button>
<div id=modal data-testid=beast-core-modal-innerWrapper hidden><h2>发起申诉</h2>
<label><input type=radio>其他</label><textarea></textarea>
<input type=file onchange="if(this.files.length)document.getElementById('cnt').textContent='1/3'">
<span id=cnt>0/3</span>
<button onclick="localStorage.submits=String(Number(localStorage.submits||0)+1);document.getElementById('modal').hidden=true">提交</button></div>""",
}

INLINE_DETAIL = """
<div><span>相关订单</span><span>ORDER_ID</span></div>
<div><span>补偿原因</span><span>运费</span></div>
<button onclick="if(navigator.userActivation.isActive)
window.open('/orders/appeals/negativeExperience?ticketSn=abc&orderSn=ORDER_ID')">我要申诉</button>"""
INLINE_FORM = """
<div class=ImportantList_msgbox style="position:fixed;right:8px;top:10px">
<button class=ImportantList_close onclick="this.parentNode.remove();localStorage.closed='yes'">收起</button></div>
<div class=orderInfoHeader><a>ORDER_ID</a></div>
<div data-testid=beast-core-select class=ST_headerFocus>
<input data-testid=beast-core-select-htmlInput id=reason placeholder="请选择申诉原因"></div>
<div data-testid=beast-core-portal-main><ul class=ST_dropdownPanel role=listbox>
<li class=ST_itemRendererLabel onclick="document.getElementById('reason').value='其他'">其他</li></ul></div>
<textarea></textarea>
<div class=UPD_list><input type=file accept=".mp4,.avi" onchange="localStorage.video='wrong'"></div>
<div class=UPD_list><div class=upload_imgTrigger onclick="this.nextElementSibling.click()">上传图片</div>
<input type=file accept=".jpg,.png" onchange="document.getElementById('cnt').textContent='1/3';document.getElementById('img').style.backgroundImage='url(/test.jpg)'">
<div id=img class=UPD_thumbnailItem style="height:10px"></div><span id=cnt>0/3</span></div>
<button onclick="document.getElementById('confirm').hidden=false">提交申请</button>
<button id=confirm hidden onclick="localStorage.submits=String(Number(localStorage.submits||0)+1)">确认并提交</button>"""

RECEIPT = "<div>待处理</div>" + "".join(
    f'<div class="Form_item_row"><label>{label}</label><div class="Form_itemContentBody">{value}</div></div>'
    for label, value in [
        ("订单编号", "ORDER_ID"), ("申诉原因", "其他"), ("申诉时间", "2026-12-21 10:19:04"),
        ("申诉描述", "核实情况"), ("申诉凭证", "<img>"),
    ]
)
