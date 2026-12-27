"""One shop per authenticated job. Deterministic order, no unrelated navigation."""

import random
import time

import httpx

from core.browser import BrowserStop

from .browser import DETAIL, LIST, Merchant, OrderError, wait
from .evidence import collect
from .form import process_form, verify


def sample_positions(total):
    maximum = total * 3 // 10
    size = random.randint(min((total + 9) // 10, maximum), maximum)
    return set(random.sample(range(1, total + 1), size))


def eligible(listing, handled, retry=None):
    listing.click("eligible")
    expected, previous = None, None
    for _ in range(100):

        def read(expected=expected, previous=previous):
            state = listing.command("appeal_list_page", skip=sorted(handled), order=retry)
            if state.get("found") and (
                expected is None or (state["page"] == expected and state["fingerprint"] != previous)
            ):
                return state

        state = wait(read, "等待可申诉订单列表", timeout=22, stable=1.5)
        if state.get("order") or not state["has_next"]:
            return state.get("order")
        expected, previous = state["page"] + 1, state["fingerprint"]
        listing.click("appeal_list_next", page=state["page"])
    raise OrderError("订单列表超过分页上限")


def run(browser, params, post, retry=None):
    mode = params["mode"]
    if mode == "同步申诉结果":
        stats = dict(checked=0, final=0, verified=0, unknown=0)
        pending = post("pending")["orders"]
        for index, order in enumerate(pending, 1):
            post("progress", message=f"按订单号同步申诉结果 {index}/{len(pending)}")
            try:
                status, message = verify(browser, order)
            except OrderError:
                status, message = "pending", "暂未查到新状态"
            post("sync", order=order, status=status, message=message)
            stats["checked"] += 1
            stats["verified"] += int(status == "verified")
            stats["unknown"] += int(status == "pending")
            stats["final"] += int(status in ("passed", "rejected"))
        return [stats]
    samples = sample_positions(params["order_limit"]) if mode == "自动提交申诉" and not retry else set()
    handled = set()
    count = errors = 0
    with browser.visit(LIST) as listing:
        listing.find("eligible")
        while count < params["order_limit"]:
            post("progress", message=f"已处理 {count} 单，正在查询可申诉订单")
            listing.check_shop(browser.uid)
            if count:
                listing.click("reset")
            while True:
                order = eligible(listing, handled, retry)
                if retry and order != retry:
                    raise OrderError("原订单已不在可申诉列表，未处理其他订单")
                if not order:
                    break
                handled.add(order)
                if post("begin", order=order)["open"]:
                    break
                if retry:
                    raise OrderError("原订单已处理，不能再次提交")
                listing.click("reset")
            if not order:
                break
            count += 1
            browser.current_order = order
            try:
                post("progress", message=f"第 {count} 单 · 核对订单与售后、聊天记录")
                with browser.follow(listing, "first_order", DETAIL, order) as detail:
                    detail.find("appeal_identity", order=order)
                    evidence, pictures = collect(browser, detail, order)
                    post("progress", message=f"第 {count} 单 · 核对申诉原因并生成说明")
                    process_form(browser, detail, order, evidence, pictures, mode, post, sample=count in samples)
                    if mode == "自动提交申诉" and count < params["order_limit"]:
                        time.sleep(3)
            except OrderError as exc:
                post("result", order=order, status="failed", message=str(exc)[:180])
                errors += 1
    if errors:
        raise BrowserStop(f"{errors} 单处理异常，请在负体验申诉记录中核对")
    return [dict(processed=count)]


def execute(job):
    channel = job["channel"]
    if job["params"]["humaninput"] and not job.get("humaninput"):
        raise BrowserStop("HumanInput 未启动")
    browser = Merchant(dict(channel, humaninput=job.get("humaninput")), job["account"]["external_id"])
    with httpx.Client(trust_env=False, timeout=28, headers={"X-Run-Key": channel["key"]}) as http:

        def post(action, **payload):
            try:
                response = http.post(channel["base"] + "/" + action, json=payload)
            except httpx.HTTPError:
                raise BrowserStop("申诉服务连接中断，请先核对处理记录") from None
            if not response.is_success:
                if action == "draft" and response.status_code in (502, 503):
                    raise BrowserStop("生成申诉说明失败，请检查服务端 AI 配置和连接")
                raise BrowserStop(f"申诉服务 {action} 返回 {response.status_code}，已停止")
            return response.json()

        try:
            browser.run_id = job["id"]
            browser.progress = lambda message: post("progress", message=message)
            return run(browser, job["params"], post, (job.get("inputs") or {}).get("retry_order"))
        except OrderError as exc:
            raise BrowserStop(str(exc)) from exc
