"""Build separate source distributions from reviewed application directories."""

import os
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

from core.catalog import ROOT, Catalog

from .modules import files, pack

DIST = ROOT / "dist"
OUTPUT = DIST / "release"


def build(role, catalog):
    package = OUTPUT / f"hlxc-{role}.zip"
    with ZipFile(package, "w", ZIP_DEFLATED) as archive:
        for name in ("platforms.json", "requirements.txt", "README.md"):
            archive.write(ROOT / name, name)
        archive.write(ROOT/"docs/workflows.md","docs/workflows.md")
        archive.write(ROOT / "client/brand-license.txt", "brand-license.txt")
        if role == "client":
            archive.write(ROOT / "client/workbench.ico", "client/workbench.ico")
        packages = {
            "client": ("identities", "execution", "qiyuan"),
            "server": ("routes", "workflows", "qiyuan", "insights", "exports"),
        }
        for source in ("core", role, "tools"):
            roots = [ROOT / source]
            if source == role:
                roots += [ROOT / role / name for name in packages[role]]
            for folder in roots:
                files_to_pack = folder.glob("*.py") if folder.parent == ROOT else folder.rglob("*.py")
                for file in files_to_pack:
                    if file.name != "verify_kernels.py" and "__pycache__" not in file.parts:
                        archive.write(file, file.relative_to(ROOT))
        if role == "server":
            sdk = Path(os.getenv("HLXC_QIYUAN_ROOT", ROOT.parent / "qiyuanbrowser")) / "sdk"
            for file in sdk.glob("*.py"):
                archive.write(file, "server/vendor/qiyuan/sdk/" + file.name)
        if role == "client":
            sdk = Path(os.getenv("HLXC_QIYUAN_ROOT", ROOT.parent / "qiyuanbrowser")) / "sdk"
            for name in ("launcher.py", "qiyuan_config.py", "errors.py", "geo.py"):
                archive.write(sdk / name, "client/qiyuan/sdk/" + name)
        for module in catalog.modules.values():
            folder = ROOT / "apps" / Path(*module.spec.id.split("."))
            for rel, path in files(folder):
                if rel == "app.json" or rel.startswith("worker/"):
                    archive.write(path, path.relative_to(ROOT))
        if role == "server":
            for _, path in files(DIST / "ui"):
                archive.write(path, path.relative_to(ROOT))
    return package


def main():
    catalog = Catalog.scan()
    if catalog.issues or not catalog.modules:
        raise SystemExit(f"Resolve module issues before packaging: {catalog.issues}")
    if not all((DIST / "ui" / app / "ui/index.html").exists() for app in ("server", "client")):
        raise SystemExit("Build the UI first")
    OUTPUT.mkdir(exist_ok=True)
    packages = [build(role, catalog) for role in ("server", "client")]
    helper = DIST / "humaninput"
    if (helper / "HumanInputClient.exe").is_file():
        package = OUTPUT / "hlxc-humaninput-windows.zip"
        with ZipFile(package, "w", ZIP_DEFLATED) as archive:
            for file in helper.glob("HumanInputClient.*"):
                if file.suffix in (".exe", ".dll", ".json"):
                    archive.write(file, "humaninput/" + file.name)
        packages.append(package)
    for key in catalog.modules:
        pack(key, DIST / "packages")
    for path in packages:
        with ZipFile(path) as archive:
            if archive.testzip() or any(
                name.startswith("var/") or name.endswith((".key", ".db", ".pyc", ".pem"))
                for name in archive.namelist()
            ):
                raise SystemExit(f"Check package contents: {path}")
            print(path.name, len(archive.namelist()), "files")


if __name__ == "__main__":
    main()
