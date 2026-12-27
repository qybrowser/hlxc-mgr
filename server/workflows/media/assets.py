"""Authenticated, immutable material store shared by devices. No client supplied paths."""

import hashlib
import re
import secrets
from uuid import uuid4

from fastapi import Depends, Header, Request
from fastapi.responses import FileResponse
from sqlalchemy import Column, Integer, MetaData, String, Table, select
from starlette.concurrency import run_in_threadpool

from core.paths import app_data
from server.auth import actor, agent
from server.db import runs
from server.routes.common import require
from server.scheduling import now, one

KEY = "media.drafts"
schema = MetaData()
files = Table(
    "media_assets",
    schema,
    Column("id", String(32), primary_key=True),
    Column("device", Integer, nullable=False),
    Column("ext", String(8), nullable=False),
    Column("digest", String(64), nullable=False),
    Column("size", Integer, nullable=False),
    Column("created", Integer, nullable=False),
)
IMAGE = {"jpg", "jpeg", "png", "webp"}
VIDEO = {"mp4", "mov"}
ROOT = app_data() / "media"
LIMIT = 1024**3


def asset_ids(params):
    return params.get("assets", [])


def materials(conn, params, device=None):
    ids = asset_ids(params)
    if not ids:
        return []
    if any(not re.fullmatch("[a-f0-9]{32}", i) for i in ids):
        raise ValueError("素材编号无效，请重新上传")
    rows = {r["id"]: r for r in conn.execute(select(files).where(files.c.id.in_(ids))).mappings()}
    result = []
    for i, key in enumerate(ids):
        r = rows.get(key)
        if not r or (device and device != r["device"]) or not (ROOT / key).is_file():
            raise ValueError("素材不存在或无权使用，请重新上传")
        allowed = VIDEO if params["kind"] == "视频" and i == 0 else IMAGE
        if params["kind"] == "文本":
            allowed = {"jpg", "jpeg", "png"}
        if r["ext"] not in allowed:
            raise ValueError("素材格式与发布类型不符")
        result.append(r)
    return result


def authorize(conn, ident, device, token):
    job = one(
        conn,
        select(runs)
        .where(
            runs.c.id == ident,
            runs.c.workflow == KEY,
            runs.c.device_id == device,
            runs.c.status == "running",
            runs.c.expires >= now(),
        )
        .with_for_update(),
    )
    require(
        job
        and job["params"].get("online")
        and secrets.compare_digest(
            hashlib.sha256(("publish:" + job["lease"]).encode()).hexdigest().encode(), token.encode()
        ),
        "执行凭据无效",
        403,
    )
    return job


def signature_ok(ext, data):
    if ext in VIDEO:
        return data[4:8] == b"ftyp"
    if ext == "png":
        return data.startswith(b"\x89PNG\r\n\x1a\n")
    if ext == "webp":
        return data.startswith(b"RIFF") and data[8:12] == b"WEBP"
    return data.startswith(b"\xff\xd8\xff")


def register_assets(app, db):
    @app.post("/api/media/assets/{ext}")
    async def upload(ext: str, request: Request, device=Depends(actor)):
        require(ext in IMAGE | VIDEO, "不支持此文件类型", 422)
        limit = LIMIT if ext in VIDEO else 20 * 1024**2
        require(
            0 < int(request.headers.get("content-length", "0")) <= limit,
            "图片上限 20 MB，视频上限 1 GB",
            413,
        )
        token = uuid4().hex
        ROOT.mkdir(parents=True, exist_ok=True)
        path = ROOT / token
        size = 0
        digest = hashlib.sha256()
        head = b""
        try:
            with path.open("xb") as f:
                async for chunk in request.stream():
                    size += len(chunk)
                    require(size <= limit, "文件过大", 413)
                    if len(head) < 16:
                        head += chunk[:16]
                    digest.update(chunk)
                    await run_in_threadpool(f.write, chunk)
            require(
                signature_ok(ext, head) and size == int(request.headers["content-length"]),
                "文件格式错误或传输不完整",
                422,
            )
            with db.begin() as conn:
                conn.execute(
                    files.insert().values(
                        id=token,
                        device=device,
                        ext=ext,
                        created=now(),
                        size=size,
                        digest=digest.hexdigest(),
                    )
                )
        except BaseException:
            path.unlink(missing_ok=True)
            raise
        return {"id": token}

    @app.get("/api/publish/{ident}/{asset}")
    def download(ident: int, asset: str, device=Depends(agent), x_run_key: str = Header(default="")):
        with db.begin() as conn:
            job = authorize(conn, ident, device, x_run_key)
            require(asset in asset_ids(job["params"]), "该素材未绑定本次任务", 403)
            row = require(one(conn, select(files).where(files.c.id == asset)))
            return FileResponse(
                ROOT / asset,
                media_type="application/octet-stream",
                headers={
                    "X-Media-Format": row["ext"],
                    "X-Media-Digest": row["digest"],
                    "Cache-Control": "no-store",
                },
            )
