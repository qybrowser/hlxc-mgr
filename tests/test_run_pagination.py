from unittest import TestCase

from fastapi.testclient import TestClient

from server.db import runs
from tests.auth_support import admin_client, application, new_device


class RunPages(TestCase):
    def test_history_beyond_dashboard_and_device_scope(self):
        app = application("sqlite:///:memory:")
        self.addCleanup(app.state.db.engine.dispose)
        admin = admin_client(app)
        first, headers = new_device(admin, "first")
        other, _ = new_device(admin, "other")
        client = TestClient(app, headers=headers)
        with app.state.db.begin() as conn:
            conn.execute(
                runs.insert(),
                [
                    dict(
                        id=i,
                        device_id=first if i <= 205 else other,
                        task_id=1,
                        account_id=3 if i == 206 else 2 if i == 2 else 1,
                        status="failed",
                        message="error",
                        params={"private": True},
                        inputs={"private": True},
                        lease="secret",
                    )
                    for i in range(1, 207)
                ],
            )
        self.assertEqual(TestClient(app).get("/api/runs").status_code, 401)
        self.assertEqual(admin.get("/api/runs").json()["total"], 206)
        self.assertEqual(len(client.get("/api/state").json()["runs"]), 200)
        latest = client.get("/api/runs?page_size=100").raise_for_status().json()
        self.assertEqual((latest["total"], latest["pages"], latest["items"][0]["id"]), (205, 3, 205))
        self.assertTrue(latest["items"][0]["latest_failure"])
        last = client.get("/api/runs?page=999&page_size=100").raise_for_status().json()
        self.assertEqual(last["page"], 3)
        self.assertEqual([r["id"] for r in last["items"]], [5, 4, 3, 2, 1])
        self.assertEqual([r["id"] for r in last["items"] if r["latest_failure"]], [2])
        for row in last["items"]:
            self.assertFalse({"params", "inputs", "lease"}.intersection(row))
        for query in ("page=-1", "page_size=101", "page_size=0"):
            self.assertEqual(client.get("/api/runs?" + query).status_code, 422)
