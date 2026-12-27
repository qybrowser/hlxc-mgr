from fakeredis import FakeRedis
from fastapi.testclient import TestClient
from sqlalchemy import select

from core.catalog import APPS
from server.api import create_app
from server.auth import create_user
from server.db import users

PASSWORD = "fixture-only-password"


def application(url, app_root=APPS, cache=None, scheduler=False):
    app = create_app(
        url,
        app_root,
        cache=cache if cache is not None else FakeRedis(decode_responses=True),
        scheduler=scheduler,
    )
    with app.state.db.begin() as conn:
        if not conn.scalar(select(users.c.id).limit(1)):
            create_user(conn, "admin", PASSWORD, "server")
    return app


def login(http, role="server", name="admin", password=PASSWORD):
    token = (
        http.post(f"/api/auth/{role}/login", json={"username": name, "password": password})
        .raise_for_status()
        .json()["token"]
    )
    return {"Authorization": "Bearer " + token}


def admin_client(app):
    http = TestClient(app)
    http.headers.update(login(http))
    return http


def new_device(http, name):
    ident = (
        http.post("/api/devices", json={"name": name, "username": name, "password": PASSWORD})
        .raise_for_status()
        .json()["id"]
    )
    return ident, login(http, "client", name)
