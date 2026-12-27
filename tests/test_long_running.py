import json
import shutil
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from sqlalchemy import select

from client.execution.agent import execute, report
from client.execution.runner import Control
from core.catalog import APPS, Catalog
from server.db import runs
from server.scheduling import tick
from tests.auth_support import admin_client, application, new_device

SERVICE = """
from core.live import report, wait

def execute(job):
    report(True, "在线 · 等待消息")
    rounds = 0
    while not wait(0.2) and rounds < 600:
        rounds += 1
    report(True, "已停止")
    return [{"轮询": rounds}]
"""

SLOW = "import time\n\ndef execute(job):\n    time.sleep(60)\n    return []\n"


def module(root, key, worker, **manifest):
    folder = root.joinpath(*key.split("."))
    (folder / "worker").mkdir(parents=True)
    (folder / "worker" / "main.py").write_text(worker, "utf-8")
    spec = dict(id=key, name=key, version="1.0.0", platforms=["pdd"], params={}, output="结果", **manifest)
    (folder / "app.json").write_text(json.dumps(spec), "utf-8")


class LongRunningTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.apps = self.root / "apps"
        shutil.copytree(APPS, self.apps)
        module(self.apps, "demo.service", SERVICE, long_running=True)
        module(self.apps, "demo.slow", SLOW, timeout=30)
        from fakeredis import FakeRedis

        self.app = application(f"sqlite:///{self.root / 'db.sqlite'}", self.apps, FakeRedis(decode_responses=True))
        self.client = admin_client(self.app)
        self.addCleanup(self.app.state.db.engine.dispose)
        self.catalog = Catalog.scan(self.apps)
        self.device, self.headers = new_device(self.client, "南区")
        self.shop = self.post("accounts", dict(platform="pdd", name="A", device_id=self.device, external_id="A"))["id"]

    def post(self, path, data=None, headers=None, status=200):
        response = self.client.post("/api/" + path, json=data, headers=headers)
        self.assertEqual(status, response.status_code, response.text)
        return response.json()

    def task(self, key, **extra):
        return self.post("tasks", dict(workflow=key, name=key, revision=self.catalog.capabilities[key],
                                       accounts=[self.shop], params={}, **extra))["id"]

    def claim(self):
        return self.post("agent/claim", report(self.catalog), self.headers)

    def run_row(self, ident):
        with self.app.state.db.begin() as conn:
            return conn.execute(select(runs).where(runs.c.id == ident)).mappings().one()

    def test_service_lane_beside_normal_slot(self):
        service = self.task("demo.service")
        normal = self.task("demo.slow")
        self.post(f"tasks/{service}/run")
        self.post(f"tasks/{normal}/run")
        first = self.claim()
        self.assertTrue(first["long_running"])
        second = self.claim()
        self.assertEqual(second["workflow"], "demo.slow")
        self.assertFalse(second["long_running"])
        # The normal slot is taken and this shop already runs this service.
        another = self.task("demo.service")
        self.post(f"tasks/{another}/run")
        again = self.task("demo.slow")
        self.post(f"tasks/{again}/run")
        self.assertIsNone(self.claim())

    def test_heartbeat_keeps_service_alive_and_reports_progress(self):
        self.post(f"tasks/{self.task('demo.service')}/run")
        job = self.claim()
        start = self.run_row(job["id"])["expires"]
        beat = {"run": job["id"], "lease": job["lease"], "progress": {"online": False, "message": "需要重新登录"}}
        with patch("server.routes.agent.now", return_value=start + 100):
            self.assertEqual(self.post("agent/heartbeat", beat, self.headers), {"stop": False})
        row = self.run_row(job["id"])
        self.assertEqual(row["expires"], start + 100 + 120)
        self.assertEqual(row["progress"]["online"], False)
        self.assertEqual(row["message"], "需要重新登录")
        self.assertEqual(self.post("agent/heartbeat", None, self.headers), {"stop": False})
        self.post("agent/heartbeat", {**beat, "lease": "wrong"}, self.headers)
        self.assertEqual(self.run_row(job["id"])["progress"]["message"], "需要重新登录")
        # Silence past the window: the scheduler stops trusting it.
        with patch("server.scheduling.now", return_value=row["expires"] + 1):
            tick(self.app.state.db, self.catalog)
        self.assertEqual(self.run_row(job["id"])["status"], "uncertain")
        self.assertEqual(self.post("agent/heartbeat", beat, self.headers), {"stop": True})

    def test_stop_running_service_end_to_end(self):
        task = self.task("demo.service")
        self.post(f"tasks/{task}/run")
        job = self.claim()
        self.post(f"runs/{job['id']}/cancel", status=409)
        control = Control()
        result = {}
        worker = threading.Thread(target=lambda: result.update(execute(self.catalog, job, control)))
        worker.start()
        deadline = time.monotonic() + 30
        while control.progress() is None and time.monotonic() < deadline:
            time.sleep(0.2)
        self.assertEqual(control.progress(), {"online": True, "message": "在线 · 等待消息"})
        self.post(f"runs/{job['id']}/stop")
        self.post(f"runs/{job['id']}/stop", status=409)
        self.post(f"tasks/{task}/run", status=409)
        beat = self.post("agent/heartbeat", {"run": job["id"], "lease": job["lease"]}, self.headers)
        self.assertTrue(beat["stop"])
        control.stop.set()
        worker.join(30)
        self.assertFalse(worker.is_alive())
        self.assertGreater(result["records"][0]["轮询"], 0)
        self.assertEqual(self.post(f"agent/finish/{job['id']}", result, self.headers), {"status": "cancelled"})
        self.assertEqual(self.run_row(job["id"])["message"], "已手动停止 · 已写入 1 条记录")
        self.post(f"tasks/{task}/run")

    def test_service_result_survives_a_template_upgrade(self):
        from sqlalchemy import update

        self.post(f"tasks/{self.task('demo.service')}/run")
        self.post(f"tasks/{self.task('demo.slow')}/run")
        service, normal = self.claim(), self.claim()
        with self.app.state.db.begin() as conn:  # both started on a revision that is since replaced
            conn.execute(update(runs).where(runs.c.id.in_([service["id"], normal["id"]])).values(revision="old"))
        self.post(f"runs/{service['id']}/stop")
        done = {"lease": service["lease"], "records": [{"轮询": 3}]}
        self.assertEqual(self.post(f"agent/finish/{service['id']}", done, self.headers), {"status": "cancelled"})
        self.assertEqual(self.run_row(service["id"])["message"], "已手动停止 · 已写入 1 条记录")
        # A normal run keeps the strict check: its result format may belong to the old revision.
        self.post(f"agent/finish/{normal['id']}", {"lease": normal["lease"], "records": [{"a": 1}]},
                  self.headers, status=409)

    def test_client_picks_up_an_upgraded_template_without_restart(self):
        from client.execution.agent import refreshed

        before = self.catalog
        self.assertIs(refreshed(before, lambda: Catalog.scan(self.apps)), before)  # nothing changed
        manifest = self.apps / "demo" / "service" / "app.json"
        manifest.write_text(manifest.read_text("utf-8").replace('"1.0.0"', '"1.0.1"'), "utf-8")
        after = refreshed(before, lambda: Catalog.scan(self.apps))
        self.assertNotEqual(after.capabilities["demo.service"], before.capabilities["demo.service"])
        self.assertEqual(after.capabilities["demo.slow"], before.capabilities["demo.slow"])

        def broken():
            raise ValueError("half-written file")

        self.assertIs(refreshed(after, broken), after)

    def test_normal_worker_is_ended_by_timeout_and_by_stop(self):
        self.post(f"tasks/{self.task('demo.slow')}/run")
        job = self.claim()
        started = time.monotonic()
        with patch.object(self.catalog.modules["demo.slow"].spec, "timeout", 1):
            result = execute(self.catalog, job)
        self.assertEqual(result["error"], "执行超过 1 秒，已终止")
        self.assertLess(time.monotonic() - started, 20)
        control = Control()
        control.stop.set()
        with patch("client.execution.runner.GRACE_NORMAL", 1):
            self.assertEqual(execute(self.catalog, job, control)["error"], "已手动停止")

    def test_manifest_flag_keeps_existing_revisions(self):
        before = Catalog.scan(APPS).capabilities
        self.assertEqual({k: v for k, v in self.catalog.capabilities.items() if k in before}, before)
        self.assertTrue(self.catalog.modules["demo.service"].spec.long_running)


if __name__ == "__main__":
    unittest.main()
