"""ecom.sync: the worker reads shop, products and orders in the browser; the server forwards them to
the 电商智能客服 service (agentServe) with its API key, and keeps one summary row per account."""

import hashlib
import secrets

import httpx
from fastapi import Depends, Header, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import inspect, select

from server.agentserve_config import settings
from server.auth import agent
from server.db import devices, output_table, runs
from server.routes.common import require
from server.scheduling import now, one

KEY = "ecom.sync"
CALLBACK = "ecomsync"
records = output_table("ecom_sync")
PLATFORMS = {"xianyu": "XIANYU", "pdd": "PINDUODUO"}


class Shop(BaseModel):
    platform: str
    seller_id: str = Field(min_length=1, max_length=128)
    name: str = Field(min_length=1, max_length=128)


class Products(BaseModel):
    platform: str
    seller_id: str = Field(min_length=1, max_length=128)
    products: list[dict] = Field(max_length=5000)
    complete: bool


class Orders(BaseModel):
    platform: str
    seller_id: str = Field(min_length=1, max_length=128)
    orders: list[dict] = Field(max_length=2000)


def initialize(db):
    records.create(db.engine, checkfirst=True)
    if not set(records.c.keys()) <= {c["name"] for c in inspect(db.engine).get_columns(records.name)}:
        raise ValueError("商品同步记录表结构不兼容")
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


async def forward(path, platform, seller_id, payload):
    url, key = settings()
    if not url or not key:
        raise HTTPException(503, "服务端未配置电商智能客服地址和 API Key")
    if platform not in PLATFORMS:
        raise HTTPException(422, "仅支持闲鱼和拼多多")
    body = {"platform_code": PLATFORMS[platform], "external_account_id": seller_id, **payload}
    try:
        async with httpx.AsyncClient(timeout=60, trust_env=False) as http:
            response = await http.post(url + path, json=body, headers={"X-API-Key": key})
    except httpx.HTTPError:
        raise HTTPException(502, "无法连接电商智能客服服务") from None
    if not response.is_success:
        try:
            detail = response.json().get("detail")
        except ValueError:
            detail = None
        if response.status_code in (401, 403):
            detail = "API Key 无效或无权访问该店铺"
        raise HTTPException(502, f"电商智能客服拒绝同步：{detail if isinstance(detail, str) else response.status_code}")
    return response.json().get("data") or {}


def register(app, db):
    @app.post("/api/ecomsync/{ident}/shop")
    async def shop(ident: int, data: Shop, device=Depends(agent), x_run_key: str = Header(default="")):
        authorize(db, ident, device, x_run_key)
        return await forward("/api/integration/sync/shop", data.platform, data.seller_id, {"name": data.name})

    @app.post("/api/ecomsync/{ident}/products")
    async def products(ident: int, data: Products, device=Depends(agent), x_run_key: str = Header(default="")):
        authorize(db, ident, device, x_run_key)
        return await forward("/api/integration/sync/products", data.platform, data.seller_id,
                             {"products": data.products, "complete": data.complete})

    @app.post("/api/ecomsync/{ident}/orders")
    async def orders(ident: int, data: Orders, device=Depends(agent), x_run_key: str = Header(default="")):
        authorize(db, ident, device, x_run_key)
        return await forward("/api/integration/sync/orders", data.platform, data.seller_id, {"orders": data.orders})


def finish(conn, job, result):
    if result.error:
        return result.error
    if result.records:
        conn.execute(
            records.insert(),
            [dict(run_id=job["id"], account_id=job["account_id"], created=now(), data=r) for r in result.records],
        )
    return f"已写入 {len(result.records)} 条记录"
