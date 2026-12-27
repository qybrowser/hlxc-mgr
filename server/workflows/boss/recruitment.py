"""Storage for boss.recruitment. Stable URLs, not display names, identify public entities."""

import hashlib
import json
import re
import secrets
from urllib.parse import urlsplit

from fastapi import Depends, Header, HTTPException
from sqlalchemy import (
    JSON,
    Column,
    ForeignKey,
    Integer,
    MetaData,
    String,
    Table,
    Text,
    delete,
    func,
    inspect,
    select,
    update,
)
from sqlalchemy.exc import IntegrityError

from server.auth import agent
from server.db import devices, pk, runs
from server.record_pages import matching, options
from server.scheduling import now, one

KEY = "boss.recruitment"
schema = MetaData()
companies = Table(
    "boss_companies",
    schema,
    pk(),
    Column("identity", String(64), nullable=False, unique=True),
    Column("url", String(300)),
    Column("name", String(255), index=True),
    Column("stage", String(80)),
    Column("scale", String(80)),
    Column("industry", String(160)),
    Column("logo", Text),
    Column("introduction", Text),
    Column("registry", JSON),
    Column("updated", Integer),
)
jobs = Table(
    "boss_recruitment",
    schema,
    pk(),
    Column("url_key", String(64), nullable=False, unique=True),
    Column("url", String(300), nullable=False),
    Column("company_id", ForeignKey("boss_companies.id"), index=True),
    Column("run_id", Integer, nullable=False, index=True),
    Column("account_id", Integer, nullable=False, index=True),
    Column("created", Integer, nullable=False),
    Column("title", String(255), index=True),
    Column("salary", String(100)),
    Column("salary_min", Integer),
    Column("salary_max", Integer),
    Column("months", Integer),
    Column("city", String(80), index=True),
    Column("experience", String(80)),
    Column("degree", String(80)),
    Column("address", Text),
    Column("description", Text),
    Column("tags", JSON),
    Column("benefits", JSON),
    Column("recruiter", String(120)),
    Column("activity", String(120)),
    Column("recruiter_role", String(200)),
    Column("filters", JSON),
    Column("data", JSON, nullable=False),
)
reservations = Table(
    "boss_detail_reservations",
    schema,
    Column("url_key", String(64), primary_key=True),
    Column("run_id", Integer, index=True),
    Column("expires", Integer),
)


def record_filters(conn, stmt, query):
    j = jobs.c
    cities = options(conn, stmt, j.city)
    if query.city:
        stmt = stmt.where(j.city == query.city)
    if query.minimum:
        stmt = stmt.where(j.salary_max >= query.minimum)
    stmt = matching(
        stmt,
        query.q,
        j.title,
        j.description,
        j.address,
        j.data["location"].as_string(),
        j.data["company"]["name"].as_string(),
        j.data["company"]["industry"].as_string(),
        j.data["tags"].as_string(),
    )
    count, companies_count = conn.execute(
        stmt.with_only_columns(func.count(j.id), func.count(func.distinct(j.company_id)))
    ).one()
    keys = (j.company_id,) if query.view == "companies" else ()
    return (
        stmt,
        keys,
        {"cities": cities, "jobs": count, "companies": companies_count, "unit": "家" if keys else "条"},
    )


def export_related(device, primary):
    # Companies have no account_id. Only include companies referenced by visible jobs.
    ids = primary.with_only_columns(jobs.c.company_id)
    return {companies: select(companies).where(companies.c.id.in_(ids))}


def initialize(db):
    schema.create_all(db.engine)
    for table in schema.tables.values():
        if not set(table.c.keys()) <= {c["name"] for c in inspect(db.engine).get_columns(table.name)}:
            raise ValueError(f"{table.name} 表结构不兼容")
    db.outputs[KEY] = jobs


def digest(text):
    return hashlib.sha256(text.encode()).hexdigest()


def canonical(value, kind="job_detail"):
    url = urlsplit(value)
    if (
        url.scheme != "https"
        or url.netloc != "www.zhipin.com"
        or not re.fullmatch("/" + kind + r"/[a-zA-Z0-9_~-]{1,180}\.html", url.path)
    ):
        raise ValueError("无效的 BOSS 详情地址")
    return "https://www.zhipin.com" + url.path


def pay(text):
    match = re.search(r"(\d+(?:\.\d+)?)\s*[-–]\s*(\d+(?:\.\d+)?)\s*[kK]", text)
    months = re.search(r"(\d+)薪", text)
    return dict(
        salary_min=round(float(match[1]) * 1000) if match else None,
        salary_max=round(float(match[2]) * 1000) if match else None,
        months=int(months[1]) if months else None,
    )


def reserve(conn, job, key):
    if conn.scalar(select(jobs.c.id).where(jobs.c.url_key == key)):
        return False
    conn.execute(delete(reservations).where(reservations.c.url_key == key, reservations.c.expires < now()))
    try:
        with conn.begin_nested():
            conn.execute(
                reservations.insert().values(
                    url_key=key, run_id=job["id"], expires=min(job["expires"], now() + 120)
                )
            )
    except IntegrityError:
        return False
    return True


