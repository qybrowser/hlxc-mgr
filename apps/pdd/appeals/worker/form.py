import time
from contextlib import ExitStack

from core.browser import BrowserStop

from .browser import FORM, LIST, OrderError, wait


def verify(browser, order):
    with browser.visit(LIST) as listing:
        listing.find("eligible")
        listing.check_shop(browser.uid)
        listing.click("eligible")
        # The initial list is limited to seven days. Wait for the expanded range
        # and settled selection before switching to all processing states.
        listing.find("list_filter", status="可申诉", stable=1.5)
        listing.click("list_status")
        listing.click("all_status_option")
        listing.find("list_filter", status="全部", stable=.5)
        listing.fill("list_input", order)
        listing.find("list_filter", status="全部", order=order, stable=.5)
        listing.click("query")

        def read():
            state = listing.command("appeal_order_state", order=order)
            if state.get("processing_status"):
                return state["processing_status"], state["status"][:80]
            if listing.command("attempt_verified", order=order).get("found"):
                return "verified", state.get("status") or "平台已受理"

        try:
            return wait(read, "按订单号核验申诉", timeout=12, stable=0.75)
        except OrderError:
            listing.find("list_filter", status="全部", order=order, stable=.5)
            listing.click("query")
            return wait(read, "按订单号核验申诉", timeout=18, stable=0.75)


def confirm(form, inline):
    end = time.monotonic() + 15
    while time.monotonic() < end:
        if inline and form.route() != FORM:
            return
        if form.command("confirm").get("found"):
            form.click("confirm")
            return
        if not inline and not form.command("dialog").get("found"):
            return
        time.sleep(0.35)


class UploadTimeout(OrderError):
    pass


def prepare_images(browser, form, expected, images):
    form.check_shop(browser.uid)
    if not form.command("appeal_reasons").get("found") and form.route() == FORM:
        form.click("open_reasons")
    form.click("reason", reasons=[expected["reason"]])
    form.fill("summary", expected["summary"])
    form.find("checked", **expected)
    for i, picture in enumerate(images):
        browser.progress(f"上传聊天凭证 {i + 1}/{len(images)}")
        form.upload(picture, **expected, index=i)
        try:
            form.find("checked", **expected, count=i + 1, timeout=40, stable=1)
        except OrderError as exc:
            if "超时" not in str(exc) and "图片上传失败" not in str(exc):
                raise
            raise UploadTimeout(str(exc) if "图片上传失败" in str(exc) else "未确认聊天截图上传完成") from exc
    form.check_shop(browser.uid)
    form.find("checked", **expected, count=len(images))


def process_form(browser, detail, order, evidence, images, mode, post, sample=False):
    origin = detail.find("appeal_identity", order=order)
    with browser.follow(detail, "open_appeal", FORM, order) as form:
        inline = form.route() == FORM
        original_url = form.location() if inline else None
        identity = dict(order=order, ticket=origin.get("ticket"))
        form.find("appeal_identity", **identity)
        if sample:
            post("sample", order=order)
            return
        if inline:
            form.click("open_reasons")
        reasons = form.find("appeal_reasons", stable=0.8)["reasons"]
        if not reasons:
            browser.snapshot(form)
            post("result", order=order, status="skipped", message="没有可选申诉原因")
            return
        evidence["reasons"] = reasons
        draft = post("draft", order=order, evidence=evidence, pictures=len(images))["draft"]
        if not draft:
            browser.snapshot(form)
            return
        if mode == "仅生成预览":
            return
        if mode != "自动提交申诉" or draft["reason"] not in reasons or not 1 <= len(draft["summary"]) <= 60:
            raise OrderError("提交模式或申诉说明校验失败")
        expected = dict(identity, **draft)
        with ExitStack() as reopened:
            for attempt in range(2):
                try:
                    prepare_images(browser, form, expected, images)
                    break
                except OrderError as exc:
                    if attempt or not inline or (not isinstance(exc, UploadTimeout)
                                                  and form.route() not in (LIST, "/home", "/orders/appeals")):
                        raise
                    browser.progress("表单中断或附件超时，核对同一申诉编号并重填一次")
                    form = reopened.enter_context(browser.visit(FORM, original_url))
                    form.find("appeal_identity", **identity)
                    form.check_shop(browser.uid)
                    form.click("open_reasons")
                    if draft["reason"] not in form.find("appeal_reasons", stable=.8)["reasons"]:
                        raise OrderError("重新打开后申诉选项改变")
            submit_once(browser, form, order, expected, len(images), inline, post)


def submit_once(browser, form, order, expected, count, inline, post):
    # Commit first. Never replay a submit or confirmation after a transport error.
    browser.progress("核对店铺、订单和凭证，准备提交申诉")
    post("prepare", order=order)
    try:
        form.click("submit", **expected, count=count)
        try:
            confirm(form, inline)
        except BrowserStop:
            if form.keep_open:
                raise
            # The site may close the form tab immediately after accepting the order.
            # Read back the original order only, without repeating the submission.
        browser.progress("已点击提交，核对申诉回执和原订单号")
        receipt = False
        if inline:
            try:
                form.find("receipt", **expected, count=count, timeout=6, stable=.6)
                form.check_shop(browser.uid)
                receipt = True
            except (BrowserStop, OrderError):
                if form.keep_open:
                    raise
        if receipt:
            status, message = "verified", "已申诉，平台待处理"
        else:
            status, message = verify(browser, order)
    except BrowserStop:
        raise
    except Exception:
        form.keep_open = True
        raise BrowserStop("申诉提交结果待核验，请先同步申诉结果，禁止重复提交") from None
    post("result", order=order, status=status, message=message)
