"""Deterministic aggregates. Evidence keys stay local and are resolved under the current ACL."""

import hashlib
import json
import re
from collections import Counter, defaultdict
from datetime import datetime
from decimal import Decimal

from sqlalchemy import select

from server.db import runs
from server.record_pages import authorized_rows, filtered_rows
from server.routes.common import require

from .privacy import mask
from .signals import Signals

DEFAULTS = {
    "boss.recruitment": ["自动化", "大模型", "AI工具", "数据分析", "客服", "销售", "运营", "提效"],
    "social.prospects": ["价格", "多少钱", "费用", "地址", "流程", "办理", "怎么", "需要"],
    "pdd.appeals": ["物流", "退款", "质量", "发货", "售后", "退货", "客服"],
}
STATES = {
    "intent": "有意向",
    "review": "待判断",
    "excluded": "已排除",
    "outside": "范围外",
    "processing": "处理中",
    "ready": "待提交",
    "preview": "仅预览",
    "skipped": "已跳过",
    "failed": "失败",
    "pending": "待核验",
    "verified": "已受理",
    "passed": "申诉通过",
    "rejected": "未通过",
}
PLATFORMS = {"douyin": "抖音", "xiaohongshu": "小红书"}


def query_for(conn, db, device, scope, source):
    key = source.workflow
    table = db.outputs.get(key)
    require(table is not None, "该数据源不可用")
    q = source.filters
    stmt = authorized_rows(table, device, q.account)
    col = table.c
    if scope.start:
        stmt = stmt.where(col.created >= scope.start)
    if scope.end:
        stmt = stmt.where(col.created < scope.end)
    if scope.task:
        stmt = stmt.where(col.run_id.in_(select(runs.c.id).where(runs.c.task_id == scope.task)))
    if scope.run:
        stmt = stmt.where(col.run_id == scope.run)
    if source.ids:
        stmt = stmt.where(col.id.in_(source.ids))
    if q.q or q.city or q.status or q.minimum or q.platform:
        stmt = filtered_rows(conn, stmt, q, db.handlers.get(key))[0]
    return stmt


def fingerprint(row):
    return hashlib.sha256(
        json.dumps(dict(row), sort_keys=True, ensure_ascii=False, default=str).encode()
    ).hexdigest()


def fields(key, row):
    d = row["data"]
    if key == "boss.recruitment":
        return {
            "城市": row["city"],
            "经验": row["experience"],
            "学历": row["degree"],
            "行业": (d.get("company") or {}).get("industry"),
            "职位筛选": (row["filters"] or {}).get("position"),
            "月薪上限": salary_band(row["salary_max"]),
        }, (row["title"], row["description"])
    if key == "social.prospects":
        return {
            "平台": PLATFORMS.get(row["platform"], row["platform"]),
            "意向判断": STATES.get(d.get("status")),
            "判断来源": "人工改判" if d.get("manual") else "流程判断",
        }, (d.get("content"),)
    if key == "media.drafts":
        return {
            "平台": PLATFORMS.get(d.get("目标平台"), d.get("目标平台")),
            "发布状态": d.get("状态"),
            "稿件类型": d.get("类型"),
        }, (d.get("标题"), d.get("正文"))
    if key == "pdd.appeals":
        return {
            "申诉状态": STATES.get(row["status"]),
            "执行方式": d.get("mode"),
            "凭证": "有图片" if d.get("pictures") else "未记录图片",
        }, (d.get("reason"), d.get("summary"))
    if key in {"pdd.orders", "pdd.reviews"}:
        dims = {"重点核对": d.get("重点核对")}
        if key == "pdd.reviews":
            dims["复核结果"] = d.get("复核结果")
        return dims, ()
    if key == "boss.jobs":
        return {}, (d.get("岗位描述"), d.get("匹配关键词"))
    return {}, ()


def salary_band(value):
    if not value or value <= 0:
        return None
    if value < 10000:
        return "低于 10K"
    if value < 20000:
        return "10K 至不足 20K"
    if value < 30000:
        return "20K 至不足 30K"
    return "30K 及以上"


def explicit_terms(question):
    explicit = re.findall(r'[“「"《](.{1,24}?)[”」"》]', question)
    return list(dict.fromkeys(w.strip() for w in explicit if w.strip()))[:8]


def keywords(question, plan):
    explicit = explicit_terms(question)
    if explicit:
        return explicit
    words = plan.get("terms", [])
    return list(dict.fromkeys(w.strip() for w in words if w.strip()))[:8]


