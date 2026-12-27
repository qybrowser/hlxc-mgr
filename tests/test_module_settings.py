"""Template order and enabled flags set on the server and seen by clients."""

import unittest

from tests.auth_support import admin_client, application, new_device


class ModuleSettingsTests(unittest.TestCase):
    def setUp(self):
        self.app = application("sqlite:///:memory:")
        self.addCleanup(self.app.state.db.engine.dispose)
        self.c = admin_client(self.app)
        self.d, self.device = new_device(self.c, "pc")
        self.ids = list(self.app.state.catalog.modules)

    def state(self, headers=None):
        return self.c.get("/api/state", headers=headers).raise_for_status().json()["modules"]

    def test_order_and_enabled_reach_the_client(self):
        modules = self.state()
        self.assertTrue(all(m["enabled"] and m["position"] is None for m in modules))
        self.assertEqual([m["name"] for m in modules], sorted(m["name"] for m in modules))
        first, second = "media.drafts", self.ids[0] if self.ids[0] != "media.drafts" else self.ids[1]
        body = {"items": [{"workflow": first, "enabled": True}, {"workflow": second, "enabled": False}]}
        self.assertEqual(self.c.post("/api/modules/settings", json=body, headers=self.device).status_code, 403)
        self.c.post("/api/modules/settings", json=body).raise_for_status()
        seen = self.state(self.device)
        self.assertEqual([m["id"] for m in seen[:2]], [first, second])
        self.assertEqual([m["enabled"] for m in seen[:2]], [True, False])
        self.assertTrue(all(m["enabled"] and m["position"] is None for m in seen[2:]))
        bad = {"items": [{"workflow": "none.such", "enabled": True}]}
        self.assertEqual(self.c.post("/api/modules/settings", json=bad).status_code, 422)
        twice = {"items": [{"workflow": first, "enabled": True}] * 2}
        self.assertEqual(self.c.post("/api/modules/settings", json=twice).status_code, 422)

    def test_disabled_template_takes_no_new_tasks(self):
        aid = self.c.post("/api/accounts", json=dict(platform="xiaohongshu", external_id="x-1", name="号",
                                                       device_id=self.d)).raise_for_status().json()["id"]
        module = self.app.state.catalog.modules["media.drafts"]
        task = dict(workflow="media.drafts", name="稿件", revision=module.revision, accounts=[aid],
                    params=dict(title="标题", body="正文", kind="文本"))
        tid = self.c.post("/api/tasks", json=task).raise_for_status().json()["id"]
        self.c.post("/api/modules/settings", json={"items": [{"workflow": "media.drafts", "enabled": False}]})
        r = self.c.post("/api/tasks", json=task, headers=self.device)
        self.assertEqual(r.status_code, 409, r.text)
        self.assertIn("已停用", r.json()["detail"])
        self.c.post(f"/api/tasks/{tid}/edit", json=dict(task, name="改名")).raise_for_status()


if __name__ == "__main__":
    unittest.main()
