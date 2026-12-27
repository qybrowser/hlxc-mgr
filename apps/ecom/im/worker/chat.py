"""The shop's Xianyu web IM tab: receive buyer pushes, keep watch on login, and send replies.

Sending is guarded twice. The target conversation must be the one open in the page, and its
newest message must still be the buyer message being answered. Anything else (a person
replied, the buyer wrote again, another chat is open, a draft is in the box) skips the send.
"""

import json
import re
import time

from client.identities.xianyu import PROBE
from core.browser import BrowserStop
from core.cdp_driver import VERIFICATION, Driver

from . import goofish

ORIGIN = "https://www.goofish.com"
IM_URL = ORIGIN + "/im"
LOGIN_CHECK = 120  # seconds between signed-in checks
SOCKET_GRACE = 60  # seconds without the IM socket before reloading the page
RELOAD_GAP = 300

HELPERS = r"""
window.__im = window.__im || {
  norm: s => String(s || '').replace(/@goofish$/, ''),
  info(el) {
    const k = Object.keys(el).find(k => k.startsWith('__reactFiber$')); let f = k && el[k];
    for (let d = 0; f && d < 20; d++, f = f.return) {
      const s = f.memoizedProps?.sessionInfo; if (s?.sessionId != null) return s;
    }
    return null;
  },
  rows() { return [...document.querySelectorAll('[class*="conversation-item--"]')]; },
  row(cid) { return this.rows().find(e => this.norm(this.info(e)?.sessionId) === this.norm(cid)) || null; },
  active() {
    const e = this.rows().find(e => /conversation-item-active--/.test(e.className));
    return e ? this.norm(this.info(e)?.sessionId) : '';
  },
  // The newest message is the lowest on screen; the list may be rendered in reverse DOM order.
  last() {
    let best = null, bottom = -Infinity;
    for (const r of document.querySelectorAll('[class*="message-row--"]')) {
      const b = r.getBoundingClientRect(); if (b.height && b.bottom > bottom) { best = r; bottom = b.bottom; }
    }
    if (!best) return null;
    const left = best.querySelector('[class*="message-text-left--"]');
    const right = best.querySelector('[class*="message-text-right--"]');
    const text = (left || right)?.innerText || '';
    return {side: left ? 'buyer' : right ? 'seller' : 'other', text};
  },
  composer() { return document.querySelector('[class*="sendbox--"] textarea') || document.querySelector('textarea'); },
  sendButton() {
    const box = document.querySelector('[class*="sendbox--"]') || document;
    return [...box.querySelectorAll('button,[role=button]')]
      .find(b => (b.innerText || '').replace(/\s+/g, '') === '发送') || null;
  },
  // The session data leaves nick/logo empty; read the row as displayed, like the agent_eshop extension.
  customer(cid) {
    const row = this.row(cid); if (!row) return {name: '', avatar: ''};
    const meta = v => !v || v.length > 64 || /^\d+$/.test(v) || /^(\d+\s*(秒|分钟|小时|天|周|月)前|昨天|今天|星期|\d{1,2}[-/:]\d{1,2})/.test(v);
    const name = [...row.querySelectorAll('[class*="nick"],[class*="name"],[title]')]
      .map(e => String(e.innerText || e.getAttribute('title') || '').trim().split('\n')[0]).find(v => !meta(v))
      || [...row.querySelectorAll('div,span')].filter(e => !e.children.length)
        .map(e => String(e.innerText || '').trim()).find(v => !meta(v)) || '';
    const img = row.querySelector('img[src^="http"]');
    return {name: name.slice(0, 64), avatar: img ? img.currentSrc || img.src : ''};
  }
};
"""


def same(a, b):
    """Rendered text loses some whitespace and emoji codes; compare loosely but on real content."""
    a, b = re.sub(r"\s+", "", a or ""), re.sub(r"\s+", "", b or "")
    return bool(a and b) and (a == b or (min(len(a), len(b)) >= 4 and (a in b or b in a)))


