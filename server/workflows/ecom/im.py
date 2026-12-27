"""ecom.im: the worker watches the shop's web IM and sends each buyer message here; the server asks
the 电商智能客服 service (agentServe) for a reply with its API key and returns it to the worker.

The seller is always the run's bound account, never a value from the worker, so one shop's run
cannot speak for another shop.
"""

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
from server.scheduling import LIVE, now, one

KEY = "ecom.im"
CALLBACK = "ecomim"
records = output_table("ecom_im")
PLATFORMS = {"xianyu": "XIANYU", "pdd": "PINDUODUO"}


class Incoming(BaseModel):
    cid: str = Field(min_length=1, max_length=128)
    peer_user_id: str = Field(min_length=1, max_length=128)
    message_id: str = Field(min_length=1, max_length=128)
    content: str = Field(min_length=1, max_length=4000)
    customer_name: str = Field(default="", max_length=128)
    avatar_url: str = Field(default="", max_length=1024)
    item_id: str = Field(default="", max_length=128)


def initialize(db):
    records.create(db.engine, checkfirst=True)
    if not set(records.c.keys()) <= {c["name"] for c in inspect(db.engine).get_columns(records.name)}:
        raise ValueError("智能客服记录表结构不兼容")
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
                # A stopping run may still answer the message it is handling.
                runs.c.status.in_(LIVE),
                runs.c.expires >= now(),
                devices.c.enabled.is_(True),
            ),
        )
    expected = hashlib.sha256(f"{CALLBACK}:{job['lease']}".encode()).hexdigest() if job else ""
    require(job and secrets.compare_digest(expected.encode(), key.encode()), "执行凭据无效", 403)
    return job


async def ask(job, data: Incoming):
    url, key = settings()
    if not url or not key:
        raise HTTPException(503, "服务端未配置电商智能客服地址和 API Key")
    account = job["account"]
    platform = PLATFORMS.get(account["platform"])
    if not platform:
        raise HTTPException(422, "智能客服暂只支持闲鱼和拼多多")
    body = {"platform_code": platform, "external_account_id": str(account["external_id"]),
            "peer_user_id": data.peer_user_id, "cid": data.cid, "message_id": data.message_id,
            "content": data.content, "customer_name": data.customer_name, "avatar_url": data.avatar_url,
            "item_id": data.item_id}
    try:
        async with httpx.AsyncClient(timeout=80, trust_env=False) as http:
            response = await http.post(url + "/api/integration/goofish/messages", json=body,
                                       headers={"X-API-Key": key})
    except httpx.HTTPError:
        raise HTTPException(502, "无法连接电商智能客服服务") from None
    if not response.is_success:
        try:
            detail = response.json().get("detail")
        except ValueError:
            detail = None
        if response.status_code in (401, 403):
            detail = "API Key 无效或无权访问该店铺"
        elif response.status_code == 404:
            detail = "智能客服中没有这个店铺，请先运行一次商品同步"
        raise HTTPException(502, f"电商智能客服未回复：{detail if isinstance(detail, str) else response.status_code}")
    data = response.json().get("data") or {}
    reply = data.get("reply") if isinstance(data.get("reply"), dict) else {}
    return {
        "duplicate": bool(data.get("duplicate")),
        "status": data.get("conversation_status") or "",
        "handoff": data.get("handoff_reason") or "",
        "reply": str(reply.get("content") or "").strip()[:2000],
    }


def register(app, db):
    @app.post("/api/ecomim/{ident}/message")
    async def message(ident: int, data: Incoming, device=Depends(agent), x_run_key: str = Header(default="")):
        return await ask(authorize(db, ident, device, x_run_key), data)


def finish(conn, job, result):
    if result.records:
        conn.execute(
            records.insert(),
            [dict(run_id=job["id"], account_id=job["account_id"], created=now(), data=r) for r in result.records],
        )
    if result.error:
        return result.error
    return f"已写入 {len(result.records)} 条记录"
