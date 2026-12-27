"""Taobao seller centre (千牛): publish an item; take it off shelf (kept for a later delist flow).

Category: Taobao's own category search gives leaf candidates, AI picks one.
Attributes: the publish form's schema (window.Json) lists each field and its options, AI picks values.
Selectors rely on the publish form's stable field ids (#sell-field-*), not on generated classes.
"""

import json
import re
import shutil
import tempfile
import time
import uuid
from pathlib import Path
from urllib.parse import quote

from core.browser import BrowserStop

from .driver import Driver, keep_on_error

ORIGIN = "https://item.upload.taobao.com"
NO_BRAND = {"value": 30025069481, "text": "无品牌/无注册商标"}  # 淘宝全类目通用的无品牌取值
PICKER = "sucai-selector"
ON_SALE = "https://myseller.taobao.com/home.htm/SellManage/on_sale"
MAIN_IMAGES = "document.querySelectorAll('#sell-field-mainImagesGroup img[src*=alicdn]').length"


CATEGORY_PAGE = ORIGIN + "/sell/ai/category.htm?force=true"
SEARCH = r"""(async words => { const out = [];
  for (const keyword of words) {
    const r = await fetch('/sell/ai/asyncOpt.htm?optType=retrievalDataAsyncOpt&jsonBody=' +
      encodeURIComponent(JSON.stringify({keyword})), {credentials: 'include'});
    const j = await r.json();
    for (const c of (j.data && j.data.category) || [])
      if (c.publish && c.leaf && !out.some(o => o.id === String(c.submitId || c.id)))
        out.push({id: String(c.submitId || c.id), path: c.path.join(' > ')});
  }
  return out; })(%s)"""
# Category attributes as the form defines them; 品牌/型号 are set through the URL.
# Only field kinds this module can fill are offered; number+unit fields (taoSirProp) are optional and skipped.
# Labels repeat within a category (two 适用空间), so each field is keyed by its id and names are made unique.
SCHEMA = r"""(() => { const ds = window.Json?.components?.catProp?.props?.dataSource || [];
  const shown = n => document.querySelector(`[id='sell-field-${n}'], [id='struct-${n}']`);
  const kinds = ['checkbox', 'select', 'combobox', 'input', 'multiSelect', 'radio'];
  const seen = {};
  return ds.filter(p => !['p-20000', 'p-20000~1'].includes(p.name) && p.label && kinds.includes(p.uiType) && shown(p.name))
    .map(p => { seen[p.label] = (seen[p.label] || 0) + 1;
      const options = Array.isArray(p.dataSource) && p.dataSource.length ? p.dataSource.map(o => String(o.text)).slice(0, 300) : null;
      return {id: p.name, name: seen[p.label] > 1 ? `${p.label}（${seen[p.label]}）` : p.label,
              required: !!p.required, multiple: false, unit: p.unit || '', options}; });  // multi-selects keep only one pick
})()"""


def find_category(browser, product, ai):
    """Leaf category id chosen by AI among Taobao's own search results."""
    with browser.tab(CATEGORY_PAGE) as page:
        d = Driver(page, ORIGIN)
        d.wait("document.readyState === 'complete' && location.pathname.startsWith('/sell/')", 40,
               "淘宝发布入口未加载，可能需要登录")
        d.check_origin()
        candidates = d.js(SEARCH % json.dumps(product["keywords"], ensure_ascii=False))
    if not candidates:
        raise BrowserStop("淘宝类目搜索没有结果（搜索词：%s），请在商品描述里写明商品名称" % "、".join(product["keywords"]))
    picked = ai.ask("category", platform="淘宝", brief=product["brief"], title=product["title"],
                    candidates=candidates[:60])["id"]
    if not picked:
        raise BrowserStop("AI 未能在淘宝候选类目中确定类目：" + "；".join(c["path"] for c in candidates[:5]))
    return picked, next(c["path"] for c in candidates if c["id"] == picked)


