from fastapi import Depends, HTTPException
from sqlalchemy import select, update

from server.auth import AddDevice, admin, create_user
from server.db import devices, users


def register(app, db, revoke):
    @app.post("/api/devices", dependencies=[Depends(admin)])
    def add_device(data: AddDevice):
        with db.begin() as conn:
            ident = conn.execute(devices.insert().values(name=data.name)).inserted_primary_key[0]
            create_user(conn, data.username, data.password, "client", ident)
            return {"id": ident}

    @app.post("/api/devices/{ident}/toggle", dependencies=[Depends(admin)])
    def toggle_device(ident: int):
        with db.begin() as conn:
            if not conn.execute(
                update(devices).where(devices.c.id == ident).values(enabled=~devices.c.enabled)
            ).rowcount:
                raise HTTPException(404, "找不到设备")
            user = conn.scalar(select(users.c.id).where(users.c.device_id == ident))
            if user:
                revoke(conn, user)
