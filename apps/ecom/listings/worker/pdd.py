"""拼多多商家后台：发布商品；下架保留给后续流程。

类目：用拼多多自己的分类搜索拿候选，AI 选一个，再在分类窗口按路径点选。
属性：商品信息页自己加载的属性模板（含必填和选项）由 CDP 被动读取，AI 选值。
不直接调用模板接口：平台对它限频。
"""
import json
import re
import time

from core.browser import BrowserStop

from .driver import Driver, keep_on_error

ORIGIN = "https://mms.pinduoduo.com"
CATEGORY_URL = ORIGIN + "/goods/category"
GOODS_LIST = ORIGIN + "/goods/goods_list"
NO_BRAND = "无品牌/无注册商标"

OWN = "(e => [...e.childNodes].filter(n => n.nodeType === 3).map(n => n.textContent).join('').trim())"
# Form labels first: the same words also appear in hint panels outside the form.
LABELS = ("(name => [...document.querySelectorAll('*')].filter(e => __hl.vis(e) && %s(e) === name"
          " && !e.closest('[class*=cate-select-modal]')).sort((a, b) => !!b.closest('label') - !!a.closest('label')))" % OWN)
FIELD_INPUT = ("(name => { for (const l of %s(name)) { let p = l; for (let i = 0; i < 6 && p; i++) { p = p.parentElement;"
               " const inp = p && p.querySelector('input:not([type=file])'); if (inp) return inp; } } return null; })" % LABELS)
MODAL = "document.querySelector('[class*=cate-select-modal_selectMainV3]')"


def own_text_el(text, root="document"):
    return ("[...%s.querySelectorAll('*')].filter(e => __hl.vis(e) && %s(e) === %s).pop()"
            % (root, OWN, json.dumps(text)))


def choose_category(d, path):
    """path: from a top-level group down to the leaf, e.g. 家居生活 > 餐饮具 > … ."""
    if len(path) < 2:
        raise BrowserStop("拼多多类目请从一级分组写到末级，用 > 分隔")
    # The page shows the chosen leaf as "二级 > 三级 > 末级", without the top-level group.
    shown = " > ".join(path[1:])
    if d.js("(document.body?.innerText || '').includes(%s)" % json.dumps(shown)):
        return
    # The section renders a few seconds after pictures and title are in (it predicts a category first).
    button = "__hl.text('选择分类') || __hl.text('手动选择商品分类') || __hl.text('手动选择分类')"
    d.wait(button, 30, "找不到选择分类按钮")
    d.click(button, "找不到选择分类按钮")
    d.wait("!!" + MODAL, 10, "分类窗口未打开")
    time.sleep(1)
    for name in path:
        try:
            d.wait("!!(" + own_text_el(name, MODAL) + ")", 10, "x")
        except BrowserStop:
            raise BrowserStop("拼多多分类中没有「%s」，请核对类目路径或店铺经营类目" % name) from None
        d.click(own_text_el(name, MODAL), "分类不可点 " + name)
        time.sleep(1.2)
    d.click("[...document.querySelectorAll('button')].filter(b => __hl.vis(b) && __hl.norm(b.innerText) === '确认').pop()",
            "分类确认按钮不可用")
    d.wait("(document.body?.innerText || '').includes(%s)" % json.dumps(shown), 10, "分类未选中")


SEARCH = r"""(async words => { const out = [];
  for (const keyword of words) {
    const r = await fetch('/vodka/v2/mms/search/categories/v2?keyword=' + encodeURIComponent(keyword), {credentials: 'include'});
    const j = await r.json();
    for (const c of (j.result && j.result.cat_info_v2_lists) || []) {
      if (!c.optional || (c.cat_qualification_detail && c.cat_qualification_detail.inValid)) continue;
      const names = [c.staple_name, c.cat_name_1, c.cat_name_2, c.cat_name_3, c.cat_name_4].filter(Boolean);
      const id = String([c.cat_id_4, c.cat_id_3, c.cat_id_2, c.cat_id_1].find(Boolean));
      if (!out.some(o => o.id === id)) out.push({id, path: names.join(' > ')});
    }
  }
  return out; })(%s)"""
TEMPLATE = r"/draco-ms/mms/template/mall"


