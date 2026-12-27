import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from sqlalchemy import update

from client.execution.agent import execute, report
from core.catalog import APPS, Catalog
from server.db import tasks
from server.scheduling import tick
from tests.auth_support import admin_client, application, new_device


def auth(key):
    return {"Authorization": "Bearer " + key}


class ServiceTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.apps = self.root / "apps"
        shutil.copytree(APPS, self.apps)
        from fakeredis import FakeRedis
        self.cache = FakeRedis(decode_responses=True)
        self.start()
        self.d1, self.h1 = self.device("南区")
        self.d2, self.h2 = self.device("北区")
        self.store = self.account("pdd", "A", self.d1)
        self.store2 = self.account("pdd", "B", self.d2)

    def start(self):
        self.app=application(f"sqlite:///{self.root / 'db.sqlite'}",self.apps,self.cache)
        self.client=admin_client(self.app)
        self.addCleanup(self.app.state.db.engine.dispose)
        self.catalog = Catalog.scan(self.apps)

    def post(self, path, data=None, headers=None, status=200):
        response = self.client.post("/api/" + path, json=data, headers=headers)
        self.assertEqual(status, response.status_code, response.text)
        return response.json()

    def state(self, headers=None):
        return self.client.get("/api/state", headers=headers).json()

    def device(self, name):
        return new_device(self.client,name)

    def account(self, platform, name, device):
        return self.post("accounts", dict(platform=platform, name=name, device_id=device, external_id=name))["id"]

    def task(self, key="pdd.orders", ids=None, params=None, **extra):
        payload = dict(workflow=key, name=key, revision=self.catalog.capabilities[key],
                       accounts=ids or [self.store], params=params or {"lines":"ABC,99\nABC,99"})
        return self.post("tasks", {**payload, **extra})["id"]

    def claim(self, device, catalog=None):
        return self.post("agent/claim", report(catalog or self.catalog), device)

    def finish(self, device, job):
        data = execute(self.catalog, job)
        self.post(f"agent/finish/{job['id']}", data, device)
        self.post(f"agent/finish/{job['id']}", data, device)
        return data

    def test_distribution_isolation_and_reuse(self):
        task = self.task(ids=[self.store,self.store2])
        self.post(f"tasks/{task}/run", headers=self.h1, status=403)
        self.post(f"tasks/{task}/run")
        j1, j2 = self.claim(self.h1), self.claim(self.h2)
        self.assertEqual(j1["account"]["id"], self.store)
        self.assertEqual(j2["account"]["id"], self.store2)
        self.assertIsNone(self.claim(self.h1))
        self.post(f"agent/finish/{j1['id']}", {"lease":j1["lease"]}, self.h2, status=404)
        self.finish(self.h1, j1)
        self.finish(self.h2, j2)
        source = self.client.get("/api/records/pdd.orders", headers=self.h1).json()
        self.assertEqual(len(source), 1)
        self.assertEqual(len(self.state(self.h1)["runs"]), 1)
        self.assertFalse(self.state(self.h1)["tasks"])
        params = {"order":source[0]["id"]}
        review = self.task("pdd.reviews", params=params)
        self.post(f"tasks/{review}/run")
        job = self.claim(self.h1)
        self.assertEqual(self.finish(self.h1, job)["records"][0]["订单号"], "ABC")
        self.post("tasks", dict(workflow="pdd.reviews", name="cross", params=params,
            revision=self.catalog.capabilities["pdd.reviews"], accounts=[self.store2]), status=422)

    def test_restart_snapshot_bad_module_and_upgrade(self):
        old = self.catalog
        task = self.task()
        file = self.apps / "pdd/orders/worker/main.py"
        file.write_text("def execute(job): return [{'new':1}]", "utf-8")
        self.post(f"tasks/{task}/run")
        self.assertIn("金额", self.finish(self.h1,self.claim(self.h1))["records"][0])
        (self.apps / "boss/jobs/worker/main.py").write_text("syntax !", "utf-8")
        self.start()
        self.assertIn("boss.jobs", self.state()["issues"])
        self.post(f"tasks/{task}/run", status=422)
        self.post(f"tasks/{task}/upgrade")
        self.post(f"tasks/{task}/run")
        self.assertIsNone(self.claim(self.h1, old))
        self.assertEqual(self.finish(self.h1, self.claim(self.h1))["records"], [{"new":1}])
        self.assertEqual(old.capabilities["media.drafts"], self.catalog.capabilities["media.drafts"])

    def test_worker_crash_does_not_break_next_task(self):
        (self.apps / "pdd/orders/worker/main.py").write_text("import os; os._exit(5)", "utf-8")
        self.start()
        bad = self.task()
        good = self.task("boss.jobs", [self.account("boss","求职",self.d1)], {"lines":"Python开发"})
        for ident in (bad,good):
            self.post(f"tasks/{ident}/run")
        self.assertIn("error", self.finish(self.h1,self.claim(self.h1)))
        self.assertEqual(len(self.finish(self.h1,self.claim(self.h1))["records"]),1)
        self.assertEqual([r["status"] for r in self.state()["runs"]], ["completed","failed"])

    def test_disabled_module_cannot_block_older_queue_or_other_timers(self):
        old = self.task()
        self.post(f"tasks/{old}/run")
        (self.apps / "pdd/orders/app.json").write_text("{}", "utf-8")
        self.start()
        good = self.task("boss.jobs", [self.account("boss","求职",self.d1)],
                         {"lines":"Python"},mode="once",due=2100000000)
        with self.app.state.db.begin() as conn:
            conn.execute(update(tasks).where(tasks.c.id==good).values(due=1))
        tick(self.app.state.db,self.catalog)
        job=self.claim(self.h1)
        self.assertEqual(job["workflow"], "boss.jobs")
        self.finish(self.h1,job)
        tick(self.app.state.db,self.catalog)
        self.assertIsNone(self.claim(self.h1))

    def test_preset_and_schema_validation(self):
        preset=dict(name="daily",workflow="pdd.orders",revision=self.catalog.capabilities["pdd.orders"],
                    params={"lines":"A,15"})
        self.post("presets",preset)
        self.assertEqual(self.state()["presets"][0]["params"]["threshold"],500)
        self.assertFalse(self.state(self.h1)["presets"])
        self.post("presets",{**preset,"params":{"lines":"abc","threshold":True}},status=422)
        self.post("presets",{**preset,"revision":"outdated"},status=409)
        self.post("presets",{**preset,"worker":"some.py"},status=422)

    def test_schedule_and_uncertain_result(self):
        self.task(mode="interval", interval=1)
        db = self.app.state.db
        with db.begin() as conn:
            conn.execute(update(tasks).values(due=1))
        tick(db,self.catalog)
        tick(db,self.catalog)
        self.assertEqual(len(self.state()["runs"]),1)
        self.claim(self.h1)
        with patch("server.scheduling.now", return_value=2100000000):
            tick(db,self.catalog)
        self.assertEqual(self.state()["runs"][0]["status"], "uncertain")
        self.assertIsNone(self.claim(self.h1))

    def test_multi_platform_and_credentials(self):
        a = self.account("toutiao","头条",self.d1)
        b = self.account("zhihu","知乎",self.d2)
        task = self.task("media.drafts",[a,b],{"title":"稿件", "body":"test"})
        self.post(f"tasks/{task}/run")
        self.assertEqual(self.finish(self.h1,self.claim(self.h1))["records"][0]["目标平台"],"toutiao")
        self.assertEqual(self.finish(self.h2,self.claim(self.h2))["records"][0]["目标平台"],"zhihu")
        self.post("devices",{"name":"x"},self.h1,403)
        self.post(f"devices/{self.d1}/toggle")
        self.post("agent/claim",report(self.catalog),self.h1,401)
