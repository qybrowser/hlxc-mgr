from typing import Literal
from urllib.parse import urlsplit

from fastapi import Depends
from pydantic import Field
from sqlalchemy import select, update

from core.catalog import Label, Strict
from server import industries
from server.auth import admin
from server.db import dictionary as D

from .common import SUPPORTED, URLS, check


class Entry(Strict):
    category: str = Field(pattern="^[a-z][a-z0-9_]{0,31}$")
    code: str = Field(pattern="^[a-z][a-z0-9_]{0,31}$")
    name: Label
    value: str = Field(max_length=1024)
    kernel: Literal["chrome", "firefox"] = "chrome"
    enabled: bool = True


def register(app, db, platforms):
    with db.begin() as conn:
        industries.initialize(conn)
        # Migrate only the former built-in creator portal. Preserve custom entries.
        conn.execute(update(D).where(D.c.category == "platform", D.c.code == "xiaohongshu",
                     D.c.value == "https://creator.xiaohongshu.com/").values(value=URLS["xiaohongshu"]))
        for key, label in platforms.items():
            if not conn.scalar(select(D.c.id).where(D.c.category == "platform", D.c.code == key)):
                conn.execute(
                    D.insert().values(
                        category="platform",
                        code=key,
                        name=label,
                        value=URLS.get(key, ""),
                        kernel="chrome",
                    )
                )

    @app.post("/api/dictionary", dependencies=[Depends(admin)])
    def save(data: Entry):
        if data.category == "industry":
            data.value = industries.memberships(data.value)
        if data.category == "platform":
            url = urlsplit(data.value)
            check(
                url.scheme == "https"
                and url.hostname
                and not url.username
                and not url.password
                and not any(c.isspace() or c == "\\" for c in data.value),
                "平台网址必须为 HTTPS",
                422,
            )
            if data.code in SUPPORTED:
                check(
                    url.hostname == urlsplit(URLS[data.code]).hostname and url.port in (None, 443),
                    "自动识别只支持对应平台的官方域名",
                    422,
                )
        with db.begin() as conn:
            match = (D.c.category == data.category) & (D.c.code == data.code)
            stmt = update(D).where(match) if conn.scalar(select(D.c.id).where(match)) else D.insert()
            conn.execute(stmt.values(**data.model_dump()))
