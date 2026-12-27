"""Device-scoped, per-run collection and manual comment review."""

import hashlib
import secrets
from typing import Literal

from fastapi import Depends, Header
from pydantic import Field
from sqlalchemy import func, select, update

from apps.social.prospects.worker.sources import parse_link, sources
from core.catalog import Strict
from server.auth import actor, agent
from server.db import accounts, devices, runs
from server.record_pages import authorized_rows, count_rows, matching
from server.routes.common import require
from server.scheduling import now, one

from .analysis import analyze
from .storage import KEY, Comment, Post, comments, leads, posts, save, schema, summary, sync_lead


def record_filters(conn, stmt, query):
    c = comments.c
    if query.platform:
        stmt = stmt.where(c.platform == query.platform)
    fields = ("name", "uid", "content", "title", "body", "account")
    stmt = matching(stmt, query.q, *(c.data[k].as_string() for k in fields))
    status = c.data["status"].as_string()
    counts = dict(conn.execute(stmt.with_only_columns(status, func.count(c.id)).group_by(status)).all())
    counts["all"] = sum(counts.values())
    keys = (c.account_id, c.user_ref)
    intent = stmt.where(status == "intent")
    counts["intent"] = count_rows(conn, intent.with_only_columns(*keys).distinct().subquery().select())
    if query.status == "intent":
        return intent, keys, {"counts": counts, "unit": "人"}
    if query.status and query.status != "all":
        stmt = stmt.where(status == query.status)
    return stmt, (), {"counts": counts}


def export_related(device, primary):
    return {table: authorized_rows(table, device) for table in (posts, leads)}


def initialize(db):
    schema.create_all(db.engine)
    db.outputs[KEY] = comments


def validate_task(params, selected):
    if len(selected) != 1:
        raise ValueError("每个拓客任务请选择一个执行浏览器")
    sources(params, selected[0]["platform"])
    if params["analysis"] == "本地关键词" and not params["include"].strip():
        raise ValueError("请填写意向词")
    if params["analysis"] == "DeepSeek 智能分析" and not params["product"].strip():
        raise ValueError("智能分析需要填写产品或服务")


def authorize(conn, ident, device, token):
    job = one(
        conn,
        select(runs)
        .join(devices, runs.c.device_id == devices.c.id)
        .where(
            runs.c.id == ident,
            runs.c.status == "running",
            runs.c.expires >= now(),
            runs.c.device_id == device,
            devices.c.enabled.is_(True),
            runs.c.workflow == KEY,
        )
        .with_for_update(),
    )
    require(
        job
        and secrets.compare_digest(
            hashlib.sha256(("prospects:" + job["lease"]).encode()).hexdigest().encode(), token.encode()
        ),
        "执行凭据无效",
        403,
    )
    return job


class Batch(Strict):
    post: Post | None = None
    items: list[Comment] = Field(default_factory=list, max_length=20)
    message: str = Field(default="", max_length=160)


class Review(Strict):
    status: Literal["intent", "excluded", "review"]


def register(app, db):
    @app.post("/api/prospects/{ident}/collect")
    async def collect(
        ident: int, data: Batch, device=Depends(agent), x_run_key: str = Header(default="")
    ):
        with db.begin() as conn:
            job = authorize(conn, ident, device, x_run_key)
            if not data.post:
                require(data.message and not data.items, "缺少作品数据", 422)
                conn.execute(update(runs).where(runs.c.id == ident).values(message=data.message))
                return {"ok": True}
            require(parse_link(job["account"]["platform"], data.post.url)[0], "缺少作品编号", 422)
            require(len(data.items) <= job["params"]["comment_limit"], "评论超出单篇限额", 422)
        labels = await analyze(job["params"], data.post, data.items)
        with db.begin() as conn:
            job = authorize(conn, ident, device, x_run_key)
            save(conn, job, data.post, data.items, labels)
        return {"ok": True}

    @app.post("/api/prospects/{ident}/review")
    async def review(ident: int, data: Review, device=Depends(actor)):
        with db.begin() as conn:
            row = require(one(conn, select(comments).where(comments.c.id == ident).with_for_update()))
            require(
                not device
                or conn.scalar(select(accounts.c.device_id).where(accounts.c.id == row["account_id"]))
                == device,
                "无权操作其他设备记录",
                403,
            )
            info = dict(row["data"], status=data.status, manual=True, reason="人工标记")
            conn.execute(
                update(comments)
                .where(comments.c.id == ident)
                .values(data=info, intent=int(data.status == "intent"))
            )
            sync_lead(conn, row["account_id"], row["user_ref"])
        return {"ok": True}


def finish(conn, job, result):
    return summary(conn, job) + (" · " + result.error if result.error else "")
