import logging
import time
from uuid import uuid4

from sqlalchemy import select, update
from .db import accounts, runs, tasks, browsers, dictionary
from .qiyuan.identity import valid_identity


# "stopping" is a running run whose stop was requested; it still holds its lease and device slot.
LIVE = ("running", "stopping")
ACTIVE = ("queued", *LIVE, "uncertain")


def now():
    return int(time.time())


def rows(conn, query):
    return [dict(row) for row in conn.execute(query).mappings()]


def one(conn, query):
    return conn.execute(query).mappings().first()


def targets(conn, db, module, ids, params):
    if len(ids) != len(set(ids)):
        raise ValueError("账号不能重复")
    identity = select(*(c for c in accounts.c if c.name != "display_name"))
    selected = rows(conn, identity.where(accounts.c.id.in_(ids)))
    if len(selected) != len(ids) or not selected:
        raise ValueError("请选择有效账号")
    validate = getattr(db.handlers.get(module.spec.id), "validate_task", None)
    if validate:
        validate(params, selected)
    result = []
    for account in selected:
        if account["platform"] not in module.spec.platforms:
            raise ValueError("所选平台不受此流程支持")
        if not conn.scalar(select(dictionary.c.enabled).where(dictionary.c.category=="platform",
                dictionary.c.code==account["platform"])):
            raise ValueError("该平台已停用")
        if module.spec.needs_login(params):
            env=one(conn,select(browsers).where(browsers.c.account_id==account["id"],
                browsers.c.device_id==account["device_id"],browsers.c.platform==account["platform"],
                browsers.c.desired!="delete").with_for_update())
            if not env or not valid_identity(account["platform"], account["external_id"]):
                raise ValueError("请先在账号管理中登录并绑定平台账号")
        inputs = {}
        for key, spec in module.spec.params.items():
            if spec.type == "record":
                table = db.outputs.get(spec.source)
                if table is None:
                    raise ValueError("上游数据模块不可用")
                row = one(conn, select(table.c.data).where(
                    table.c.id == params[key], table.c.account_id == account["id"]))
                if not row:
                    raise ValueError("来源记录不存在或与目标账号不匹配")
                inputs[key] = row["data"]
        result.append((account, inputs))
    return result


def dispatch(conn, db, catalog, task):
    module = catalog.modules.get(task["workflow"])
    if not module or module.revision != task["revision"]:
        raise ValueError("模板已变更，请确认参数并重新绑定版本")
    batch = uuid4().hex
    for account, inputs in targets(conn, db, module, task["accounts"], task["params"]):
        conn.execute(runs.insert().values(batch=batch, task_id=task["id"], name=task["name"],
            workflow=task["workflow"], revision=task["revision"], version=task["version"],
            account_id=account["id"], account=account, device_id=account["device_id"],
            params=task["params"], inputs=inputs, created=now(), status="queued", message="等待设备领取"))
    return batch


def tick(db, catalog):
    at = now()
    with db.begin() as conn:
        conn.execute(update(runs).where(runs.c.status.in_(LIVE), runs.c.expires < at)
                     .values(status="uncertain", finished=at, message="执行超时或设备心跳中断，需核验，未自动重试"))
        ids = list(conn.scalars(select(tasks.c.id).where(
            tasks.c.enabled.is_(True), tasks.c.due <= at).order_by(tasks.c.due)))
    for task_id in ids:
        try:
            with db.begin() as conn:
                task = one(conn, select(tasks).where(tasks.c.id == task_id, tasks.c.enabled.is_(True),
                    tasks.c.due <= at).with_for_update())
                if task is None:
                    continue
                active = conn.scalar(select(runs.c.id).where(runs.c.task_id == task_id,
                    runs.c.status.in_(ACTIVE)).limit(1))
                if not active:
                    dispatch(conn, db, catalog, task)
                elif task["mode"] == "once":
                    continue
                due = at + task["interval"] * 60 if task["mode"] == "interval" else None
                conn.execute(update(tasks).where(tasks.c.id == task_id).values(due=due))
        except ValueError:
            # One stale workflow must not block other timers. Its old parameters are preserved.
            with db.begin() as conn:
                conn.execute(update(tasks).where(tasks.c.id == task_id).values(enabled=False))
        except Exception:
            logging.exception("Schedule failed for %s", task_id)
