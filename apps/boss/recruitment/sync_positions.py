"""Refresh the catalog from an already open BOSS city homepage. Run before packaging."""

import argparse
import json
import re
from pathlib import Path

from core.browser import Browser

ROOT = Path(__file__).parent
READ_POSITIONS = """[...document.querySelectorAll('a[ka^=position_grandson_click_]')].map(a => [
  a.closest('.position-select-dropdown__main').querySelector('.position-select-title').textContent.trim(),
  a.closest('.position-select-dropdown__grandson').querySelector('.position-select-dropdown__label').textContent.trim(),
  a.textContent.trim(),
  a.getAttribute('ka').slice('position_grandson_click_'.length)
])"""


def build(rows):
    tree, codes = {}, {}
    for category, section, name, code in rows or []:
        if not all(isinstance(x, str) and x.strip() == x and 0 < len(x) <= 80
                   and x not in {"__proto__", "constructor", "prototype"} for x in (category, section, name)):
            raise ValueError("职位分类或名称异常")
        if not re.fullmatch("[0-9]{6}", code) or codes.setdefault(name, code) != code:
            raise ValueError(f"职位编码无效或存在重名冲突：{name}")
        leaves = tree.setdefault(category, {}).setdefault(section, [])
        if name not in leaves:
            leaves.append(name)
    if len(tree) < 20 or len(codes) < 700:
        raise ValueError("职位列表不完整，请确认 BOSS 城市首页已加载完整的职位类型菜单")
    return tree, codes


def update(rows):
    tree, codes = build(rows)
    spec_file = ROOT / "app.json"
    tree_file = ROOT / "frontend/filters.json"
    spec = json.loads(spec_file.read_text("utf8"))
    filters = json.loads(tree_file.read_text("utf8"))
    spec["params"]["position"]["choices"] = list(codes)
    filters["position"] = tree
    for path, data in ((spec_file, spec), (tree_file, filters), (ROOT / "worker/positions.json", codes)):
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", "utf8")
    print(f"{len(tree)} 个大类，{sum(map(len, tree.values()))} 个方向，{len(codes)} 个不同职位")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("port", type=int, help="本机已打开 BOSS 城市首页的 Chromium 调试端口")
    args = parser.parse_args()
    update(Browser(args.port).inspect("https://www.zhipin.com", READ_POSITIONS))
