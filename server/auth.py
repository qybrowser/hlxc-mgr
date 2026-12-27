"""One active login per user. Both the device agent and its browser present that login."""

import hashlib
import re
import secrets
from pathlib import Path
from typing import Annotated, Literal

import redis
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from fastapi import Depends, HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import Field, StringConstraints
from sqlalchemy import select, update
from starlette.concurrency import run_in_threadpool

from core.catalog import Label, Strict

from . import web_session
from .db import devices, users
from .scheduling import now, one

Username = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=64, pattern=r"^[\p{L}\p{N}_.@-]+$")
]
Password = Annotated[str, StringConstraints(min_length=10, max_length=128)]
hasher = PasswordHasher()
dummy = hasher.hash(secrets.token_urlsafe(24))
LOGIN = {"/api/auth/server/login", "/api/auth/client/login"}


class Credentials(Strict):
    username: Username
    password: str = Field(min_length=1, max_length=128)


class AddUser(Strict):
    username: Username
    password: Password
    user_type: Literal["server", "client"]
    device_id: int | None = None


class AddDevice(Strict):
    name: Label
    username: Username
    password: Password


class Reset(Strict):
    password: Password


class Change(Reset):
    current: str = Field(min_length=1, max_length=128)


def create_user(conn, username, password, role, device_id=None):
    if role not in ("server", "client") or (role == "client") != bool(device_id):
        raise HTTPException(422, "客户端用户必须绑定一台设备，服务端用户不能绑定设备")
    if device_id and not conn.scalar(select(devices.c.id).where(devices.c.id == device_id)):
        raise HTTPException(422, "设备不存在")
    return conn.execute(
        users.insert().values(
            username=username,
            password_hash=hasher.hash(password),
            user_type=role,
            device_id=device_id,
            created=now(),
        )
    ).inserted_primary_key[0]


def bootstrap(db, folder: Path):
    # Only initialize an empty user table. Never change existing passwords on restart.
    with db.begin() as conn:
        if conn.scalar(select(users.c.id).limit(1)):
            return
        accounts = [("admin", "server", None)]
        for ident in conn.scalars(select(devices.c.id).order_by(devices.c.id)):
            accounts.append(("client" if ident == 1 else f"client{ident}", "client", ident))
        entries = []
        for name, role, device in accounts:
            password = secrets.token_urlsafe(18)
            create_user(conn, name, password, role, device)
            entries.append(f"{role}  {name}  {password}")
        path = folder / "first-login.txt"
        import os

        with os.fdopen(
            os.open(path, os.O_CREAT | os.O_WRONLY | os.O_EXCL, 0o600), "w", encoding="utf-8"
        ) as output:
            output.write(
                "入口  用户名  初始密码\n" + "\n".join(entries) + "\n首次登录后请修改密码并删除本文件。\n"
            )
        print(f"Initial login file: {path}")


def verify(encoded, password):
    try:
        return hasher.verify(encoded, password)
    except (VerificationError, InvalidHashError):
        return False


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def session_key(ident):
    return f"hlxc:auth:session:{ident}"


def enabled(row):
    return (
        row
        and row.enabled
        and (
            (row.user_type == "server" and row.device_id is None)
            or (row.user_type == "client" and row.device_id and row.device_enabled)
        )
    )


def lookup():
    return select(users, devices.c.enabled.label("device_enabled")).outerjoin(
        devices, users.c.device_id == devices.c.id
    )


def actor(request: Request):
    return request.state.user["device_id"] or 0


def admin(device=Depends(actor)):
    if device:
        raise HTTPException(403, "需要服务端用户权限")


def agent(device=Depends(actor)):
    if not device:
        raise HTTPException(403, "需要客户端用户权限")
    return device


def public(row):
    return {k: row[k] for k in ("id", "username", "user_type", "device_id")}


