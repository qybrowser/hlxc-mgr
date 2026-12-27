from typing import Literal

from fastapi import Depends, HTTPException, Request
from sqlalchemy import select

from server.auth import AddUser, Reset, admin, create_user, hasher
from server.db import users
from server.scheduling import one, rows


def register(app, db, revoke):
    @app.get("/api/users", dependencies=[Depends(admin)])
    def list_users():
        with db.begin() as conn:
            return rows(
                conn,
                select(
                    users.c.id,
                    users.c.username,
                    users.c.user_type,
                    users.c.device_id,
                    users.c.enabled,
                    users.c.last_login,
                ).order_by(users.c.id),
            )

    @app.post("/api/users", dependencies=[Depends(admin)])
    def add(data: AddUser):
        with db.begin() as conn:
            return {"id": create_user(conn, data.username, data.password, data.user_type, data.device_id)}

    @app.post("/api/users/{ident}/{action}", dependencies=[Depends(admin)])
    def manage(ident: int, action: Literal["toggle", "reset"], request: Request, data: Reset | None = None):
        if request.state.user["id"] == ident:
            raise HTTPException(403, "请使用个人密码设置，不能停用当前用户")
        with db.begin() as conn:
            row = one(conn, select(users).where(users.c.id == ident).with_for_update())
            if not row:
                raise HTTPException(404, "用户不存在")
            if action == "toggle":
                revoke(conn, ident, enabled=not row.enabled)
            elif data:
                revoke(conn, ident, password_hash=hasher.hash(data.password))
            else:
                raise HTTPException(422, "请填写新密码")
