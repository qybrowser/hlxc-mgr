"""Install only kernel archives authenticated by the server's runtime manifest."""

import hashlib
import os
import re
import shutil
import tempfile
from pathlib import Path, PureWindowsPath
from zipfile import BadZipFile, ZipFile

import httpx


def extract(archive, directory, tick=None):
    with ZipFile(archive) as z:
        total = 0
        for member in z.infolist():
            path = PureWindowsPath(member.filename)
            total += member.file_size
            if (
                path.anchor
                or ".." in path.parts
                or any(
                    p.rstrip(" .") != p or ":" in p or PureWindowsPath(p).is_reserved() for p in path.parts
                )
                or total > 4 * 1024**3
                or (member.external_attr >> 16) & 0o170000 == 0o120000
            ):
                raise ValueError("内核压缩包路径或大小异常")
        for member in z.infolist():
            if tick:
                tick()
            z.extract(member, directory)


class InstallError(ValueError):
    def __init__(self, reason, message):
        self.reason = reason
        super().__init__(message)


def version_key(version):
    if not isinstance(version, str) or not re.fullmatch(r"[0-9]{1,6}(?:\.[0-9]{1,6}){1,4}", version):
        raise InstallError("manifest", "无效内核版本")
    parts = tuple(map(int, version.split(".")))
    return parts + (0,) * (5 - len(parts))


def resolve(http, cmd):
    try:
        response = http.get("/api/v1/sdk/runtime-manifest", timeout=55)
        response.raise_for_status()
        items = response.json()["data"]["browser"]
        available = [
            a
            for a in items
            if a["kernel"] == cmd["kernel"] and version_key(a["version"]) >= version_key(cmd["version"])
        ]
        return max(
            available, key=lambda a: version_key(a["version"]), default=None
        ), "manifest" if items else "missing"
    except httpx.HTTPStatusError as exc:
        if exc.response.status_code < 500:
            raise
    except (httpx.RequestError, ValueError, TypeError, KeyError):
        pass
    return None, "manifest"


def download(artifact, archive, notify):
    url = artifact["url"]
    if not url.startswith("https://") or not re.fullmatch("[a-fA-F0-9]{64}", artifact.get("sha256", "")):
        raise InstallError("manifest", "内核清单无效")
    digest = hashlib.sha256()
    size = 0
    limit = 2 * 1024**3
    # Use an independent client so the CDN never receives the desktop login.
    notify("downloading")
    try:
        for _ in range(6):
            with httpx.stream("GET", url, timeout=30, follow_redirects=False) as r:
                if r.has_redirect_location:
                    dest = r.url.join(r.headers["location"])
                    if dest.scheme != "https":
                        raise InstallError("download", "不安全的内核下载地址")
                    url = str(dest)
                    continue
                r.raise_for_status()
                length = r.headers.get("content-length", "")
                total = artifact.get("size") or (int(length) if length.isdigit() else 0)
                if total > limit:
                    raise InstallError("archive", "内核压缩包过大")
                with archive.open("wb") as f:
                    for chunk in r.iter_bytes():
                        size += len(chunk)
                        if size > limit:
                            raise InstallError("archive", "内核压缩包过大")
                        digest.update(chunk)
                        f.write(chunk)
                        notify("downloading", size, total)
                break
        else:
            raise InstallError("download", "内核下载重定向过多")
    except httpx.HTTPError as exc:
        raise InstallError("download", "内核下载失败") from exc
    notify("verifying")
    if digest.hexdigest() != artifact["sha256"].lower():
        raise InstallError("checksum", "内核校验失败")


def install(http, cmd, root, progress=None):
    version_key(cmd["version"])
    if progress:
        progress("checking", cmd["version"])
    artifact, reason = resolve(http, cmd)
    version = artifact["version"] if artifact else cmd["version"]
    names = (
        "QyBrowser.exe",
        "firefox.exe" if cmd["kernel"] == "firefox" else "chrome.exe",
    )
    folder = root / "client"
    folder.mkdir(exist_ok=True, parents=True)
    target = folder / version

    def notify(stage, received=0, total=0):
        if progress:
            progress(stage, version, received, total)

    if any((target / n).is_file() for n in names):
        return version
    source = (
        Path(
            os.getenv(
                "HLXC_KERNEL_CACHE",
                str(Path(os.getenv("APPDATA", ".")) / "Qiyuan" / "client"),
            )
        )
        / version
    )
    with tempfile.TemporaryDirectory(dir=folder) as tmp:
        stage = Path(tmp) / "kernel"
        if any((source / n).is_file() for n in names):
            notify("copying")

            def copy(src, dst):
                notify("copying")
                return shutil.copy2(src, dst)

            shutil.copytree(source, stage, copy_function=copy)
        elif artifact:
            archive = Path(tmp) / "kernel.zip"
            download(artifact, archive, notify)
            notify("extracting")
            try:
                extract(archive, stage, lambda: notify("extracting"))
            except (BadZipFile, ValueError, RuntimeError, EOFError) as exc:
                raise InstallError("archive", "内核解压失败") from exc
            matches = [p for n in names for p in stage.rglob(n) if p.is_file()]
            if not matches:
                raise InstallError("archive", "没有内核可执行文件")
            stage = min(matches, key=lambda p: len(p.parts)).parent
        else:
            raise InstallError(reason, "缺少内核或清单不可用")
        # Never overwrite a working installation, including one just installed by another process.
        if any((target / n).is_file() for n in names):
            return version
        if target.exists():
            if target.is_symlink() or not target.is_dir():
                raise InstallError("disk", "内核目录不可用")
            backup = folder / (version + ".incomplete-" + Path(tmp).name)
            target.rename(backup)
            try:
                stage.rename(target)
            except OSError:
                backup.rename(target)
                raise
        else:
            stage.rename(target)
    return version