def register(app, db, cache):
    @app.exception_handler(RequestValidationError)
    async def validation_error(request, exc):
        # Never echo passwords, proxy URLs, or credentials supplied in a rejected request.
        return JSONResponse({"detail": [{"loc": list(e["loc"]), "msg": e["msg"]} for e in exc.errors()]}, 422)

    def authenticate(header):
        match = re.fullmatch(r"Bearer ([1-9][0-9]{0,9})\.([0-9a-f]{64})", header)
        if not match:
            return None
        ident = int(match.group(1))
        saved = cache.get(session_key(ident))
        if not saved:
            return None
        with db.begin() as conn:
            row = one(conn, lookup().where(users.c.id == ident))
        if not enabled(row) or not secrets.compare_digest(saved, digest(f"{row.version}:{header[7:]}")):
            return None
        return public(row)

    @app.middleware("http")
    async def require_login(request: Request, call_next):
        path = request.url.path
        public_page = request.method in ("GET", "HEAD") and (
            path in ("/", "/server", "/client") or path.startswith("/assets/")
        )
        try:
            if not public_page and not (request.method == "POST" and path in LOGIN):
                principal = await run_in_threadpool(authenticate, web_session.credential(request))
                if not principal or ("authorization" not in request.headers and principal["user_type"] != "server"):
                    return JSONResponse(
                        {"detail": "登录已失效，请重新登录"}, 401, headers={"WWW-Authenticate": "Bearer"}
                    )
                request.state.user = principal
            response = await call_next(request)
        except redis.RedisError:
            return JSONResponse({"detail": "登录服务暂不可用，请检查 Redis"}, 503)
        if not public_page:
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.post("/api/auth/server/login")
    @app.post("/api/auth/client/login")
    def login(request: Request, data: Credentials, response: Response):
        role = request.url.path.split("/")[3]
        address = request.client.host if request.client else "unknown"
        key = "hlxc:auth:attempts:" + digest(f"{address}:{role}:{data.username}")
        attempts = cache.incr(key)
        if attempts == 1 or cache.ttl(key) < 0:
            cache.expire(key, 60)
        if attempts > 10:
            raise HTTPException(429, "登录过于频繁，请稍后再试")
        with db.begin() as conn:
            row = one(conn, lookup().where(users.c.username == data.username))
            if (
                not verify(row.password_hash if row else dummy, data.password)
                or not enabled(row)
                or row.user_type != role
            ):
                raise HTTPException(401, "用户名或密码错误，或当前登录入口不可用")
            token = f"{row.id}.{secrets.token_hex(32)}"
            conn.execute(update(users).where(users.c.id == row.id).values(last_login=now()))
            cache.set(session_key(row.id), digest(f"{row.version}:{token}"))
            cache.delete(key)
            if role == "server" and request.headers.get("x-hlxc-web") == "server":
                web_session.remember(request, response, token)
                return dict(user=public(row))
            return dict(token=token, user=public(row))

    def revoke(conn, ident, **fields):
        conn.execute(update(users).where(users.c.id == ident).values(version=users.c.version + 1, **fields))
        cache.delete(session_key(ident))

    @app.post("/api/auth/logout")
    def logout(request: Request, response: Response):
        ident = request.state.user["id"]
        key = session_key(ident)
        with db.begin() as conn:
            version = conn.scalar(select(users.c.version).where(users.c.id == ident).with_for_update())
            if cache.get(key) == digest(f"{version}:{web_session.credential(request)[7:]}"):
                cache.delete(key)
                web_session.clear(request, response)
        return {"ok": True}

    @app.post("/api/auth/password")
    def change(data: Change, request: Request, response: Response):
        with db.begin() as conn:
            ident = request.state.user["id"]
            current = conn.scalar(select(users.c.password_hash).where(users.c.id == ident).with_for_update())
            if not verify(current, data.current):
                raise HTTPException(422, "当前密码错误")
            revoke(conn, ident, password_hash=hasher.hash(data.password))
            web_session.clear(request, response)

    from .routes import devices as device_routes
    from .routes import users as user_routes

    user_routes.register(app, db, revoke)
    device_routes.register(app, db, revoke)
