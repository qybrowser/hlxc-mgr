import unittest

from server.industries import initialize
from tests.auth_support import admin_client, application, new_device


class IndustryTest(unittest.TestCase):
    def setUp(self):
        app = application("sqlite:///:memory:")
        self.db = app.state.db
        self.addCleanup(self.db.engine.dispose)
        self.admin = admin_client(app)
        _, self.device = new_device(self.admin, "reader")

    def state(self):
        return self.admin.get("/api/state", headers=self.device).raise_for_status().json()

    def groups(self):
        return {
            row["name"]: row["value"]
            for row in self.state()["dictionary"]
            if row["category"] == "industry"
        }

    def test_default_groups_and_custom_membership_survive_restart(self):
        groups = self.groups()
        self.assertEqual(
            list(groups), ["电商零售", "社交媒体", "招聘人才", "本地生活", "房地产", "教育学术"]
        )
        self.assertEqual(set(groups["招聘人才"].split(",")), {"boss.jobs", "boss.recruitment"})
        modules = self.state()["modules"]
        self.assertEqual(
            {k for v in groups.values() for k in v.split(",") if k}, {m["id"] for m in modules}
        )
        entry = {
            "category": "industry",
            "code": "local",
            "name": "本地服务",
            "value": "social.prospects, media.drafts,social.prospects",
        }
        self.admin.post("/api/dictionary", json=entry).raise_for_status()
        with self.db.begin() as conn:
            initialize(conn)
        self.assertEqual(self.groups()["本地服务"], "social.prospects,media.drafts")
        self.assertNotIn("本地生活", self.groups())
        self.assertEqual(self.state()["modules"], modules)

    def test_only_admin_can_manage_and_disabled_entries_stay_hidden(self):
        entry = {"category": "industry", "code": "new", "name": "其他业务", "value": "media.drafts"}
        self.assertEqual(
            self.admin.post("/api/dictionary", headers=self.device, json=entry).status_code, 403
        )
        self.assertEqual(
            self.admin.post("/api/dictionary", json={**entry, "value": "bad value"}).status_code, 422
        )
        self.admin.post("/api/dictionary", json=entry).raise_for_status()
        self.assertIn("其他业务", self.groups())
        self.admin.post("/api/dictionary", json={**entry, "enabled": False}).raise_for_status()
        self.assertNotIn("其他业务", self.groups())
        self.assertNotIn("new", self.state()["platforms"])
        admin_entries = self.admin.get("/api/state").json()["dictionary"]
        self.assertTrue(any(row["code"] == "new" and not row["enabled"] for row in admin_entries))
