"""电商商品上架：每个任务账号一次，按平台在指纹浏览器里打开新标签页操作。

标题、描述由 AI 按平台生成；淘宝、拼多多的类目和属性由 AI 从平台自己给出的候选和选项里识别。
任何一步拿不到平台的明确结果就停止，并保留标签页供人工核对。
下架代码保留在各平台模块的 delist() 和本文件的 delist_item()，当前流程不调用。
"""

import time
from importlib import import_module

from core.browser import Browser, BrowserStop

from . import pdd, product, taobao, xianyu
from .ai import Writer
from .driver import Driver, keep_on_error  # noqa: F401  (keep_on_error re-exported for older callers)

MODULES = {"xianyu": xianyu, "taobao": taobao, "pdd": pdd}
NAMES = {"xianyu": "闲鱼", "taobao": "淘宝", "pdd": "拼多多"}
HOMES = {
    "xianyu": "https://www.goofish.com/",
    "taobao": "https://myseller.taobao.com/home.htm/QnworkbenchHome/",
    "pdd": "https://mms.pinduoduo.com/home/",
}
# Delisting, kept for a later flow: (page to open, origin to check).
DELIST = {
    "xianyu": (lambda item: f"{xianyu.ORIGIN}/item?id={item}", xianyu.ORIGIN),
    "taobao": (lambda item: taobao.ON_SALE, "https://myseller.taobao.com"),
    "pdd": (lambda item: pdd.GOODS_LIST, pdd.ORIGIN),
}


def check_identity(browser, platform, external_id):
    """Run the account probe in a fresh foreground tab: probes in long-hidden tabs are throttled."""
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


def delist_item(browser, platform, item_id):
    """下架一个商品（当前流程未使用）。"""
    url, origin = DELIST[platform]
    with browser.tab(url(item_id)) as page:
        d = Driver(page, origin)
        return keep_on_error(page, lambda: MODULES[platform].delist(d, item_id))


def execute(job):
    p, account, channel = job["params"], job["account"], job["channel"]
    platform = account["platform"]
    if platform not in MODULES:
        raise BrowserStop("该流程只支持闲鱼、淘宝、拼多多账号")
    if channel.get("protocol", "cdp") != "cdp":
        raise BrowserStop("需要 Chromium 内核的浏览器环境")
    prod = product.build(p)  # parameter mistakes fail before any page opens
    ai = Writer(channel)
    copy = ai.ask("copy", platform=NAMES[platform], brief=prod["brief"], price=prod["price"])
    prod.update(title=copy["title"], description=copy["description"], keywords=copy["keywords"],
                model=copy.get("model") or "")

    browser = Browser(channel["port"])
    check_identity(browser, platform, account["external_id"])
    result = MODULES[platform].run(browser, prod, ai)
    row = {"平台": NAMES[platform], "账号": account["name"], "操作": "存草稿" if prod["draft"] else "发布上架",
           "标题": prod["title"],
           "售价": prod["price"], "库存": prod["stock"]}
    if prod.get("类目") and "类目" not in result:
        row["类目"] = prod["类目"]
    return [{**row, **result}]