def publish_url(cat, model=""):
    """Open the form for a leaf category directly. 品牌/型号 are the category's key properties."""
    if not str(cat).isdigit():
        raise BrowserStop("淘宝类目ID需为数字")
    keys = {"p-20000": NO_BRAND}
    if model:
        keys["p-20000~1"] = model
    return (f"{ORIGIN}/sell/v2/publish.htm?catId={cat}&newRouter=1"
            f"&keyProps={quote(json.dumps(keys, ensure_ascii=False, separators=(',', ':')))}")


def field(fid, inner=""):
    # Two page generations exist: #sell-field-<id> and #struct-<id>.
    sel = ", ".join(f"[id='{p}{fid}'] {inner}".strip() for p in ("sell-field-", "struct-"))
    return "document.querySelector(%s)" % json.dumps(sel)


def fill(d, fid, text, message):
    for attempt in range(3):
        if attempt:
            d.key("Escape")  # a dropdown left open by the previous field can swallow the typing
            time.sleep(0.8)
        d.type(field(fid, "input"), text, message)
        d.key("Tab")
        time.sleep(0.3)
        value = d.js(field(fid, "input") + ".value")
        if value.replace(",", "") == text:
            return
    raise BrowserStop(f"{message}：页面显示为 {value}")


def open_overlay(d):
    return "[...document.querySelectorAll('.next-overlay-wrapper.opened')].pop()"


def choose(d, fid, values):
    shown = d.js(field(fid) + ".innerText")
    if all(v in shown.split("\n", 1)[-1] for v in values):
        return
    d.key("Escape")
    time.sleep(0.2)
    for value in values:
        # Some multi-selects close after each pick: reopen for every value.
        if not d.js("!!(%s?.querySelector('.info-content'))" % open_overlay(d)):
            d.click(field(fid, ".next-select"), "未找到属性 " + fid)
            d.wait(open_overlay(d) + "?.querySelector('.info-content')", 8, "属性选项未加载 " + fid)
        target = ("[...(%s).querySelectorAll('.info-content')].find(e => __hl.norm(e.innerText) === %s)"
                  % (open_overlay(d), json.dumps(value)))
        if not d.js("!!(" + target + ")"):
            # Long lists are searchable; narrow them before giving up.
            d.type(open_overlay(d) + ".querySelector('input')", value, "属性搜索框不可用 " + fid)
            time.sleep(1)
        d.click(target, f"属性 {fid} 没有选项「{value}」")
        time.sleep(0.4)
    d.key("Escape")
    time.sleep(0.3)
    shown = d.js(field(fid) + ".innerText")
    if not all(v in shown for v in values):
        raise BrowserStop(f"属性 {fid} 未能选中 {values}")


PROP_ID = ("(name => { const items = [...document.querySelectorAll('[id^=struct-p-], [id^=sell-field-p-]')];"
           " const hit = items.find(e => { const l = e.querySelector('label');"
           " return l && __hl.norm(l.innerText).replace(/[*：:]/g, '').trim() === name; });"
           " return hit ? hit.id.replace(/^(struct-|sell-field-)/, '') : null; })")


def fill_props(d, props, strict=True):
    """Category properties by their on-page label: dropdowns are chosen, text fields are typed.

    strict: every name must exist (hand-written props). AI props skip fields the form hides meanwhile."""
    unknown = []
    for name, values in props.items():
        fid = d.js("%s(%s)" % (PROP_ID, json.dumps(name)))
        if not fid:
            unknown.append(name)
            continue
        if d.js("!!" + field(fid, ".next-select")):
            choose(d, fid, values)
        elif d.js("!!" + field(fid, "input")):
            fill(d, fid, "、".join(values), "属性填写失败 " + name)
        else:
            unknown.append(name)
    if unknown and strict:
        raise BrowserStop("淘宝该类目没有这些属性：" + "、".join(unknown))


