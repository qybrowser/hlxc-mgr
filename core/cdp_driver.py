"""Small helpers over core.browser.Page: real mouse clicks, text input, frames and file choosers.

Every element lookup is a JS expression that returns an Element (or null). The driver scrolls
it into view and clicks its centre with trusted input events, because several platform
widgets ignore synthetic clicks.
"""

import json
import time

from core.browser import BrowserStop

# Installed on demand in each document. Pure DOM helpers, no network access.
HELPERS = r"""
(() => {
  if (window.__hl) return;
  const vis = e => { if (!e) return false; const r = e.getBoundingClientRect();
    return r.width > 0 && r.height > 0 && getComputedStyle(e).visibility !== 'hidden'; };
  const norm = s => (s || '').replace(/\s+/g, ' ').trim();
  window.__hl = {
    vis, norm,
    // Deepest visible element whose normalised text equals (or starts with) the given text.
    text(t, root = document, prefix = false) {
      const all = [...root.querySelectorAll('*')].filter(e => {
        if (!vis(e) || ['SCRIPT', 'STYLE'].includes(e.tagName)) return false;
        const s = norm(e.innerText ?? e.textContent);
        return prefix ? s.startsWith(t) : s === t;
      });
      return all.filter(e => !all.some(o => o !== e && e.contains(o))).pop() || null;
    },
    texts(t, root = document) {
      const all = [...root.querySelectorAll('*')].filter(e => vis(e) && norm(e.innerText ?? e.textContent) === t);
      return all.filter(e => !all.some(o => o !== e && e.contains(o)));
    },
    box(e) { const r = e.getBoundingClientRect(); return [r.x + r.width / 2, r.y + r.height / 2]; },
  };
})();
"""


# Slider / security checks (Alibaba baxia & nocaptcha, PDD). They are left to a person.
VERIFICATION = r"""(() => {
  const t = document.body?.innerText || '';
  if (/拖动下方滑块|按住滑块|拖动到最右边|向右滑动完成验证|请完成安全验证/.test(t)) return true;
  if (document.querySelector('#baxia-dialog-content, .nc-container, #nc_1_n1z')) return true;
  return [...document.querySelectorAll('iframe')].some(f => /punish|captcha|baxia/.test(f.src) && __hl.vis(f));
})()"""
HUMAN_SECONDS = 300


def keep_on_error(page, step):
    """A half-filled form or an unexpected dialog is left open for the operator to see."""
    try:
        return step()
    except BrowserStop as exc:
        page.keep_open = True
        raise BrowserStop(f"{exc}（标签页已保留，请在浏览器中查看）") from None


