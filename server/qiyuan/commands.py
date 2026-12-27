from fastapi import Depends
from sqlalchemy import select, update

from core.catalog import Strict
from server.auth import agent
from server.db import browsers as B
from server.db import dictionary as D
from server.db import runs
from server.scheduling import now, one, rows

from .common import check, owned, platform


class RunAuth(Strict):
    run_id: int
    lease: str


def register(app, db, platforms):
    @app.post("/api/agent/browsers/{ident}/prepare")
    def prepare(ident: int, data: RunAuth, device=Depends(agent)):
        login_step(ident, data, device, "prepare")

    @app.post("/api/agent/browsers/{ident}/ready")
    def ready(ident: int, data: RunAuth, device=Depends(agent)):
        login_step(ident, data, device, "ready")

    def login_step(ident, data, device, step):
        with db.begin() as conn:
            b = owned(conn, ident, device)
            job = one(
                conn,
                select(runs).where(
                    runs.c.id == data.run_id,
                    runs.c.lease == data.lease,
                    runs.c.device_id == device,
                    runs.c.account_id == b["account_id"],
                    runs.c.status == "running",
                    runs.c.expires >= now(),
                ),
            )
            check(
                job and app.state.catalog.modules[job["workflow"]].spec.needs_login(job["params"]),
                "任务授权无效",
                403,
            )
            platform(conn, b["platform"])
            check(b["desired"] in ("closed", "open"), "浏览器正在关闭")
            if step == "prepare":
                if b["desired"] == "closed":
                    conn.execute(
                        update(B)
                        .where(B.c.id == ident)
                        .values(
                            desired="open",
                            generation=B.c.generation + 1,
                            message="任务等待登录，请在启元浏览器手动登录",
                            seen=0,
                        )
                    )
                message = "等待手动登录并核对账号"
            else:
                check(
                    b["connected"] and b["login"] == "identified" and now() - b["seen"] < 30,
                    "请先登录对应账号",
                )
                message = "账号已核对，流程执行中"
            conn.execute(update(runs).where(runs.c.id == data.run_id).values(message=message))

    @app.get("/api/agent/browsers")
    def commands(device=Depends(agent)):
        with db.begin() as conn:
            result = []
            for b in rows(conn, select(B).where(B.c.device_id == device, B.c.desired != "closed")):
                cmd = {
                    k: b[k]
                    for k in (
                        "id",
                        "code",
                        "platform",
                        "account_id",
                        "kernel",
                        "version",
                        "generation",
                        "desired",
                    )
                }
                if b["desired"] == "open":
                    p = one(
                        conn,
                        select(D).where(D.c.category == "platform", D.c.code == b["platform"]),
                    )
                    if p and p["enabled"]:
                        cmd.update(url=p["value"])
                    else:
                        cmd["desired"] = "close"
                result.append(cmd)
            return result
