"""The shop's PDD merchant chat tab (mms.pinduoduo.com/chat-merchant): read buyer messages, send replies.

The page is a Vue 2 app. Its Vuex store holds every conversation (`chatList`: buyer `userInfo`,
`lastMessage`, `messageList`) and the open one (`currentUserInfo`). Messages are
{from: {uid, role}, to, type, content, msg_id, ts, template_name, info}; buyers have role "user",
the shop "mall_cs"; type 0 is plain text; platform notices have no from.role.

from.role alone does not say a person wrote it (checked 2026-12-27). The platform injects messages
with role "user" too (template_name user_source "[当前用户来自 商品详情页]", mall_robot_same_answer,
merchant_robot_system_hint_*), and PDD's own shop robot answers as "mall_cs" (mall_robot_text_msg,
merchant_robot_open_guide_hint). What a buyer typed has role "user" and no template_name. The goods
the buyer came from are in the goods card (template user_goods_card, info.goodsID) and in
user_source (info.goods_info.goods_id), which arrives about a second after the first question.

Why the store and not the socket (checked 2026-12-24): live chat travels as binary frames on
titan-ws (a private format); m-ws only carries a JSON auth frame. The store is the page's own
decoded copy, so it is the steadier layer. shape() checks the fields used here; if they change,
the account shows offline with a clear reason instead of answering wrongly.

Sending is guarded like Xianyu: the target chat must be the open one and its newest message must
still be the buyer message being answered (same msg_id). Anything else skips the send.
"""

import json
import re
import time

from core.browser import BrowserStop
from core.cdp_driver import VERIFICATION, Driver

from .chat import Skip

ORIGIN = "https://mms.pinduoduo.com"
IM_URL = ORIGIN + "/chat-merchant/index.html"
LOGIN_CHECK = 120
POLL_GAP = 1.0  # seconds between store reads
TEXT = 0
ITEM_WAIT = 3  # seconds a fresh buyer message waits for the goods notice that follows it

HELPERS = r"""
window.__pdd = window.__pdd || {
  st() { return document.querySelector('#app')?.__vue__?.$store?.state || null; },
  now() { return Date.now() / 1000; },
  sec(ts) { ts = Number(ts) || 0; return ts > 1e12 ? ts / 1000 : ts; },
  view(m, c) {
    return {cid: String(c.userInfo?.uid || ''), id: String(m.msg_id || ''), role: m.from?.role || '',
            type: m.type, ts: this.sec(m.ts), text: m.type === 0 ? String(m.content || '') : ''};
  },
  // Platform automation: PDD's own shop robot and its hints. Not a person, never a shop reply.
  robot(m) { return /robot|_hint|guide/i.test(String(m.template_name || '')); },
  // What the buyer typed or sent (text, picture). Platform cards and notices carry a template_name.
  buyer(m) { return m.from?.role === 'user' && !m.template_name; },
  // A person on the shop side (a human agent, or this worker's own reply).
  staff(m) { return m.from?.role === 'mall_cs' && !this.robot(m); },
  goods(m) {
    const t = m.template_name, i = m.info || {};
    const id = t === 'user_goods_card' ? (i.goodsID || (String(i.linkUrl || '').match(/goods_id=(\d+)/) || [])[1])
             : t === 'user_source' ? i.goods_info?.goods_id : null;
    return id ? String(id) : '';
  },
  msgs(c) {
    const all = [...(c.messageList || [])];
    if (c.lastMessage && !all.some(x => x.msg_id === c.lastMessage.msg_id)) all.push(c.lastMessage);
    return all.filter(x => x).sort((a, b) => this.sec(a.ts) - this.sec(b.ts));
  },
  // Buyer messages of every conversation, newest pushes included (lastMessage may not be in messageList yet).
  // item: the goods the buyer is asking about: the newest goods card or source notice up to a few
  // seconds after the message (user_source lands just after the first question).
  incoming() {
    const st = this.st(); if (!st) return null;
    const out = [];
    for (const c of st.chatList || []) {
      const all = this.msgs(c), cards = all.filter(x => this.goods(x));
      for (const m of all.slice(-20)) {
        if (!this.buyer(m)) continue;
        const ts = this.sec(m.ts);
        const near = cards.filter(x => this.sec(x.ts) <= ts + 5);
        out.push({...this.view(m, c), item: near.length ? this.goods(near[near.length - 1]) : ''});
      }
    }
    return out;
  },
  chat(cid) {
    const st = this.st(); if (!st) return null;
    const cur = st.currentUserInfo;
    if (cur && String(cur.userInfo?.uid) === String(cid)) return cur;
    return (st.chatList || []).find(c => String(c.userInfo?.uid) === String(cid)) || null;
  },
  current() { return String(this.st()?.currentUserInfo?.userInfo?.uid || ''); },
  // Newest message from a person: the buyer, or a person on the shop side. Platform notices,
  // goods cards and PDD's own robot replies can land after a buyer message; they are neither a
  // new question nor a shop reply.
  last(cid) {
    const c = this.chat(cid); if (!c) return null;
    let m = null;
    for (const x of this.msgs(c))
      if (x.msg_id && (this.buyer(x) || this.staff(x))) m = x;
    return m ? this.view(m, c) : null;
  },
  // The fields this worker relies on; false means the page changed and replies must pause.
  shape() {
    const st = this.st(); if (!st) return 'loading';
    if (!Array.isArray(st.chatList) || !st.userInfo || !('currentUserInfo' in st)) return 'changed';
    const msgs = [];
    for (const c of st.chatList.slice(0, 5)) {
      if (!c.userInfo || c.userInfo.uid == null || !Array.isArray(c.messageList)) return 'changed';
      msgs.push(...c.messageList.slice(-10), c.lastMessage);
    }
    // Notices lack from/msg_id; people's messages must still look like {from: {role}, msg_id, type, ts}.
    const real = msgs.filter(m => m && typeof m === 'object');
    if (real.length && !real.some(m => m.from?.role && 'msg_id' in m && 'type' in m && 'ts' in m)) return 'changed';
    return 'ok';
  },
  row(cid) {
    for (const el of document.querySelectorAll('li.chat-item .chat-detail')) {
      if (String(el.__vue__?.chat?.userInfo?.uid) === String(cid))
        return el.closest('li.chat-item').querySelector('.chat-item-box') || el;
    }
    return null;
  },
  customer(cid) {
    const u = this.chat(cid)?.userInfo || {};
    return {name: String(u.nickname || '').slice(0, 64), avatar: String(u.avatar || '')};
  },
  composer() { return document.querySelector('#replyTextarea'); },
  sendButton() { return document.querySelector('.send-btn'); },
};
"""