def ai_props(d, product, ai, category):
    fields = d.js(SCHEMA)
    if not fields:
        return
    answer = ai.ask("props", platform="淘宝", brief=product["brief"], title=product["title"],
                    category=category, fields=[{k: v for k, v in f.items() if k != "id"} for f in fields])
    spec = {f["name"]: f for f in fields}
    for name, values in answer["values"].items():
        f = spec.get(name)
        if not f:
            continue
        try:
            if f["options"] is None and d.js("!!" + field(f["id"], "input")):
                fill(d, f["id"], "、".join(values), "属性填写失败 " + name)
            elif d.js("!!" + field(f["id"], ".next-select")):
                choose(d, f["id"], values)
        except BrowserStop:
            if f["required"]:
                raise
            d.key("Escape")  # an optional attribute the form will not take is left empty
            time.sleep(0.3)
    if answer.get("missing"):
        raise BrowserStop("AI 无法确定淘宝必填属性：" + "、".join(answer["missing"]) + "，请在商品描述里补充")


# The picker's own scripts call input.click(); they run in the page world, not in our isolated world,
# so the patch is injected as a script element. A data flag keeps it from being applied twice.
NO_FILE_DIALOG = r"""(() => { if (document.documentElement.dataset.hlxcNoDialog) return 1;
  const s = document.createElement('script');
  s.textContent = `(() => { const click = HTMLInputElement.prototype.click;
    HTMLInputElement.prototype.click = function () { if (this.type === 'file') return; return click.call(this); };
    HTMLInputElement.prototype.showPicker = function () {}; })();`;
  document.documentElement.appendChild(s); s.remove();
  document.documentElement.dataset.hlxcNoDialog = '1'; return 1; })()"""


def picker_select(d, slot_expr, name, files, uploaded):
    """Open the material picker on one image slot and pick the library picture called name."""
    d.click(slot_expr, "图片位不可用")
    d.wait_frame(PICKER, 15, "图片空间未打开")
    d.fwait(PICKER, "document.body && document.body.innerText.includes('本地上传')", 20, "图片空间未加载")
    time.sleep(1.5)
    names = json.dumps([Path(f).name for f in files])
    present = d.fjs(PICKER, "%s.every(n => [...document.querySelectorAll('*')].some(e => e.childElementCount === 0"
                            " && __hl.norm(e.textContent) === n))" % names)
    if not uploaded and not present:
        # Upload every picture once, into the shop's picture space. 本地上传 calls click() on a file
        # input, which opens a Windows file dialog that nobody closes; the files are set over CDP
        # instead, so file inputs in the picker frame are kept from opening that dialog.
        d.fjs(PICKER, NO_FILE_DIALOG)
        d.fjs(PICKER, "__hl.text('本地上传').click()")
        d.fwait(PICKER, "document.querySelector('input[type=file]')", 10, "上传控件未出现")
        d.set_files("document.querySelector('input[type=file]')", files, d.frame(PICKER)[1])
        d.fwait(PICKER, "/%d 个文件上传成功/.test(document.body.innerText)" % len(files), 120, "图片上传未完成")
        d.fjs(PICKER, "(() => { const e = __hl.text('完成'); (e.closest('button') || e).click(); })()")
        time.sleep(1.5)
    card = ("[...document.querySelectorAll('*')].filter(e => e.childElementCount === 0 && __hl.norm(e.textContent) === %s)[0]"
            "?.closest('[class*=main-show]')?.querySelector('img')" % json.dumps(name))
    d.fwait(PICKER, "!!(" + card + ")", 20, "图片空间中没有 " + name)
    before = d.js(MAIN_IMAGES)
    d.fjs(PICKER, "(() => { const img = %s; ['mousedown','mouseup','click'].forEach(t => img.dispatchEvent("
                  "new MouseEvent(t, {bubbles: true, cancelable: true, view: window}))); })()" % card)
    d.wait(MAIN_IMAGES + " > %d" % before, 15, "图片未能选中 " + name)
    time.sleep(0.5)


def run(browser, product, ai):
    cat, path = find_category(browser, product, ai)
    with browser.tab(publish_url(cat, product.get("model", ""))) as page:
        d = Driver(page, ORIGIN)
        result = keep_on_error(page, lambda: publish(d, product, ai=ai, category=path))
    return {**result, "类目": path}