def find_category(d, product, ai):
    candidates = d.js(SEARCH % json.dumps(product["keywords"], ensure_ascii=False))
    if not candidates:
        raise BrowserStop("拼多多分类搜索没有结果（搜索词：%s），请在商品描述里写明商品名称" % "、".join(product["keywords"]))
    picked = ai.ask("category", platform="拼多多", brief=product["brief"], title=product["title"],
                    candidates=candidates[:60])["id"]
    if not picked:
        raise BrowserStop("AI 未能在拼多多候选分类中确定分类：" + "；".join(c["path"] for c in candidates[:5]))
    return next(c["path"] for c in candidates if c["id"] == picked).split(" > ")


def template_fields(d):
    """Attribute fields of the category template the goods page loaded itself."""
    until = time.monotonic() + 20
    while time.monotonic() < until:
        for body in d.responses():
            modules = ((body or {}).get("result") or {}).get("modules")
            if modules:
                fields = []
                for prop in (p for m in modules for p in m.get("propertys") or []):
                    name = prop.get("name_alias")
                    if not name or name == "品牌":
                        continue
                    options = [v["value"] for v in (prop.get("values") or {}).get("content") or [] if v.get("value")]
                    fields.append({"name": name, "required": bool(prop.get("required")),
                                   "multiple": (prop.get("choose_max_num") or 1) > 1,
                                   "unit": prop.get("value_unit") or "", "options": options[:300] or None})
                return fields
        time.sleep(1)
    return []


def ai_props(d, product, ai, category):
    fields = [f for f in template_fields(d) if d.js("!!%s(%s)" % (FIELD_INPUT, json.dumps(f["name"])))]
    values = {}
    if fields:
        values = ai.ask("props", platform="拼多多", brief=product["brief"], title=product["title"],
                        category=category, fields=fields)["values"]
    fill_props(d, values, NO_BRAND, strict=False)


def run(browser, product, ai):
    with browser.tab(CATEGORY_URL) as page:
        d = Driver(page, ORIGIN)
        return keep_on_error(page, lambda: publish(d, product, ai=ai))


def fill_props(d, props, brand, strict=True):
    """下拉属性选同名选项，文本属性直接填写。品牌不在属性表里单独配置。"""
    props = dict(props)
    props.setdefault("品牌", [brand])
    unknown = []
    for label, values in props.items():
        inp = "%s(%s)" % (FIELD_INPUT, json.dumps(label))
        if not d.js("!!" + inp):
            unknown.append(label)
        elif d.js("(%s).placeholder.startsWith('请输入') && (%s).placeholder !== '请输入品牌名称搜索'" % (inp, inp)):
            fill(d, inp, "、".join(values), "属性填写失败 " + label)
        else:
            for value in values:
                try:
                    choose(d, label, value)
                except BrowserStop:
                    time.sleep(1)
                    choose(d, label, value)  # dropdowns occasionally re-render mid-pick
    if unknown and strict:
        raise BrowserStop("拼多多该类目没有这些属性：" + "、".join(unknown))


def choose(d, label, option):
    inp = "%s(%s)" % (FIELD_INPUT, json.dumps(label))
    if not d.js("!!" + inp):
        return False
    if option in field_value(d, label):
        return True
    d.key("Escape")
    time.sleep(0.2)
    d.click(inp, "属性不可用 " + label)
    if label == "品牌":
        # The brand list is filled by searching.
        time.sleep(0.5)
        d.js(inp + ".focus()")
        d.page.call("Input.insertText", text="无品牌" if option == NO_BRAND else option)
        time.sleep(2.5)  # picking from the list before the search answers stores a bare brand id
    # Options are unclassed leaf divs in the open dropdown panel (a portal outside the form).
    opt = ("[...document.querySelectorAll('[class*=ST_dropdownPanel] *')]"
           ".filter(e => __hl.vis(e) && e.childElementCount === 0 && __hl.norm(e.textContent) === %s).pop()" % json.dumps(option))
    for _ in range(3):
        d.wait("!!(" + opt + ")", 8, f"属性 {label} 没有选项 {option}")
        time.sleep(0.6)  # the list animates and re-renders while it loads; find and click in one step
        if d.js("(o => o ? (o.click(), true) : false)(%s)" % opt):
            break
    time.sleep(0.6)
    d.key("Escape")
    time.sleep(0.3)
    if option not in field_value(d, label):
        raise BrowserStop(f"属性 {label} 未能选中 {option}")
    return True


