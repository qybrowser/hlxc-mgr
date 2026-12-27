"""Extract a concise result for both historic tracebacks and new worker failures."""

import re

from .logging_setup import redact


def summary(value):
    if not value:
        return ""
    value = str(value).strip()
    prefix = re.match(r"已保存 \d+ 条 · ", value)
    saved = prefix[0] if prefix else ""
    if "页面跳转至登录、验证或其他站点，已停止" in value:
        return saved + "页面跳转，采集已停止。请在浏览器检查登录或验证提示后再运行。"
    if "BrowserStop:" in value:
        return saved + redact(value.rsplit("BrowserStop:", 1)[1].strip().split("\n")[0])[:200]
    if (
        "Traceback (" in value
        or re.search(r'File ".+?", line \d+', value)
        or "\n" in value
        or "^^^^" in value
    ):
        return saved + "流程执行异常，请查看客户端日志"
    return redact(value)[:240]
