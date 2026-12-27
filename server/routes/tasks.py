from typing import Literal
from uuid import uuid4

from fastapi import Depends
from pydantic import Field
from sqlalchemy import select, update

from core.catalog import Label, Strict
from server.auth import actor, admin
from server.db import accounts, presets, runs, tasks
from server.routes.common import module_for, require
from server.routes.modules import enabled
from server.scheduling import ACTIVE, dispatch, now, one, targets


class Named(Strict):
    name: Label


class Account(Named):
    device_id: int
    external_id: str = Field(min_length=1, max_length=120)
    platform: str


class Preset(Named):
    workflow: str
    revision: str
    params: dict


class Task(Preset):
    accounts: list[int] = Field(min_length=1, max_length=100)
    mode: Literal["manual", "once", "interval"] = "manual"
    interval: int = Field(default=60, ge=1, le=525600)
    due: int | None = None


def register(app, db, catalog):
    def accessible(task, device, conn):
        require(task)
        if device:
            owned = set(conn.scalars(select(accounts.c.id).where(accounts.c.device_id == device)))
            require(set(task["accounts"]) <= owned, "任务包含其他设备账号", 403)
        return task

    @app.post("/api/presets", dependencies=[Depends(admin)])
    async def add_preset(data: Preset):
        module = module_for(catalog, data.workflow, data.revision)
        data.params = module.spec.validate_params(data.params)
        with db.begin() as conn:
            conn.execute(presets.insert().values(**data.model_dump()))

    def save_task(data, device, ident=None):
        module = module_for(catalog, data.workflow, data.revision)
        data.params = module.spec.validate_params(data.params)
        data.due = (
            now() + data.interval * 60
            if data.mode == "interval"
            else data.due
            if data.mode == "once"
            else None
        )
        if data.mode == "once":
            require(data.due and now() < data.due < 2147483647, "请设置未来的执行时间", 422)
        with db.begin() as conn:
            if ident is not None:
                current = accessible(
                    one(conn, select(tasks).where(tasks.c.id == ident).with_for_update()), device, conn
                )
                require(current["workflow"] == data.workflow, "编辑任务不能切换流程模板", 409)
                require(
                    not conn.scalar(
                        select(runs.c.id)
                        .where(
                            runs.c.task_id == ident, runs.c.status.in_(ACTIVE)
                        )
                        .limit(1)
                    ),
                    "任务正在执行或有待处理记录，请处理后再修改",
                    409,
                )
                if current["mode"] == data.mode == "interval" and current["interval"] == data.interval:
                    data.due = current["due"]
            accessible(data.model_dump(), device, conn)
            # A disabled template takes no new tasks; existing tasks can still be edited and keep running.
            require(ident is not None or enabled(conn, data.workflow), "该流程模板已停用，不能新建任务", 409)
            targets(conn, db, module, data.accounts, data.params)
            validate_save = getattr(db.handlers.get(data.workflow), "validate_save", None)
            if validate_save:
                validate_save(conn, data, device)
            if ident is not None:
                conn.execute(
                    update(tasks)
                    .where(tasks.c.id == ident)
                    .values(**data.model_dump(), version=module.spec.version)
                )
                return {"id": ident}
            result = conn.execute(
                tasks.insert().values(**data.model_dump(), created=now(), version=module.spec.version)
            )
            return {"id": result.inserted_primary_key[0]}

    @app.post("/api/tasks")
    async def add_task(data: Task, device=Depends(actor)):
        return save_task(data, device)

    @app.post("/api/tasks/{ident}/edit")
    async def edit_task(ident: int, data: Task, device=Depends(actor)):
        return save_task(data, device, ident)

    @app.post("/api/runs/{ident}/retry")
    async def retry(ident: int, device=Depends(actor)):
        with db.begin() as conn:
            old = require(one(conn, select(runs).where(runs.c.id == ident)))
            require(not device or device == old["device_id"], "无权重试其他设备的任务", 403)
            task = require(one(conn, select(tasks).where(tasks.c.id == old["task_id"]).with_for_update()))
            require(old["status"] == "failed" and task["enabled"], "只能重试已启用任务的失败记录", 409)
            aid = old["account_id"]
            handler = db.handlers.get(old["workflow"])
            can_resume = getattr(handler, "can_resume_revision", None)
            require(
                task["workflow"] == old["workflow"]
                and aid in task["accounts"]
                and task["params"] == old["params"]
                and (task["revision"] == old["revision"] or (can_resume and can_resume(old, task))),
                "任务已修改或升级，请核对新参数后从任务管理运行",
                409,
            )
            require(
                not conn.scalar(
                    select(runs.c.id)
                    .where(runs.c.task_id == task["id"], runs.c.account_id == aid, runs.c.id > ident)
                    .limit(1)
                    .with_for_update()
                ),
                "该账号已有更新的执行记录",
                409,
            )
            module = module_for(catalog, task["workflow"], task["revision"])
            hook = getattr(handler, "retry_inputs", None)
            inputs = dict(old["inputs"] or {})
            if hook:
                inputs.update(hook(conn, old, task))
            account, _ = targets(conn, db, module, [aid], old["params"])[0]
            require(
                account["device_id"] == old["device_id"]
                and account["external_id"] == old["account"]["external_id"]
                and account["platform"] == old["account"]["platform"],
                "执行账号或设备已变更",
                409,
            )
            inputs["source_run"] = ident
            batch = uuid4().hex
            result = conn.execute(
                runs.insert().values(
                    batch=batch,
                    task_id=task["id"],
                    name=task["name"],
                    workflow=old["workflow"],
                    revision=task["revision"],
                    version=task["version"],
                    account_id=aid,
                    account=account,
                    device_id=account["device_id"],
                    params=old["params"],
                    inputs=inputs,
                    created=now(),
                    status="queued",
                    message=f"重试 #{ident} · 等待设备领取",
                )
            )
            return {"batch": batch, "id": result.inserted_primary_key[0]}

    @app.post("/api/tasks/{ident}/{action}")
    async def control(ident: int, action: Literal["run", "toggle", "upgrade"], device=Depends(actor)):
        with db.begin() as conn:
            task = accessible(
                one(conn, select(tasks).where(tasks.c.id == ident).with_for_update()), device, conn
            )
            stmt = update(tasks).where(tasks.c.id == ident)
            if action == "toggle":
                conn.execute(stmt.values(enabled=not task["enabled"]))
                return
            require(
                not conn.scalar(
                    select(runs.c.id)
                    .where(runs.c.task_id == ident, runs.c.status.in_(ACTIVE))
                    .limit(1)
                ),
                "有待处理的运行记录",
                409,
            )
            if action == "upgrade":
                m = require(catalog.modules.get(task["workflow"]))
                params = m.spec.validate_params(task["params"])
                targets(conn, db, m, task["accounts"], params)
                conn.execute(stmt.values(revision=m.revision, version=m.spec.version, params=params))
                return
            require(task["enabled"], "任务已停用", 409)
            return {"batch": dispatch(conn, db, catalog, task)}

    @app.post("/api/runs/{ident}/cancel")
    async def cancel(ident: int, device=Depends(actor)):
        with db.begin() as conn:
            stmt = update(runs).where(runs.c.id == ident, runs.c.status.in_(["queued", "uncertain"]))
            if device:
                stmt = stmt.where(runs.c.device_id == device)
            require(
                conn.execute(
                    stmt.values(status="cancelled", finished=now(), message="已人工关闭")
                ).rowcount,
                "记录已变化或无权操作",
                409,
            )

    @app.post("/api/runs/{ident}/stop")
    async def stop(ident: int, device=Depends(actor)):
        # The device learns of it on its next heartbeat (about 12 s), lets the worker finish its
        # current step, and reports the result. Running state and lease stay until then.
        with db.begin() as conn:
            stmt = update(runs).where(runs.c.id == ident, runs.c.status == "running")
            if device:
                stmt = stmt.where(runs.c.device_id == device)
            require(
                conn.execute(stmt.values(status="stopping", message="正在停止，等待设备确认")).rowcount,
                "记录已变化或无权操作",
                409,
            )
