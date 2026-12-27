import unittest

from server.db import accounts
from tests.auth_support import admin_client, application, new_device


class RecordPageTest(unittest.TestCase):
    def setUp(self):
        app = application("sqlite:///:memory:")
        self.db = app.state.db
        self.addCleanup(self.db.engine.dispose)
        self.http = admin_client(app)
        device, self.headers = new_device(self.http, "reader")
        with self.db.begin() as conn:
            for aid in (1, 2):
                conn.execute(
                    accounts.insert().values(
                        id=aid,
                        platform="boss",
                        name=str(aid),
                        external_id=str(aid),
                        device_id=device + aid - 1,
                    )
                )

    def insert(self, workflow, values):
        with self.db.begin() as conn:
            conn.execute(
                self.db.outputs[workflow].insert(),
                [
                    dict({"account_id": 1, "run_id": 1, "created": 1, "data": {}}, **value)
                    for value in values
                ],
            )

    def page(self, workflow, **params):
        params.setdefault("page", 1)
        return (
            self.http.get("/api/records/" + workflow, params=params, headers=self.headers)
            .raise_for_status()
            .json()
        )

    def test_beyond_500_and_account_boundaries(self):
        self.insert("pdd.orders", [{"account_id": 1} for _ in range(521)] + [{"account_id": 2}])
        last = self.page("pdd.orders", page=27)
        self.assertEqual((last["pages"], last["total"], last["items"][0]["id"]), (27, 521, 1))
        self.assertEqual(self.page("pdd.orders", page=999, page_size=100)["page"], 6)
        self.assertEqual(self.page("pdd.orders", account=2)["total"], 0)
        self.assertEqual(self.http.get("/api/records/pdd.orders?page=1").json()["total"], 522)
        self.assertEqual(len(self.http.get("/api/records/pdd.orders").json()), 500)
        for params in ("page=0", "page_size=101", "page_size=-1"):
            self.assertEqual(self.http.get("/api/records/pdd.orders?" + params).status_code, 422)

    def test_company_groups_and_filtering_before_paging(self):
        self.insert(
            "boss.recruitment",
            [
                {
                    "id": i,
                    "company_id": cid,
                    "url_key": str(i),
                    "url": str(i),
                    "title": "工程师",
                    "data": {"company": {"name": "技术中心"}, "tags": ["C++"]},
                    "city": city,
                    "salary_max": salary,
                    "account_id": aid,
                }
                for i, cid, city, salary, aid in [
                    (1, 1, "北京", 40000, 1),
                    (2, 2, "上海", 22000, 1),
                    (3, 1, "北京", 30000, 1),
                    (4, 1, "广州", 50000, 2),
                ]
            ],
        )
        result = self.page("boss.recruitment", view="companies", page_size=1)
        self.assertEqual(result["meta"]["jobs"], 3)
        self.assertEqual(result["total"], 2)
        self.assertEqual([row["id"] for row in result["items"]], [3, 1])
        self.assertNotIn("广州", result["meta"]["cities"])
        self.assertEqual(self.page("boss.recruitment", q="C++", city="北京", minimum=35000)["total"], 1)
        self.assertEqual(self.page("boss.recruitment", q="技术中心")["total"], 3)

    def test_grouped_leads_and_comment_counts(self):
        self.insert(
            "social.prospects",
            [
                {
                    "platform": "douyin",
                    "ref": str(i),
                    "user_ref": user,
                    "intent": int(status == "intent"),
                    "data": {"status": status, "content": "登记"},
                    "account_id": aid,
                }
                for i, user, status, aid in [
                    (1, "A", "intent", 1),
                    (2, "B", "intent", 1),
                    (3, "A", "intent", 1),
                    (4, "C", "review", 1),
                    (5, "A", "intent", 2),
                ]
            ],
        )
        result = self.page("social.prospects", status="intent", page_size=1, q="登记")
        self.assertEqual(result["meta"]["counts"], {"all": 4, "review": 1, "intent": 2})
        self.assertEqual([r["id"] for r in result["items"]], [3, 1])
        self.assertEqual(self.page("social.prospects", platform="xiaohongshu")["total"], 0)

    def test_publication_and_appeal_filters(self):
        self.insert(
            "media.drafts",
            [
                {"data": {"标题": "100%达成", "状态": "已发布"}},
                {"data": {"标题": "1000", "状态": "未提交"}},
            ],
        )
        page = self.page("media.drafts", q="100%", status="已发布")
        self.assertEqual(page["total"], 1)
        self.assertEqual(set(page["meta"]["states"]), {"已发布", "未提交"})
        self.insert(
            "pdd.appeals",
            [
                {"order_id": str(i), "status": v, "updated": 1, "data": {"shop": "旗舰店"}}
                for i, v in enumerate(["pending", "passed"])
            ],
        )
        result = self.page("pdd.appeals", q="旗舰", status="passed")
        self.assertTrue(result["meta"]["pending"])
        self.assertEqual(result["total"], 1)
