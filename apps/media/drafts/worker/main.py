"""The local draft path makes no platform or material requests."""

import hashlib
import tempfile
from pathlib import Path

import httpx

from core.browser import BrowserStop
from .rules import content, validate


def fetch(http, channel, asset, directory):
    with http.stream("GET", channel["base"] + "/" + asset) as res:
        res.raise_for_status()
        ext = res.headers["X-Media-Format"]
        if ext not in ("mp4", "mov", "jpg", "jpeg", "webp", "png"):
            raise BrowserStop("素材格式无效")
        file = directory / f"{asset}.{ext}"
        digest = hashlib.sha256()
        with file.open("xb") as f:
            for chunk in res.iter_bytes():
                digest.update(chunk)
                f.write(chunk)
        if digest.hexdigest() != res.headers["X-Media-Digest"]:
            raise BrowserStop("素材下载不完整")
        return str(file)


def execute(job):
    p, account = job["params"], job["account"]
    if not p.get("online"):
        return [
            {
                "标题": p["title"].strip(),
                "正文": p["body"],
                "字数": len(p["body"]),
                "目标平台": account["platform"],
                "目标账号": account["name"],
                "状态": "待审核",
            }
        ]
    from .publisher import publish

    validate(p, {account["platform"]})
    channel = job["channel"]
    try:
        with httpx.Client(trust_env=False, timeout=75, headers={"X-Run-Key": channel["key"]}) as http:

            def stage(name):
                res = http.post(channel["base"] + "/stage", json={"stage": name})
                if res.status_code == 409:
                    raise BrowserStop("该账号有相同稿件提交记录，请核对创作后台，已拦截重复提交")
                res.raise_for_status()

            stage("upload")
            with tempfile.TemporaryDirectory(prefix="hlxc-media-", ignore_cleanup_errors=True) as d:
                files = [fetch(http, channel, asset, Path(d)) for asset in p["assets"]]
                return [publish(channel, account, p, files, content(p), stage)]
    except httpx.HTTPError:
        raise BrowserStop("素材传输或发布授权失败，请检查网络和任务记录") from None
