import json
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from sqlalchemy import update

from server.db import accounts
from tests.auth_support import admin_client, application, new_device


class InsightsTest(unittest.TestCase):
    def setUp(self):
        self.app = application("sqlite:///:memory:")
        self.db = self.app.state.db
        self.addCleanup(self.db.engine.dispose)
        self.admin = admin_client(self.app)
        self.device, self.auth = new_device(self.admin, "reader")
        self.other, self.elsewhere = new_device(self.admin, "second")
        self.client = TestClient(self.app)
        self.client.headers.update(self.auth)
        self.scope = {"sources": [{"workflow": "boss.recruitment", "filters": {"city": "北京"}}]}
        self.path = "/api/insights"
        self.complete = patch("server.insights.analysis.complete").start()
        self.addCleanup(patch.stopall)
        patch("server.insights.routes.api_key", return_value="mock").start()
        self.jobs = self.db.outputs["boss.recruitment"]
        with self.db.begin() as conn:
            for aid, device in [(1, self.device), (2, self.other)]:
                conn.execute(
                    accounts.insert().values(
                        id=aid, name=str(aid), device_id=device, external_id=str(aid), platform="boss"
                    )
                )
            conn.execute(
                self.jobs.insert(),
                [
                    {
                        "id": i,
                        "url": str(i),
                        "url_key": str(i),
                        "created": i,
                        "run_id": 2,
                        "account_id": aid,
                        "city": city,
                        "title": "运营",
                        "description": "自动化分析 联系人张先生 13800001111",
                        "company_id": aid,
                        "data": {"title": "运营", "secret": "private original text"},
                    }
                    for i, aid, city in [(1, 1, "北京"), (2, 1, "北京"), (3, 1, "上海"), (4, 2, "北京")]
                ],
            )
            conn.execute(
                self.db.outputs["social.prospects"].insert(),
                [
                    {
                        "id": i,
                        "account_id": 1,
                        "platform": "douyin",
                        "ref": str(i),
                        "user_ref": "u",
                        "intent": 1,
                        "created": 1,
                        "run_id": 1,
                        "data": {"status": "intent", "content": "咨询费用"},
                    }
                    for i in [1, 2]
                ],
            )

    def ask(self, **opts):
        if "session" not in opts:
            opts.setdefault("scope", self.scope)
        out = self.client.post(self.path + "/ask", json={"question": "分析“自动化”", **opts})
        self.assertEqual(out.status_code, 200, out.text)
        return self.client.get(self.path + "/history/" + str(out.json()["id"])).raise_for_status().json()

    def test_records_followup_snapshot_and_access(self):
        self.assertEqual(TestClient(self.app).get(self.path).status_code, 401)
        self.assertEqual(self.client.get(self.path).json()["totals"]["boss.recruitment"], 3)
        self.assertEqual(self.admin.get(self.path).json()["totals"]["boss.recruitment"], 4)
        scope = {**self.scope, "start": 2, "end": 3, "run": 2}
        self.assertEqual(self.client.post(self.path + "/scope", json=scope).json()["boss.recruitment"], 1)
        self.scope["sources"].append({"workflow": "social.prospects"})
        chat = self.ask()
        path = self.path + "/history/" + str(chat["id"])
        report = chat["turns"][0]["report"]
        jobs, social = report["sources"]
        self.assertEqual(jobs["metrics"]["记录"], 2)
        self.assertEqual(jobs["metrics"]["公司"], 1)
        self.assertEqual(social["metrics"]["意向用户"], 1)
        self.assertEqual(social["metrics"]["记录"], 2)
        self.assertNotIn("private original", json.dumps(report))
        proof = path + "/1/boss.recruitment/"
        self.assertEqual(self.client.get(proof + "3").status_code, 404)
        self.assertEqual(self.client.get(proof + "4").status_code, 404)
        self.assertEqual(self.client.get(proof + "1").json()["changed"], False)
        self.assertEqual(self.admin.get(path).status_code, 404)
        self.assertEqual(self.admin.get(path, headers=self.elsewhere).status_code, 404)
        with self.db.begin() as c:
            c.execute(update(self.jobs).where(self.jobs.c.id == 1).values(city="杭州"))
        self.assertTrue(self.client.get(proof + "1").json()["changed"])
        new = self.ask(session=chat["id"], version=1)
        self.assertEqual([t["report"]["sources"][0]["metrics"]["记录"] for t in new["turns"]], [2, 1])
        self.assertEqual(
            self.client.post(
                self.path + "/ask", json={"session": chat["id"], "question": "旧版本", "version": 1}
            ).status_code,
            409,
        )
        self.complete.assert_not_called()
        with self.db.begin() as c:
            c.execute(update(accounts).where(accounts.c.id == 1).values(device_id=self.other))
        self.assertEqual(self.client.get(path).status_code, 403)
        self.assertEqual(self.client.get(proof + "1").status_code, 403)
        self.assertFalse(self.client.get(self.path).json()["history"])

    def test_keyword_pair_and_planning(self):
        result = self.ask(question="对照“自动化”和“智能体”", scope=self.scope)
        charts = {c["title"]: c["items"] for c in result["turns"][0]["report"]["sources"][0]["charts"]}
        self.assertEqual(charts["两词对照"][0]["label"], "仅含 自动化")
        self.assertEqual(charts["两词对照"][0]["value"], 2)
        self.complete.side_effect = [
            {"terms": ["运营", "自动化"]},
            {
                "findings": [
                    {
                        "title": "建议",
                        "detail": "分析",
                        "caution": "抽样",
                        "action": "复核",
                        "refs": ["F1"],
                    }
                ]
            },
        ]
        result = self.ask(ai=True, question="发现软件商机")
        report = result["turns"][0]["report"]
        self.assertTrue(report["ai"])
        self.assertEqual(report["sources"][0]["terms"], ["运营", "自动化"])
        self.assertEqual(self.complete.call_count, 2)

    def test_valid_response_redaction_and_history(self):
        answer = {
            "findings": [
                {"title": "机会", "detail": "分析", "caution": "抽样", "action": "复核", "refs": ["F1"]}
            ],
            "display": ["C1", "wrong"],
            "next": ["下一步？"],
        }
        self.complete.side_effect = [answer, answer]
        self.scope["sources"][0]["ids"] = [1, 3, 4]
        chat = self.ask(ai=True)
        result = chat["turns"][0]["report"]
        self.assertTrue(result["ai"])
        self.assertEqual(result["sources"][0]["metrics"]["记录"], 1)
        self.assertEqual(result["display"], ["C1"])
        self.assertEqual(result["findings"][0]["refs"][0]["ids"], [1])
        payload = json.dumps(self.complete.call_args.args[2], ensure_ascii=False)
        self.assertNotIn("自动化分析", payload)
        self.assertNotIn("private original", payload)
        self.ask(session=chat["id"], version=1, ai=True, excerpts=True)
        req = self.complete.call_args.args[2]
        self.assertEqual(len(req["previous"]), 1)
        payload = json.dumps(req, ensure_ascii=False)
        self.assertIn("自动化分析", payload)
        self.assertNotIn("13800001111", payload)
        self.assertNotIn("张先生", payload)
        self.assertNotIn("private original", payload)

    def test_unknown_evidence_and_missing_key(self):
        self.complete.side_effect = [
            {
                "findings": [
                    {
                        "title": "伪造",
                        "detail": "无效",
                        "caution": "抽样",
                        "action": "复核",
                        "refs": ["F999"],
                    }
                ]
            },
        ]
        report = self.ask(ai=True)["turns"][0]["report"]
        self.assertFalse(report["ai"])
        self.assertTrue(report["notice"])
        self.assertFalse(report["findings"])
        with patch("server.insights.routes.api_key", return_value=None):
            self.assertIn("尚未配置", self.ask(ai=True)["turns"][0]["report"]["notice"])
        self.assertEqual(self.complete.call_count, 1)
        self.scope["sources"][0]["ids"] = [4]
        self.assertEqual(
            self.client.post(
                self.path + "/ask", json={"question": "分析", "scope": self.scope, "ai": True}
            ).status_code,
            422,
        )
        self.assertEqual(self.complete.call_count, 1)

    def test_quick_analysis_uses_real_activities_and_keeps_only_verified_claims(self):
        with self.db.begin() as c:
            c.execute(
                update(self.jobs)
                .where(self.jobs.c.id <= 2)
                .values(description="编制报表，负责对账。禁止上传的招聘原文")
            )
        valid = {
            "title": "先验证对账报表",
            "detail": "2 条职位提到报表汇总，涉及 1 家公司。",
            "caution": "描述未说明是否手工执行",
            "action": "访谈 5 家公司",
            "refs": ["F1"],
        }
        self.complete.return_value = {
            "findings": [
                {"title": "不完整"},
                dict(valid, detail="涉及 999 家公司"),
                dict(valid, title="标题筛选会完全错过"),
                dict(valid, detail="企业普遍使用某工具"),
                valid,
            ]
        }
        result = self.ask(ai=True, question="找出容易被忽略的细节或反常现象")
        report = result["turns"][0]["report"]
        self.assertEqual(report["focus"], "detail")
        self.assertEqual(len(report["findings"]), 1)
        self.assertEqual(self.complete.call_count, 1)
        self.assertEqual(report["sources"][0]["terms"], [])
        payload = json.dumps(self.complete.call_args.args[2]["facts"], ensure_ascii=False)
        self.assertNotIn("禁止上传", payload)
        self.assertNotIn("反常", payload)
        self.assertIn("同时提到报表汇总和对账结算", payload)
        self.assertIn("标题没出现同类词", payload)
        self.assertEqual(report["findings"][0]["refs"][0]["ids"], [2, 1])

    def test_shortcut_repairs_bad_reference_once(self):
        valid = {"title": "建议", "detail": "解释", "caution": "边界", "action": "下一步", "refs": ["F1"]}
        self.complete.side_effect = [{"findings": [dict(valid, refs=["X"])]}, {"findings": [valid]}]
        result = self.ask(ai=True, focus="operations")
        self.assertTrue(result["turns"][0]["report"]["ai"])
        self.assertEqual(self.complete.call_count, 2)
        self.complete.side_effect = [{}, {}]
        failed = self.ask(ai=True, focus="detail")["turns"][0]["report"]
        self.assertFalse(failed["ai"])
        self.assertTrue(failed["requested_ai"])
        self.assertIn("依据", failed["notice"])
        self.assertEqual(self.complete.call_count, 4)

    def test_shortcuts_and_deletion(self):
        url = self.path + "/shortcuts"
        body = {"name": "常用", "question": "分析我的数据"}
        self.client.post(url, json=body).raise_for_status()
        self.assertFalse(self.admin.get(self.path).json()["shortcuts"])
        item = self.client.get(self.path).json()["shortcuts"][0]
        self.assertEqual(self.admin.post(url, json=item).status_code, 404)
        self.client.post(url, json={**item, "name": "新名称"}).raise_for_status()
        self.client.post(url + "/" + str(item["id"]) + "/delete").raise_for_status()
        self.assertFalse(self.client.get(self.path).json()["shortcuts"])
        chat = self.ask()
        path = self.path + "/history/" + str(chat["id"])
        self.assertEqual(self.admin.post(path + "/delete").status_code, 404)
        self.client.post(path + "/delete").raise_for_status()
        self.assertEqual(self.client.get(path).status_code, 404)