def summarize(conn, db, device, scope, source, name, words, allowance, *, shortcut=False):
    key = source.workflow
    table = db.outputs[key]
    stmt = query_for(conn, db, device, scope, source).order_by(table.c.id.desc())
    counters = defaultdict(Counter)
    examples = defaultdict(dict)
    accounts, entities, intent, run_ids = set(), set(), set(), set()
    samples = []
    total = 0
    amount = Decimal(0)
    signals = Signals(key)
    terms = (
        (words or ([] if shortcut else DEFAULTS.get(key, [])))
        if key in {*DEFAULTS, "boss.jobs", "media.drafts"}
        else []
    )

    def stamp(row):
        if row["id"] not in stamps:
            stamps[row["id"]] = fingerprint(row)

    def add(dim, value, row):
        label = str(value or "未记录")[:60]
        counters[dim][label] += 1
        refs = examples[dim].setdefault(label, [])
        if len(refs) < 3:
            refs.append(row["id"])
            stamp(row)

    stamps = {}
    for row in conn.execute(stmt.execution_options(yield_per=250)).mappings():
        total += 1
        aid = row["account_id"]
        accounts.add(aid)
        run_ids.add(row["run_id"])
        data = row["data"]
        if key == "boss.recruitment" and row["company_id"]:
            entities.add(row["company_id"])
        if key == "social.prospects":
            user = (aid, row["user_ref"])
            entities.add(user)
            if data.get("status") == "intent":
                intent.add(user)
        if key in {"pdd.orders", "pdd.reviews"} and re.fullmatch(
            r"\d{1,12}(?:\.\d{1,2})?", str(data.get("金额", ""))
        ):
            amount += Decimal(str(data["金额"]))
        if key == "pdd.appeals":
            entities.add((aid, row["order_id"]))
        signals.observe(row, stamp)
        dims, parts = fields(key, row)
        for dim, value in dims.items():
            add(dim, value, row)
        text = " ".join(str(x) for x in parts if x)
        if text:
            folded = text.casefold()
            matches = [term for term in terms if term.casefold() in folded]
            for term in matches:
                add("关键词命中", term, row)
            if len(terms) == 2 and matches:
                label = "同时命中两词" if len(matches) == 2 else "仅含 " + matches[0]
                add("两词对照", label, row)
            if matches and key in {"boss.recruitment", "social.prospects"}:
                category = dims.get("行业") if key == "boss.recruitment" else dims.get("平台")
                if category:
                    for term in matches:
                        add(
                            "行业与关键词" if key == "boss.recruitment" else "平台与关键词",
                            f"{category} · {term}",
                            row,
                        )
            if len(samples) < allowance and key in {
                "boss.recruitment",
                "social.prospects",
                "media.drafts",
                "boss.jobs",
            }:
                stamps[row["id"]] = fingerprint(row)
                samples.append({"id": row["id"], "text": mask(text)[:200]})
        add("写入日期", datetime.fromtimestamp(row["created"]).date().isoformat(), row)
        add("执行批次", "#" + str(row["run_id"]), row)
    metrics = {"记录": total, "执行批次": len(run_ids), "账号": len(accounts)}
    if key == "boss.recruitment":
        metrics["公司"] = len(entities)
    if key == "pdd.appeals":
        metrics["去重订单"] = len(entities)
    if key == "social.prospects":
        metrics.update({"按账号去重用户": len(entities), "意向用户": len(intent)})
    if key == "pdd.orders":
        metrics["合计金额（元）"] = str(amount)
    charts = []
    for dim, counts in counters.items():
        trend = dim == "写入日期"
        keys = sorted(counts)[-14:] if trend else [k for k, _ in counts.most_common(10)]
        items = [{"label": k, "value": counts[k], "refs": examples[dim][k]} for k in keys]
        charts.append(
            {
                "title": dim,
                "kind": "trend" if trend else "bar",
                "items": items,
                "omitted": len(counts) - len(items),
            }
        )
    observations = signals.results()
    ids = {i for chart in charts for item in chart["items"] for i in item["refs"]} | {
        s["id"] for s in samples
    }
    ids.update(i for item in observations for i in item["ids"])
    return {
        "observations": observations,
        "workflow": key,
        "name": name,
        "metrics": metrics,
        "charts": charts,
        "terms": terms,
        "evidence": {str(i): stamps[i] for i in ids},
        "samples": samples,
    }, accounts
