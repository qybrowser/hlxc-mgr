from urllib.parse import unquote, urlsplit

from fastapi import HTTPException
from sqlalchemy import select

from server.db import browsers as B
from server.db import dictionary as D
from server.scheduling import now, one, rows

URLS = dict(
    boss="https://www.zhipin.com/",
    pdd="https://mms.pinduoduo.com/",
    xianyu="https://www.goofish.com/",
    taobao="https://myseller.taobao.com/home.htm/QnworkbenchHome/",
    wechat_mp="https://mp.weixin.qq.com/",
    toutiao="https://mp.toutiao.com/",
    baijiahao="https://baijiahao.baidu.com/",
    zhihu="https://www.zhihu.com/",
    xiaohongshu="https://www.xiaohongshu.com/explore",
    douyin="https://www.douyin.com/user/self",
)
SUPPORTED = ("boss", "pdd", "xiaohongshu", "douyin", "xianyu", "taobao")
DEFAULTS = {"chrome": "150.0.7871.115", "firefox": "153.0.4"}


def check(ok, detail, code=409):
    if not ok:
        raise HTTPException(code, detail)


def proxy_settings(value):
    if not value:
        return {"proxy_mode": "no_proxy"}, ""
    try:
        url = urlsplit(value)
        port = url.port
        host = url.hostname
    except ValueError:
        raise HTTPException(422, "代理地址格式错误") from None
    check(
        url.scheme in ("http", "https", "socks5")
        and host
        and port
        and not url.query
        and not url.fragment
        and url.path in ("", "/")
        and len(host) <= 253,
        "请填写有效的代理协议、主机和端口",
        422,
    )
    return dict(
        proxy_mode="custom",
        custom_proxy_type=url.scheme,
        custom_proxy_addr=host,
        custom_proxy_port=port,
        custom_proxy_username=unquote(url.username or ""),
        custom_proxy_password=unquote(url.password or ""),
    ), f"{url.scheme}://{host}:{port}"


def snapshot(conn, device):
    entries = rows(conn, select(D).order_by(D.c.id))
    query = select(B)
    if device:
        query = query.where(B.c.device_id == device)
    envs = rows(conn, query.order_by(B.c.id.desc()))
    for b in envs:
        b.pop("code")
        b["preparing"] = b["desired"] == "open" and (
            not b["seen"] or (b["login"] == "preparing" and now() - b["seen"] <= 40)
        )
        if now() - b["seen"] > 40:
            b["connected"], b["login"] = False, "unknown"
            if b["desired"] == "open" and b["seen"]:
                b["message"] = "等待设备连接"
    return dict(
        dictionary=[
            e for e in entries
            if not device or e["category"] == "platform" or (e["category"] == "industry" and e["enabled"])
        ],
        platforms={e["code"]: e["name"] for e in entries if e["category"] == "platform"},
        browsers=envs,
        login_platforms=SUPPORTED,
    )


def platform(conn, code):
    item = one(
        conn,
        select(D).where(D.c.category == "platform", D.c.code == code, D.c.enabled.is_(True)),
    )
    check(item, "平台不存在或已停用", 422)
    return item


def owned(conn, ident, device):
    item = one(conn, select(B).where(B.c.id == ident).with_for_update())
    check(
        item and (not device or item["device_id"] == device),
        "找不到可操作的浏览器",
        404,
    )
    return item
