"""Settings page helpers: open the data folder and pack the logs for support."""

import os
import subprocess
import sys
import time
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

from core.paths import app_data

RECENT = 7 * 86400  # only logs written in the last week
BROWSER_TAIL = 5 * 1024 * 1024  # browser logs reach hundreds of MB; their end is what matters


def open_folder(path=None):
    path = Path(path or app_data())
    if sys.platform == "win32":
        os.startfile(path)  # noqa: S606 - our own data folder
    else:
        subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", str(path)])
    return str(path)


def export_logs(folder):
    logs = app_data() / "logs"
    stamp = time.strftime("%Y%m%d_%H%M%S")
    dest = Path(folder) / f"客户端日志_{stamp}.zip"
    since = time.time() - RECENT
    count = 0
    partial = dest.with_suffix(".part")
    try:
        with ZipFile(partial, "w", ZIP_DEFLATED) as archive:
            for file in sorted(logs.glob("*.log")):
                if file.name.startswith("server") or file.stat().st_mtime < since:
                    continue
                if file.name.startswith("browser-") and file.stat().st_size > BROWSER_TAIL:
                    with open(file, "rb") as f:
                        f.seek(-BROWSER_TAIL, os.SEEK_END)
                        archive.writestr(file.name, f.read())
                else:
                    archive.write(file, file.name)
                count += 1
        if not count:
            return {"error": "最近 7 天没有日志"}
        partial.replace(dest)
        return {"filename": dest.name, "path": str(dest), "count": count}
    finally:
        partial.unlink(missing_ok=True)
