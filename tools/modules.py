"""Local, trusted operator only. No remote code installation endpoint."""

import argparse
import hashlib
import json
import re
import tempfile
import zipfile
from datetime import datetime
from pathlib import Path
from uuid import uuid4

from core.catalog import APPS, ROOT, Catalog, Manifest

LIMIT = 32 * 1024 * 1024


def location(root, key):
    if not re.fullmatch(r"[a-z][a-z0-9]{0,19}\.[a-z][a-z0-9_]{0,27}", key):
        raise ValueError("流程 ID 无效")
    target = root.joinpath(*key.split("."))
    if target.resolve() != root.resolve().joinpath(*key.split(".")):
        raise ValueError("应用目录不允许链接")
    return target


def files(folder):
    for file in sorted(folder.rglob("*")):
        if not file.is_file():
            continue
        relative = file.relative_to(folder)
        if any(
            part.startswith(".") or part in ("__pycache__", "node_modules", "dist") for part in relative.parts
        ):
            continue
        if file.suffix in (".pyc", ".pyo"):
            continue
        if file.resolve() != folder.resolve() / relative:
            raise ValueError("不允许打包链接")
        yield relative.as_posix(), file


def pack(key, destination, root=APPS):
    folder = location(root, key)
    catalog = Catalog.scan(root)
    if key not in catalog.modules:
        raise ValueError(catalog.issues.get(key, "找不到流程"))
    version = catalog.modules[key].spec.version
    destination.mkdir(parents=True, exist_ok=True)
    package = destination / f"{key}-{version}.hlapp"
    with zipfile.ZipFile(package, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, file in files(folder):
            archive.write(file, name)
    return package


def unpack(package, stage):
    with zipfile.ZipFile(package) as archive:
        if len(archive.filelist) > 1000 or sum(i.file_size for i in archive.filelist) > LIMIT:
            raise ValueError("包超过 1000 个文件或 32 MiB")
        spec = Manifest.model_validate_json(archive.read("app.json"))
        folder = location(stage, spec.id)
        for entry in archive.filelist:
            parts = entry.filename.split("/")
            if any(
                not part
                or part.startswith(".")
                or part.rstrip(" .") != part
                or "\\" in part
                or ":" in part
                or Path(part).is_reserved()
                for part in parts
            ):
                raise ValueError("包内路径不合法")
            target = folder.joinpath(*parts)
            if not target.resolve().is_relative_to(folder.resolve()):
                raise ValueError("越界路径")
            target.parent.mkdir(exist_ok=True, parents=True)
            with target.open("xb") as out:
                out.write(archive.read(entry))
    check = Catalog.scan(stage)
    if spec.id not in check.modules:
        raise ValueError(check.issues.get(spec.id, "应用未通过检查"))
    return spec


def install(package, root=APPS, backup_root=ROOT / "var" / "backups", rollback=False):
    # Stage beside the destination. Only one verified module directory can be replaced.
    root = root.resolve()
    backup_root = backup_root.resolve()
    with tempfile.TemporaryDirectory(dir=root.parent) as directory:
        stage = Path(directory)
        spec = unpack(package, stage)
        incoming = location(stage, spec.id)
        target = location(root, spec.id)
        target.parent.mkdir(exist_ok=True, parents=True)
        backup = None
        if target.exists():
            old = Manifest.model_validate_json((target / "app.json").read_bytes())
            if old.id != spec.id:
                raise ValueError("目录和已有流程 ID 不符")
            if not rollback and tuple(map(int, spec.version.split("."))) <= tuple(
                map(int, old.version.split("."))
            ):
                raise ValueError("请递增版本号，降级或恢复旧版请显式使用 --rollback")
            backup_dir = backup_root / (datetime.now().strftime("%Y%m%d-%H%M%S-") + uuid4().hex[:8])
            backup_dir.mkdir(parents=True)
            if not backup_dir.resolve().is_relative_to(backup_root):
                raise ValueError("备份路径异常")
            backup = backup_dir / spec.id
            target.rename(backup)
        try:
            incoming.rename(target)
        except OSError:
            if backup:
                backup.rename(target)
            raise
        return spec, backup


def scaffold(key, name, root=APPS):
    target = location(root, key)
    spec = Manifest.model_validate(
        {
            "id": key,
            "name": name,
            "version": "1.0.0",
            "platforms": [key.split(".")[0]],
            "params": {"keyword": {"label": "关键词", "type": "text"}},
            "output": name + "记录",
        }
    )
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists():
        raise FileExistsError("流程目录已存在，未覆盖")
    with tempfile.TemporaryDirectory(dir=target.parent) as temp:
        staged = Path(temp) / "template"
        (staged / "worker").mkdir(parents=True)
        (staged / "worker" / "main.py").write_text(
            'def execute(job):\n    # 只返回可序列化的业务字段。\n    return [{"keyword": job["params"]["keyword"]}]\n',
            encoding="utf-8",
        )
        (staged / "app.json").write_text(
            json.dumps(spec.model_dump(exclude_unset=True), ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        staged.rename(target)
    return target


def main():
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="command", required=True)
    new = sub.add_parser("new")
    new.add_argument("key")
    new.add_argument("--name", required=True)
    sub.add_parser("check")
    sub.add_parser("pack").add_argument("key")
    installer = sub.add_parser("install")
    installer.add_argument("package", type=Path)
    installer.add_argument("--rollback", action="store_true")
    args = parser.parse_args()
    if args.command == "new":
        print(scaffold(args.key, args.name))
    elif args.command == "check":
        catalog = Catalog.scan()
        for key, mod in catalog.modules.items():
            print(key, mod.spec.version, mod.revision[:12])
        for key, error in catalog.issues.items():
            print(key, error)
        if catalog.issues:
            raise SystemExit(1)
    elif args.command == "pack":
        package = pack(args.key, ROOT / "dist" / "packages")
        print(package, hashlib.sha256(package.read_bytes()).hexdigest())
    else:
        spec, backup = install(args.package, rollback=args.rollback)
        print(spec.id, spec.version, "Restart required. Backup:", backup or "-")


if __name__ == "__main__":
    main()