MALL = """(async () => {
  const r = await fetch('/earth/api/mallInfo/commonMallInfo', {redirect: 'error', cache: 'no-store',
                                                                 signal: AbortSignal.timeout(5000)});
  if (!r.ok) return null;
  const mall = (await r.json())?.result;
  return mall?.mall_id ? String(mall.mall_id) : null;
})()"""


class PddChat:
    platform = "拼多多"

    def __init__(self, page, seller):
        self.page, self.seller = page, str(seller)
        self.d = Driver(page, ORIGIN)
        page.on_event = self.event
        self.queue, self.seen = [], set()
        self.since = None  # page clock when watching began; older messages are history
        self.polled = 0.0
        self.login_checked, self.logged_in, self.reloaded = 0.0, True, 0.0

    def event(self, e):
        if not e.get("method", "").startswith("Network."):
            self.d.events.append(e)
            del self.d.events[:-50]

    def start(self):
        self.page.call("Page.bringToFront")  # background tabs throttle timers and the socket
        self.page.call("Page.navigate", url=IM_URL)

    def js(self, expr):
        return self.d.js(HELPERS + ";" + expr)

    # ---- incoming --------------------------------------------------------------------------
    def poll(self):
        try:
            now, rows = self.js("[__pdd.now(), __pdd.incoming()]")
        except (BrowserStop, TypeError, ValueError):
            return
        if rows is None:
            return  # store not ready
        if self.since is None:
            self.since = now - 2
        for r in rows:
            key = r["id"] or f"{r['cid']}|{r['ts']}|{r['text']}"
            if key in self.seen:
                continue
            if not r["item"] and 0 <= now - r["ts"] < ITEM_WAIT:
                continue  # the goods notice may still be on its way; look again next poll
            self.seen.add(key)
            if r["ts"] < self.since or not r["cid"]:
                continue  # already there when the run started
            self.queue.append(dict(cid=r["cid"], sender=r["cid"], peer=r["cid"], message_id=r["id"],
                                   text=re.sub(r"\s+", " ", r["text"]).strip(), item_id=r["item"],
                                   received=time.monotonic()))
        if len(self.seen) > 4000:
            self.seen = set(list(self.seen)[-2000:])

    def next(self):
        if time.monotonic() - self.polled >= POLL_GAP:
            self.polled = time.monotonic()
            self.poll()
        return self.queue.pop(0) if self.queue else None

    # ---- online state ----------------------------------------------------------------------
    def health(self):
        try:
            where = self.d.js("location.origin + location.pathname")
        except BrowserStop:
            return False, "聊天页未响应，等待恢复"
        if not where.startswith(IM_URL):
            if "login" in where:
                return False, "需要重新登录拼多多商家后台，请在浏览器中扫码登录"
            if time.monotonic() - self.reloaded > 30:
                self.reload()
            return False, "聊天页已离开，正在返回"
        try:
            if self.d.js(VERIFICATION):
                return False, "出现滑块或安全验证，请在浏览器中人工完成"
            shape = self.js("__pdd.shape()")
        except BrowserStop:
            shape = "loading"
        if shape == "changed":
            return False, "拼多多聊天页结构有变化，已暂停回复，需要更新客服模板"
        if shape != "ok":
            return False, "聊天页正在加载"
        now = time.monotonic()
        if now - self.login_checked > (LOGIN_CHECK if self.logged_in else 15):
            self.login_checked = now
            try:
                mall = self.d.js(MALL)
            except BrowserStop:
                mall = None
            self.logged_in = mall == self.seller
            if mall and not self.logged_in:
                return False, "浏览器中登录的拼多多店铺与任务账号不符，已暂停回复"
        if not self.logged_in:
            return False, "拼多多登录已失效，请在浏览器中重新登录"
        return True, ""

    def reload(self):
        self.reloaded = time.monotonic()
        self.since = None  # re-baseline: what the reloaded page shows is history
        try:
            self.page.call("Page.navigate", url=IM_URL)
        except BrowserStop:
            pass

    def customer(self, cid):
        try:
            return self.js(f"__pdd.customer({json.dumps(cid)})") or {}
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
        if self.js("__pdd.current()") != cid:
            if not self.js(f"!!__pdd.row({target})"):
                raise Skip("会话不在聊天列表中")
            self.page.call("Page.bringToFront")
            self.d.click(f"__pdd.row({target})", "会话不在聊天列表中")
        if not self.wait(f"__pdd.current() === {target} && !!__pdd.composer()", 6):
            raise Skip("未能打开该会话")
        time.sleep(0.8)

    def check(self, m):
        last = self.js(f"__pdd.last({json.dumps(m['cid'])})")
        if not last:
            raise Skip("会话消息未加载")
        if last["role"] != "user":
            raise Skip("会话中已有店铺回复，可能已人工处理")
        if m["message_id"] and last["id"] != m["message_id"]:
            raise Skip("买家又发了新消息，按新消息处理")

    def reply(self, m, text):
        """Send text into m's conversation. Returns a note; raises Skip when it is not safe."""
        cid = m["cid"]
        self.open(cid)
        self.check(m)
        if self.js("(__pdd.composer()?.value || '').trim().length"):
            raise Skip("输入框里有未发送的内容，可能有人正在回复")
        compact = re.sub(r"\s+", "", text)
        filled = (f"(__pdd.composer()?.value || '').replace(/\\s+/g, '') === {json.dumps(compact)}"
                  " && !!__pdd.sendButton()")
        shown = (f"(l => !!l && l.role !== 'user' && l.text.replace(/\\s+/g, '')"
                 f".includes({json.dumps(compact[:20])}))(__pdd.last({json.dumps(cid)}))")
        self.d.type("__pdd.composer()", "", "未找到消息输入框", clear=False)
        self.page.call("Input.insertText", text=text)
        try:
            if not self.wait(filled, 4):
                raise Skip("回复未能填入输入框")
            if self.js("__pdd.current()") != cid:
                raise Skip("发送前会话已切换")
            self.check(m)
            self.d.click("__pdd.sendButton()", "未找到发送按钮")
        except BaseException:
            self.clear()
            raise
        sent = self.wait(shown, 8)
        return "已发送" if sent else "已点击发送，页面未显示新消息，请人工确认"

    def clear(self):
        try:
            if self.js("(__pdd.composer()?.value || '').length"):
                self.d.type("__pdd.composer()", "", "未找到消息输入框", clear=True)
        except BrowserStop:
            pass
