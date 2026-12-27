"""Run-scoped callbacks for merchant appeals. Persist intent before touching Submit."""

import hashlib
import secrets
from collections import Counter
from typing import Literal

from fastapi import Depends, Header, HTTPException
from pydantic import Field
from sqlalchemy import (
    JSON,
    Column,
    Integer,
    MetaData,
    String,
    Table,
    UniqueConstraint,
    inspect,
    select,
    update,
)
from sqlalchemy.exc import IntegrityError

from core.catalog import Strict
from server.auth import actor, agent
from server.db import devices, pk, runs, tasks
from server.record_pages import matching
from server.routes.common import require
from server.scheduling import dispatch, now, one

from .draft import AppealDraftInput, generate_appeal_draft

KEY = "pdd.appeals"
schema = MetaData()
orders = Table(
    "pdd_appeals",
    schema,
    pk(),
    Column("run_id", Integer, nullable=False, index=True),
    Column("account_id", Integer, nullable=False, index=True),
    Column("order_id", String(40), nullable=False),
    Column("status", String(32), nullable=False),
    Column("created", Integer, nullable=False),
    Column("updated", Integer, nullable=False),
    Column("data", JSON, nullable=False),
    UniqueConstraint("run_id", "order_id"),
)
# A timeout after clicking must never turn into a second submission on the next run.
submissions = Table(
    "pdd_appeal_submissions",
    schema,
    Column("account_id", Integer, primary_key=True),
    Column("order_id", String(40), primary_key=True),
    Column("record_id", Integer, nullable=False),
    Column("state", String(32), nullable=False),
    Column("updated", Integer, nullable=False),
)


def record_filters(conn, stmt, query):
    c = orders.c
    pending = conn.scalar(stmt.with_only_columns(c.id).where(c.status == "pending").limit(1))
    if query.status:
        stmt = stmt.where(c.status == query.status)
    return matching(stmt, query.q, c.order_id, c.data["shop"].as_string()), (), {"pending": bool(pending)}


def initialize(db):
    schema.create_all(db.engine)
    for table in schema.tables.values():
        if not set(table.c.keys()) <= {c["name"] for c in inspect(db.engine).get_columns(table.name)}:
            raise ValueError("申诉记录表结构不兼容")
    db.outputs[KEY] = orders


class Payload(Strict):
    order: str = Field(default="", pattern=r"^\d{6}-\d{10,25}$")
    message: str = Field(default="", max_length=180)
    evidence: AppealDraftInput | None = None
    pictures: int = Field(default=0, ge=0, le=3)
    status: Literal["skipped", "failed", "verified", "passed", "rejected", "pending"] = "pending"


def save(conn, row, status, **values):
    conn.execute(
        update(orders)
        .where(orders.c.id == row["id"])
        .values(status=status, updated=now(), data={**row["data"], **values, "status": status})
    )


def authorize(conn, ident, device, key):
    job = one(
        conn,
        select(runs)
        .join(devices, runs.c.device_id == devices.c.id)
        .where(
            runs.c.id == ident,
            runs.c.device_id == device,
            runs.c.workflow == KEY,
            runs.c.status == "running",
            runs.c.expires >= now(),
            devices.c.enabled.is_(True),
        )
        .with_for_update(),
    )
    require(
        job
        and secrets.compare_digest(
            hashlib.sha256(("pddappeals:" + job["lease"]).encode()).hexdigest().encode(), key.encode()
        ),
        "执行凭据无效",
        403,
    )
    return job