def publish(d, product, submit=True, ai=None, category=""):
    d.wait(field("title", "input"), 40, "发布页未加载，可能需要登录或类目权限")
    d.check_origin()
    d.viewport(1600, 1400)
    time.sleep(1)

    # 1:1 main pictures. The first pick uploads them all, the rest reuse the picture space.
    # Copies get a per-run name so a same-named older picture in the library is never picked.
    tag = uuid.uuid4().hex[:6]
    with tempfile.TemporaryDirectory(prefix="hlxc-tb-", ignore_cleanup_errors=True) as tmp:
        files = []
        for path in product["main"]:
            src = Path(path)
            dst = Path(tmp) / f"{src.stem[:20]}_{tag}{src.suffix.lower()}"
            shutil.copyfile(src, dst)
            files.append(str(dst))
        slots = ("[...document.querySelectorAll('#sell-field-mainImagesGroup div.main-content')]"
                 ".filter(e => __hl.norm(e.innerText) === '上传图片')[0]")
        for i, path in enumerate(files):
            before = d.js(MAIN_IMAGES)
            for attempt in range(3):
                try:
                    # Retries re-check the library, so already uploaded pictures are not uploaded again.
                    picker_select(d, slots, Path(path).name, files, uploaded=i > 0 and attempt == 0)
                    break
                except BrowserStop:
                    d.key("Escape")  # the picker frame sometimes disappears; close it and reopen
                    time.sleep(2)
                    if d.js(MAIN_IMAGES) > before:
                        break
                    if attempt == 2:
                        raise
    filled = d.js(MAIN_IMAGES)
    if filled < len(product["main"]):
        raise BrowserStop(f"主图只上传了 {filled} 张")

    d.type(field("title", "input"), product["title"], "标题输入框不可用")
    if ai:
        ai_props(d, product, ai, category)
    else:
        fill_props(d, product["tb_props"])

    fill(d, "price", str(product["price"]), "一口价填写失败")
    fill(d, "batchInventory-card", str(product["stock"]), "库存填写失败")

    d.click("__hl.text('立刻上架', document.querySelector('#sell-field-startTime'))", "上架时间选项缺失")
    d.click("__hl.text('48小时内发货', document.querySelector('#sell-field-tmDeliveryTime'))", "发货时间选项缺失")
    if not d.js("document.querySelector('#sell-field-tbExtractWay input[type=checkbox]').checked"):
        d.click("__hl.text('使用物流配送', document.querySelector('#sell-field-tbExtractWay'))", "物流配送选项缺失")
        time.sleep(1)
    if not d.js(field("tbExtractWay", ".next-select") + ".innerText.trim()"):
        d.click(field("tbExtractWay", ".next-select"), "运费模板不可选")
        first = open_overlay(d) + "?.querySelector('li, .next-menu-item, [role=option]')"
        d.wait("!!" + first, 8, "店铺没有运费模板，请先在千牛新建")
        d.click(first, "运费模板不可选")
        time.sleep(0.5)
    if not submit:
        return {"状态": "预览完成", "说明": "已填写发布页，未提交"}
    if product.get("draft"):
        return save_draft(d)

    d.click("[...document.querySelectorAll('button')].find(b => __hl.norm(b.innerText) === '提交宝贝信息')",
            "未找到提交按钮")
    return wait_result(d)


SAVED_AT = "((document.body?.innerText || '').match(/最后保存于\\s*([\\d-]+ [\\d:]+)/) || [])[1] || ''"


def save_draft(d):
    """保存草稿: the page confirms with a toast or a new 最后保存于 time."""
    before = d.js(SAVED_AT)
    time.sleep(1.1)  # the stamp has minute precision; a toast is the main signal
    d.click("[...document.querySelectorAll('button')].find(b => __hl.norm(b.innerText).includes('保存草稿'))",
            "未找到保存草稿按钮")
    d.wait("/保存成功|草稿保存成功|已保存|草稿箱最大保存/.test(document.body?.innerText || '') || (%s) !== %s"
           % (SAVED_AT, json.dumps(before)), 20, "保存草稿后没有收到成功提示")
    if d.js("(document.body?.innerText || '').includes('草稿箱最大保存')"):
        raise BrowserStop("淘宝草稿箱已满（最多 10 条），请在发布页「草稿」列表删除不用的草稿后重试")
    return {"状态": "已存草稿", "说明": "在千牛商品发布页底部「草稿」（信封图标）中打开，可继续编辑发布；草稿箱最多 10 条"}


