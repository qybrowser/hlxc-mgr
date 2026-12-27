"""Owner-private analysis sessions. Never hold a transaction during model I/O."""

from threading import Lock

from fastapi import Request
from sqlalchemy import delete, insert, select, update

from server.auth import enabled, lookup
from server.db import accounts, users
from server.llm import api_key
from server.record_pages import authorized_rows, count_rows
from server.routes.common import require
from server.scheduling import now, rows

from .analysis import plan, report_for
from .facts import explicit_terms, fingerprint, keywords, query_for, summarize
from .models import Ask, Scope, Shortcut, schema, sessions, shortcuts, turns
from .privacy import mask
from .signals import focus_for


def allowed(conn, user):
    stmt = select(accounts.c.id)
    if user["device_id"]:
        stmt = stmt.where(accounts.c.device_id == user["device_id"])
    return set(conn.scalars(stmt))


def check_owner(conn, user, ids):
    principal = conn.execute(lookup().where(users.c.id == user["id"])).first()
    require(
        enabled(principal)
        and principal.device_id == user["device_id"]
        and set(ids) <= allowed(conn, user),
        "数据权限已变化，请重新选择范围",
        403,
    )


def session_for(conn, user, ident):
    chat = (
        conn.execute(select(sessions).where(sessions.c.owner == user["id"], sessions.c.id == ident))
        .mappings()
        .first()
    )
    require(chat)
    check_owner(conn, user, chat["accounts"])
    return chat


def previous(conn, ident):
    result = []
    for turn in conn.execute(
        select(turns).where(turns.c.session_id == ident).order_by(turns.c.number.desc()).limit(4)
    ):
        if turn.report.get("requested_ai"):
            result.append(
                {
                    "question": mask(turn.question),
                    "findings": [
                        mask(f["title"] + " " + f["detail"] + " " + f["action"])[:500]
                        for f in turn.report["findings"]
                    ],
                }
            )
    return result[::-1]


def analyze(db, catalog, user, body):
    known = set()
    history = []
    scope = body.scope
    device = user["device_id"]
    with db.begin() as conn:
        if body.session:
            chat = session_for(conn, user, body.session)
            require(chat["version"] == body.version, "对话已更新，请重新打开", 409)
            known = set(chat["accounts"])
            scope = Scope.model_validate(chat["scope"])
            if body.ai:
                history = previous(conn, body.session)
        available = allowed(conn, user)
        for source in scope.sources:
            require(source.workflow in db.outputs, "数据源不可用")
            if source.filters.account:
                require(source.filters.account in available, "账号不可用", 403)
        if body.ai:
            require(
                any(
                    conn.scalar(
                        query_for(conn, db, device, scope, src)
                        .with_only_columns(db.outputs[src.workflow].c.id)
                        .limit(1)
                    )
                    for src in scope.sources
                ),
                "所选范围没有数据",
                422,
            )
    key = api_key() if body.ai else None
    focus = focus_for(body.question, body.focus)
    context = {
        "focus": focus,
        "question": mask(body.question),
        "previous": history,
        "sources": [catalog.modules[src.workflow].spec.output for src in scope.sources],
    }
    terms = keywords(
        body.question,
        plan(key, context)
        if focus == "general"
        and not explicit_terms(body.question)
        and any(
            s.workflow in {"boss.jobs", "boss.recruitment", "social.prospects", "media.drafts"}
            for s in scope.sources
        )
        else {},
    )
    sources = []
    used = set()
    with db.begin() as conn:
        for src, name in zip(scope.sources, context["sources"], strict=True):
            data, aids = summarize(
                conn,
                db,
                device,
                scope,
                src,
                name,
                terms,
                30 // len(scope.sources) if body.excerpts and key else 0,
                shortcut=focus != "general",
            )
            used.update(aids)
            sources.append(data)
        require(used, "所选范围没有数据，请调整筛选条件", 422)
        check_owner(conn, user, known | used)
    report = report_for(sources, context, key, body.ai)
    report.update(requested_ai=body.ai, excerpts=body.excerpts)
    ts = now()
    with db.begin() as conn:
        check_owner(conn, user, known | used)
        ident = body.session
        version = body.version + 1 if ident else 1
        values = {"updated": ts, "accounts": sorted(known | used), "version": version}
        if not ident:
            ident = conn.execute(
                insert(sessions).values(
                    **values, owner=user["id"], title=body.question[:92], scope=scope.model_dump()
                )
            ).inserted_primary_key[0]
        else:
            result = conn.execute(
                update(sessions)
                .where(
                    sessions.c.id == ident,
                    sessions.c.owner == user["id"],
                    sessions.c.version == body.version,
                )
                .values(**values)
            )
            require(result.rowcount == 1, "对话已变更，请重新打开", 409)
        conn.execute(
            insert(turns).values(
                session_id=ident, number=version, created=ts, question=body.question, report=report
            )
        )
    return {"id": ident}


