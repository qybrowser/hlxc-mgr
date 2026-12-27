import re
from datetime import datetime, timedelta

# One visibility choice for both platforms, written in each platform's own words.
SCOPES = {
    "xiaohongshu": {"公开": "公开可见", "好友可见": "仅互关好友可见", "仅自己可见": "仅自己可见"},
    "douyin": {"公开": "公开", "好友可见": "好友可见", "仅自己可见": "仅自己可见"},
}
# Earliest scheduled time each platform accepts; both allow at most 14 days ahead.
LEAD = {"xiaohongshu": timedelta(hours=1), "douyin": timedelta(hours=2)}
FORMAT = "%Y-%m-%d %H:%M"


def scheduled(params, platforms, now=None):
    """Parse the shared schedule ("" = publish at once) and check every selected platform accepts it."""
    value = params.get("schedule", "").strip()
    if not value:
        return None
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2} \d{2}:\d{2}", value):
        raise ValueError("定时发布时间格式为 2026-01-31 18:30")
    try:
        at = datetime.strptime(value, FORMAT)
    except ValueError:
        raise ValueError("定时发布时间不是有效日期") from None
    now = now or datetime.now()
    lead = max(LEAD[p] for p in platforms)
    if at < now + lead or at > now + timedelta(days=14):
        raise ValueError(f"定时发布需在 {lead.seconds // 3600} 小时后、14 天内")
    if params.get("draft"):
        raise ValueError("存为草稿时不能设置定时发布")
    return at


def content(params):
    tags = list(dict.fromkeys(v for v in re.split(r"[\s#，,]+", params["topics"].strip()) if v))
    return params["body"].strip() + ("\n" + " ".join("#" + v for v in tags) if tags else "")


def validate(params, platforms):
    if not platforms or platforms - {"xiaohongshu", "douyin"}:
        raise ValueError("在线发布只支持已绑定的小红书、抖音账号")
    if params.get("draft") and params["submit"]:
        raise ValueError("存为草稿和正式发布只能选一个")
    if params.get("scope", "公开") not in SCOPES["douyin"]:
        raise ValueError("可见范围无效")
    scheduled(params, platforms)
    kind = params["kind"]
    if kind == "文本":
        if len(params["assets"]) > 1 or ("douyin" in platforms and len(params["assets"]) != 1):
            raise ValueError("抖音原生文章需要上传一张封面")
        if len(params["xhs_intro"]) > 1000:
            raise ValueError("小红书长文简介最多 1000 字")
        if len(params["dy_summary"]) > 30:
            raise ValueError("抖音文章摘要最多 30 字")
    count = len(params["assets"])
    maximum = 18 if "xiaohongshu" in platforms else 30
    if kind == "图文" and not 1 <= count <= maximum:
        raise ValueError(f"请上传 1 至 {maximum} 张图片")
    if kind == "视频" and count != 1:
        raise ValueError("请上传一个视频文件")
    title_limit = 30 if platforms == {"douyin"} and kind != "图文" else 20
    body_limit = 20000 if kind == "文本" else 1000
    if len(params["title"].strip()) > title_limit or len(content(params)) > body_limit:
        raise ValueError(f"标题最多 {title_limit} 字，正文和话题合计最多 {body_limit} 字")
