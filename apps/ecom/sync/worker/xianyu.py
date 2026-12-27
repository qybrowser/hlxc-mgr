"""闲鱼：在售商品取自个人主页的商品列表，订单取自闲鱼卖家工作台「订单管理」。"""

import time
from datetime import datetime, timedelta, timezone

from core.browser import BrowserStop

from .capture import open_page

ORIGIN = "https://www.goofish.com"
SELLER = "https://seller.goofish.com"
PERSONAL = ORIGIN + "/personal"
ORDERS = SELLER + "/?site=COMMONPRO#/seller-trade/order-manage"
CHINA = timezone(timedelta(hours=8))
SOLD = 1  # itemStatus of a sold item; every other status the profile lists counts under its 在售 tab
MAX_PAGES = 100

# Item lists lazy-load as the page scrolls; scroll every scrollable box, as a person would.
SCROLL = """(() => { for (const e of [document.scrollingElement, ...document.querySelectorAll('*')])
  if (e && e.scrollHeight > e.clientHeight + 80 && e.clientHeight > 80) e.scrollTop = e.scrollHeight; return true; })()"""
NEXT_PAGE = "document.querySelector('.ant-pagination-next:not(.ant-pagination-disabled)')"


def api(name):
    return lambda request, response: response.get("api") == name and "SUCCESS" in str(response.get("ret"))


def products(browser):
    with open_page(browser, PERSONAL, ORIGIN, r"mtop\.idle\.web\.xyh\.item\.list") as cap:
        body = cap.next(api("mtop.idle.web.xyh.item.list"), "闲鱼个人主页的商品列表没有加载出来")["data"]
        groups = body.get("itemGroupList") or []
        expected = next((g.get("itemNumber") for g in groups if g.get("defaultGroup")), None)
        on_sale = next((g.get("itemNumber") for g in groups if g.get("groupName") == "在售"), None)
        cards = list(body.get("cardList") or [])
        pages = 1
        while body.get("nextPage") and pages < MAX_PAGES:
            cap.d.js(SCROLL)
            body = cap.next(api("mtop.idle.web.xyh.item.list"), "闲鱼商品列表翻页没有加载出来")["data"]
            cards += body.get("cardList") or []
            pages += 1
            time.sleep(0.5)
        if body.get("nextPage"):
            raise BrowserStop("闲鱼商品超过 %d 页，未同步" % MAX_PAGES)
    items = {}
    for card in cards:
        data = card.get("cardData") or {}
        sku = str(data.get("id") or (data.get("detailParams") or {}).get("itemId") or "")
        if sku:
            items[sku] = data
    if expected is not None and len(items) < expected:
        # Completeness matters: anything missing would be marked as delisted in customer service.
        raise BrowserStop(f"闲鱼商品列表不完整（读到 {len(items)} 件，主页显示 {expected} 件），未同步")
    selling = [{"sku": sku, "name": str(d.get("title") or "").strip()[:255],
                "price": str((d.get("priceInfo") or {}).get("price") or "")}
               for sku, d in items.items() if d.get("itemStatus") != SOLD and d.get("title")]
    if on_sale is not None and len(selling) != on_sale:
        raise BrowserStop(f"闲鱼在售商品数对不上（读到 {len(selling)} 件，主页「在售」显示 {on_sale} 件），未同步")
    return selling


def status(common):
    text = str(common.get("orderStatus") or "")
    refund = "REQUESTED" if common.get("inRefund") == "true" else "NONE"
    if "关闭" in text:
        return "CLOSED", "PENDING", refund
    if "成功" in text:
        return "COMPLETED", "DELIVERED", refund
    if common.get("consignTime") or "已发货" in text or "收货" in text:
        return "SHIPPED", "SHIPPED", refund
    if common.get("paySuccessTime") or "发货" in text:
        return "PAID", "PENDING", refund
    return "UNPAID", "PENDING", refund


def order_row(item):
    common, price = item.get("commonData") or {}, item.get("priceVO") or {}
    buyer = item.get("buyerInfoVO") or {}
    created = datetime.strptime(common["createTime"], "%Y-%m-%d %H:%M:%S").replace(tzinfo=CHINA)
    state, shipping, refund = status(common)
    # Only ids, amounts and states: the buyer's phone, address and real name stay on the platform.
    return created, {
        "order_id": str(common["orderId"]), "product_sku": str(common.get("itemId") or ""),
        "quantity": max(1, int(price.get("buyNum") or 1)), "amount": str(price.get("totalPrice") or "0"),
        "status": state, "shipping_status": shipping, "refund_status": refund,
        "created_at": created.isoformat(), "buyer_external_id": str(buyer.get("buyerId") or ""),
        "buyer_name": str(buyer.get("userNick") or "")[:128],
    }


def orders(browser, days):
    cutoff = datetime.now(CHINA) - timedelta(days=days)
    found = {}
    with open_page(browser, ORDERS, SELLER, r"mtop\.taobao\.idle\.trade\.merchant\.sold\.get") as cap:
        accept = api("mtop.taobao.idle.trade.merchant.sold.get")
        body = cap.next(accept, "闲鱼卖家工作台的订单列表没有加载出来（账号可能未开通卖家工作台）")
        for page in range(MAX_PAGES):
            rows = [order_row(i) for i in (body["data"].get("module") or {}).get("items") or []]
            for created, row in rows:
                if created >= cutoff:
                    found[row["order_id"]] = row
            # Newest first: stop once a page reaches past the requested range.
            if not rows or min(c for c, _ in rows) < cutoff or not cap.d.js("!!" + NEXT_PAGE):
                break
            cap.d.click(NEXT_PAGE, "闲鱼订单翻页失败")
            body = cap.next(accept, "闲鱼订单翻页没有加载出来")
        else:
            raise BrowserStop("闲鱼订单超过 %d 页，请缩短时间范围" % MAX_PAGES)
    return list(found.values())
