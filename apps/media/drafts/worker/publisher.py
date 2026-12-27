"""Operate a fresh creator tab. A click alone never means a successful post."""

import json
import time
from pathlib import Path
from urllib.parse import urlsplit

from client.identities import identify
from . import article
from .rules import SCOPES
from core.browser import Browser, BrowserStop

URLS = {
    "xiaohongshu": "https://creator.xiaohongshu.com/publish/publish?source=official",
    "douyin": "https://creator.douyin.com/creator-micro/content/upload",
}
SCRIPT = Path(__file__).with_name("editor.js").read_text("utf8").strip().strip(";")
# Content lists used to confirm a publish when the editor shows no receipt.
MANAGERS = {
    "xiaohongshu": "https://creator.xiaohongshu.com/new/note-manager",
    "douyin": "https://creator.douyin.com/creator-micro/content/manage",
}
COUNT = r"""((title) => [...document.querySelectorAll('body *')].filter(n => n.getClientRects().length
  && n.childElementCount === 0 && (n.innerText || '').includes(title)).length)(%s)"""


def listed(browser, platform, title):
    """How many entries in the platform's content list carry this title (None if the list never loads)."""
    with browser.tab(MANAGERS[platform]) as page:
        for _ in range(20):
            time.sleep(1)
            if page.evaluate("document.readyState") == "complete" and page.evaluate(
                "document.querySelectorAll('body *').length > 200"
            ):
                time.sleep(3)  # the list renders after the shell
                return page.evaluate(COUNT % json.dumps(title))
    return None


def control(page, xhs, captions=("发布",)):
    """Locate the unique publish (or save-draft) button, including Xiaohongshu's web component."""
    root = page.call("DOM.getDocument", depth=0)["root"]["nodeId"]
    selector = "xhs-publish-btn" if xhs else "button"
    ids = page.call("DOM.querySelectorAll", nodeId=root, selector=selector)["nodeIds"]

    def walk(node):
        yield node
        for key in ("children", "shadowRoots"):
            for child in node.get(key, []):
                yield from walk(child)

    matches = []
    for node_id in ids:
        tree = page.call("DOM.describeNode", nodeId=node_id, depth=-1, pierce=True)["node"]
        for n in walk(tree):
            if n["nodeName"] != "BUTTON":
                continue
            title = "".join(a.get("nodeValue", "") for a in walk(n) if a["nodeName"] == "#text").strip()
            if title in captions:
                matches.append(n["backendNodeId"])
    if len(matches) != 1:
        raise BrowserStop(f"未找到唯一的「{captions[0]}」按钮，请核对平台编辑器")
    return page.call("DOM.resolveNode", backendNodeId=matches[0])["object"]["objectId"]


def button(page, object_id, origin, click=False, captions=("发布",)):
    func = """function(expected,click,captions){
       if(location.origin!==expected||!this.isConnected||this.disabled||
          this.getAttribute('aria-disabled')==='true'||!this.getClientRects().length||
          !captions.includes(this.innerText.trim())||getComputedStyle(this).visibility==='hidden')return false;
       if(click)this.click();
       return true
    }"""
    reply = page.call(
        "Runtime.callFunctionOn",
        objectId=object_id,
        functionDeclaration=func,
        arguments=[{"value": origin}, {"value": click}, {"value": list(captions)}],
        returnByValue=True,
        userGesture=click,
    )
    if not reply.get("result", {}).get("value"):
        raise BrowserStop(f"「{captions[0]}」按钮不可用，未执行点击")


