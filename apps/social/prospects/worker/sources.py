"""Only accept full first-party links. Never persist navigation tokens in results."""

import re
from urllib.parse import parse_qs, quote, unquote, urlsplit

NAMES = {"小红书": "xiaohongshu", "抖音": "douyin"}
ORIGINS = {"xiaohongshu": "https://www.xiaohongshu.com", "douyin": "https://www.douyin.com"}
FILTERS = {
    "xiaohongshu": {
        "sort": ["综合", "最新", "最多点赞", "最多评论", "最多收藏"],
        "scope": ["不限", "已看过", "未看过", "已关注"],
        "duration": ["不限"],
    },
    "douyin": {
        "sort": ["综合", "最新", "最多点赞"],
        "scope": ["不限", "关注的人", "最近看过", "还未看过"],
        "location": ["不限"],
    },
}


def parse_link(platform, url, *, discovered=False):
    origin = ORIGINS[platform]
    if not url.startswith(origin + "/") or re.search(r"[\s\\\x00-\x1f]", url) or len(url) > 4000:
        raise ValueError("请使用所选平台的完整 HTTPS 网页链接")
    parsed = urlsplit(url)
    path = parsed.path.rstrip("/")
    if platform == "xiaohongshu":
        match = re.fullmatch(r"/(?:explore|discovery/item|search_result)/([0-9a-fA-F]{24})", path)
        if match and (discovered or not path.startswith("/search_result/")):
            return match[1], origin + "/explore/" + match[1] + (
                "?" + parsed.query if parsed.query else ""
            )
        if path == "/search_result" and parse_qs(parsed.query).get("keyword", [""])[0].strip():
            return "", url
    else:
        match = re.fullmatch(r"/(video|note)/([0-9]{1,32})", path)
        if match:
            return match[2], origin + path
        if re.fullmatch("/search/[^/]+", path) and unquote(path[8:]).strip():
            return "", url
    raise ValueError("不支持此链接，请先打开分享短链，再复制作品页或搜索页完整地址")


def sources(params, platform):
    if NAMES.get(params["platform"]) != platform:
        raise ValueError("采集平台与账号不一致")
    for field, allowed in FILTERS[platform].items():
        if params[field] not in allowed:
            raise ValueError("当前平台不支持此搜索筛选项")
    lines = [v.strip() for v in params["sources"].splitlines() if v.strip()]
    keywords = params["source_type"] == "关键词"
    limit = 10 if keywords else 50
    if not 1 <= len(lines) <= limit:
        raise ValueError(f"请输入 1 至 {limit} 行{params['source_type']}")
    result = []
    for i, line in enumerate(dict.fromkeys(lines), 1):
        if keywords:
            if re.match(r"(https?://|www\.|xhslink\.com|v\.douyin\.com)", line, re.I) or len(line) > 80:
                raise ValueError(f"第 {i} 行请填写 80 字以内的关键词，不要填写链接")
            word = quote(line, safe="")
            path = (
                "/search_result?keyword=" + word + "&source=web_search_result_notes"
                if platform == "xiaohongshu"
                else "/search/" + word + "?type=video"
            )
            result.append(("", ORIGINS[platform] + path, line))
        else:
            try:
                ident, url = parse_link(platform, line)
            except ValueError as exc:
                raise ValueError(f"第 {i} 行{exc}") from None
            result.append((ident, url, "作品链接" if ident else "搜索链接"))
    return result
