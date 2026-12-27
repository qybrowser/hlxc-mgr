from typing import Literal

from fastapi import Depends, Header
from pydantic import Field
from sqlalchemy import select, update

from core.catalog import Strict
from server.auth import agent
from server.db import browsers as B
from server.db import devices, runs
from server.scheduling import now, one

from .commands import RunAuth
from .common import check, owned, platform
from .service import VERSION, version_key


class RuntimeProgress(Strict):
    generation: int
    stage: Literal["checking", "copying", "downloading", "verifying", "extracting", "starting"]
    version: str = Field(pattern="^" + VERSION.pattern + "$")
    received: int = Field(default=0, ge=0, le=2**31)
    total: int = Field(default=0, ge=0, le=2**31)
    run: RunAuth | None = None

    def message(self):
        label = {
            "checking": "正在检查内核更新",
            "copying": "正在从本机缓存安装内核",
            "downloading": "正在下载内核",
            "verifying": "正在校验内核文件",
            "extracting": "正在解压安装内核",
            "starting": "正在启动浏览器",
        }[self.stage]
        if self.stage == "downloading" and self.received:
            label += f" · {self.received / 1048576:.1f} MB"
            if self.total:
                label += f" / {self.total / 1048576:.1f} MB（{min(100, self.received * 100 // self.total)}%）"
        return label


def register(app, db, platforms):
    qy = app.state.qiyuan

    @app.get("/api/v1/sdk/runtime-manifest", dependencies=[Depends(agent)])
    def manifest():
        return {"code": 200, "success": True, "data": {"browser": qy.artifacts()}}

    @app.post("/api/agent/browsers/{ident}/runtime")
    def runtime(ident: int, data: RuntimeProgress, device=Depends(agent)):
        # Publish a new environment version only after installation, under the same
        # generation lock as close/delete. No cloud I/O inside the transaction.
        if data.stage == "starting":
            with db.begin() as conn:
                current = owned(conn, ident, device)
            if current["version"] != data.version:
                check(
                    version_key(data.version) > version_key(current["version"])
                    and data.version == qy.latest(current["kernel"]),
                    "内核版本已变化，请重新打开",
                )
        with db.begin() as conn:
            b = owned(conn, ident, device)
            check(
                b["generation"] == data.generation and b["desired"] == "open",
                "浏览器指令已变更",
            )
            platform(conn, b["platform"])
            fields = {}
            if data.stage == "starting" and data.version != b["version"]:
                check(b["version"] == current["version"], "内核版本已变更")
                qy.invoke(conn, "env_update", b["code"], browser_version=data.version)
                fields["version"] = data.version
            at = now()
            message = data.message()
            if data.stage not in ("checking", "starting"):
                message = f"{data.version} · {message}"
            conn.execute(
                update(B)
                .where(B.c.id == ident)
                .values(
                    **fields,
                    login="preparing",
                    connected=False,
                    message=message,
                    seen=at,
                )
            )
            conn.execute(update(devices).where(devices.c.id == device).values(seen=at))
            if data.run:
                job = one(
                    conn,
                    select(runs)
                    .where(
                        runs.c.id == data.run.run_id,
                        runs.c.lease == data.run.lease,
                        runs.c.device_id == device,
                        runs.c.account_id == b["account_id"],
                        runs.c.status == "running",
                        runs.c.expires >= at,
                    )
                    .with_for_update(),
                )
                check(job, "任务授权无效", 403)
                spec = app.state.catalog.modules[job["workflow"]].spec
                check(spec.needs_login(job["params"]), "任务无需浏览器", 403)
                conn.execute(
                    update(runs)
                    .where(runs.c.id == job["id"])
                    .values(
                        message=message,
                        expires=max(job["expires"], at + spec.timeout + 225),
                    )
                )
        return {"ok": True}

    @app.get("/api/v1/browser/md5/{code}")
    def config(
        code: str,
        device=Depends(agent),
        authorization: str = Header(default=""),
        encrypt_type: Literal["aes", "rsa"] = "aes",
        version: str = "1.0",
    ):
        with db.begin() as conn:
            b = one(
                conn,
                select(B)
                .join(devices, B.c.device_id == devices.c.id)
                .where(B.c.code == code, B.c.desired == "open", devices.c.enabled.is_(True)),
            )
            check(b and b["device_id"] == device, "浏览器未打开或不属于当前设备", 403)
            payload = qy.invoke(
                conn,
                "get_encrypted_fingerprint",
                code,
                encrypt_type,
                version,
                authorization[7:],
            )
            return dict(code=200, success=True, message="OK", data=payload)
