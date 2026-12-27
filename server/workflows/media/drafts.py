"""Per-account delivery receipts. A submit reservation survives timeouts and client restarts."""

import hashlib
import json

from fastapi import Depends, Header
from sqlalchemy import Column, Integer, String, Table, func, select, update

from core.catalog import Strict
from server.auth import agent
from server.db import browsers, output_table, runs
from server.record_pages import matching, options
from server.routes.common import require
from server.scheduling import now, one

from .assets import KEY, authorize, materials, register_assets, schema

records = output_table("media_drafts")
submits = Table(
    "media_submits",
    schema,
    Column("fingerprint", String(64), primary_key=True),
    Column("run_id", Integer, unique=True, nullable=False),
    Column("state", String(24), nullable=False),
)


def record_filters(conn, stmt, query):
    data = records.c.data

    def field(key):
        text = data[key].as_string()
        if conn.dialect.name == "sqlite":
            # SQLite matches the literal encoding of non-ASCII JSON keys.
            return func.coalesce(text, func.json_extract(data, "$." + json.dumps(key)))
        return text

    status = field("状态")
    states = options(conn, stmt, status)
    if query.status:
        stmt = stmt.where(status == query.status)
    stmt = matching(stmt, query.q, *(field(key) for key in ("目标账号", "标题", "正文")))
    return stmt, (), {"states": states}


def initialize(db):
    schema.create_all(db.engine)
    records.create(db.engine, checkfirst=True)
    db.outputs[KEY] = records


def validate_task(params, selected):
    if not params["online"]:
        if params["submit"] or params.get("draft"):
            raise ValueError("正式发布和存为平台草稿需要启用平台编辑器")
        return
    from apps.media.drafts.worker.rules import validate

    validate(params, {a["platform"] for a in selected})


def validate_save(conn, task, device):
    materials(conn, task.params, device)
    if task.params["online"]:
        require(
            all(
                conn.scalar(select(browsers.c.kernel).where(browsers.c.account_id == aid)) == "chrome"
                for aid in task.accounts
            ),
            "在线发布当前需要 Chromium 账号",
            422,
        )
        if task.params["submit"]:
            require(task.mode != "interval", "同一份稿件请手动或定时一次发布，避免重复发布", 422)


def fingerprint(conn, job):
    params = job["params"]
    data = [
        job["account_id"],
        params["kind"],
        params["title"].strip(),
        params["body"].strip(),
        [r["digest"] for r in materials(conn, params)[: len(params["assets"])]],
    ]
    return hashlib.sha256(json.dumps(data).encode()).hexdigest()


def retry_inputs(conn, old, task):
    require(
        not conn.scalar(select(submits.c.run_id).where(submits.c.run_id == old["id"])),
        "已有提交记录，请在创作后台核验，禁止重复发布",
        409,
    )
    return {}


class Step(Strict):
    stage: str


def register(app, db):
    register_assets(app, db)

    @app.post("/api/publish/{ident}/stage")
    def progress(ident: int, data: Step, device=Depends(agent), x_run_key: str = Header(default="")):
        with db.begin() as conn:
            job = authorize(conn, ident, device, x_run_key)
            params = job["params"]
            if data.stage == "reserve":
                require(params["submit"], "预览任务不能正式提交", 403)
                token = fingerprint(conn, job)
                require(
                    not conn.scalar(select(submits.c.run_id).where(submits.c.fingerprint == token)),
                    "同一账号已有相同稿件的提交记录，请人工核验",
                    409,
                )
                conn.execute(submits.insert().values(fingerprint=token, run_id=ident, state="sending"))
                message = "已进入发布步骤，正在等待平台回执"
            elif data.stage == "upload":
                if params["submit"]:
                    require(
                        not conn.scalar(
                            select(submits.c.run_id).where(
                                submits.c.fingerprint == fingerprint(conn, job)
                            )
                        ),
                        "重复稿件，请在创作后台核对",
                        409,
                    )
                message = "正在准备素材及创作表单"
            else:
                raise ValueError("无效的发布阶段")
            conn.execute(update(runs).where(runs.c.id == ident).values(message=message))
        return {"ok": True}


def finish(conn, job, result):
    p = job["params"]
    reservation = one(conn, select(submits).where(submits.c.run_id == job["id"]))
    row = result.records[0] if len(result.records) == 1 else {}
    note = result.error
    if not p["online"]:
        status = "准备失败" if note else "待审核"
    elif reservation:
        status = row.get("状态")
        if note or status not in ("发布成功", "已提交审核", "已提交"):
            status = "待核验"
            note = "提交后未获得明确回执，请在平台核验，切勿重复提交"
        conn.execute(update(submits).where(submits.c.run_id == job["id"]).values(state=status))
    elif p["submit"] or note or row.get("状态") != ("已存草稿" if p.get("draft") else "预览完成"):
        status = "未提交"
        note = note or "没有有效的发布回执"
    else:
        status = row["状态"]
    account = job["account"]
    data = {
        "标题": p["title"],
        "正文": p["body"],
        "话题": p["topics"],
        "字数": len(p["body"]),
        "类型": p["kind"],
        "目标平台": account["platform"],
        "目标账号": account["name"],
        "状态": status,
        "说明": note or str(row.get("说明", ""))[:240],
        "素材数": len(p["assets"]),
        "可见范围": p.get("scope", "") if p["online"] else "",
        "定时发布": p.get("schedule", "") if p["submit"] else "",
    }
    conn.execute(
        records.insert().values(run_id=job["id"], account_id=job["account_id"], created=now(), data=data)
    )
    return " · ".join(filter(None, [p["kind"], status, data["说明"]]))


def completion_status(conn, job, result):
    row = conn.scalar(select(records.c.data).where(records.c.run_id == job["id"]))
    if row["状态"] == "待核验":
        return "uncertain"
    if row["状态"] in ("未提交", "准备失败"):
        return "failed"
    return "completed"
