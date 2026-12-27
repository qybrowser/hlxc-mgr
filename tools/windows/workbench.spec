# -*- mode: python ; coding: utf-8 -*-
from pathlib import Path
from PyInstaller.utils.win32.versioninfo import (
    VSVersionInfo, FixedFileInfo, StringFileInfo, StringTable, StringStruct, VarFileInfo, VarStruct,
)

brand = "智能运营工作台"
icon = str(Path(SPECPATH) / 'client' / 'workbench.ico')


def metadata(name, description):
    strings = {
        "FileDescription": description,
        "ProductName": brand,
        "InternalName": name,
        "OriginalFilename": name + ".exe",
        "FileVersion": "1.0.0.0",
        "ProductVersion": "1.0.0.0",
    }
    return VSVersionInfo(
        ffi=FixedFileInfo(filevers=(1, 0, 0, 0), prodvers=(1, 0, 0, 0)),
        kids=[
            StringFileInfo([StringTable("080404B0", [StringStruct(k, v) for k, v in strings.items()])]),
            VarFileInfo([VarStruct("Translation", [2052, 1200])]),
        ],
    )


# Both processes share one runtime. Keep GUI and redirected console entry points separate.
a = Analysis(
    ["desktop.py", "core/worker.py"], pathex=[SPECPATH],
    datas=[(icon, "client")],
    hiddenimports=[
        "client.identities." + module.stem
        for module in (Path(SPECPATH) / "client" / "identities").glob("*.py")
        if module.stem != "__init__"
    ] + ["client.qiyuan.sdk.geo", "socksio", "csv", "decimal", "webview.platforms.winforms"],
    excludes=["tkinter", "pytest", "IPython", "matplotlib", "numpy", "pandas", "scipy",
              "PyQt5", "PyQt6", "PySide2", "PySide6", "gi", "cefpython3"],
)
pyz = PYZ(a.pure)
hooks, entries = a.scripts[:-2], a.scripts[-2:]
assert [script[0] for script in entries] == ["desktop", "worker"], entries


def program(script, name, description, console):
    return EXE(
        pyz, hooks + [script], [], name=name, console=console, icon=icon,
        version=metadata(name, description), exclude_binaries=True, upx=False,
    )


desktop = program(entries[0], brand, brand + " · 客户端", False)
worker = program(entries[1], brand + "-任务执行", brand + " · 任务执行", True)
bundle = COLLECT(desktop, worker, a.binaries, a.datas, name=brand, upx=False)
