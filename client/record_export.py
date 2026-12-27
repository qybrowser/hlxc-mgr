"""Save verified module archives in the folder selected by the desktop user."""

import os
import re
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.parse import unquote
from zipfile import BadZipFile, ZipFile

import httpx


def choose_folder(window):
    import webview

    kind = webview.FileDialog.FOLDER if hasattr(webview, "FileDialog") else webview.FOLDER_DIALOG
    selection = window.create_file_dialog(kind)
    if not selection:
        return None
    return Path(selection[0] if isinstance(selection, (list, tuple)) else selection)


def save_export(window, url, token, workflow, permitted):
    if not re.fullmatch(r"[a-z][a-z0-9_]*\.[a-z][a-z0-9_]*", workflow):
        return {"error": "业务模块无效"}
    folder = choose_folder(window)
    if folder is None:
        return {"cancelled": True}
    if not permitted():
        return {"error": "登录已变更，导出已取消"}
    partial = None
    try:
        with httpx.stream(
            "POST",
            url + f"/api/records/{workflow}/export.zip",
            headers={"Authorization": "Bearer " + token},
            timeout=180,
            trust_env=False,
        ) as response:
            if response.status_code == 422:
                return {"error": "当前模块暂无可导出的数据"}
            if response.status_code != 200:
                return {"error": "导出失败，请检查登录状态及模块权限", "status": response.status_code}
            if response.headers.get("content-type") != "application/zip":
                return {"error": "未收到有效的 ZIP 文件"}
            name = unquote(response.headers.get("content-disposition", "").partition("UTF-8''")[2])
            if not re.fullmatch(r"[\w（）-]{1,160}_\d{8}_\d{6}\.zip", name):
                name = workflow + ".zip"
            with NamedTemporaryFile(dir=folder, delete=False) as file:
                partial = Path(file.name)
                for chunk in response.iter_bytes():
                    file.write(chunk)
                if response.num_bytes_downloaded != int(response.headers["content-length"]):
                    return {"error": "文件下载不完整，请重试"}

        with ZipFile(partial) as archive:
            if not archive.namelist() or archive.testzip():
                return {"error": "压缩包校验失败，请重试"}
        if not permitted():
            return {"error": "登录已变更，导出已取消"}
        for i in range(1000):
            dest = folder / (name if not i else f"{name[:-4]} ({i}).zip")
            try:
                # Publish only a complete file, without replacing an earlier download.
                if os.name == "nt":
                    partial.rename(dest)
                    partial = None
                else:
                    os.link(partial, dest)
                return {"filename": dest.name, "path": str(dest)}
            except FileExistsError:
                continue
        return {"error": "下载目录中同名文件过多"}
    except BadZipFile:
        return {"error": "压缩包校验失败，请重试"}
    finally:
        if partial:
            partial.unlink(missing_ok=True)
