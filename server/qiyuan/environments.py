import secrets
from typing import Literal

from fastapi import Depends
from pydantic import Field
from sqlalchemy import select, update

from core.catalog import Strict
from server.auth import actor
from server.db import accounts, devices, runs, tasks
from server.db import browsers as B

from .common import DEFAULTS, check, owned, platform, proxy_settings
from .service import version_key


class Create(Strict):
    device_id: int
    platform: str
    proxy: str = Field(default="", max_length=512)
    account_id: int | None = None


class Edit(Strict):
    proxy: str = Field(max_length=512)


def register(app, db, platforms):
    qy = app.state.qiyuan

    @app.post("/api/browsers")
    def create(data: Create, device=Depends(actor)):
        check(not device or data.device_id == device, "只能在本机添加账号", 403)
        settings, masked = proxy_settings(data.proxy)
        with db.begin() as conn:
            p = platform(conn, data.platform)
            check(p["value"], "请先设置平台网址", 422)
            check(
                conn.scalar(
                    select(devices.c.id).where(devices.c.id == data.device_id, devices.c.enabled.is_(True))
                ),
                "设备已停用或不存在",
            )
            if data.account_id is not None:
                check(
                    conn.scalar(
                        select(accounts.c.id)
                        .where(
                            accounts.c.id == data.account_id,
                            accounts.c.platform == data.platform,
                            accounts.c.device_id == data.device_id,
                        )
                        .with_for_update()
                    ),
                    "无法绑定该账号",
                    403,
                )
                check(
                    not conn.scalar(select(B.c.id).where(B.c.account_id == data.account_id)),
                    "该账号已绑定",
                )
            kernel = p["kernel"]
            version = DEFAULTS[kernel]  # Resolve the runtime on the device just before launch.
            code = qy.invoke(
                conn,
                "env_create",
                name=p["name"] + "·" + secrets.token_hex(4),
                browser_kernel=kernel,
                browser_version=version,
                **settings,
            )["code"]
            ident = conn.execute(
                B.insert().values(
                    device_id=data.device_id,
                    platform=data.platform,
                    account_id=data.account_id,
                    code=code,
                    kernel=kernel,
                    version=version,
                    proxy=masked,
                )
            ).inserted_primary_key[0]
            return {"id": ident}

    @app.post("/api/browsers/{ident}/{action}")
    def control(
        ident: int,
        action: Literal["open", "close", "update", "upgrade", "delete"],
        data: Edit | None = None,
        device=Depends(actor),
    ):
        if action == "upgrade":
            with db.begin() as conn:
                current = owned(conn, ident, device)
                check(current["desired"] == "closed", "请先关闭浏览器")
            version = qy.latest(current["kernel"])
        with db.begin() as conn:
            b = owned(conn, ident, device)
            aid = b["account_id"]
            check(b["desired"] != "delete", "正在等待设备删除")
            if action == "open":
                platform(conn, b["platform"])
                if b["desired"] == "open":
                    return
            if aid:
                check(
                    not conn.scalar(
                        select(runs.c.id).where(
                            runs.c.account_id == aid,
                            runs.c.status.in_(["running", "stopping", "queued"]),
                        )
                    ),
                    "账号有运行中或排队中的任务",
                )
            fields = {}
            if action in ("update", "upgrade"):
                check(b["desired"] == "closed" and not b["connected"], "请先关闭浏览器")
                if action == "update":
                    check(data is not None, "请填写代理配置", 422)
                    settings, fields["proxy"] = proxy_settings(data.proxy)
                    qy.invoke(conn, "env_update", b["code"], **settings)
                else:
                    check(
                        version_key(version) > version_key(b["version"]),
                        "没有更新版本",
                    )
                    conn.execute(
                        update(B)
                        .where(B.c.id == ident)
                        .values(message=f"发现新版 {version}，下次打开时自动安装")
                    )
                    return
                conn.execute(
                    update(B).where(B.c.id == ident).values(**fields, message="已更新，下次打开生效")
                )
                return
            if action == "delete" and aid:
                check(
                    not any(aid in ids for ids in conn.scalars(select(tasks.c.accounts))),
                    "账号已有任务，请保留历史关联",
                )
            conn.execute(
                update(B)
                .where(B.c.id == ident)
                .values(
                    desired=action,
                    generation=B.c.generation + 1,
                    connected=False,
                    seen=0,
                    login="unknown",
                    message={
                        "open": "正在等待设备检查内核",
                        "close": "等待关闭",
                        "delete": "等待设备清理环境",
                    }[action],
                )
            )
