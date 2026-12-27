"""Read only evidence for the current order. Screenshots stay in worker memory."""

from contextlib import contextmanager
from urllib.parse import parse_qs, urlsplit

from .browser import AFTER, CHAT, DETAIL, OrderError


@contextmanager
def linked(browser, detail, order, target, path):
    # An evidence link may replace the current page. Keep the original detail for the form.
    with browser.visit(DETAIL, detail.location()) as copy:
        copy.find("appeal_identity", order=order)
        with browser.follow(copy, target, path, order) as page:
            params = parse_qs(urlsplit(page.location()).query)
            if (params.get("orderSn") or params.get("ordersn")) != [order]:
                raise OrderError("关联凭证页面订单号不匹配")
            yield page


def capture(page, params, state):
    clip = dict(params, signature=state["signature"])
    if not state.get("empty"):
        clip["page"] = state["page"]
    box = page.find("clip", **clip)["box"]
    image = page.capture(box)
    if page.find("clip", **clip)["box"] != box or not image:
        raise OrderError("截图期间聊天内容或区域改变")
    return image


def chat_pages(page, order, direct, previous=None):
    params = dict(order=order, direct=direct)

    def read(**args):
        return page.find("chat_page_state", **params, **args, timeout=22, stable=1)

    state = read(previous=previous)
    if state.get("empty"):
        return [], [capture(page, params, state)], True
    for _ in range(24):
        dest = state.get("advance")
        if not dest:
            break
        if dest <= state["page"]:
            raise OrderError("聊天分页未前进")
        page.click("chat_forward", **params, page=state["page"], destination=dest)
        state = read(page=dest, previousMessages=state["signature"])
    if state.get("advance") or state.get("empty"):
        raise OrderError("未确认聊天最后一页")
    messages = state["messages"]
    pictures = [capture(page, params, state)]
    if state["page"] > 1:
        page.click("chat_back", **params, page=state["page"])
        prior = read(page=state["page"] - 1, previousMessages=state["signature"])
        if prior.get("empty"):
            raise OrderError("聊天分页记录不一致")
        messages = prior["messages"] + messages
        if state["count"] < 5:
            pictures.append(capture(page, params, prior))
    return messages[-200:], pictures, False


def collect(browser, detail, order):
    reason = detail.find("compensation_reason", order=order)
    material = dict(compensation_reason=reason["reason"], buyer_description=reason.get("buyer_description"))
    if detail.command("detail_after_sales", order=order).get("found"):
        with linked(browser, detail, order, "detail_after_sales", AFTER) as page:
            material["after_sales"] = page.find("after_sales_application", order=order)["application"]
    chat = None
    if detail.command("detail_order_chat", order=order).get("found"):
        try:
            with linked(browser, detail, order, "detail_order_chat", CHAT) as page:
                chat = chat_pages(page, order, True)
        except OrderError:
            pass
    if chat is None:
        for attempt in range(2):
            with browser.visit(CHAT) as page:
                page.click("chat_mode")
                page.fill("chat_input", order)
                before = page.command("chat_signature")["signature"]
                page.click("chat_query")
                try:
                    chat = chat_pages(page, order, False, before)
                    break
                except OrderError as exc:
                    if attempt or "chat_page_state" not in str(exc):
                        raise
                    browser.progress("聊天查询超时，重新查询本单")
    messages, images, empty = chat
    material.update(chat_messages=messages, chat_empty=empty)
    return material, images
