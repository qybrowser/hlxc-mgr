"""Page authorized rows or whole groups, keeping the newest record first."""

from math import ceil

from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select, tuple_

from server.db import accounts
from server.scheduling import rows


def record_name(module):
    # These labels distinguish manual input from collection without changing workflow revisions.
    return {"boss.jobs": "手动岗位筛选", "boss.recruitment": "BOSS招聘信息"}.get(
        module.spec.id, module.spec.output
    )


class RecordQuery(BaseModel):
    account: int = Field(0, ge=0)
    page: int | None = Field(None, ge=1)
    page_size: int | None = Field(None, ge=1, le=100)
    q: str = Field("", max_length=200)
    city: str = Field("", max_length=80)
    minimum: int = Field(0, ge=0, le=2147483647)
    view: str = Field("", max_length=32)
    platform: str = Field("", max_length=32)
    status: str = Field("", max_length=32)


def authorized_rows(table, device, account=0):
    stmt = select(table)
    if device:
        stmt = stmt.where(
            table.c.account_id.in_(select(accounts.c.id).where(accounts.c.device_id == device))
        )
    if account:
        stmt = stmt.where(table.c.account_id == account)
    return stmt


def filtered_rows(conn, stmt, query, handler):
    customize = getattr(handler, "record_filters", None)
    return customize(conn, stmt, query) if customize else (stmt, (), {})


def matching(stmt, query, *columns):
    if not query.strip():
        return stmt
    return stmt.where(or_(*(col.icontains(query.strip(), autoescape=True) for col in columns)))


def options(conn, stmt, column):
    query = (
        stmt.with_only_columns(column)
        .where(column.is_not(None), column != "")
        .distinct()
        .order_by(column)
    )
    return list(conn.scalars(query))


def count_rows(conn, stmt):
    return conn.scalar(stmt.with_only_columns(func.count(), maintain_column_froms=True))


def paginate(conn, table, stmt, query, handler):
    stmt, keys, meta = filtered_rows(conn, stmt, query, handler)
    size = query.page_size or 20
    if keys:
        # Fetch the page of group keys first, then only their authorized matching rows.
        groups = stmt.with_only_columns(*keys).group_by(*keys)
        total = count_rows(conn, groups.subquery().select())
    else:
        total = count_rows(conn, stmt)
    pages = max(1, ceil(total / size))
    page = min(query.page or 1, pages)
    offset = (page - 1) * size
    if keys:
        selected = conn.execute(groups.order_by(func.max(table.c.id).desc()).offset(offset).limit(size))
        stmt = stmt.where(tuple_(*keys).in_([tuple(row) for row in selected]))
    else:
        stmt = stmt.offset(offset).limit(size)
    items = rows(conn, stmt.order_by(table.c.id.desc()))
    return {"items": items, "page": page, "page_size": size, "total": total, "pages": pages, "meta": meta}
