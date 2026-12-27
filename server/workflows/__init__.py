"""Only trusted server-installed workflow adapters may register persistence or routes."""

import logging
from importlib import import_module
from pathlib import Path


def handler_for(key):
    platform, name = key.split(".")
    if not (Path(__file__).parent / platform / (name + ".py")).is_file():
        return None
    handler = import_module(f"{__name__}.{key}")
    if handler.KEY != key or not all(
        callable(getattr(handler, n, None)) for n in ("initialize", "register", "finish")
    ):
        raise ValueError("Invalid workflow handler")
    return handler


def register_handlers(app, db, catalog):
    for key, handler in list(db.handlers.items()):
        start = len(app.routes)
        try:
            handler.register(app, db)
        except Exception:
            del app.router.routes[start:]
            db.handlers.pop(key)
            db.outputs.pop(key, None)
            catalog.disable(key, "业务接口初始化失败，请查看服务端日志")
            logging.exception("业务模块 %s 注册失败", key)
