"""AI through the server: the API key never reaches the executing PC."""

import httpx

from core.browser import BrowserStop

STEPS = {"copy": "生成标题和描述", "category": "识别类目", "props": "识别商品属性"}


class Writer:
    def __init__(self, channel):
        if not channel.get("base"):
            raise BrowserStop("缺少 AI 回调通道，请升级客户端")
        self.base, self.key = channel["base"], channel["key"]

    def ask(self, step, **payload):
        try:
            response = httpx.post(self.base + "/" + step, json=payload, headers={"X-Run-Key": self.key},
                                  timeout=100, trust_env=False)
        except httpx.HTTPError:
            raise BrowserStop(f"AI {STEPS[step]}失败：服务端连接中断") from None
        if not response.is_success:
            try:
                detail = response.json().get("detail")
            except ValueError:
                detail = None
            raise BrowserStop(f"AI {STEPS[step]}失败：{detail if isinstance(detail, str) else response.status_code}")
        return response.json()
