"""电商商品同步：读取店铺信息、在售商品和近期订单，经服务端推送到电商智能客服。

只读取平台页面自己加载的数据，不点击任何会改动店铺的按钮（只用翻页）。
"""

import time
from importlib import import_module

from core.browser import Browser, BrowserStop
from core.cdp_driver import Driver

from . import pdd, xianyu
from .capture import Relay

MODULES = {"xianyu": xianyu, "pdd": pdd}
NAMES = {"xianyu": "闲鱼", "pdd": "拼多多"}
HOMES = {"xianyu": "https://www.goofish.com/", "pdd": "https://mms.pinduoduo.com/home/"}


def identity(browser, platform, external_id):
    """The signed-in shop, read in a fresh foreground tab (hidden tabs are throttled)."""
    adapter = import_module("client.identities." + platform)
    with browser.tab(HOMES[platform]) as page:
        page.call("Page.bringToFront")
        d = Driver(page, adapter.ORIGIN)
        found = None
        for _ in range(12):
            time.sleep(2.5)
            d.verification()
            try:
                found = d.js(adapter.PROBE)
            except BrowserStop:
                found = None
            if found:
                break
        if not found:
            page.keep_open = True
            raise BrowserStop("%s未登录或登录已失效，请在保留的标签页扫码登录后重试" % NAMES[platform])
    if str(found.get("external_id")) != str(external_id):
        raise BrowserStop("浏览器中登录的%s账号（%s）与任务账号不符" % (NAMES[platform], found.get("name")))
    return found


def execute(job):
    p, account, channel = job["params"], job["account"], job["channel"]
    platform = account["platform"]
    if platform not in MODULES:
        raise BrowserStop("该流程只支持闲鱼、拼多多账号")
    if channel.get("protocol", "cdp") != "cdp":
        raise BrowserStop("需要 Chromium 内核的浏览器环境")
    if not (p["sync_products"] or p["sync_orders"]):
        raise BrowserStop("请至少选择同步商品或同步订单")
    relay, browser, module = Relay(channel), Browser(channel["port"]), MODULES[platform]

    shop = identity(browser, platform, account["external_id"])
    seller = str(shop["external_id"])
    linked = relay.post("shop", platform=platform, seller_id=seller, name=shop["name"])
    row = {"平台": NAMES[platform], "账号": account["name"], "店铺": shop["name"], "卖家ID": seller,
           "智能客服账号": linked.get("name") or ""}
    if p["sync_products"]:
        items = module.products(browser)
        done = relay.post("products", platform=platform, seller_id=seller, products=items, complete=True)
        row.update({"在售商品": len(items), "新增商品": done.get("created", 0), "更新商品": done.get("updated", 0),
                    "标记下架": done.get("marked_off_sale", 0)})
    if p["sync_orders"]:
        orders = module.orders(browser, p["order_days"])
        for start in range(0, max(len(orders), 1), 500):
            done = relay.post("orders", platform=platform, seller_id=seller, orders=orders[start:start + 500])
        row.update({f"订单（近{p['order_days']}天）": len(orders)})
    row["状态"] = "已同步"
    return [row]
