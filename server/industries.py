"""Industry memberships are display metadata and do not affect task revisions."""
import re

from fastapi import HTTPException
from sqlalchemy import select

from server.db import dictionary

DEFAULTS = (
    ("retail", "电商零售", "pdd.appeals,pdd.orders,pdd.reviews,ecom.listings,ecom.sync,ecom.im"),
    ("social", "社交媒体", "media.drafts,social.prospects"),
    ("recruitment", "招聘人才", "boss.jobs,boss.recruitment"),
    ("local", "本地生活", ""),
    ("property", "房地产", ""),
    ("education", "教育学术", ""),
)


def initialize(conn):
    existing = set(conn.scalars(select(dictionary.c.code).where(dictionary.c.category == "industry")))
    for code, name, value in DEFAULTS:
        if code not in existing:
            conn.execute(dictionary.insert().values(category="industry", code=code, name=name, value=value))


def memberships(value):
    ids = dict.fromkeys(item.strip() for item in value.split(",") if item.strip())
    if not all(re.fullmatch(r"[a-z][a-z0-9]{0,19}\.[a-z][a-z0-9_]{0,27}", key) for key in ids):
        raise HTTPException(422, "关联的流程模板编号无效")
    return ",".join(ids)
