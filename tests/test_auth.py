from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from fakeredis import FakeRedis
from fastapi.testclient import TestClient
from sqlalchemy import select

from server.api import create_app
from server.db import users
from tests.auth_support import PASSWORD, admin_client, application, login, new_device


class AuthTest(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.cache = FakeRedis(decode_responses=True)
        self.app = application("sqlite:///" + str(self.root / "state.db"), cache=self.cache)
        self.addCleanup(self.app.state.db.engine.dispose)
        self.http = TestClient(self.app)
        self.admin = admin_client(self.app)

    def test_protect_every_api_before_validation(self):
        for route in self.app.routes:
            if not route.path.startswith("/api/") or route.path.endswith("/login"):
                continue
            for method in route.methods:
                with self.subTest(path=route.path):
                    res = self.http.request(method, route.path)
                    self.assertEqual(res.status_code, 401)
        for value in ("admin", "Bearer admin", "Bearer bad", "Bearer 1." + "a" * 64):
            self.assertEqual(self.http.get("/api/state", headers={"Authorization": value}).status_code, 401)
        self.assertEqual(self.http.get("/openapi.json").status_code, 401)
        self.assertEqual(
            self.http.post("/api/recruitment/1/save", headers={"X-Run-Key": "x"}).status_code, 401
        )

    def test_roles_rotation_and_logout(self):
        device, first = new_device(self.admin, "demo")
        for name, role in (("admin", "client"), ("demo", "server")):
            res = self.http.post(f"/api/auth/{role}/login", json={"username": name, "password": PASSWORD})
            self.assertEqual(res.status_code, 401)
        self.assertEqual(self.http.get("/api/users", headers=first).status_code, 403)
        self.assertEqual(self.admin.post("/api/agent/heartbeat").status_code, 403)
        self.assertEqual(self.http.get("/api/state", headers=first).json()["device"], device)
        second = login(self.http, "client", "demo")
        self.assertEqual(self.http.get("/api/state", headers=first).status_code, 401)
        self.assertEqual(self.cache.ttl("hlxc:auth:session:2"), -1)
        self.assertNotIn(second["Authorization"][7:], self.cache.get("hlxc:auth:session:2"))
        self.http.post("/api/auth/logout", headers=second).raise_for_status()
        self.assertEqual(self.http.get("/api/state", headers=second).status_code, 401)
        self.assertEqual(self.admin.get("/api/state").status_code, 200)

    def test_reset_disable_and_own_password(self):
        _, client = new_device(self.admin, "operator")
        listing = self.admin.get("/api/users").json()
        self.assertNotIn("password_hash", listing[0])
        uid = next(u["id"] for u in listing if u["username"] == "operator")
        self.admin.post(f"/api/users/{uid}/reset", json={"password": "updated-password"}).raise_for_status()
        self.assertEqual(self.http.get("/api/state", headers=client).status_code, 401)
        new = login(self.http, "client", "operator", "updated-password")
        self.admin.post(f"/api/users/{uid}/toggle").raise_for_status()
        self.assertEqual(self.http.get("/api/state", headers=new).status_code, 401)
        self.admin.post(f"/api/users/{uid}/toggle").raise_for_status()
        self.assertEqual(self.http.get("/api/state", headers=new).status_code, 401)
        self.admin.post(
            "/api/auth/password", json={"current": PASSWORD, "password": "admin-updated"}
        ).raise_for_status()
        self.assertEqual(self.admin.get("/api/state").status_code, 401)
        login(self.http, password="admin-updated")

    def test_bootstrap(self):
        path = self.root / "initial.db"
        for _ in range(2):
            app = create_app(
                "sqlite:///" + str(path), cache=self.cache, initial_dir=self.root, scheduler=False
            )
            password = (self.root / "first-login.txt").read_text("utf8").splitlines()[1].split()[2]
            with app.state.db.begin() as conn:
                encoded = conn.scalar(select(users.c.password_hash))
                self.assertNotIn(password, encoded)
                self.assertTrue(encoded.startswith("$argon2id$"))
            login(TestClient(app), password=password)
            app.state.db.engine.dispose()

    def test_admin_cookie_restart_and_logout(self):
        web = TestClient(self.app)
        header = {"X-HLXC-Web":"server"}
        login = web.post("/api/auth/server/login", headers=header, json=dict(username="admin",password=PASSWORD))
        self.assertNotIn("token",login.raise_for_status().json())
        cookie = login.headers["set-cookie"].lower()
        for attr in ("httponly","samesite=strict","max-age=","path=/api/"):
            self.assertIn(attr,cookie)
        self.assertEqual(web.get("/api/state").status_code,401)
        restore = {"X-HLXC-Web":"restore"}
        self.assertEqual(web.post("/api/auth/logout",headers=restore).status_code,401)
        self.assertEqual(web.get("/api/state",headers={**restore,"Sec-Fetch-Site":"cross-site"}).status_code,401)
        self.assertEqual(web.get("/api/state",headers=restore).status_code,200)
        restart = application("sqlite:///" + str(self.root / "state.db"),cache=self.cache)
        self.addCleanup(restart.state.db.engine.dispose)
        after = TestClient(restart)
        after.cookies.update(web.cookies)
        self.assertEqual(after.get("/api/state",headers=restore).status_code,200)
        self.assertEqual(after.get("/api/users",headers={"X-HLXC-Web":"server.2"}).status_code,401)
        active = {"X-HLXC-Web":"server.1"}
        self.assertEqual(after.get("/api/users",headers=active).status_code,200)
        self.assertEqual(after.post("/api/auth/logout",headers=active).status_code,200)
        self.assertFalse(after.cookies)
        self.assertEqual(web.get("/api/state",headers=restore).status_code,401)
