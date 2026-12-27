from fastapi import Depends
from pydantic import Field
from sqlalchemy import select

from core.catalog import Label, Strict
from server.auth import actor, admin
from server.db import accounts, devices
from server.qiyuan import common as browser_api
from server.routes.common import require


class Named(Strict):
    name: Label


class Rename(Strict):
    name: Label | None


class Account(Named):
    device_id: int
    external_id: str = Field(min_length=1, max_length=120)
    platform: str


def register(app, db, catalog):
    @app.post("/api/accounts", dependencies=[Depends(admin)])
    async def add_account(data: Account, device=Depends(actor)):
        require(not device or data.device_id == device, "只能绑定当前设备", 403)
        data.external_id = data.external_id.strip()
        with db.begin() as conn:
            require(
                data.platform in browser_api.snapshot(conn, device)["platforms"] and data.external_id,
                "平台或账号标识无效",
                422,
            )
            require(conn.scalar(select(devices.c.id).where(devices.c.id == data.device_id)))
            result = conn.execute(accounts.insert().values(**data.model_dump()))
            return {"id": result.inserted_primary_key[0]}

    @app.post("/api/accounts/{ident}/rename")
    async def rename_account(ident: int, data: Rename, device=Depends(actor)):
        target = select(accounts.c.id).where(accounts.c.id == ident)
        if device:
            target = target.where(accounts.c.device_id == device)
        with db.begin() as conn:
            require(conn.scalar(target.with_for_update()), "账号不存在或无权修改")
            conn.execute(accounts.update().where(accounts.c.id == ident).values(display_name=data.name))
        return {"id": ident}