def delist(d, item_id):
    """出售中的宝贝 → 按 ID 搜索 → 勾选 → 批量下架 → 确定。"""
    d.wait("location.href.includes('SellManage') && document.body.innerText.includes('批量下架')", 40,
           "出售中的宝贝页面未加载，可能需要登录")
    d.check_origin()
    d.viewport(1600, 1400)
    time.sleep(2)
    d.dismiss_popups()
    row = ("[...document.querySelectorAll('tr')].find(r => r.innerText.includes('ID:%s') && r.cells[0]"
           "?.querySelector('.next-checkbox'))" % item_id)
    d.type("document.querySelector('input[placeholder^=多个ID]')", str(item_id), "商品ID搜索框不可用")
    d.click("[...document.querySelectorAll('button')].find(b => __hl.norm(b.innerText) === '搜索')", "搜索按钮不可用")
    # Wait for the search result itself: the old list stays on screen until it re-renders.
    listed = "[...new Set(document.body.innerText.match(/ID:\\d+/g) || [])]"
    try:
        d.wait("(ids => ids.length === 1 && ids[0] === 'ID:%s')(%s)" % (item_id, listed), 20, "x")
    except BrowserStop:
        if d.js("(%s).includes('ID:%s')" % (listed, item_id)):
            raise BrowserStop("按商品ID搜索未生效，未执行下架")
        return {"状态": "未在售", "商品ID": str(item_id), "说明": "出售中列表没有该商品，可能已下架"}
    time.sleep(1.5)
    checked_ids = ("[...document.querySelectorAll('tr')].filter(r => r.cells[0]?.querySelector("
                   "'.next-checkbox-wrapper.checked, input[aria-checked=true]')).map(r => (r.innerText.match(/ID:(\\d+)/) || [])[1])"
                   ".filter(Boolean)")  # the select-all header row has no ID
    checked = d.js(checked_ids)
    for _ in range(3):
        if checked:
            break
        d.dismiss_popups()
        d.click("(%s).cells[0].querySelector('.next-checkbox')" % row, "商品勾选框不可用")
        time.sleep(1)
        checked = d.js(checked_ids)
    if checked != [str(item_id)]:
        raise BrowserStop("勾选的商品不正确：%s" % checked)
    d.click("__hl.text('批量下架')", "批量下架按钮不可用")
    dlg = ("[...document.querySelectorAll('.next-dialog, [role=dialog]')].filter(e => __hl.vis(e)"
           " && e.innerText.includes('确认下架'))[0]")
    d.wait("!!(" + dlg + ")", 10, "下架确认框未出现")
    ok_button = "[...(%s).querySelectorAll('button')].find(b => __hl.norm(b.innerText) === '确定')" % dlg
    for _ in range(3):
        time.sleep(1)  # the dialog animates in; an early click is swallowed
        if not d.js("!!(" + dlg + ")"):
            break
        d.click(ok_button, "下架确认按钮不可用")
    d.wait("!(" + row + ")", 20, "下架后商品仍在出售中列表")
    return {"状态": "已下架", "商品ID": str(item_id), "说明": "已从出售中移到仓库中"}


def wait_result(d):
    until = time.monotonic() + 60
    while time.monotonic() < until:
        time.sleep(1)
        until += d.verification()
        url = d.js("location.href")
        found = re.search(r"[?&](?:itemId|primaryId|id)=(\d{6,})", url)
        text = d.js("(document.body?.innerText || '').slice(0, 3000)")
        if found and ("成功" in text or "success" in url):
            return {"状态": "已上架", "商品ID": found.group(1), "链接": f"https://item.taobao.com/item.htm?id={found.group(1)}"}
        errors = d.js("[...document.querySelectorAll('.next-form-item-help, .sell-error, [class*=error-msg], .next-message-error')]"
                      ".filter(__hl.vis).map(e => __hl.norm(e.innerText)).filter(Boolean).slice(0, 6)")
        if errors:
            d.page.manual_action("淘宝提示：" + "；".join(errors))
    d.page.manual_action("提交后未出现成功页面，请在千牛核对")
