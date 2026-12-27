"""A catalog is created once per process. Running jobs never import from a mutable app directory."""
import hashlib
import json
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

ROOT = Path(sys.executable).parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parents[1]
APPS = ROOT / "apps"
Name = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]{0,27}$")]
Label = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Param(Strict):
    label: Label
    # folder: a path on the executing PC, typed in or picked with the desktop client's folder dialog.
    type: Literal["text", "textarea", "number", "switch", "select", "record", "multi", "folder"]
    default: str | int | bool | list[Label] = ""
    custom: bool = False
    choices: list[Label] = []
    required: bool = True
    min: int = 0
    max: int = 1000000
    source: str = ""

    def check(self, value):
        if self.type == "multi":
            ok = (isinstance(value, list) and len(value) <= 30 and (value or not self.required)
                  and all(isinstance(v, str) and v == v.strip() and 0 < len(v) <= 80
                          and (self.custom or v in self.choices) for v in value)
                  and len(set(value)) == len(value))
        elif self.type in ("number", "record"):
            ok = type(value) is int and (value > 0 if self.type == "record" else self.min <= value <= self.max)
        elif self.type == "switch":
            ok = type(value) is bool
        else:
            ok = isinstance(value, str) and len(value) <= 50000 and (not self.required or bool(value.strip()))
            if self.type == "select":
                ok = ok and value in self.choices
        if not ok:
            raise ValueError(f"请检查「{self.label}」")
        return value


class Manifest(Strict):
    id: Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9]{0,19}\.[a-z][a-z0-9_]{0,27}$")]
    name: Label
    version: Annotated[str, StringConstraints(pattern=r"^\d{1,5}\.\d{1,5}\.\d{1,5}$")]
    description: str = ""
    platforms: list[Name] = Field(min_length=1)
    params: dict[Name, Param]
    output: Label
    timeout: int = Field(default=60, ge=1, le=3600)
    # Runs until stopped (e.g. customer service). Kept alive by heartbeats instead of `timeout`,
    # and executed beside the device's normal one-at-a-time slot.
    long_running: bool = False
    enabled: bool = True
    requires_login: bool = False
    login_switch: Name | None = None
    callback: Name | None = None
    humaninput_switch: Name | None = None

    def needs_login(self, params):
        return self.requires_login or bool(self.login_switch and params.get(self.login_switch))

    @model_validator(mode="after")
    def validate_manifest(self):
        if self.login_switch and (self.login_switch not in self.params or self.params[self.login_switch].type != "switch"):
            raise ValueError("登录开关必须引用当前模板的开关参数")
        if self.humaninput_switch and (self.humaninput_switch not in self.params or
                self.params[self.humaninput_switch].type != "switch"):
            raise ValueError("HumanInput 开关必须引用当前模板的开关参数")
        if self.id.startswith("sys."):
            raise ValueError("sys 为系统保留前缀")
        for param in self.params.values():
            if param.type == "record" and not param.source:
                raise ValueError("记录选择器缺少来源")
            if param.type == "select" and not param.choices:
                raise ValueError("下拉框缺少选项")
            if param.default != "":
                param.check(param.default)
        return self

    def validate_params(self, values):
        if values.keys() - self.params.keys():
            raise ValueError("包含未声明参数，请重新选择模板")
        params = {key: spec.check(values.get(key, spec.default)) for key, spec in self.params.items()}
        count = 1
        for key, spec in self.params.items():
            if spec.type == "multi":
                count *= max(1, len(params[key]))
        if count > 100:
            raise ValueError(f"共 {count} 种条件组合，单次最多 100 种，请分批创建任务")
        return params


@dataclass
class Module:
    spec: Manifest
    revision: str
    files: dict[str, bytes]

    @property
    def table(self):
        return self.spec.id.replace(".", "_")

    def public(self):
        return {**self.spec.model_dump(), "revision": self.revision, "table": self.table}


@dataclass
class Catalog:
    modules: dict[str, Module] = field(default_factory=dict)
    issues: dict[str, str] = field(default_factory=dict)

    @property
    def capabilities(self):
        return {key: mod.revision for key, mod in self.modules.items()}

    def disable(self, key, reason):
        self.modules.pop(key, None)
        self.issues[key] = reason

    @classmethod
    def scan(cls, root=APPS):
        catalog = cls()
        for path in sorted(root.glob("*/*/app.json")):
            key = ".".join(path.parent.relative_to(root).parts)
            try:
                spec = Manifest.model_validate_json(path.read_bytes())
                if key != spec.id:
                    raise ValueError(f"清单 ID 须与目录 {key} 一致")
                if not spec.enabled:
                    catalog.disable(key, "已停用，修改清单后重启生效")
                    continue
                signature = spec.model_dump()
                for flag in ("callback", "humaninput_switch", "login_switch"):
                    if signature[flag] is None:
                        signature.pop(flag)
                if not spec.requires_login:
                    signature.pop('requires_login')
                if not spec.long_running:
                    signature.pop('long_running')
                # Adding multiselect support must not invalidate pre-existing workflows.
                for param in signature["params"].values():
                    if not param["custom"]:
                        del param["custom"]
                digest = hashlib.sha256(json.dumps(signature, sort_keys=True).encode())
                files = {}
                for file in sorted((path.parent / "worker").rglob("*")):
                    if not file.is_file() or "__pycache__" in file.parts or file.suffix in (".pyc", ".pyo"):
                        continue
                    rel = file.relative_to(path.parent).as_posix()
                    data = file.read_bytes()
                    if file.suffix == ".py":
                        compile(data, rel, "exec")
                    files[rel] = data
                    digest.update(rel.encode() + b"\0" + hashlib.sha256(data).digest())
                if "worker/main.py" not in files:
                    raise ValueError("缺少 worker/main.py")
                catalog.modules[key] = Module(spec, digest.hexdigest(), files)
            except Exception as exc:
                catalog.disable(key, str(exc)[:400])
        return catalog
