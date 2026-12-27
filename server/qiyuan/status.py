from typing import Literal

from fastapi import Depends
from pydantic import Field
from sqlalchemy import delete, select, update

from core.catalog import Strict
from server.auth import agent
from server.db import accounts, runs
from server.db import browsers as B
from server.scheduling import now, one

from .identity import valid_identity
from .common import SUPPORTED, check, owned

ERRORS = {
    "missing": "本机缺少内核，请在服务端配置启元云开发者授权后重新打开",
    "manifest": "无法获取可用的内核清单，请检查云授权、版本及网络后重新打开",
    "download": "内核下载失败，请检查网络后重新打开",
    "checksum": "内核文件校验失败，未安装，请重新打开或检查清单",
    "archive": "内核包无效，未安装，请检查发布文件",
    "disk": "内核安装失败，请检查磁盘空间和目录权限",
}


class Status(Strict):
    generation: int
    error: str = Field(default="", max_length=24)
    connected: bool
    status: Literal["closed", "error", "unknown", "waiting", "identified", "unsupported", "busy"]
    name: str = Field(default="", max_length=80)
    external_id: str = Field(default="", max_length=120)


def register(app, db, platforms):
    qy = app.state.qiyuan

    @app.post("/api/agent/browsers/{ident}/status")
    def report(ident: int, data: Status, device=Depends(agent)):
        with db.begin() as conn:
            b = owned(conn, ident, device)
            check(
                data.generation == b["generation"] and b["desired"] != "closed",
                "浏览器指令已变更",
            )
            aid = b["account_id"]
            if b["desired"] == "delete":
                check(
                    data.status == "closed" and not data.connected,
                    "请先完成本机环境清理",
                )
                qy.invoke(conn, "env_delete", b["code"])
                conn.execute(delete(B).where(B.c.id == ident))
                if aid:
                    conn.execute(delete(accounts).where(accounts.c.id == aid))
                return
            login = "unknown"
            desired = b["desired"]
            message = {
                "waiting": "请在启元浏览器手动登录",
                "closed": "已关闭",
                "unknown": "等待平台页面就绪",
                "unsupported": "此平台尚未接入登录识别",
                "error": ERRORS.get(data.error, "启动失败，请检查内核、授权和客户端日志"),
                "busy": "流程执行中",
                "identified": "已登录",
            }[data.status]
            if data.status in ("closed", "error"):
                check(not data.connected, "关闭状态无效", 422)
                desired = "closed"
            else:
                check(desired == "open", "浏览器正在关闭")
                if data.status == "busy":
                    check(
                        data.connected
                        and aid
                        and conn.scalar(
                            select(runs.c.id).where(
                                runs.c.account_id == aid,
                                runs.c.status.in_(("running", "stopping")),
                                runs.c.device_id == device,
                            )
                        ),
                        "没有正在执行的任务",
                    )
                    login = b["login"]
                if data.connected and data.status == "waiting":
                    login = "waiting"
                if data.status == "identified":
                    check(
                        data.connected
                        and b["platform"] in SUPPORTED
                        and data.name.strip()
                        and valid_identity(b["platform"], data.external_id),
                        "无效的平台身份",
                        422,
                    )
                    account = one(conn, select(accounts).where(accounts.c.id == aid)) if aid else None
                    duplicate = conn.scalar(
                        select(accounts.c.id).where(
                            accounts.c.platform == b["platform"],
                            accounts.c.external_id == data.external_id,
                        )
                    )
                    if (duplicate and duplicate != aid) or (
                        account and account["external_id"] not in (data.external_id, "local-63303")
                    ):
                        login, message = (
                            "mismatch",
                            "登录账号与绑定不符或已被绑定，请切换账号",
                        )
                    else:
                        info = dict(name=data.name.strip(), external_id=data.external_id)
                        if not aid:
                            aid = conn.execute(
                                accounts.insert().values(**info, device_id=device, platform=b["platform"])
                            ).inserted_primary_key[0]
                        elif account["name"] != data.name or account["external_id"] != data.external_id:
                            conn.execute(update(accounts).where(accounts.c.id == aid).values(**info))
                        login = "identified"
            conn.execute(
                update(B)
                .where(B.c.id == ident)
                .values(
                    account_id=aid,
                    connected=data.connected,
                    seen=now(),
                    message=message,
                    login=login,
                    desired=desired,
                )
            )
            return {"login": login, "account_id": aid}