def field_value(d, label):
    """Text a select shows: its input value, or the selected label rendered beside it."""
    return d.js("(() => { const i = %s(%s); if (!i) return ''; const box = i.closest('[class*=select], [class*=Select]') || i.parentElement;"
                " return i.value + ' ' + __hl.norm(box.innerText) + ' ' + (i.title || ''); })()" % (FIELD_INPUT, json.dumps(label)))


PRICE_TABLE = ("[...document.querySelectorAll('table')].find(t => /库存/.test(t.innerText) && /拼单价/.test(t.innerText))")


def price_input(column):
    """Input under the price/stock table column whose header contains column."""
    return ("(() => { const t = %s; if (!t) return null; const ths = [...t.querySelectorAll('th')];"
            " const i = ths.findIndex(h => h.innerText.includes(%s)); const row = [...t.querySelectorAll('tbody tr')][0];"
            " return i < 0 || !row ? null : row.cells[i].querySelector('input'); })()" % (PRICE_TABLE, json.dumps(column)))


def fill(d, expr, text, message):
    d.type(expr, text, message)
    d.key("Tab")
    time.sleep(0.3)
    value = d.js("(%s).value" % expr)
    if value.replace(",", "") not in (text, text + ".00"):
        raise BrowserStop(f"{message}：页面显示为 {value}")


def publish(d, product, submit=True, ai=None):
    d.wait("location.pathname.startsWith('/goods/category') && !!document.querySelector('input[type=file]')",
           40, "发布页未加载，可能需要登录")
    d.check_origin()
    d.page.call("Page.bringToFront")  # background tabs throttle uploads
    d.viewport(1600, 1200)
    time.sleep(3)  # the upload widget is re-rendered after the page script loads
    d.dismiss_popups()
    # The upload tile shows "上传图片 (N/10)".
    count = "+((document.body?.innerText || '').match(/上传图片\\s*\\((\\d+)\\/10\\)/) || [0, 0])[1]"
    want = len(product["main"])
    for attempt in range(2):
        if d.js(count) >= want:
            break
        d.set_files("document.querySelector('input[type=file]')", product["main"])
        try:
            d.wait(count + " >= %d" % want, 60, "x")
        except BrowserStop:
            if attempt:
                raise BrowserStop("主图上传未完成（页面显示 %s/10）" % d.js(count)) from None
    time.sleep(2)
    title = "document.querySelector('input[placeholder^=商品标题组成]')"
    d.type(title, product["title"], "标题输入框不可用")
    path = find_category(d, product, ai) if ai else product["pdd_category"]
    product["类目"] = " > ".join(path)
    choose_category(d, path)
    if ai:
        d.watch(TEMPLATE)  # before 下一步: the goods page requests its template while loading
    next_button = "[...document.querySelectorAll('button')].filter(b => __hl.vis(b) && b.innerText.includes('下一步')).pop()"
    for attempt in range(3):
        time.sleep(2)  # a click right after the category settles is ignored
        if d.js("location.pathname.includes('/goods/goods_add')"):
            break
        d.click(next_button, "下一步按钮不可用")
        try:
            d.wait("location.pathname.includes('/goods/goods_add')", 15, "x")
            break
        except BrowserStop:
            if attempt == 2:
                raise BrowserStop("点击下一步后没有进入商品信息页") from None
    d.wait("!!(" + price_input("库存") + ")", 40, "商品信息页未加载")
    time.sleep(2)
    d.dismiss_popups()
    if ai:
        ai_props(d, product, ai, product["类目"])
    else:
        fill_props(d, product["pdd_props"], NO_BRAND if product["no_brand"] else product["brand"])
    single = round(product["price"] + 3, 2)
    fill(d, price_input("库存"), str(product["stock"]), "库存填写失败")
    fill(d, price_input("拼单价"), str(product["price"]), "拼单价填写失败")
    fill(d, price_input("单买价"), str(single), "单买价填写失败")
    ref = "document.querySelector('input[placeholder=应大于商品最大单买价]')"
    fill(d, ref, str(max(product["original_price"], single + 1)), "参考价填写失败")
    if not submit:
        return {"状态": "预览完成", "说明": "已填写发布页，未提交"}
    if product.get("draft"):
        d.click("[...document.querySelectorAll('button')].filter(b => __hl.vis(b) && __hl.norm(b.innerText) === '保存草稿').pop()",
                "未找到保存草稿按钮")
        d.wait("/保存成功|草稿保存成功|已保存/.test(document.body?.innerText || '')", 20, "保存草稿后没有收到成功提示")
        goods = re.search(r"goods_id=(\d+)", d.js("location.href"))
        return {"状态": "已存草稿", **({"商品ID": goods.group(1)} if goods else {}),
                "说明": "商家后台「商品管理 > 草稿箱」中可继续编辑发布"}
    d.click("[...document.querySelectorAll('button')].find(b => __hl.norm(b.innerText) === '提交并上架')", "提交按钮不可用")
    return wait_result(d)


