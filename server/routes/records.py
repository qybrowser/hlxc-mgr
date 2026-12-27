from typing import Annotated

from fastapi import Depends, Query

from server.auth import actor
from server.record_pages import RecordQuery, authorized_rows, paginate
from server.routes.common import require
from server.scheduling import rows


def register(app, db, catalog):
    @app.get("/api/records/{workflow}")
    async def records(
        workflow: str, query: Annotated[RecordQuery, Query()], device: Annotated[int, Depends(actor)]
    ):
        table = db.outputs.get(workflow)
        require(table is not None)
        stmt = authorized_rows(table, device, query.account)
        with db.begin() as conn:
            if query.page is None and query.page_size is None:
                # Compatibility for older clients expecting a bare array.
                return rows(conn, stmt.order_by(table.c.id.desc()).limit(500))
            return paginate(conn, table, stmt, query, db.handlers.get(workflow))
