"""闲鱼网页版：发布宝贝与下架。闲鱼没有独立标题，描述首行即标题。"""
import re
import time

from core.browser import BrowserStop

ORIGIN = "https://www.goofish.com"
PUBLISH_URL = ORIGIN + "/publish"
EDITOR = "document.querySelector('[class*=editor--][contenteditable]')"
PRICES = "[...document.querySelectorAll('input.ant-input[placeholder=\"0.00\"]')]"
# A slider shown by the platform leaves the request pending: give up after 8 s instead of hanging.
DETAIL = ("(id => window.lib?.mtop?.request ? Promise.race([window.lib.mtop.request({api: 'mtop.taobao.idle.pc.detail', v: '1.0',"
          " data: {itemId: id}, type: 'POST', dataType: 'json'}).then(r => ({status: r?.data?.itemDO?.itemStatus,"
          " text: r?.data?.itemDO?.itemStatusStr || ''}), e => ({error: String(e?.ret || e).slice(0, 120)})),"
          " new Promise(r => setTimeout(() => r({error: 'timeout'}), 8000))]) : null)")


def ensure_login(d):
    d.verification()  # a slider is solved by a person; the task waits for it
    if d.js("!!document.querySelector('iframe[src*=\"login\"], [class*=login-modal], [class*=loginModal]')"):
        d.page.manual_action("闲鱼要求登录，请在浏览器中扫码登录后重新运行")


def fill_price(d, index, value, message):
    d.type("%s[%d]" % (PRICES, index), str(value), message)
    d.key("Tab")
    time.sleep(0.3)
    shown = d.js("%s[%d].value" % (PRICES, index))
    if float(shown or 0) != float(value):
        raise BrowserStop(f"{message}：页面显示为 {shown}")


MAX_PICTURES = 9


def run(browser, product, ai=None):
    """闲鱼按描述自己识别分类和属性；AI 只负责标题和描述。详情图接在主图后面一起上传。"""
    from .driver import Driver, keep_on_error
    pictures = (product["main"] + product["detail"])[:MAX_PICTURES]
    with browser.tab(PUBLISH_URL) as page:
        d = Driver(page, ORIGIN)
        return keep_on_error(page, lambda: publish(d, {**product, "main": pictures}))


def publish(d, product, submit=True):
    d.page.call("Page.bringToFront")  # background tabs throttle uploads
    d.wait("!!(%s) || document.body.innerText.includes('登录')" % EDITOR, 40, "闲鱼发布页未加载")
    d.check_origin()
    ensure_login(d)
    d.wait("!!(%s)" % EDITOR, 20, "闲鱼发布页未加载，可能需要登录")
    d.viewport(1600, 1200)
    time.sleep(1)

    d.set_files("document.querySelector('input[type=file]')", product["main"])
    # Uploaded pictures render as previews holding the CDN copy; other page images are not counted.
    # (each card also holds small icon images, so only picture-sized ones count).
    d.wait("[...document.querySelectorAll('[class*=imgList--] [class*=preview-container] img[src*=alicdn]')]"
           ".filter(i => i.getBoundingClientRect().width > 60).length >= %d"
           " && !/上传中/.test(document.body.innerText)" % len(product["main"]), 120, "闲鱼图片上传未完成")

    text = product["title"] + "\n" + product["description"]
    d.type(EDITOR, text, "描述输入框不可用")
    time.sleep(3)  # 闲鱼按描述自动识别分类、成色等属性
    d.wait("%s.length >= 2" % PRICES, 15, "价格输入框未出现")
    fill_price(d, 0, product["price"], "售价填写失败")
    fill_price(d, 1, product["original_price"], "原价填写失败")
    if not submit:
        return {"状态": "预览完成", "说明": "已填写发布页，未提交"}
    if product.get("draft"):
        d.page.keep_open = True  # the web version has no draft box: the filled form waits in its tab
        return {"状态": "待发布", "说明": "闲鱼网页版没有草稿箱，已填好表单未发布，标签页已保留，确认后点「发布」"}

    d.click("document.querySelector('button[class*=publish-button]')", "发布按钮不可用")
    until = time.monotonic() + 60
    while time.monotonic() < until:
        time.sleep(1)
        until += d.verification()
        url = d.js("location.href")
        found = re.search(r"/item\?id=(\d+)", url)
        if found:
            return {"状态": "已上架", "商品ID": found.group(1), "链接": url}
        errors = d.js("[...document.querySelectorAll('.ant-message-notice, .ant-form-item-explain-error, [class*=error--]')]"
                      ".filter(__hl.vis).map(e => __hl.norm(e.innerText)).filter(Boolean).slice(0, 5)")
        if errors:
            raise BrowserStop("闲鱼发布失败：" + "；".join(errors))
    d.page.manual_action("闲鱼发布后未跳转到宝贝页，请在浏览器中确认")


def status(d, item_id):
    for _ in range(3):
        found = d.js("%s(%s)" % (DETAIL, json_str(item_id))) or {}
        if "status" in found:
            return found
        time.sleep(2)  # the detail API times out now and then
    return found


def json_str(value):
    return '"%s"' % re.sub(r"\D", "", str(value))


def delist(d, item_id):
    d.page.call("Page.bringToFront")
    btn = "[...document.querySelectorAll('div[class*=sellerButton--]')].find(e => __hl.norm(e.innerText) === '下架')"
    d.wait("!!(%s) || [...document.querySelectorAll('div[class*=sellerButton--]')].some(e => /已下架|重新上架/.test(e.innerText))"
           " || /宝贝不存在|已删除/.test(document.body.innerText)" % btn, 40,
           "闲鱼宝贝页未加载，或这不是本账号的宝贝")
    d.check_origin()
    ensure_login(d)
    time.sleep(1)
    before = status(d, item_id)
    if before.get("status") == -2 or not d.js("!!(%s)" % btn):
        if before.get("status") == -2:
            return {"状态": "已下架", "商品ID": str(item_id), "说明": "宝贝原本就是下架状态"}
        raise BrowserStop("宝贝页没有下架按钮，可能不是本账号的宝贝：%s" % before)
    # This button ignores trusted mouse input; its own click handler opens the confirm dialog.
    confirm = ("[...document.querySelectorAll('button, [class*=btn]')].filter(e => __hl.vis(e)"
               " && __hl.norm(e.innerText) === '确定').pop()")
    for attempt in range(3):
        d.js("(%s).click()" % btn)
        try:
            d.wait("!!(%s)" % confirm, 8, "x")
            break
        except BrowserStop:
            if attempt == 2:
                raise BrowserStop("下架确认框未出现") from None
    time.sleep(0.8)
    d.js("(%s).click()" % confirm)  # dialogs can stack; the newest 确定 is the live one
    until = time.monotonic() + 30
    while time.monotonic() < until:
        time.sleep(1.5)
        after = status(d, item_id)
        if after.get("status") == -2:
            return {"状态": "已下架", "商品ID": str(item_id), "说明": after.get("text") or "已下架"}
    raise BrowserStop("闲鱼下架后状态未变化：%s" % status(d, item_id))