class Chat:
    def __init__(self, page, seller):
        self.page, self.seller = page, str(seller)
        self.d = Driver(page, ORIGIN)
        page.on_event = self.event
        self.queue, self.seen = [], set()
        self.sockets, self.socket_lost = set(), None
        self.login_checked, self.logged_in, self.reloaded = 0.0, True, 0.0

    # ---- page and pushes -------------------------------------------------------------------
    def start(self):
        self.page.call("Network.enable")
        self.page.call("Page.bringToFront")  # background tabs throttle timers and may never connect
        self.page.call("Page.navigate", url=IM_URL)
        self.socket_lost = time.monotonic()

    def event(self, e):
        method, p = e.get("method", ""), e.get("params", {})
        if method == "Network.webSocketCreated" and goofish.WS_HOST in p.get("url", ""):
            self.sockets.add(p["requestId"])
            self.socket_lost = None
        elif method == "Network.webSocketClosed" and p.get("requestId") in self.sockets:
            self.sockets.discard(p["requestId"])
            if not self.sockets:
                self.socket_lost = time.monotonic()
        elif method == "Network.webSocketFrameReceived" and p.get("requestId") in self.sockets:
            frame = goofish.frame_json(p["response"].get("payloadData", ""), p["response"].get("opcode", 1))
            if frame is not None:
                self.take(frame)
        elif not method.startswith("Network."):
            self.d.events.append(e)
            del self.d.events[:-50]

    def take(self, frame):
        for decoded in goofish.records(frame):
            m = goofish.message(decoded)
            if not m["cid"] or not m["peer"] or m["peer"] == self.seller or m["sender"] == self.seller:
                continue  # our own messages echo back through sync
            key = m["message_id"] or f"{m['cid']}|{m['peer']}|{m['text']}"
            if key in self.seen:
                continue
            self.seen.add(key)
            if len(self.seen) > 2000:
                self.seen = set(list(self.seen)[-1000:])
            m["received"] = time.monotonic()
            self.queue.append(m)

    def pump(self):
        try:
            self.page.call("Runtime.evaluate", expression="1")
        except BrowserStop:
            pass

    def next(self):
        self.pump()
        return self.queue.pop(0) if self.queue else None

    def js(self, expr):
        return self.d.js(HELPERS + ";" + expr)

    # ---- online state ----------------------------------------------------------------------
    def health(self):
        """(online, reason). Never solves anything itself: a person handles login and sliders."""
        self.pump()
        try:
            where = self.d.js("location.origin + location.pathname")
        except BrowserStop:
            return False, "消息页未响应，等待恢复"
        if not where.startswith(IM_URL):
            if "passport" in where or "login" in where:
                return False, "需要重新登录闲鱼，请在浏览器中扫码登录"
            if time.monotonic() - self.reloaded > 30:
                self.reload()
            return False, "消息页已离开，正在返回"
        try:
            if self.d.js(VERIFICATION):
                return False, "出现滑块或安全验证，请在浏览器中人工完成"
        except BrowserStop:
            pass
        now = time.monotonic()
        if now - self.login_checked > (LOGIN_CHECK if self.logged_in else 15):
            self.login_checked = now
            try:
                found = self.d.js(PROBE)
            except BrowserStop:
                found = None
            self.logged_in = bool(found) and str(found.get("external_id")) == self.seller
            if found and not self.logged_in:
                return False, "浏览器中登录的闲鱼账号与任务账号不符，已暂停回复"
        if not self.logged_in:
            return False, "闲鱼登录已失效，请在浏览器中重新登录"
        if self.socket_lost and now - self.socket_lost > SOCKET_GRACE:
            if now - self.reloaded > RELOAD_GAP:
                self.reload()
            return False, "消息连接已断开，正在重新连接"
        return True, ""

    def reload(self):
        self.reloaded = time.monotonic()
        self.socket_lost = time.monotonic()
        try:
            self.page.call("Page.navigate", url=IM_URL)
        except BrowserStop:
            pass

    def customer(self, cid):
        try:
            return self.js(f"__im.customer({json.dumps(cid)})") or {}
        except BrowserStop:
            return {}

    # ---- sending ---------------------------------------------------------------------------
    def wait(self, expr, seconds):
        until = time.monotonic() + seconds
        while time.monotonic() < until:
            try:
                value = self.js(expr)
            except BrowserStop:
                value = None
            if value:
                return value
            time.sleep(0.3)
        return None

    def open(self, cid):
        target = json.dumps(cid)
        if not self.js(f"!!__im.row({target})"):  # also (re)installs the helpers after a reload
            raise Skip("会话不在消息列表中")
        self.page.call("Page.bringToFront")
        if self.js("__im.active()") != cid.removesuffix("@goofish"):
            self.d.click(f"__im.row({target})", "会话不在消息列表中")
        if not self.wait(f"__im.active() === __im.norm({target})", 6):
            raise Skip("未能打开该会话")
        # The pane loads after the row turns active; let the previous chat's rows go first.
        time.sleep(0.8)
        if not self.wait("!!__im.last()", 8):
            raise Skip("会话消息未加载")
        time.sleep(0.5)

    def check(self, m):
        last = self.js("__im.last()")
        if not last:
            raise Skip("会话消息未加载")
        if last["side"] == "seller":
            raise Skip("会话中已有卖家回复，可能已人工处理")
        if last["side"] != "buyer" or not same(last["text"], m["text"]):
            raise Skip("买家又发了新消息或消息内容不一致，按新消息处理")

    def reply(self, m, text):
        """Send text into m's conversation. Returns a note; raises Skip when it is not safe."""
        cid = m["cid"]
        self.open(cid)
        self.check(m)
        if self.js("(__im.composer()?.value || '').trim().length"):
            raise Skip("输入框里有未发送的内容，可能有人正在回复")
        compact = re.sub(r"\s+", "", text)
        filled = (f"(__im.composer()?.value || '').replace(/\\s+/g, '') === {json.dumps(compact)}"
                  " && !!__im.sendButton() && !__im.sendButton().disabled")
        shown = (f"(l => !!l && l.side === 'seller' && l.text.replace(/\\s+/g, '')"
                 f".includes({json.dumps(compact[:20])}))(__im.last())")
        self.d.type("__im.composer()", "", "未找到消息输入框", clear=False)
        self.page.call("Input.insertText", text=text)
        try:
            if not self.wait(filled, 4):
                raise Skip("回复未能填入输入框")
            # Last look right before sending: still the same chat and the same buyer message.
            if self.js("__im.active()") != cid.removesuffix("@goofish"):
                raise Skip("发送前会话已切换")
            self.check(m)
            self.d.click("__im.sendButton()", "未找到发送按钮")
        except BaseException:
            self.clear()
            raise
        sent = self.wait(shown, 8)
        return "已发送" if sent else "已点击发送，页面未显示新消息，请人工确认"

    def clear(self):
        """Remove only the text this worker typed (callers checked the box was empty before)."""
        try:
            if self.js("(__im.composer()?.value || '').length"):
                self.d.type("__im.composer()", "", "未找到消息输入框", clear=True)
        except BrowserStop:
            pass


class Skip(Exception):
    """Not safe to send this reply; the message is logged and left to a person."""
