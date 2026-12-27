"""Large language model settings (系统管理 → 大模型设置) and the request every AI feature sends.

The key lives in the server's database, set from the admin console. It is never returned to the
browser and never sent to executing PCs. Without a saved key, the LLM_API_KEY or DEEPSEEK_API_KEY
environment variable is used with the DeepSeek defaults. Every provider is called through its
OpenAI-compatible /chat/completions endpoint.
"""

import os

from pydantic import BaseModel, Field
from sqlalchemy import select

from server.db import settings as table

# id: (name, base_url, example model, supports response_format=json_object)
PROVIDERS = {
    "deepseek": ("DeepSeek", "https://api.deepseek.com", "deepseek-flash", True),
    "qwen": ("通义千问（阿里云百炼）", "https://dashscope.aliyuncs.com/compatible-mode/v1", "qwen-plus", True),
    "kimi": ("Kimi（月之暗面）", "https://api.moonshot.cn/v1", "moonshot-v1-8k", True),
    "zhipu": ("智谱 GLM", "https://open.bigmodel.cn/api/paas/v4", "glm-4-flash", True),
    "doubao": ("豆包（火山方舟）", "https://ark.cn-beijing.volces.com/api/v3", "", True),
    "siliconflow": ("硅基流动", "https://api.siliconflow.cn/v1", "deepseek-ai/DeepSeek-V3", True),
    "openai": ("OpenAI", "https://api.openai.com/v1", "gpt-4o-mini", True),
    "gemini": ("Google Gemini", "https://generativelanguage.googleapis.com/v1beta/openai", "gemini-2.5-flash", True),
    "claude": ("Anthropic Claude", "https://api.anthropic.com/v1", "claude-sonnet-5-6", False),
    "ollama": ("Ollama（本机模型，无需 Key）", "http://127.0.0.1:11434/v1", "qwen2.5:7b", True),
    "custom": ("其他 OpenAI 兼容服务", "", "", True),
}
KEYLESS = {"ollama"}
DEFAULT = "deepseek"
_db = None


def bind(db):
    global _db
    _db = db


class Settings(BaseModel):
    provider: str = Field(DEFAULT, pattern="^(" + "|".join(PROVIDERS) + ")$")
    base_url: str = Field("", max_length=300)
    model: str = Field("", max_length=120)
    # Empty keeps the saved key; "-" removes it.
    api_key: str = Field("", max_length=400)
    proxy: str = Field("", max_length=300)


def _stored():
    if _db is None:
        return None
    with _db.begin() as conn:
        return conn.scalar(select(table.c.value).where(table.c.name == "llm"))


def config():
    """{provider, base_url, model, api_key, proxy} with defaults filled in."""
    saved = _stored() or {}
    provider = saved.get("provider") if saved.get("provider") in PROVIDERS else DEFAULT
    _, url, model, _ = PROVIDERS[provider]
    key = saved.get("api_key") or ""
    if not saved:
        key = os.environ.get("LLM_API_KEY") or os.environ.get("DEEPSEEK_API_KEY") or ""
    if not key and provider in KEYLESS:
        key = provider
    return {
        "provider": provider,
        "base_url": (saved.get("base_url") or url).strip().rstrip("/"),
        "model": (saved.get("model") or model).strip(),
        "api_key": key.strip(),
        "proxy": (saved.get("proxy") or "").strip(),
    }


def api_key():
    """The key, or None when AI features are not configured."""
    c = config()
    return c["api_key"] if c["api_key"] and c["base_url"] and c["model"] else None


def public():
    """What the admin console may see: the key only as a masked tail."""
    c = config()
    key = "" if c["provider"] in KEYLESS else c["api_key"]
    return {
        **{k: c[k] for k in ("provider", "base_url", "model", "proxy")},
        "key": ("••••" + key[-4:]) if key else "",
        "providers": [
            {"id": k, "name": n, "base_url": u, "model": m, "keyless": k in KEYLESS}
            for k, (n, u, m, _) in PROVIDERS.items()
        ],
    }


def save(data: Settings):
    previous = _stored() or {}
    key = data.api_key.strip()
    if not key:
        key = previous.get("api_key", "") if previous.get("provider") == data.provider else ""
    elif key == "-":
        key = ""
    value = {**data.model_dump(), "api_key": key}
    with _db.begin() as conn:
        if conn.scalar(select(table.c.name).where(table.c.name == "llm")):
            conn.execute(table.update().where(table.c.name == "llm").values(value=value))
        else:
            conn.execute(table.insert().values(name="llm", value=value))


def client_options():
    """httpx client options: no system proxy unless one is set here."""
    proxy = config()["proxy"]
    return {"trust_env": False, **({"proxy": proxy} if proxy else {})}


def request(key, **body):
    """(url, keyword arguments) for httpx post to the configured chat completions endpoint."""
    c = config()
    body = {"model": c["model"], **body}
    if c["provider"] == "deepseek":
        body["thinking"] = {"type": "disabled"}
    if not PROVIDERS[c["provider"]][3]:
        body.pop("response_format", None)
    return c["base_url"] + "/chat/completions", {"headers": {"Authorization": "Bearer " + key}, "json": body}


def register(app, db, _catalog=None):
    import httpx
    from fastapi import Depends, HTTPException

    from server.auth import admin

    bind(db)

    @app.get("/api/settings/llm", dependencies=[Depends(admin)])
    def show():
        return public()

    @app.post("/api/settings/llm", dependencies=[Depends(admin)])
    def update(data: Settings):
        if data.provider == "custom" and not data.base_url.strip():
            raise HTTPException(422, "请填写接口地址")
        save(data)
        return public()

    @app.post("/api/settings/llm/test", dependencies=[Depends(admin)])
    async def test():
        key = api_key()
        if not key:
            raise HTTPException(422, "请先填写 API Key 和模型名称")
        url, options = request(key, max_tokens=20, messages=[{"role": "user", "content": "回复：好"}])
        try:
            async with httpx.AsyncClient(timeout=20, **client_options()) as client:
                response = await client.post(url, **options)
        except httpx.HTTPError as exc:
            raise HTTPException(502, "无法连接模型服务：" + type(exc).__name__) from None
        if response.status_code >= 400:
            raise HTTPException(502, f"模型服务返回 {response.status_code}，请检查 Key、模型名称和接口地址")
        try:
            response.json()["choices"][0]["message"]
        except (ValueError, KeyError, IndexError, TypeError):
            raise HTTPException(502, "接口返回的不是 OpenAI 兼容格式") from None
        return {"ok": True, "model": config()["model"]}


def post(client, key, **body):
    """client.post to the configured model; awaitable when client is an httpx.AsyncClient."""
    url, options = request(key, **body)
    return client.post(url, **options)
