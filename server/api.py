import asyncio
import json
import logging
from contextlib import asynccontextmanager, suppress

from fastapi import FastAPI
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy.exc import IntegrityError

from core.catalog import APPS, ROOT, Catalog

from . import auth, llm
from .connections import redis_client
from .db import Database
from .http_logging import log_requests
from .insights import routes as insights
from .qiyuan import routes as browser_api
from .routes import accounts, agent, exports, modules, records, state, tasks
from .scheduling import tick
from .workflows import register_handlers


def create_app(url, app_root=APPS, *, scheduler=True, cache=None, initial_dir=None):
    if cache is None:
        cache = redis_client()
    catalog = Catalog.scan(app_root)
    db = Database(url, catalog)
    if initial_dir is not None:
        auth.bootstrap(db, initial_dir)
    platforms = json.loads((ROOT / "platforms.json").read_text("utf-8"))
    for module in catalog.modules.values():
        for platform in module.spec.platforms:
            platforms.setdefault(platform, platform)

    async def schedule():
        while True:
            try:
                tick(db, catalog)
            except Exception:
                logging.exception("Scheduler tick failed")
            await asyncio.sleep(2)

    @asynccontextmanager
    async def lifespan(_):
        timer = asyncio.create_task(schedule()) if scheduler else None
        try:
            yield
        finally:
            if timer:
                timer.cancel()
                with suppress(asyncio.CancelledError):
                    await timer
            cache.close()
            db.engine.dispose()

    app = FastAPI(title="智能运营工作台", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    auth.register(app, db, cache)
    app.state.db, app.state.catalog = db, catalog
    app.middleware("http")(log_requests)
    register_handlers(app, db, catalog)

    @app.exception_handler(ValueError)
    async def invalid(_, exc):
        return JSONResponse({"detail": str(exc)}, status_code=422)

    @app.exception_handler(IntegrityError)
    async def conflict(_, exc):
        return JSONResponse({"detail": "名称、用户名、设备绑定或平台账号已存在"}, status_code=409)

    browser_api.register(app, db, platforms)
    for routes in (accounts, tasks, records, exports, agent, state, modules, insights, llm):
        routes.register(app, db, catalog)

    # Two separate front ends built by vite: the admin console and the desktop client's window.
    ui = ROOT / "dist" / "ui"
    admin_page, client_page = ui / "server/ui/index.html", ui / "client/ui/index.html"
    if admin_page.exists() and client_page.exists():
        app.mount("/assets", StaticFiles(directory=ui / "assets"), name="assets")
        no_store = {"Cache-Control": "no-store"}

        @app.get("/")
        @app.get("/server")
        async def admin_index():
            return FileResponse(admin_page, headers=no_store)

        @app.get("/client")
        async def client_index():
            return FileResponse(client_page, headers=no_store)

    return app