def publish(channel, account, params, files, body, stage):
    platform = account["platform"]
    if channel.get("protocol", "cdp") != "cdp":
        raise BrowserStop("发布需要 Chromium")
    browser = Browser(channel["port"])

    def identity():
        if identify(browser, platform).get("external_id") != account["external_id"]:
            raise BrowserStop("登录账号与任务账号不符或已退出")

    identity()
    xhs = platform == "xiaohongshu"
    params = {**params, "scope": SCOPES[platform][params.get("scope", "公开")], "schedule": params.get("schedule", "").strip()}
    draft = bool(params.get("draft"))
    captions = ("暂存离开",) if draft else ("发布", "定时发布") if params["schedule"] else ("发布",)
    url = URLS[platform]
    origin = urlsplit(url).scheme + "://" + urlsplit(url).netloc
    with browser.tab(url) as page:

        def command(action):
            args = json.dumps([action, xhs, params, body], ensure_ascii=True)
            script = article.SCRIPT if action.startswith("article-") else SCRIPT
            # Some platform dropdowns ignore script clicks; the page asks for a real mouse click instead.
            # Douyin's editor drops "\n" from inserted text; the page asks for the body to be typed.
            typed = False
            for _ in range(6):
                if page.evaluate("location.origin") != origin:
                    page.manual_action("未进入对应创作后台，请核对登录状态")
                data = page.evaluate("(" + script + ")(..." + args + ")")
                if data.get("stop"):
                    page.manual_action(data["stop"])
                if data.get("type") is not None:
                    if typed:
                        page.manual_action("正文分段输入后仍未生效，请在保留的标签页手动处理")
                    typed = True
                    type_lines(data["type"])
                    continue
                if not data.get("mouse"):
                    return data
                x, y = data["mouse"]
                page.call("Input.dispatchMouseEvent", type="mouseMoved", x=x, y=y)
                for kind in ("mousePressed", "mouseReleased"):
                    page.call("Input.dispatchMouseEvent", type=kind, x=x, y=y, button="left", clickCount=1)
                time.sleep(0.8)
            page.manual_action("平台选项点击后未生效，请在保留的标签页手动设置")

        def key(name, code):
            for kind in ("keyDown", "keyUp"):
                extra = dict(text="\r") if name == "Enter" and kind == "keyDown" else {}
                page.call("Input.dispatchKeyEvent", type=kind, key=name, code=name,
                          windowsVirtualKeyCode=code, nativeVirtualKeyCode=code, **extra)

        def type_lines(lines):
            """Type paragraphs with a real Enter between them; never after the last line, whose
            trailing #话题 may have opened the topic list (Enter would pick a topic there)."""
            page.call("Page.bringToFront")
            for i, line in enumerate(lines):
                if line:
                    page.call("Input.insertText", text=line)
                    time.sleep(0.15)
                if i < len(lines) - 1:
                    if "#" in line:
                        key("Escape", 27)  # close the topic list before the line break
                        time.sleep(0.2)
                    key("Enter", 13)
                    time.sleep(0.1)
            time.sleep(0.5)

        def wait(action, seconds, message):
            until = time.monotonic() + seconds
            while time.monotonic() < until:
                data = command(action)
                if data.get("ok"):
                    return data
                time.sleep(0.65)
            page.manual_action(message)

        wait("select", 25, "未找到目标发布类型")
        if params["kind"] == "文本":
            page.keep_open = True
            article.prepare(page, xhs, files, origin, wait)
        else:
            info = wait("file", 15, "没有匹配的素材上传控件")
            if len(files) > 1 and not info.get("multiple"):
                raise BrowserStop("平台当前控件不接受多图")
            root = page.call("DOM.getDocument")["root"]["nodeId"]
            elements = page.call("DOM.querySelectorAll", nodeId=root, selector='input[type="file"]')[
                "nodeIds"
            ]
            page.call("DOM.setFileInputFiles", nodeId=elements[info["index"]], files=files)
            wait("ready", 600 if params["kind"] == "视频" else 90, "未确认素材上传完成或编辑器未就绪")
        page.keep_open = True
        if not command("fill").get("ok"):
            raise BrowserStop("无法填写稿件")
        time.sleep(0.8)
        if not command("check").get("ok"):
            raise BrowserStop("无法核对稿件")
        target = control(page, xhs, captions)
        # Platform validation can still be in progress after cover processing.
        for attempt in range(9):
            try:
                button(page, target, origin, captions=captions)
                break
            except BrowserStop:
                if attempt == 8:
                    raise
                time.sleep(1)
                target = control(page, xhs, captions)
        when = f"，定时 {params['schedule']}" if params["schedule"] else ""
        def checked():
            identity()
            # The identity probe may activate its own (frozen) tab; return focus to the editor.
            page.call("Page.bringToFront")
            time.sleep(0.5)

        def press(target):
            """Xiaohongshu ignores script clicks on 发布/暂存离开: press with a real mouse event."""
            # A hidden tab takes the click but Xiaohongshu only finishes publishing once it is visible.
            page.call("Page.bringToFront")
            for _ in range(10):
                if page.evaluate("document.visibilityState") == "visible":
                    break
                time.sleep(0.5)
            else:
                page.manual_action("发布页不在前台，请保持启元浏览器窗口打开（不要最小化）后重试")
            button(page, target, origin, captions=captions)
            page.call("DOM.scrollIntoViewIfNeeded", objectId=target)
            time.sleep(0.8)  # let the scroll settle before measuring
            quad = page.call("DOM.getBoxModel", objectId=target)["model"]["content"]
            x, y = (quad[0] + quad[4]) / 2, (quad[1] + quad[5]) / 2
            page.call("Input.dispatchMouseEvent", type="mouseMoved", x=x, y=y)
            for kind in ("mousePressed", "mouseReleased"):
                page.call("Input.dispatchMouseEvent", type=kind, x=x, y=y, button="left", clickCount=1)

        if draft:
            checked()
            for attempt in range(2):
                if attempt:
                    # Only press again while the editor (and so the unsaved draft) is still there.
                    target = control(page, xhs, captions)
                press(target)
                for _ in range(20):
                    time.sleep(0.3)
                    if page.evaluate("location.origin") == origin and command("receipt").get("status"):
                        page.keep_open = False
                        return {"状态": "已存草稿", "说明": "已在平台点击暂存，请在创作后台草稿箱查看"}
            raise BrowserStop("点击暂存后未看到保存提示，请在创作后台草稿箱核对")
        if not params["submit"]:
            return {"状态": "预览完成", "说明": f"素材和正文已填入{when}，未点击发布，请查看保留的创作页面"}
        title = params["title"].strip()
        before = listed(browser, platform, title)  # opens the content list in its own tab
        checked()
        if not command("check").get("ok"):
            raise BrowserStop("提交前核对失败")
        target = control(page, xhs, captions)
        stage("reserve")
        press(target)  # exactly once: a publish is never pressed twice
        for _ in range(90):
            time.sleep(0.5)
            data = command("receipt")
            if data.get("status"):
                page.keep_open = False
                return {"状态": data["status"], "说明": f"已收到平台回执{when}，最终状态以创作后台为准"}
        # No toast: the content list is the evidence. A new entry with this title means it went through.
        for _ in range(3):
            after = listed(browser, platform, title)
            if before is not None and after is not None and after > before:
                page.keep_open = False
                return {"状态": "已提交审核", "说明": f"作品管理已出现该稿件{when}，最终状态以创作后台为准"}
            time.sleep(10)
        raise BrowserStop("提交后未获取明确结果，请核验平台记录")
