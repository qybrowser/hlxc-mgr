"""IM 智能客服：常驻在闲鱼网页版消息页或拼多多商家后台聊天页，把买家咨询交给电商智能客服，并在对应会话里回复。

Runs until a person stops it (core.live). The run's records are a log of what happened to each
buyer message; message text stays in the 电商智能客服 service and is not copied here.
"""

import time

import httpx

from core.browser import Browser, BrowserStop
from core.live import report, stopping, wait

from .chat import Chat, Skip
from .pdd import PddChat

MAX_LOG = 480
CHATS = {"xianyu": (Chat, "闲鱼"), "pdd": (PddChat, "拼多多")}


class Relay:
    """The server asks the 电商智能客服 service; its API key never reaches this PC."""

    def __init__(self, channel):
        if not channel.get("base"):
            raise BrowserStop("缺少智能客服回调通道，请升级客户端")
        self.base, self.key = channel["base"], channel["key"]

    def ask(self, **payload):
        try:
            response = httpx.post(self.base + "/message", json=payload, headers={"X-Run-Key": self.key},
                                  timeout=100, trust_env=False)
        except httpx.HTTPError:
            raise Failed("服务端连接中断") from None
        if not response.is_success:
            try:
                detail = response.json().get("detail")
            except ValueError:
                detail = None
            raise Failed(detail if isinstance(detail, str) else f"服务端返回 {response.status_code}")
        return response.json()


class Failed(Exception):
    pass


class Log:
    def __init__(self):
        self.rows, self.counts = [], dict(收到=0, 已回复=0, 未发送=0, 转人工=0, 跳过=0, 失败=0)
        self.started = time.time()

    def add(self, m, result, note=""):
        self.counts[result if result in self.counts else "跳过"] += 1
        self.rows.append({"时间": time.strftime("%m-%d %H:%M:%S"), "会话": "…" + m["cid"].split("@")[0][-6:],
                          "结果": result, "说明": note[:200]})
        del self.rows[:-MAX_LOG]

    def status(self):
        c = self.counts
        extra = "".join(f" · {k} {c[k]} 条" for k in ("未发送", "转人工", "跳过", "失败") if c[k])
        return f"收到 {c['收到']} 条 · 已回复 {c['已回复']} 条" + extra

    def result(self):
        c = self.counts
        hours = (time.time() - self.started) / 3600
        summary = (f"运行 {hours:.1f} 小时，收到 {c['收到']} 条，已回复 {c['已回复']} 条，只生成未发送 {c['未发送']} 条，"
                   f"转人工 {c['转人工']} 条，跳过 {c['跳过']} 条，失败 {c['失败']} 条")
        return self.rows + [{"时间": time.strftime("%m-%d %H:%M:%S"), "会话": "", "结果": "本次运行汇总", "说明": summary}]


def handle(chat, relay, log, m, params):
    log.counts["收到"] += 1
    if not m["text"]:
        return log.add(m, "跳过", "非文字消息（图片、语音、卡片等），未交给智能客服")
    who = chat.customer(m["cid"])
    try:
        answer = relay.ask(cid=m["cid"], peer_user_id=m["peer"], message_id=m["message_id"] or m["cid"] + str(time.time()),
                           content=m["text"][:4000], customer_name=who.get("name") or "",
                           avatar_url=who.get("avatar") or "", item_id=m.get("item_id") or "")
    except Failed as exc:
        return log.add(m, "失败", "智能客服调用失败：" + str(exc))
    if answer.get("duplicate"):
        return log.add(m, "跳过", "这条消息之前已处理过")
    text = answer.get("reply") or ""
    if not text:
        if answer.get("status") == "WAITING_USER":
            return log.add(m, "转人工", "已转人工，等待人工客服回复，智能客服不再自动回复")
        if answer.get("status") == "HUMAN_ACTIVE":
            return log.add(m, "转人工", "人工客服接待中，智能客服不插话")
        return log.add(m, "跳过", f"智能客服未给出回复（会话状态 {answer.get('status') or '未知'}）")
    if params["send_mode"] != "自动发送":
        return log.add(m, "未发送", "只生成不发送：" + text[:150])
    if wait(max(0.0, params["reply_delay"] - (time.monotonic() - m["received"]))):
        return log.add(m, "跳过", "运行已停止，未发送")
    try:
        note = chat.reply(m, text)
    except Skip as exc:
        return log.add(m, "跳过", f"未发送：{exc}")
    except BrowserStop as exc:
        return log.add(m, "失败", f"发送失败：{exc}")
    log.add(m, "已回复", note)
    if answer.get("status") == "WAITING_USER":
        log.counts["转人工"] += 1


def execute(job):
    params, account, channel = job["params"], job["account"], job["channel"]
    if account["platform"] not in CHATS:
        raise BrowserStop("IM 智能客服暂只支持闲鱼和拼多多账号")
    if channel.get("protocol", "cdp") != "cdp":
        raise BrowserStop("需要 Chromium 内核的浏览器环境")
    relay, browser, log = Relay(channel), Browser(channel["port"]), Log()
    kind, label = CHATS[account["platform"]]
    report(None, f"正在打开{label}消息页")
    with browser.tab("about:blank") as page:
        chat = kind(page, account["external_id"])
        chat.start()
        wait(8)
        online_since = None
        while not stopping():
            online, reason = chat.health()
            if not online:
                online_since = None
                report(False, reason)
                wait(5)
                continue
            if online_since is None:
                online_since = time.monotonic()
                mode = "自动回复" if params["send_mode"] == "自动发送" else "只生成不发送"
                report(True, f"在线 · {mode} · {log.status()}")
            m = chat.next()
            if m is None:
                wait(1)
                continue
            try:
                handle(chat, relay, log, m, params)
            except BrowserStop as exc:
                log.add(m, "失败", str(exc))
            report(True, f"在线 · {log.status()}")
    report(None, "已停止 · " + log.status())
    return log.result()
