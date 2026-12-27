"""ecom.listings: run-scoped AI callbacks plus the module's usual result table."""

import hashlib
import secrets

from fastapi import Depends, Header
from sqlalchemy import inspect, select

from server.auth import agent
from server.db import devices, output_table, runs
from server.routes.common import require
from server.scheduling import now, one

from .copywriter import CategoryInput, CopyInput, PropsInput, fill_props, pick_category, write_copy

KEY = "ecom.listings"
CALLBACK = "listings"
records = output_table("ecom_listings")


def initialize(db):
    records.create(db.engine, checkfirst=True)
    if not set(records.c.keys()) <= {c["name"] for c in inspect(db.engine).get_columns(records.name)}:
        raise ValueError("商品上架记录表结构不兼容")
    db.outputs[KEY] = records


def authorize(db, ident, device, key):
    with db.begin() as conn:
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
            ),
        )
    expected = hashlib.sha256(f"{CALLBACK}:{job['lease']}".encode()).hexdigest() if job else ""
    require(job and secrets.compare_digest(expected.encode(), key.encode()), "执行凭据无效", 403)


def register(app, db):
    # No database lock is held while AI answers.
    @app.post("/api/listings/{ident}/copy")
    async def copy(ident: int, data: CopyInput, device=Depends(agent), x_run_key: str = Header(default="")):
        authorize(db, ident, device, x_run_key)
        return await write_copy(data)

    @app.post("/api/listings/{ident}/category")
    async def category(
        ident: int, data: CategoryInput, device=Depends(agent), x_run_key: str = Header(default="")
    ):
        authorize(db, ident, device, x_run_key)
        return await pick_category(data)

    @app.post("/api/listings/{ident}/props")
    async def props(ident: int, data: PropsInput, device=Depends(agent), x_run_key: str = Header(default="")):
        authorize(db, ident, device, x_run_key)
        return await fill_props(data)


def finish(conn, job, result):
    if result.error:
        return result.error
    if result.records:
        conn.execute(
            records.insert(),
            [dict(run_id=job["id"], account_id=job["account_id"], created=now(), data=r) for r in result.records],
        )
    return f"已写入 {len(result.records)} 条记录"