def save_company(conn, row, job_url):
    company = row["company"]
    url = canonical(company["url"], "gongsi") if company.get("url") else ""
    # Anonymous employers sharing a display name must not be merged.
    identity = digest(url or company.get("registry", {}).get("公司名称") or job_url)
    company["url"] = url
    values = {
        k: v
        for k, v in company.items()
        if k in ("name", "url", "logo", "scale", "stage", "industry", "introduction", "registry") and v
    }
    values["updated"] = now()
    stmt = select(companies.c.id).where(companies.c.identity == identity).with_for_update()
    ident = conn.scalar(stmt)
    if not ident:
        try:
            with conn.begin_nested():
                return conn.execute(
                    companies.insert().values(identity=identity, **values)
                ).inserted_primary_key[0]
        except IntegrityError:
            ident = conn.scalar(stmt)
            if not ident:
                raise
    conn.execute(update(companies).where(companies.c.id == ident).values(**values))
    return ident


def persist(conn, job, url, row):
    key = digest(url)
    if not conn.scalar(
        select(reservations.c.run_id)
        .where(
            reservations.c.url_key == key, reservations.c.run_id == job["id"], reservations.c.expires >= now()
        )
        .with_for_update()
    ):
        raise HTTPException(409, "详情未预留或已超时")
    if (
        canonical(row.get("url", "")) != url
        or not row.get("title")
        or not row.get("description")
        or not isinstance(row.get("company"), dict)
        or not row["company"].get("name")
    ):
        raise ValueError("岗位信息不完整或地址不一致")
    row["url"] = url
    row["company_id"] = save_company(conn, row, url)
    row.update(pay(row.get("salary", "")))
    values = {
        k: row.get(k)
        for k in (
            "title",
            "salary",
            "salary_min",
            "salary_max",
            "months",
            "city",
            "experience",
            "degree",
            "address",
            "description",
            "tags",
            "benefits",
            "recruiter",
            "activity",
            "recruiter_role",
            "filters",
            "company_id",
        )
    }
    conn.execute(
        jobs.insert().values(
            **values,
            url_key=key,
            url=url,
            run_id=job["id"],
            account_id=job["account_id"],
            created=now(),
            data=row,
        )
    )
    conn.execute(delete(reservations).where(reservations.c.url_key == key))


def can_resume_revision(old, task):
    # The 1.1.7 patch preserves both the 1.1.6 filter format and job identity.
    return old["version"] == "1.1.6" and task["version"] == "1.1.7"


def retry_inputs(conn, old, task):
    # Only a retry inherits progress. A new scheduled or manual run starts at zero.
    source = old
    ids = []
    while source:
        ids.append(source["id"])
        parent = (source["inputs"] or {}).get("source_run")
        if not parent or parent >= source["id"]:
            break
        source = one(conn, select(runs).where(
            runs.c.id == parent, runs.c.task_id == task["id"], runs.c.workflow == KEY,
            runs.c.status == "failed", runs.c.account_id == old["account_id"],
            runs.c.device_id == old["device_id"]
        ))
        if source and (source["params"] != old["params"]
                       or source["account"]["external_id"] != old["account"]["external_id"]):
            break
    counts = {}
    for filters in conn.scalars(select(jobs.c.filters).where(
        jobs.c.run_id.in_(ids), jobs.c.account_id == old["account_id"]
    )):
        if filters:
            key = tuple(sorted(filters.items()))
            counts[key] = counts.get(key, 0) + 1
    return {"resume_counts": [{"filters": dict(k), "saved": n} for k, n in counts.items()]}


def finish(conn, job, result):
    conn.execute(delete(reservations).where(reservations.c.run_id == job["id"]))
    count = conn.scalar(select(func.count()).select_from(jobs).where(jobs.c.run_id == job["id"]))
    stats = result.records[0] if result.records else {}
    if result.error:
        return f"已保存 {count} 条 · {result.error}"
    message = f"搜索 {int(stats.get('groups', 0))} 组 · 新增 {count} 条 · 跳过 {int(stats.get('skipped', 0))} 条"
    if stats.get("resumed_groups"):
        message += f" · 沿用已达上限的 {int(stats['resumed_groups'])} 组"
    if stats.get("skipped_groups"):
        reasons = list(dict.fromkeys(str(reason)[:120] for reason in stats.get("skip_reasons", [])))
        message += f" · 筛选不可用，跳过 {int(stats['skipped_groups'])} 组"
        if reasons:
            message += "（" + "、".join(reasons[:30]) + ("等" if len(reasons) > 30 else "") + "）"
    if stats.get("detail_timeouts"):
        message += f" · 详情超时跳过 {int(stats['detail_timeouts'])} 条"
    if stats.get("search_returns"):
        message += f" · 网站自动返回搜索页 {int(stats['search_returns'])} 次"
    if stats.get("returns"):
        message += f" · 网站自动返回详情 {int(stats['returns'])} 次"
    return message


def register(app, db):
    @app.post("/api/recruitment/{ident}/{action}")
    async def step(
        ident: int, action: str, payload: dict, device=Depends(agent), x_run_key: str = Header(default="")
    ):
        if len(json.dumps(payload, ensure_ascii=False)) > 250000:
            raise HTTPException(413, "单条记录过大")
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
                )
                .with_for_update(),
            )
            if not job or not secrets.compare_digest(digest("recruitment:" + job["lease"]), x_run_key):
                raise HTTPException(403, "执行凭据过期")
            if action == "progress":
                conn.execute(
                    update(runs)
                    .where(runs.c.id == ident)
                    .values(message=str(payload.get("message", ""))[:300])
                )
                return {"ok": True}
            url = canonical(payload["url"])
            if action == "reserve":
                return {"open": reserve(conn, job, digest(url))}
            if action == "release":
                conn.execute(delete(reservations).where(
                    reservations.c.run_id == ident, reservations.c.url_key == digest(url)
                ))
                return {"ok": True}
            if action == "save":
                persist(conn, job, url, payload["data"])
                return {"ok": True}
            raise HTTPException(404)
