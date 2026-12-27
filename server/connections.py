"""Server-only connection settings. Never import or execute another application's code."""

import ast
import os
from pathlib import Path

import redis
from sqlalchemy.engine import make_url

from core.catalog import ROOT


def development_settings(storage: Path):
    ref = storage / "dev-settings.path"
    if not ref.exists():
        return {}
    path = Path(ref.read_text("utf-8-sig").strip())
    wanted = {"DATABASE_URL", "REDIS_HOST", "REDIS_PORT", "REDIS_PASSWORD", "REDIS_DB"}
    try:
        source = ast.parse(path.read_text("utf-8-sig"))
        cls = next(n for n in source.body if isinstance(n, ast.ClassDef) and n.name == "DevSettings")
        return {
            n.target.id: ast.literal_eval(n.value)
            for n in cls.body
            if isinstance(n, ast.AnnAssign) and isinstance(n.target, ast.Name) and n.target.id in wanted
        }
    except (OSError, SyntaxError, ValueError, StopIteration):
        raise ValueError("无法读取本机 DevSettings 数据库配置") from None


def database_url(storage: Path) -> str:
    path = storage / "db.url"
    url = os.getenv("HLXC_DB_URL") or (path.read_text("utf-8-sig").strip() if path.exists() else "")
    try:
        if url:
            config = make_url(url)
            if config.database != "hlxc_mgr":
                raise ValueError
        else:
            local = make_url(development_settings(storage)["DATABASE_URL"])
            if local.host not in ("localhost", "127.0.0.1", "::1"):
                raise ValueError
            # Reuse only the local instance and credentials. Never use the source schema.
            config = local.set(database="hlxc_mgr", query={})
        if config.get_backend_name() != "mysql":
            raise ValueError
        config = config.set(drivername="mysql+pymysql").update_query_dict({"charset": "utf8mb4"})
        return config.render_as_string(hide_password=False)
    except Exception:
        raise ValueError("服务端需要独立的 MySQL hlxc_mgr 库，请检查 HLXC_DB_URL 或本地配置") from None


def redis_client(storage: Path = ROOT / "var"):
    options = dict(protocol=2, socket_timeout=3, socket_connect_timeout=2, decode_responses=True)
    url = os.getenv("HLXC_REDIS_URL")
    local_url = storage / "redis.url"
    if not url and local_url.exists():
        url = local_url.read_text("utf-8-sig").strip()
        if not url:
            raise ValueError("var/redis.url 不能为空")
    if url:
        return redis.Redis.from_url(url, **options)
    local = development_settings(storage)
    host = local.get("REDIS_HOST", "127.0.0.1")
    if host not in ("localhost", "127.0.0.1", "::1"):
        raise ValueError("非本机 Redis 请配置 HLXC_REDIS_URL")
    return redis.Redis(
        host=host,
        port=local.get("REDIS_PORT", 6379),
        db=local.get("REDIS_DB", 0),
        password=local.get("REDIS_PASSWORD"),
        **options,
    )