def handle(conn, job, action, req, draft=None):
    account, ident, order = job["account_id"], job["id"], req.order
    mode = job["params"]["mode"]
    limit = job["params"]["order_limit"]
    if action == "progress":
        conn.execute(update(runs).where(runs.c.id == ident).values(message=req.message))
        return {"ok": True}
    locked = select(submissions).where(submissions.c.account_id == account)
    if action == "pending":
        require(mode == "同步申诉结果", "任务模式不匹配", 409)
        return {
            "orders": list(
                conn.scalars(
                    locked.with_only_columns(submissions.c.order_id)
                    .where(submissions.c.state.in_(["pending", "verified"]))
                    .order_by(submissions.c.updated, submissions.c.record_id)
                    .limit(limit)
                )
            )
        }
    require(order, "缺少订单号", 422)
    guard = locked.where(submissions.c.order_id == order)
    existing = one(conn, guard.with_for_update())
    if action == "sync":
        require(
            mode == "同步申诉结果" and existing and existing["state"] in ("pending", "verified"),
            "非待核验订单",
            409,
        )
        require(req.status in ("passed", "rejected", "verified", "pending"), "状态错误", 422)
        original = one(conn, select(orders).where(orders.c.id == existing["record_id"]).with_for_update())
        state = existing["state"] if req.status == "pending" else req.status
        save(conn, original, state, message=req.message, sync_run=ident)
        conn.execute(
            update(submissions)
            .where(submissions.c.record_id == original["id"])
            .values(state=state, updated=now())
        )
        return {"ok": True}
    require(mode != "同步申诉结果", "同步模式不能发起申诉", 409)
    record = one(
        conn, select(orders).where(orders.c.run_id == ident, orders.c.order_id == order).with_for_update()
    )
    retry = (job.get("inputs") or {}).get("retry_order")
    require(not retry or order == retry, "重试只允许原订单", 409)
    if action == "begin":
        if existing or record:
            return {"open": False}
        count = len(conn.execute(select(orders.c.id).where(orders.c.run_id == ident)).all())
        require(count < limit, "已达处理上限", 409)
        data = dict(order_id=order, shop=job["account"]["name"], mode=mode, status="processing")
        conn.execute(
            orders.insert().values(
                run_id=ident,
                account_id=account,
                order_id=order,
                status="processing",
                created=now(),
                updated=now(),
                data=data,
            )
        )
        return {"open": True}
    require(record, "订单未登记", 409)
    if action == "sample":
        require(mode == "自动提交申诉" and not existing and not retry
                and record["status"] == "processing", "不能跳过此订单", 409)
        conn.execute(submissions.insert().values(account_id=account, order_id=order,
                     record_id=record["id"], state="excluded", updated=now()))
        save(conn, record, "skipped", submission_planned=False, message="按计划仅采集并打开表单，后续排除")
        return {"ok": True}
    if action == "draft":
        require(record["status"] == "processing" and req.evidence and req.pictures, "缺少核对材料", 409)
        if draft is None:
            save(conn, record, "skipped", message="证据不足或无适用申诉原因")
        else:
            save(
                conn,
                record,
                "preview" if mode == "仅生成预览" else "ready",
                **draft,
                pictures=req.pictures,
                chat_empty=req.evidence.chat_empty,
            )
        return {"draft": draft}
    if action == "prepare":
        require(
            mode == "自动提交申诉" and record["status"] == "ready" and not existing,
            "该订单不允许重复提交",
            409,
        )
        try:
            conn.execute(
                submissions.insert().values(
                    account_id=account,
                    order_id=order,
                    record_id=record["id"],
                    state="pending",
                    updated=now(),
                )
            )
        except IntegrityError:
            raise HTTPException(409, "该订单已有提交记录") from None
        save(conn, record, "pending", message="提交结果待核验，请勿重复提交")
        return {"ok": True}
    if action == "result":
        if record["status"] == "pending":
            require(
                existing
                and existing["record_id"] == record["id"]
                and req.status in ("pending", "verified", "passed", "rejected"),
                "待核验状态不允许回退",
                409,
            )
            conn.execute(
                update(submissions)
                .where(submissions.c.record_id == record["id"])
                .values(state=req.status, updated=now())
            )
        else:
            require(
                record["status"] in ("processing", "ready") and req.status in ("skipped", "failed"),
                "状态错误",
                409,
            )
        save(conn, record, req.status, message=req.message)
        return {"ok": True}
    raise HTTPException(404)


