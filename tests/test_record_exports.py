import io
import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch
from zipfile import ZipFile

import httpx
from fastapi.testclient import TestClient

from client.session import DesktopLogin
from server.db import accounts
from tests.auth_support import admin_client, application, new_device


class RecordExportTest(unittest.TestCase):
    def setUp(self):
        self.app = application("sqlite:///:memory:")
        self.db = self.app.state.db
        self.addCleanup(self.db.engine.dispose)
        self.http = admin_client(self.app)
        device, self.headers = new_device(self.http, "exporter")
        with self.db.begin() as conn:
            for i in (1, 2):
                conn.execute(
                    accounts.insert().values(
                        id=i, name=str(i), external_id=str(i), platform="boss", device_id=device + i - 1
                    )
                )

    def insert(self, key, rows):
        with self.db.begin() as conn:
            conn.execute(
                self.db.outputs[key].insert(),
                [dict({"created": 1, "run_id": 1, "account_id": 1}, **r) for r in rows],
            )

    def download(self, key, *, admin=False):
        return self.http.post(f"/api/records/{key}/export.zip", headers={} if admin else self.headers)

    def tables(self, response):
        response.raise_for_status()
        self.assertEqual(response.headers["content-type"], "application/zip")
        self.assertEqual(int(response.headers["content-length"]), len(response.content))
        with ZipFile(io.BytesIO(response.content)) as archive:
            self.assertIsNone(archive.testzip())
            return {name: json.loads(archive.read(name)) for name in archive.namelist()}

    def test_raw_tables_full_scope_and_permissions(self):
        key = "pdd.orders"
        path = f"/api/records/{key}/export.zip"
        self.assertEqual(TestClient(self.app).post(path).status_code, 401)
        self.assertEqual(self.download("unknown.module").status_code, 404)
        self.assertEqual(self.download(key).status_code, 422)
        data = {
            "金额": "99.00",
            "订单号": "A123456",
            "备注": " =2+3",
            "嵌套": ["a,\nb", None, {"原文": "未脱敏"}],
        }
        self.insert(
            key, [{"data": data}] + [{"data": {}} for _ in range(520)] + [{"data": {}, "account_id": 2}]
        )
        rows = self.tables(self.download(key))["pdd_orders.json"]
        self.assertEqual(len(rows), 521)
        self.assertEqual(rows[0], {"id": 1, "account_id": 1, "created": 1, "run_id": 1, "data": data})
        self.assertEqual(len(self.tables(self.download(key, admin=True))["pdd_orders.json"]), 522)

    def test_recruitment_links_without_other_device_companies(self):
        from server.workflows.boss.recruitment import companies

        with self.db.begin() as conn:
            conn.execute(
                companies.insert(), [{"id": i, "identity": str(i), "name": f"企业{i}"} for i in (1, 2)]
            )
        self.insert(
            "boss.recruitment",
            [
                {
                    "company_id": aid,
                    "account_id": aid,
                    "url_key": str(i),
                    "title": "开发",
                    "url": str(i),
                    "data": {"tags": ["C++"]},
                }
                for i, aid in enumerate([1, 1, 2])
            ],
        )
        result = self.tables(self.download("boss.recruitment"))
        self.assertEqual(set(result), {"boss_recruitment.json", "boss_companies.json"})
        self.assertEqual([r["company_id"] for r in result["boss_recruitment.json"]], [1, 1])
        self.assertEqual([r["id"] for r in result["boss_companies.json"]], [1])
        self.assertEqual(result["boss_companies.json"][0]["name"], "企业1")
        self.assertEqual(
            len(self.tables(self.download("boss.recruitment", admin=True))["boss_companies.json"]), 2
        )

    def test_social_all_three_tables_including_post_without_comment(self):
        from server.workflows.social.storage import leads, posts

        base = [
            {"platform": "douyin", "ref": "x", "account_id": i, "data": {"name": f"昵称{i}"}}
            for i in [1, 2]
        ]
        self.insert("social.prospects", [{**r, "user_ref": "x", "intent": 1} for r in base])
        with self.db.begin() as conn:
            for t in (posts, leads):
                conn.execute(t.insert(), [{**r, "run_id": 1, "created": 1} for r in base])
            conn.execute(posts.insert().values(**{**base[0], "ref": "y", "created": 1, "run_id": 1}))
        result = self.tables(self.download("social.prospects"))
        self.assertEqual(
            {k: len(v) for k, v in result.items()},
            {"social_posts.json": 2, "social_prospects.json": 1, "social_comments.json": 1},
        )
        self.assertTrue(all(r["account_id"] == 1 for table in result.values() for r in table))

    def test_module_names_and_empty_exports(self):
        state = self.http.get("/api/state", headers=self.headers).raise_for_status().json()
        labels = {m["id"]: m["output"] for m in state["modules"]}
        self.assertEqual(labels["boss.jobs"], "手动岗位筛选")
        self.assertEqual(labels["boss.recruitment"], "BOSS招聘信息")
        for key in self.db.outputs:
            self.assertEqual(self.download(key).status_code, 422)


class DesktopExportTest(unittest.TestCase):
    def test_choose_folder_cancel_and_no_overwrite(self):
        login = DesktopLogin.__new__(DesktopLogin)
        login._url = "http://localhost"
        login._window = Mock()
        login._current = "testing"
        login._window.get_current_url.return_value = "http://other/client"
        data = io.BytesIO()
        with ZipFile(data, "w") as archive:
            archive.writestr("jobs.json", "[]")
        body = data.getvalue()
        with (
            TemporaryDirectory() as temp,
            patch("client.record_export.httpx.stream") as stream,
        ):
            self.assertIn("error", login.export_records("boss.jobs"))
            stream.assert_not_called()
            login._window.get_current_url.return_value = "http://localhost/client?desktop=1"
            picker = login._window.create_file_dialog
            picker.assert_not_called()
            picker.return_value = None
            self.assertTrue(login.export_records("boss.jobs")["cancelled"])
            stream.assert_not_called()
            picker.return_value = (temp,)
            for length in (len(body), len(body), len(body) + 1):
                stream.return_value.__enter__.return_value = httpx.Response(
                    200,
                    headers={
                        "content-type": "application/zip",
                        "content-length": str(length),
                        "content-disposition": "attachment; filename*=UTF-8''../../wrong.zip",
                    },
                    stream=httpx.ByteStream(body),
                )
                result = login.export_records("boss.jobs")
                if length == len(body):
                    self.assertEqual(Path(result["path"]), Path(temp) / result["filename"])
                    self.assertEqual((Path(temp) / result["filename"]).read_bytes(), body)
                else:
                    self.assertIn("error", result)
            self.assertEqual(picker.call_count, 4)
            self.assertEqual(
                sorted(f.name for f in Path(temp).iterdir()), ["boss.jobs (1).zip", "boss.jobs.zip"]
            )
