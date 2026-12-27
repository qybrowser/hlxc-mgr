"""商品内容：任务里只填图片文件夹、商品描述、价格和库存；标题、描述、类目、属性由 AI 按平台生成。

主图文件夹：按文件名排序取前 5 张；文件名含 detail/详情 的视为详情图。
详情图文件夹（可选）：其中全部图片按文件名排序作为详情图。
"""

import re
from pathlib import Path

from core.browser import BrowserStop

IMAGE_EXT = {".jpg", ".jpeg", ".png"}
NO_BRAND = "无品牌"
MAX_BYTES = 3 * 1024 * 1024


def chars(text):
    """Taobao and PDD count a Chinese character as two."""
    return sum(1 if ord(c) < 128 else 2 for c in text)


def parse_props(text):
    """「属性名=值」每行一个；多个值用、或逗号分隔。（保留：手工指定属性时使用）"""
    props = {}
    for n, line in enumerate((text or "").splitlines(), 1):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        m = re.match(r"^([^=＝]+?)\s*[=＝]\s*(.+)$", line)
        name, value = (m.group(1).strip(), m.group(2)) if m else ("", "")
        values = [v.strip() for v in re.split(r"[、,，]", value) if v.strip()]
        if not name or not values:
            raise BrowserStop(f"属性第 {n} 行格式应为「属性名=值」：{line}")
        props[name] = values
    return props


def item_ids(text, platform_name):
    """「闲鱼:123 淘宝:456」或单个ID。返回本平台的ID。（保留：下架流程使用）"""
    text = (text or "").strip()
    if not text:
        return ""
    pairs = re.findall(r"(闲鱼|淘宝|拼多多)\s*[:：=]\s*(\d+)", text)
    if pairs:
        return dict(pairs).get(platform_name, "")
    ids = re.findall(r"\d{6,}", text)
    if len(ids) > 1:
        raise BrowserStop("多个商品ID请写成「闲鱼:ID 淘宝:ID 拼多多:ID」")
    return ids[0] if ids else ""


def folder(value, label):
    root = Path((value or "").strip().strip('"'))
    if not str(root).strip() or str(root) == ".":
        return None
    if not root.is_dir():
        raise BrowserStop(f"{label}不存在：{root}（路径需在执行任务的电脑上）")
    return sorted(p for p in root.iterdir() if p.is_file() and p.suffix.lower() in IMAGE_EXT)


def images(main_dir, detail_dir):
    files = folder(main_dir, "主图文件夹")
    if files is None:
        raise BrowserStop("请填写主图文件夹")
    detail = [p for p in files if re.search(r"detail|详情", p.stem, re.I)]
    main = [p for p in files if p not in detail][:5]
    extra = folder(detail_dir, "详情图文件夹")
    if extra is not None:
        detail = extra
    if not main:
        raise BrowserStop(f"主图文件夹里没有 jpg/png 图片：{main_dir}")
    for p in main + detail:
        if p.stat().st_size > MAX_BYTES:
            raise BrowserStop(f"图片超过 3MB，平台会拒收：{p.name}")
    return [str(p) for p in main], [str(p) for p in detail[:20]]


def build(p):
    brief = p["description"].strip()
    if len(brief) < 4:
        raise BrowserStop("请填写商品描述，AI 会据此生成标题、描述并识别类目和属性")
    price, original, stock = p["price"], p["original_price"], p["stock"]
    if not 1 <= price < original:
        raise BrowserStop("售价需大于 0 且低于原价")
    main, detail = images(p.get("images_dir", ""), p.get("detail_dir", ""))
    return {
        "brief": brief,
        "brand": NO_BRAND,  # 平台品牌库里没有时一律选无品牌，品牌名由 AI 写进标题
        "no_brand": True,
        "model": "",
        "price": price,
        "original_price": original,
        "stock": stock,
        "main": main,
        "detail": detail,
        "draft": p.get("publish_mode", "直接发布") == "保存到草稿",
        # Filled per platform by AI: title, description, keywords, model.
    }