def retry_inputs(conn, old, task):
    if old["params"]["mode"] != "自动提交申诉":
        return {}
    account, source = old["account_id"], old["id"]
    require(old["status"] == "failed" and task["workflow"] == KEY and task["enabled"]
            and task["mode"] == "manual" and task["accounts"] == [account]
            and task["params"]["order_limit"] == old["params"]["order_limit"] == 1
            and task["params"]["mode"] == old["params"]["mode"] == "自动提交申诉",
            "仅支持单店单笔提交前失败的手动任务", 409)
    require(not conn.scalar(select(runs.c.id).where(
        runs.c.task_id == task["id"], runs.c.id > source)), "请核对最新执行记录", 409)
    order = require(conn.scalar(select(orders.c.order_id).where(
        orders.c.run_id == source, orders.c.account_id == account, orders.c.status == "failed")))
    require(not conn.scalar(select(submissions.c.record_id).where(
        submissions.c.account_id == account, submissions.c.order_id == order)),
        "已有提交或排除记录，不能重试", 409)
    return {"retry_order": order}


def register(app, db):
    @app.post("/api/pdd-appeals/retry/{source}")
    async def retry_failed_order(source: int, device=Depends(actor)):
        # Pin a new single-order run to a failed attempt. Never mutate the saved task.
        with db.begin() as conn:
            old = require(one(conn, select(runs).where(runs.c.id == source, runs.c.workflow == KEY)))
            require(not device or old["device_id"] == device, "无权重试", 403)
            task = require(one(conn, select(tasks).where(tasks.c.id == old["task_id"]).with_for_update()))
            account = old["account_id"]
            require(old["params"]["mode"] == "自动提交申诉", "仅支持自动提交申诉", 409)
            order = retry_inputs(conn, old, task)["retry_order"]
            batch = dispatch(conn, db, app.state.catalog, task)
            result = conn.execute(update(runs).where(runs.c.batch == batch,
                runs.c.device_id == old["device_id"], runs.c.account_id == account)
                .values(inputs={"retry_order": order, "source_run": source}))
            require(result.rowcount == 1, "原店铺或执行设备已经改变", 409)
            return {"batch": batch}

    @app.post("/api/pddappeals/{ident}/{action}")
    async def step(
        ident: int, action: str, req: Payload, device=Depends(agent), x_run_key: str = Header(default="")
    ):
        draft = None
        if action == "draft":
            with db.begin() as conn:
                authorize(conn, ident, device, x_run_key)
                require(
                    req.evidence
                    and req.pictures
                    and conn.scalar(
                        select(orders.c.id).where(
                            orders.c.run_id == ident,
                            orders.c.order_id == req.order,
                            orders.c.status == "processing",
                        )
                    ),
                    "请先登记本单并核对凭证",
                    409,
                )
            draft = (await generate_appeal_draft(req.evidence))["draft"]
        with db.begin() as conn:
            job = authorize(conn, ident, device, x_run_key)
            return handle(conn, job, action, req, draft)


def finish(conn, job, result):
    counts = Counter()
    for row in conn.execute(select(orders).where(orders.c.run_id == job["id"])).mappings().all():
        state = row["status"]
        if state in ("processing", "ready"):
            state = "failed"
            save(conn, row, state, message="流程中断，未进入提交步骤")
        counts[state] += 1
    if job["params"]["mode"] == "同步申诉结果":
        stats = result.records[0] if result.records else {}
        msg = (f"查询 {int(stats.get('checked', 0))} 单 · 平台已受理 {int(stats.get('verified', 0))} 单"
               f" · 已出结果 {int(stats.get('final', 0))} 单 · 未查到 {int(stats.get('unknown', 0))} 单")
    else:
        labels = {
            "preview": "预览",
            "verified": "已提交核验",
            "pending": "待核验",
            "passed": "申诉通过",
            "rejected": "未通过",
            "skipped": "跳过",
            "failed": "失败",
        }
        msg = (
            " · ".join(f"{label} {counts[k]} 单" for k, label in labels.items() if counts[k])
            or "本次处理 0 单"
        )
    return msg + (" · " + result.error if result.error else "")