def register(app, db, catalog):
    schema.create_all(db.engine)
    lock = Lock()
    working = set()

    @app.get("/api/insights")
    def dashboard(request: Request):
        user = request.state.user
        with db.begin() as conn:
            accessible = allowed(conn, user)
            history = []
            for h in conn.execute(
                select(
                    sessions.c.id,
                    sessions.c.title,
                    sessions.c.updated,
                    sessions.c.version,
                    sessions.c.accounts,
                )
                .where(sessions.c.owner == user["id"])
                .order_by(sessions.c.updated.desc(), sessions.c.id.desc())
            ):
                if set(h.accounts) <= accessible:
                    history.append(
                        {"id": h.id, "title": h.title, "updated": h.updated, "version": h.version}
                    )
            saved = rows(
                conn,
                select(shortcuts.c.id, shortcuts.c.name, shortcuts.c.question)
                .where(shortcuts.c.owner == user["id"])
                .order_by(shortcuts.c.id),
            )
            totals = {
                k: count_rows(conn, authorized_rows(t, user["device_id"])) for k, t in db.outputs.items()
            }
        return {"history": history, "shortcuts": saved, "totals": totals, "configured": bool(api_key())}

    @app.post("/api/insights/scope")
    def preview(request: Request, scope: Scope):
        with db.begin() as conn:
            return {
                src.workflow: count_rows(
                    conn, query_for(conn, db, request.state.user["device_id"], scope, src)
                )
                for src in scope.sources
            }

    @app.post("/api/insights/ask")
    def ask(request: Request, body: Ask):
        user = request.state.user
        with lock:
            require(user["id"] not in working, "已有分析正在生成，请稍后查看历史", 409)
            working.add(user["id"])
        try:
            return analyze(db, catalog, user, body)
        finally:
            with lock:
                working.discard(user["id"])

    @app.post("/api/insights/shortcuts")
    def save_shortcut(request: Request, body: Shortcut):
        owner = request.state.user["id"]
        name = body.name.strip()
        require(name, "请填写快捷入口名称", 422)
        with db.begin() as conn:
            if body.id:
                result = conn.execute(
                    update(shortcuts)
                    .where(shortcuts.c.owner == owner, shortcuts.c.id == body.id)
                    .values(name=name, question=body.question)
                )
                require(result.rowcount)
            else:
                conn.execute(insert(shortcuts).values(owner=owner, name=name, question=body.question))
        return {"ok": True}

    @app.post("/api/insights/shortcuts/{ident}/delete")
    def remove_shortcut(request: Request, ident: int):
        with db.begin() as conn:
            require(
                conn.execute(
                    delete(shortcuts).where(
                        shortcuts.c.owner == request.state.user["id"], shortcuts.c.id == ident
                    )
                ).rowcount
            )
        return {"ok": True}

    @app.get("/api/insights/history/{ident}")
    def open_session(request: Request, ident: int):
        with db.begin() as conn:
            chat = session_for(conn, request.state.user, ident)
            messages = rows(
                conn, select(turns).where(turns.c.session_id == ident).order_by(turns.c.number)
            )
        return {"id": ident, "scope": chat["scope"], "version": chat["version"], "turns": messages}

    @app.post("/api/insights/history/{ident}/delete")
    def remove_session(request: Request, ident: int):
        with db.begin() as conn:
            require(
                conn.execute(
                    delete(sessions).where(
                        sessions.c.owner == request.state.user["id"], sessions.c.id == ident
                    )
                ).rowcount
            )
            conn.execute(delete(turns).where(turns.c.session_id == ident))
        return {"ok": True}

    @app.get("/api/insights/history/{ident}/{number}/{workflow}/{record}")
    def evidence(request: Request, ident: int, number: int, workflow: str, record: int):
        user = request.state.user
        with db.begin() as conn:
            chat = session_for(conn, user, ident)
            report = conn.scalar(
                select(turns.c.report).where(turns.c.session_id == ident, turns.c.number == number)
            )
            require(report)
            src = next((s for s in report["sources"] if s["workflow"] == workflow), None)
            require(src and str(record) in src["evidence"] and workflow in db.outputs)
            table = db.outputs[workflow]
            row = (
                conn.execute(
                    authorized_rows(table, user["device_id"]).where(
                        table.c.id == record, table.c.account_id.in_(chat["accounts"])
                    )
                )
                .mappings()
                .first()
            )
            require(row, "原记录已删除或不可见")
            return {
                "id": record,
                "run": row["run_id"],
                "created": row["created"],
                "data": row["data"],
                "changed": fingerprint(row) != src["evidence"][str(record)],
            }