class Driver:
    def __init__(self, page, origin):
        self.page = page
        self.origin = origin
        self.events = []
        self.checked = 0.0
        self.watched = None
        page.on_event = self.event

    def event(self, e):
        # Only responses a caller asked to watch are kept; the rest of the network traffic is dropped.
        if self.watched and e.get("method", "").startswith("Network."):
            pattern, seen, done = self.watched
            p = e.get("params", {})
            if e["method"] == "Network.responseReceived" and pattern.search(p["response"]["url"]):
                seen.add(p["requestId"])
            elif e["method"] == "Network.loadingFinished" and p["requestId"] in seen:
                done.append(p["requestId"])
            return
        self.events.append(e)

    def watch(self, pattern):
        """Start keeping the page's own responses whose URL matches pattern (read with responses())."""
        import re
        self.watched = (re.compile(pattern), set(), [])
        self.page.call("Network.enable")

    def responses(self):
        """Bodies of finished watched responses, newest first, parsed as JSON where possible."""
        self.js("1")  # let pending events arrive
        out = []
        for rid in reversed(self.watched[2]):
            try:
                body = self.page.call("Network.getResponseBody", requestId=rid).get("body", "")
                out.append(json.loads(body))
            except (BrowserStop, ValueError):
                continue
        return out

    def verification(self):
        """If the platform shows a slider, wait for a person to solve it. Returns the seconds spent."""
        self.checked = time.monotonic()
        try:
            if not self.js(VERIFICATION):
                return 0
        except BrowserStop:
            return 0
        start = time.monotonic()
        self.page.call("Page.bringToFront")
        while time.monotonic() - start < HUMAN_SECONDS:
            time.sleep(2)
            try:
                if not self.js(VERIFICATION):
                    time.sleep(2)  # let the page resume after the check
                    return time.monotonic() - start
            except BrowserStop:
                pass
        self.page.manual_action("平台弹出滑块/安全验证，%d 分钟内未完成" % (HUMAN_SECONDS // 60))

    # ---- evaluation -------------------------------------------------------------------------
    def js(self, expr, ctx=None):
        params = dict(expression=HELPERS + "\n;" + expr, returnByValue=True, awaitPromise=True, userGesture=True)
        if ctx:
            params["contextId"] = ctx
        for attempt in range(4):
            try:
                res = self.page.call("Runtime.evaluate", **params)
                break
            except BrowserStop:
                # The context disappears briefly while a page navigates or a frame reloads.
                if attempt == 3:
                    raise
                time.sleep(1)
        if "exceptionDetails" in res:
            detail = res["exceptionDetails"].get("exception", {}).get("description", "")
            raise BrowserStop("页面脚本执行失败：" + detail.split("\n")[0][:120])
        return res["result"].get("value")

    def wait(self, expr, seconds, message, ctx=None, interval=0.5):
        until = time.monotonic() + seconds
        expr = "(v => v instanceof Element ? true : v)(" + expr + ")"
        while True:
            try:
                value = self.js(expr, ctx)
            except BrowserStop as exc:
                # While a page is still loading, the probed nodes may not exist yet.
                if "脚本执行失败" not in str(exc):
                    raise
                value = None
            if value:
                return value
            if ctx is None and time.monotonic() - self.checked > 3:
                until += self.verification()  # time a person spends on a slider does not count
            if time.monotonic() > until:
                raise BrowserStop(message)
            time.sleep(interval)

    def check_origin(self):
        if self.js("location.origin") != self.origin:
            self.page.manual_action("页面已离开 " + self.origin + "，可能需要重新登录或验证")

    # ---- input ------------------------------------------------------------------------------
    def mouse(self, x, y):
        for kind in ("mouseMoved", "mousePressed", "mouseReleased"):
            self.page.call("Input.dispatchMouseEvent", type=kind, x=x, y=y, button="left", clickCount=1)

    def click(self, element_expr, message, ctx=None, offset=(0, 0)):
        """Click the element returned by element_expr, scrolled to the viewport centre."""
        xy = self.js(
            "(() => { const e = (" + element_expr + "); if (!e) return null;"
            " e.scrollIntoView({block: 'center', inline: 'center'}); return __hl.box(e); })()",
            ctx,
        )
        if not xy:
            raise BrowserStop(message)
        time.sleep(0.15)
        self.mouse(xy[0] + offset[0], xy[1] + offset[1])
        return xy

    def click_text(self, text, message, root="document", prefix=False):
        return self.click("__hl.text(%s, %s, %s)" % (json.dumps(text), root, "true" if prefix else "false"), message)

    def type(self, element_expr, text, message, clear=True):
        ok = self.js(
            "(() => { const e = (" + element_expr + "); if (!e) return false;"
            " e.scrollIntoView({block: 'center'}); e.focus();"
            " if (e.select) e.select(); else document.execCommand('selectAll');"
            " return document.activeElement === e || e.contains(document.activeElement); })()"
        )
        if not ok:
            raise BrowserStop(message)
        if clear:
            self.key("Backspace")
        if text:
            self.page.call("Input.insertText", text=text)

    def key(self, name):
        codes = {"Enter": 13, "Backspace": 8, "Escape": 27, "Tab": 9}
        for kind in ("keyDown", "keyUp"):
            self.page.call("Input.dispatchKeyEvent", type=kind, key=name, code=name,
                           windowsVirtualKeyCode=codes[name])

    # ---- frames and files -------------------------------------------------------------------
    def frame(self, url_part):
        def walk(node):
            yield node["frame"]
            for child in node.get("childFrames", []):
                yield from walk(child)

        frames = [f for f in walk(self.page.call("Page.getFrameTree")["frameTree"]) if url_part in f["url"]]
        if not frames:
            return None
        fid = frames[-1]["id"]
        try:
            ctx = self.page.call("Page.createIsolatedWorld", frameId=fid, worldName="hlxc")["executionContextId"]
        except BrowserStop:
            return None  # the frame is navigating; callers poll again
        return fid, ctx

    def fjs(self, url_part, expr):
        """Evaluate in a frame, resolving it again each time: picker frames reload themselves."""
        for attempt in range(20):
            found = self.frame(url_part)
            if found:
                try:
                    return self.js(expr, found[1])
                except BrowserStop as exc:
                    if "脚本执行失败" in str(exc) or attempt == 19:
                        raise
            time.sleep(1)
        raise BrowserStop("页面内嵌窗口不可用")

    def fwait(self, url_part, expr, seconds, message):
        until = time.monotonic() + seconds
        expr = "(v => v instanceof Element ? true : v)(" + expr + ")"
        while True:
            value = self.fjs(url_part, expr)
            if value:
                return value
            if time.monotonic() > until:
                raise BrowserStop(message)
            time.sleep(0.5)

    def wait_frame(self, url_part, seconds, message):
        until = time.monotonic() + seconds
        while time.monotonic() < until:
            found = self.frame(url_part)
            if found:
                return found
            time.sleep(0.5)
        raise BrowserStop(message)

    def set_files(self, input_expr, files, ctx=None):
        params = dict(expression=input_expr)
        if ctx:
            params["contextId"] = ctx
        obj = self.page.call("Runtime.evaluate", **params)["result"]
        if obj.get("subtype") != "node":
            raise BrowserStop("没有找到图片上传控件")
        self.page.call("DOM.setFileInputFiles", objectId=obj["objectId"], files=files)

    def choose_files(self, element_expr, files, message, seconds=10):
        """Click a control that opens a native file chooser and answer it with files."""
        self.page.call("Page.setInterceptFileChooserDialog", enabled=True)
        try:
            self.events.clear()
            self.click(element_expr, message)
            until = time.monotonic() + seconds
            while time.monotonic() < until:
                for event in self.events:
                    if event.get("method") == "Page.fileChooserOpened":
                        self.page.call("DOM.setFileInputFiles", backendNodeId=event["params"]["backendNodeId"],
                                       files=files)
                        return
                self.page.call("Runtime.evaluate", expression="1")  # pump events
                time.sleep(0.3)
            raise BrowserStop(message)
        finally:
            self.page.call("Page.setInterceptFileChooserDialog", enabled=False)

    def dismiss_popups(self, rounds=3):
        """Close promotional dialogs that block the page. Never touches confirm/submit buttons."""
        for _ in range(rounds):
            closed = self.js(r"""(() => {
              const sel = '.next-dialog-close, .ant-modal-close, [class*=dialog] [class*=close], [class*=Dialog] [class*=close],'
                + ' [class*=modal] [class*=close], [class*=Modal] [class*=close], [class*=popup] [class*=close]';
              // Only close buttons inside a fixed overlay: form widgets also carry "modal" class names.
              const floating = e => { for (let p = e; p && p !== document.body; p = p.parentElement)
                if (getComputedStyle(p).position === 'fixed') return true; return false; };
              const btn = [...document.querySelectorAll(sel)].filter(e => __hl.vis(e) && floating(e)
                && !/确定|确认|提交|删除|下架|发布/.test(e.innerText || ''))[0];
              if (!btn) return false;
              btn.click();
              return true;
            })()""")
            if not closed:
                return
            time.sleep(0.8)

    def viewport(self, width, height):
        self.page.call("Emulation.setDeviceMetricsOverride", width=width, height=height, deviceScaleFactor=1,
                       mobile=False)
