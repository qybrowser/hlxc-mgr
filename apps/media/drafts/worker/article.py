"""Native article editors have different cover steps from ordinary posts."""

import time
from pathlib import Path
from core.browser import BrowserStop

SCRIPT = Path(__file__).with_name("article.js").read_text("utf8").strip().strip(";")


def upload_cover(page, path, origin):
    ids = []

    def receive(event):
        if event["method"] == "Page.fileChooserOpened":
            ids.append(event["params"]["backendNodeId"])

    page.call("Page.setInterceptFileChooserDialog", enabled=True)
    page.on_event = receive
    try:
        page.call(
            "Runtime.evaluate",
            userGesture=True,
            expression="""(()=>{
            const label=[...document.querySelectorAll('span')].find(n=>n.innerText.trim()==='点击上传封面图'&&n.getClientRects().length)
            if(location.pathname.endsWith('/post/article'))label?.click()
        })()""",
        )
        for _ in range(15):
            if ids:
                break
            time.sleep(0.2)
            page.evaluate("true")
        if len(ids) != 1 or page.evaluate("location.origin") != origin:
            raise BrowserStop("抖音文章封面上传入口无法确认")
        page.call("DOM.setFileInputFiles", backendNodeId=ids[0], files=[path])
    finally:
        page.on_event = None
        page.call("Page.setInterceptFileChooserDialog", enabled=False)


def prepare(page, xhs, files, origin, wait):
    wait("article-open", 20, "未找到新建文章入口")
    wait("article-write", 25, "原生文章编辑器未就绪")
    wait("article-check", 5, "未能核对原生文章")
    if xhs:
        wait("article-cover", 12, "缺少添加封面入口")
        wait("article-style", 45, "小红书封面样式未就绪")
        wait("article-next", 30, "请检查长文字数或封面，下一步不可用")
        wait("article-final", 30, "未进入长文发布设置")
    else:
        upload_cover(page, files[0], origin)
        wait("article-crop", 25, "请在抖音文章编辑器核对封面裁剪")
        wait("article-cropped", 60, "文章封面未确认完成")
