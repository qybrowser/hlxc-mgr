"""Foreground actions are opt-in per task and tied to its managed helper."""
import base64
import json
import secrets
import time
from contextlib import suppress
from pathlib import Path
from tempfile import TemporaryDirectory

import httpx

from core.browser import BrowserStop

SCRIPT = Path(__file__).with_suffix(".js").read_text("utf8")


class PickerNotSet(Exception):
    pass


def act(page, target, args, *, text=None, image=None):
    token = secrets.token_hex(16)
    driver = page.driver
    headers = {"X-Agent-Token": driver["token"]}
    with httpx.Client(base_url=driver["url"], headers=headers, trust_env=False, timeout=45) as client:
        def send(action, **data):
            try:
                response = client.post("/managed/browser/" + action, json=dict(token=token, scale=1, **data))
                if action == "upload" and "选择框未能稳定保留凭证路径" in response.json().get("error", ""):
                    raise PickerNotSet()
                if response.is_success and response.json().get("ok"):
                    return
            except (httpx.HTTPError, ValueError):
                pass
            raise BrowserStop(f"HumanInput {target}/{action} 失败，请检查前台窗口、遮挡和缩放")

        # A late SPA title update can erase the tag while Windows resolves the
        # foreground owner. Retry only the reversible focus check, never the input.
        marker = "[PDD-FOCUS-" + token + "]"
        for attempt in range(3):
            page.call("Page.bringToFront")
            time.sleep(.25 * (attempt + 1))
            original = page.evaluate("document.title")
            tag = json.dumps(marker + original)
            page.evaluate("document.title=" + tag)
            try:
                send("focus")
                break
            except BrowserStop:
                if attempt == 2:
                    raise
            finally:
                page.evaluate("if(document.title===" + tag + ")document.title=" + json.dumps(original))
        xy = None
        for _ in range(24):
            hit = page.command(target, "position", **args)
            if hit.get("found") and hit == xy:
                break
            xy = hit
            time.sleep(.12)
        else:
            raise BrowserStop(f"HumanInput 无法定位 {target}，请检查页面和窗口焦点")
        point = dict(x=xy["x"], y=xy["y"], calibrated=True)
        try:
            markers = page.evaluate("(()=>{" + SCRIPT + "\nreturn anchors('" + token + "')})()")
            time.sleep(.22)
            send("calibrate", **markers)
            send("move", **point)
            if page.command(target, "recheck", **args) != xy:
                raise BrowserStop(f"HumanInput 点击前 {target} 已移动或被遮挡")
            if image is not None:
                data = base64.b64decode(image, validate=True)
                if not data.startswith(b"\xff\xd8\xff"):
                    raise BrowserStop("申诉凭证不是 JPEG，已停止上传")
                # The picker closes before Chromium reads chunks from the file.
                # Keep it alive through the final upload and form acknowledgement.
                folder = page.resources.enter_context(TemporaryDirectory())
                path = Path(folder) / "evidence.jpg"
                path.write_bytes(data)
                send("upload", **point, text=str(path))
                return
            send("click", **point)
            if text is not None:
                if not page.command(target, "focus_check", **args).get("found"):
                    raise BrowserStop("输入框已失去焦点")
                send("shortcut", **point, shortcut="select_all")
                if not page.command(target, "focus_check", **args).get("found"):
                    raise BrowserStop("输入前窗口焦点已变化")
                send("type", **point, text=text, wpm=95, allowTypos=False, errorRate=0)
        finally:
            with suppress(Exception):
                page.evaluate("document.querySelectorAll('[data-hlxc-anchor=\"" + token +
                              "\"]').forEach(n=>n.remove())")
