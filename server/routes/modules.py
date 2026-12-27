"""Order and enable installed templates per deployment. Clients list only enabled ones, in this order."""

from fastapi import Depends
from pydantic import Field
from sqlalchemy import delete, select

from core.catalog import Strict
from server.auth import admin
from server.db import module_settings
from server.routes.common import require


class Setting(Strict):
    workflow: str = Field(min_length=1, max_length=64)
    enabled: bool


class Settings(Strict):
    # The list order is the display order.
    items: list[Setting] = Field(max_length=500)


def stored(conn):
    return {r.workflow: r for r in conn.execute(select(module_settings))}


def ordered(conn, catalog, record_name):
    """Installed templates in display order. Unconfigured ones follow the configured ones by name."""
    rows = stored(conn)
    modules = []
    for key, m in catalog.modules.items():
        row = rows.get(key)
        modules.append({
            **m.public(),
            "output": record_name(m),
            "enabled": row.enabled if row else True,
            "position": row.position if row else None,
        })
    modules.sort(key=lambda m: (m["position"] is None, m["position"] or 0, m["name"], m["id"]))
    return modules


def enabled(conn, workflow):
    row = conn.execute(select(module_settings.c.enabled).where(module_settings.c.workflow == workflow)).first()
    return row is None or row.enabled


def register(app, db, catalog):
    @app.post("/api/modules/settings", dependencies=[Depends(admin)])
    async def save(data: Settings):
        keys = [s.workflow for s in data.items]
        require(len(set(keys)) == len(keys), "模板重复", 422)
        require(set(keys) <= set(catalog.modules), "包含未安装的模板，请刷新后重试", 422)
        with db.begin() as conn:
            # Templates that are no longer installed keep their row, so reinstalling restores it.
            conn.execute(delete(module_settings).where(module_settings.c.workflow.in_(keys)))
            if keys:
                conn.execute(module_settings.insert(), [
                    {"workflow": s.workflow, "position": i, "enabled": s.enabled}
                    for i, s in enumerate(data.items)
                ])
        return {"ok": True}
