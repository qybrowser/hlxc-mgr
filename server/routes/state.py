from fastapi import Depends, Query, Request
from sqlalchemy import select

from core.results import summary
from server.auth import actor
from server.db import accounts, devices, presets, runs, tasks
from server.qiyuan import common as browser_api
from server.record_pages import RecordQuery, paginate, record_name
from server.routes.modules import ordered
from server.scheduling import now, rows


def history_query(device):
    stmt = select(*(c for c in runs.c if c.name not in ("lease", "inputs", "params")))
    return stmt.where(runs.c.device_id == device) if device else stmt


def summarize(items):
    for item in items:
        if item["status"] == "failed":
            item["message"] = summary(item["message"])


def register(app, db, catalog):
    @app.get("/api/runs")
    async def run_page(
        page: int = Query(1, ge=1),
        page_size: int = Query(10, ge=1, le=100),
        device=Depends(actor),
    ):
        newer = runs.alias("newer")
        superseded = (
            select(newer.c.id)
            .where(
                newer.c.task_id == runs.c.task_id,
                newer.c.account_id == runs.c.account_id,
                newer.c.id > runs.c.id,
            )
            .exists()
        )
        stmt = history_query(device).add_columns(
            ((runs.c.status == "failed") & ~superseded).label("latest_failure")
        )
        with db.begin() as conn:
            result = paginate(conn, runs, stmt, RecordQuery(page=page, page_size=page_size), None)
            summarize(result["items"])
            return result

    @app.get("/api/state")
    async def state(request: Request, device=Depends(actor)):
        with db.begin() as conn:
            d = devices.c
            device_query = select(d.id, d.name, d.enabled, d.seen, d.capabilities, d.issues)
            account_query = select(accounts)
            history = history_query(device)
            if device:
                device_query = device_query.where(d.id == device)
                account_query = account_query.where(accounts.c.device_id == device)
            users = rows(conn, account_query)
            # Display overrides belong to the workbench, never to the platform identity.
            for account in users:
                if alias := account.pop("display_name"):
                    account["platform_name"] = account["name"]
                    account["name"] = alias
            ids = {a["id"] for a in users}
            items = [
                task
                for task in rows(conn, select(tasks).order_by(tasks.c.id.desc()))
                if not device or set(task["accounts"]) <= ids
            ]
            recent = rows(conn, history.order_by(runs.c.id.desc()).limit(200))
            summarize(recent)
            return dict(
                user=request.state.user,
                device=device,
                time=now(),
                **browser_api.snapshot(conn, device),
                modules=ordered(conn, catalog, record_name),
                issues=catalog.issues,
                devices=rows(conn, device_query),
                accounts=users,
                tasks=items,
                runs=recent,
                presets=[] if device else rows(conn, select(presets)),
            )
