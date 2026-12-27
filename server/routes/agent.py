import json
import logging
import secrets

from fastapi import Depends
from pydantic import Field
from sqlalchemy import select, update

from core.catalog import Strict
from core.results import summary
from server.auth import agent
from server.db import devices, runs
from server.routes.common import module_for, require
from server.scheduling import LIVE, now, one, rows


class Report(Strict):
    capabilities: dict[str, str]
    issues: dict[str, str] = {}


class Completion(Strict):
    lease: str
    error: str = Field(default="", max_length=1000)
    records: list[dict] = Field(default=[], max_length=500)


class Progress(Strict):
    online: bool | None = None
    message: str = Field(default="", max_length=200)


class Beat(Strict):
    run: int
    lease: str
    progress: Progress | None = None


# A long-running run must be heard from within this window, or the scheduler marks it uncertain.
LIVE_WINDOW = 120
MAX_SERVICES = 5


def register(app, db, catalog):
    def long_running(workflow):
        module = catalog.modules.get(workflow)
        return bool(module and module.spec.long_running)

    @app.post("/api/agent/heartbeat")
    async def heartbeat(beat: Beat | None = None, device=Depends(agent)):
        with db.begin() as conn:
            at = now()
            conn.execute(update(devices).where(devices.c.id == device).values(seen=at))
            if beat is None:  # device-level ping from older clients
                return {"stop": False}
            job = one(conn, select(runs).where(runs.c.id == beat.run, runs.c.device_id == device,
                runs.c.lease == beat.lease, runs.c.status.in_(LIVE)).with_for_update())
            if not job:
                # Closed elsewhere (timed out, deleted): the worker has nothing left to report to.
                return {"stop": True}
            values = {}
            if long_running(job["workflow"]):
                values["expires"] = max(job["expires"] or 0, at + LIVE_WINDOW)
            if beat.progress:
                values["progress"] = {**beat.progress.model_dump(), "at": at}
                if beat.progress.message and job["status"] == "running":
                    values["message"] = beat.progress.message
            if values:
                conn.execute(update(runs).where(runs.c.id == job["id"]).values(**values))
            return {"stop": job["status"] == "stopping"}

    @app.post("/api/agent/claim")
    async def claim(report: Report, device=Depends(agent)):
        with db.begin() as conn:
            at = now()
            conn.execute(update(devices).where(devices.c.id == device).values(seen=at, **report.model_dump()))
            supported = [
                m.revision
                for m in catalog.modules.values()
                if report.capabilities.get(m.spec.id) == m.revision
            ]
            if not supported:
                return None
            live = rows(conn, select(runs.c.workflow, runs.c.account_id).where(
                runs.c.device_id == device, runs.c.status.in_(LIVE)))
            services = [r for r in live if long_running(r["workflow"])]
            # Normal runs share one slot per device; long-running runs get their own lane.
            normal_busy = len(services) < len(live)
            candidates = rows(conn, select(runs.c.id, runs.c.workflow, runs.c.account_id)
                .where(runs.c.device_id == device, runs.c.status == "queued", runs.c.revision.in_(supported))
                .order_by(runs.c.id).limit(50))
            pick = None
            for candidate in candidates:
                if long_running(candidate["workflow"]):
                    # One service per account and workflow, e.g. one customer-service loop per shop.
                    if len(services) < MAX_SERVICES and not any(
                            s["workflow"] == candidate["workflow"] and s["account_id"] == candidate["account_id"]
                            for s in services):
                        pick = candidate
                        break
                elif not normal_busy:
                    pick = candidate
                    break
            if not pick:
                return None
            job = one(conn, select(runs).where(runs.c.id == pick["id"], runs.c.status == "queued")
                      .with_for_update())
            if not job:
                return None
            lease = secrets.token_hex(24)
            spec = catalog.modules[job["workflow"]].spec
            limit = LIVE_WINDOW if spec.long_running else spec.timeout
            timeout = limit + (180 if spec.needs_login(job["params"]) else 0)
            taken = conn.execute(
                update(runs)
                .where(runs.c.id == job["id"], runs.c.status == "queued")
                .values(status="running", lease=lease, expires=at + timeout + 45, message="设备执行中")
            )
            if taken.rowcount:
                return {
                    **{
                        k: job[k]
                        for k in ("id", "workflow", "version", "revision", "account", "params", "inputs")
                    },
                    "lease": lease,
                    "long_running": spec.long_running,
                }

    @app.post("/api/agent/finish/{ident}")
    async def finish(ident: int, result: Completion, device=Depends(agent)):
        if (
            len(
                json.dumps(
                    result.records, ensure_ascii=False, allow_nan=False, separators=(",", ":")
                ).encode()
            )
            > 1024 * 1024
        ):
            raise ValueError("业务数据超过 1 MB")
        with db.begin() as conn:
            job = require(
                one(
                    conn,
                    select(runs)
                    .where(runs.c.id == ident, runs.c.device_id == device, runs.c.lease == result.lease)
                    .with_for_update(),
                )
            )
            if job["status"] in ("completed", "failed") or (job["status"] == "uncertain" and job["finished"] and job["expires"] >= now()):
                return {"status": job["status"]}
            require(job["status"] in LIVE and job["expires"] >= now(), "执行凭证已失效", 409)
            if result.error:
                result.error = summary(result.error)
            status = "failed" if result.error else "completed"
            message = result.error or f"已写入 {len(result.records)} 条记录"

            def installed():
                # A long-running service often outlives a template upgrade; its log must still land.
                if long_running(job["workflow"]):
                    return require(catalog.modules.get(job["workflow"]), "流程未安装", 409)
                return module_for(catalog, job["workflow"], job["revision"])

            if job["workflow"] in db.handlers:
                installed()
                handler = db.handlers[job["workflow"]]
                message = handler.finish(conn, job, result)
                if determine := getattr(handler, "completion_status", None):
                    status = determine(conn, job, result)
            elif result.records and not result.error:
                installed()
                table = db.outputs[job["workflow"]]
                conn.execute(
                    table.insert(),
                    [
                        dict(run_id=ident, account_id=job["account_id"], created=now(), data=row)
                        for row in result.records
                    ],
                )
            if job["status"] == "stopping":
                # Whatever the worker managed to save is kept; the run ends as stopped by a person.
                status = "cancelled"
                message = "已手动停止" + ("" if result.error or not message else " · " + message)
            conn.execute(
                update(runs).where(runs.c.id == ident).values(status=status, finished=now(), message=message)
            )
            logging.getLogger(__name__).info(
                "任务 #%s workflow=%s device=%s status=%s", ident, job["workflow"], device, status
            )
            return {"status": status}
