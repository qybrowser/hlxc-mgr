"""拼多多：在售商品取自「商品列表」（在售中、未售罄），订单取自「订单查询」（近 90 天）。

拼多多订单页不显示买家 ID，昵称也是打码的，所以订单不带买家，由智能客服在会话里按订单号关联。
"""

import time
from datetime import datetime, timedelta, timezone

from core.browser import BrowserStop

from .capture import open_page

ORIGIN = "https://mms.pinduoduo.com"
GOODS = ORIGIN + "/goods/goods_list"
ORDERS = ORIGIN + "/orders/list"
CHINA = timezone(timedelta(hours=8))
MAX_PAGES = 200
NEXT_PAGE = ("[...document.querySelectorAll('[data-testid=beast-core-pagination-next], li[class*=PGT_next]')]"
             ".find(e => __hl.vis(e) && !/disabled/i.test(e.className + ' ' + (e.getAttribute('aria-disabled') || '')))")


def ok(response):
    return response.get("success") is True and isinstance(response.get("result"), dict)


def goods_page(request, response):
    return isinstance(request, dict) and request.get("is_onsale") == 1 and ok(response) \
        and "goods_list" in response["result"]


def order_page(request, response):
    # The page also asks for a one-row "consolidated orders" count with the same API; skip it.
    return isinstance(request, dict) and request.get("pageSize", 0) > 1 and "consolidateTypeList" not in request \
        and ok(response) and "pageItems" in response["result"]


def yuan(fen):
    return f"{int(fen) / 100:.2f}"


def walk(cap, accept, first_message):
    """Yield each page's result, clicking the pager until its last page."""
    result = cap.next(accept, first_message)["result"]
    for _ in range(MAX_PAGES):
        yield result
        nxt = cap.d.js("!!(" + NEXT_PAGE + ")")
        if not nxt:
            return
        cap.d.click(NEXT_PAGE, "拼多多翻页失败")
        result = cap.next(accept, "拼多多翻页后的列表没有加载出来")["result"]
        time.sleep(0.5)
    raise BrowserStop("拼多多列表超过 %d 页，未同步" % MAX_PAGES)


def products(browser):
    items, total = {}, None
    with open_page(browser, GOODS, ORIGIN, r"/vodka/v2/mms/query/display/mall/goodsList") as cap:
        for result in walk(cap, goods_page, "拼多多商品列表没有加载出来"):
            total = result.get("total")
            for g in result["goods_list"]:
                prices = g.get("sku_group_price") or [0]
                items[str(g["id"])] = {
                    "sku": str(g["id"]), "name": str(g.get("goods_name") or "").strip()[:255],
                    "price": yuan(prices[0]), "inventory": max(0, int(g.get("quantity") or 0)),
                    "description": str(g.get("goods_desc") or "")[:4000],
                }
            if len(items) >= (total or 0):
                break
    if total is not None and len(items) < total:
        raise BrowserStop(f"拼多多商品列表不完整（读到 {len(items)} 件，共 {total} 件），未同步")
    return list(items.values())


def status(o):
    after_sale = o.get("after_sales_status")
    refund = "REQUESTED" if after_sale not in (None, 0) else "NONE"
    text = str(o.get("order_status_str") or "")
    if "取消" in text or "关闭" in text:
        return "CLOSED", "PENDING", refund
    if o.get("pay_status") != 2:
        return "UNPAID", "PENDING", refund
    if o.get("confirm_time") and "收货" in text and "待" not in text:
        return "COMPLETED", "DELIVERED", refund
    if o.get("shipping_status") in (1, 2) or o.get("shipping_time"):
        return "SHIPPED", "SHIPPED", refund
    return "PAID", "PENDING", refund


def orders(browser, days):
    cutoff = datetime.now(CHINA) - timedelta(days=days)
    found = {}
    with open_page(browser, ORDERS, ORIGIN, r"/mangkhut/mms/recentOrderList") as cap:
        for result in walk(cap, order_page, "拼多多订单列表没有加载出来"):
            rows = result.get("pageItems") or []
            oldest = None
            for o in rows:
                created = datetime.fromtimestamp(int(o.get("order_time") or o.get("created_at")), CHINA)
                oldest = created if oldest is None or created < oldest else oldest
                if created < cutoff:
                    continue
                state, shipping, refund = status(o)
                found[o["order_sn"]] = {
                    "order_id": str(o["order_sn"]), "product_sku": str(o.get("goods_id") or ""),
                    "quantity": max(1, int(o.get("goods_number") or 1)), "amount": yuan(o.get("order_amount") or 0),
                    "status": state, "shipping_status": shipping, "refund_status": refund,
                    "tracking_number": str(o.get("tracking_number") or "")[:128], "created_at": created.isoformat(),
                }
            if not rows or (oldest and oldest < cutoff):
                break
    return list(found.values())
