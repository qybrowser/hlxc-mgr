"""Build a native Windows desktop from the allowlisted client sources."""

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile, ZIP_DEFLATED

from core.catalog import Catalog, ROOT
from tools.release import OUTPUT, DIST, build

BRAND = "智能运营工作台"


def main():
    if sys.platform != "win32":
        raise SystemExit("请在 Windows 上构建客户端")
    parser = argparse.ArgumentParser()
    parser.add_argument("--server", default="http://127.0.0.1:8765")
    options = parser.parse_args()
    catalog = Catalog.scan()
    if catalog.issues or not catalog.modules:
        raise SystemExit(f"流程检查失败 {catalog.issues}")
    OUTPUT.mkdir(parents=True, exist_ok=True)
    archive = build("client", catalog)
    with TemporaryDirectory(dir=DIST) as folder:
        work = Path(folder)
        with ZipFile(archive) as src:
            src.extractall(work)
        for name in ("desktop.py", "workbench.spec"):
            shutil.copy2(ROOT / "tools" / "windows" / name, work)
        env = dict(os.environ, PYINSTALLER_CONFIG_DIR=str(work / "cache"))
        subprocess.run(
            [sys.executable, "-X", "utf8", "-m", "PyInstaller", "--log-level", "WARN", "workbench.spec"],
            cwd=work,
            env=env,
            check=True,
        )
        app = work / "dist" / BRAND
        shutil.copytree(work / "apps", app / "apps")
        for name in ("platforms.json", "brand-license.txt"):
            shutil.copy2(work / name, app)
        for file in (DIST / "humaninput").glob("HumanInputClient.*"):
            if file.suffix in (".exe", ".dll", ".json"):
                (app / "humaninput").mkdir(exist_ok=True)
                shutil.copy2(file, app / "humaninput")
        (app / "server.txt").write_text(options.server + "\n", encoding="utf8")
        if Catalog.scan(app / "apps").capabilities != catalog.capabilities:
            raise RuntimeError("打包后模块校验失败")
        package = work / "hlxc-desktop-windows.zip"
        with ZipFile(package, "w", ZIP_DEFLATED) as target:
            for file in sorted(app.rglob("*")):
                if file.is_file():
                    target.write(file, file.relative_to(app.parent))
        with ZipFile(package) as target:
            if target.testzip():
                raise RuntimeError("Windows 发布包校验失败")
        package.replace(OUTPUT / package.name)
        print(OUTPUT / package.name)


if __name__ == "__main__":
    main()
