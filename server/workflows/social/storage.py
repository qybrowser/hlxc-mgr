from collections import Counter
from hashlib import sha256

from pydantic import Field
from sqlalchemy import (
    delete,
    JSON,
    Column,
    Integer,
    MetaData,
    String,
    Table,
    UniqueConstraint,
    select,
    update,
)

from apps.social.prospects.worker.sources import ORIGINS, parse_link
from core.catalog import Strict
from server.db import pk
from server.scheduling import now, one

schema = MetaData()
KEY = "social.prospects"


def table(name, *extra):
    return Table(
        name,
        schema,
        pk(),
        Column("account_id", Integer, nullable=False, index=True),
        Column("run_id", Integer, nullable=False, index=True),
        Column("created", Integer, nullable=False),
        Column("platform", String(24), nullable=False),
        Column("ref", String(64), nullable=False),
        Column("data", JSON, nullable=False),
        *extra,
        UniqueConstraint("account_id", "ref"),
    )


posts = table("social_posts")
comments = table(
    "social_comments",
    Column("user_ref", String(64), nullable=False, index=True),
    Column("intent", Integer, nullable=False),
)
leads = table("social_prospects")


class Post(Strict):
    url: str = Field(max_length=4000)
    title: str = Field(default="", max_length=300)
    body: str = Field(default="", max_length=6000)
    author: str = Field(default="", max_length=120)
    source: str = Field(default="", max_length=100)


class Comment(Strict):
    cid: str = Field(default="", max_length=120, pattern=r"^[\w-]*$")
    uid: str = Field(max_length=150, pattern=r"^[a-zA-Z0-9_-]+$")
    name: str = Field(max_length=120)
    content: str = Field(min_length=1, max_length=2500)
    parent: str = Field(default="", max_length=800)
    region: str = Field(default="", max_length=60)
    published: str = Field(default="", max_length=60)
    timestamp: int = Field(default=0, ge=0, le=9999999999)


def digest(*parts):
    return sha256("\0".join(parts).encode()).hexdigest()


def upsert(conn, t, job, ref, data):
    aid = job["account_id"]
    row = one(conn, select(t).where(t.c.account_id == aid, t.c.ref == ref).with_for_update())
    values = dict(run_id=job["id"], data=data, created=now())
    if t is comments:
        if row and row["data"].get("manual"):
            for k in ("manual", "status", "reason"):
                data[k] = row["data"][k]
        values.update(
            user_ref=digest(data["platform"], data["uid"]), intent=int(data["status"] == "intent")
        )
    if row:
        conn.execute(update(t).where(t.c.id == row["id"]).values(**values))
        return row["id"]
    return conn.execute(
        t.insert().values(**values, account_id=aid, ref=ref, platform=job["account"]["platform"])
    ).inserted_primary_key[0]


def save(conn, job, post, items, labels):
    platform = job["account"]["platform"]
    work, url = parse_link(platform, post.url)
    if not work:
        raise ValueError("缺少有效的作品编号")
    fields = dict(
        post.model_dump(),
        url=url.split("?")[0],
        platform=platform,
        work_id=work,
        account=job["account"]["name"],
    )
    pid = upsert(conn, posts, job, digest(platform, work), fields)
    prefix = "/user/profile/" if platform == "xiaohongshu" else "/user/"
    for item, (state, why) in zip(items, labels, strict=True):
        if state == "outside":
            continue
        ident = item.cid or digest(item.uid, item.content, item.parent)
        data = {
            **fields,
            **item.model_dump(),
            "post_id": pid,
            "status": state,
            "reason": why,
            "profile": ORIGINS[platform] + prefix + item.uid,
        }
        upsert(conn, comments, job, digest(platform, work, ident), data)
        sync_lead(conn, job["account_id"], digest(platform, item.uid))


def sync_lead(conn, account_id, ref):
    row = one(
        conn,
        select(comments)
        .where(comments.c.account_id == account_id, comments.c.user_ref == ref, comments.c.intent == 1)
        .order_by(comments.c.id.desc())
        .limit(1),
    )
    if not row:
        conn.execute(delete(leads).where(leads.c.account_id == account_id, leads.c.ref == ref))
        return
    user = {k: row["data"][k] for k in ("platform", "uid", "name", "profile")}
    job = dict(account_id=account_id, id=row["run_id"], account=dict(platform=row["platform"]))
    upsert(conn, leads, job, ref, dict(user, last_comment_id=row["id"]))


def summary(conn, job):
    rows = conn.execute(select(comments.c.data).where(comments.c.run_id == job["id"])).scalars().all()
    users = {r["uid"] for r in rows if r["status"] == "intent"}
    counts = Counter(r["status"] for r in rows)
    n = len(conn.execute(select(posts.c.id).where(posts.c.run_id == job["id"])).all())
    return f"作品 {n} 篇 · 评论 {len(rows)} 条 · 意向用户 {len(users)} 人 · 待判断 {counts['review']} 条"