def delist(d, item_id):
    """商品列表 → 按商品ID查询 → 该行「下架」→ 确定。"""
    d.wait("location.pathname.startsWith('/goods/goods_list') && document.body.innerText.includes('批量下架')", 40,
           "商品列表未加载，可能需要登录")
    d.check_origin()
    d.viewport(1600, 1200)
    time.sleep(1.5)
    d.dismiss_popups()
    d.type("document.querySelector('input[placeholder=多个查询请空格或逗号隔开依次输入]')", str(item_id), "商品ID查询框不可用")
    d.click("[...document.querySelectorAll('button')].find(b => __hl.norm(b.innerText) === '查询')", "查询按钮不可用")
    row = "[...document.querySelectorAll('tr')].find(r => r.innerText.includes('ID: %s'))" % item_id
    d.wait("!!(" + row + ")", 15, "商品列表中没有 %s" % item_id)
    time.sleep(1)
    if "已下架" in d.js("(%s).innerText" % row):
        return {"状态": "已下架", "商品ID": str(item_id), "说明": "商品原本就是下架状态"}
    d.click("[...(%s).querySelectorAll('*')].filter(e => e.childElementCount === 0 && __hl.vis(e)"
            " && __hl.norm(e.textContent) === '下架')[0]" % row, "该商品没有下架按钮")
    pop = ("[...document.querySelectorAll('[class*=PP_popover], [class*=Popover], [class*=MDL_inner]')]"
           ".filter(e => __hl.vis(e) && e.innerText.includes('确定下架')).pop()")
    d.wait("!!(" + pop + ")", 10, "下架确认框未出现")
    d.click("[...(%s).querySelectorAll('button')].find(b => __hl.norm(b.innerText) === '确定')" % pop, "下架确认按钮不可用")
    d.wait("(r => !r || r.innerText.includes('已下架'))(%s)" % row, 20, "下架后商品状态未变化")
    return {"状态": "已下架", "商品ID": str(item_id), "说明": "商品列表显示已下架"}


def wait_result(d):
    for _ in range(90):
        time.sleep(1)
        d.verification()
        url = d.js("location.href")
        m = re.search(r"/goods_add/success\?goods_id=(\d+)", url)
        if m:
            audit = "wait_audit=true" in url
            return {"状态": "待审核" if audit else "已上架", "商品ID": m.group(1),
                    "链接": "https://mobile.yangkeduo.com/goods.html?goods_id=" + m.group(1)}
        # Only the success page counts. Field errors and dialogs are reported, never confirmed blindly.
        errs = d.js(r"""[...document.querySelectorAll('[class*=Form_itemError], [class*=errorMsg], [class*=ErrorMsg],'
            + ' [class*=Toast], [class*=toast], [class*=MDL_inner]')]
          .filter(e => __hl.vis(e) && !e.closest('[class*=MaterialModal]'))
          .map(e => __hl.norm(e.innerText)).filter(s => s && s.length < 300)""")
        submitting = d.js("[...document.querySelectorAll('button')].some(b => __hl.norm(b.innerText) === '提交中')")
        if errs and not submitting and _ > 3:
            d.page.manual_action("拼多多未发布成功：" + "；".join(dict.fromkeys(errs))[:400])
    d.page.manual_action("拼多多提交后没有进入发布成功页，请在商家后台确认")
