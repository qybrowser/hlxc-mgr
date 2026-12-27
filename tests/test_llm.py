import unittest
from unittest.mock import AsyncMock, Mock, patch

import httpx
from fastapi.testclient import TestClient

from server import llm
from tests.auth_support import admin_client, application, new_device


class LlmSettingsTest(unittest.TestCase):
    def setUp(self):
        self.app = application("sqlite:///:memory:")
        self.addCleanup(self.app.state.db.engine.dispose)
        self.admin = admin_client(self.app)
        env = patch.dict("os.environ", {}, clear=False)
        env.start()
        self.addCleanup(env.stop)
        for name in ("LLM_API_KEY", "DEEPSEEK_API_KEY"):
            __import__("os").environ.pop(name, None)

    def test_defaults_to_deepseek_without_a_key(self):
        data = self.admin.get("/api/settings/llm").raise_for_status().json()
        self.assertEqual((data["provider"], data["model"], data["key"]), ("deepseek", "deepseek-flash", ""))
        self.assertIsNone(llm.api_key())

    def test_key_is_saved_but_never_returned(self):
        secret = "sk-test-0123456789abcd"
        self.admin.post("/api/settings/llm", json={"provider": "deepseek", "api_key": secret}).raise_for_status()
        data = self.admin.get("/api/settings/llm").json()
        self.assertNotIn(secret, str(data))
        self.assertEqual(data["key"], "••••abcd")
        self.assertEqual(llm.api_key(), secret)
        # An empty key keeps the saved one; another provider starts without it.
        self.admin.post("/api/settings/llm", json={"provider": "deepseek", "model": "x"}).raise_for_status()
        self.assertEqual(llm.api_key(), secret)
        self.admin.post("/api/settings/llm", json={"provider": "qwen"}).raise_for_status()
        self.assertIsNone(llm.api_key())
        self.assertEqual(llm.config()["base_url"], "https://dashscope.aliyuncs.com/compatible-mode/v1")

    def test_request_follows_the_provider(self):
        self.admin.post("/api/settings/llm", json={"provider": "deepseek", "api_key": "k"}).raise_for_status()
        url, options = llm.request("k", response_format={"type": "json_object"}, messages=[])
        self.assertEqual(url, "https://api.deepseek.com/chat/completions")
        self.assertEqual(options["json"]["thinking"], {"type": "disabled"})
        payload = {"provider": "claude", "api_key": "k", "model": "m", "proxy": "http://127.0.0.1:7890"}
        self.admin.post("/api/settings/llm", json=payload).raise_for_status()
        url, options = llm.request("k", response_format={"type": "json_object"}, messages=[])
        self.assertEqual(url, "https://api.anthropic.com/v1/chat/completions")
        self.assertNotIn("thinking", options["json"])
        self.assertNotIn("response_format", options["json"])
        self.assertEqual(llm.client_options()["proxy"], "http://127.0.0.1:7890")

    def test_local_model_needs_no_key(self):
        self.admin.post("/api/settings/llm", json={"provider": "ollama"}).raise_for_status()
        self.assertTrue(llm.api_key())

    def test_connection_check(self):
        self.admin.post("/api/settings/llm", json={"provider": "deepseek", "api_key": "k"}).raise_for_status()
        ok = Mock(status_code=200)
        ok.json.return_value = {"choices": [{"message": {"content": "好"}}]}
        with patch.object(httpx.AsyncClient, "post", new=AsyncMock(return_value=ok)):
            self.assertTrue(self.admin.post("/api/settings/llm/test", json={}).json()["ok"])
        with patch.object(httpx.AsyncClient, "post", new=AsyncMock(return_value=Mock(status_code=401))):
            self.assertEqual(self.admin.post("/api/settings/llm/test", json={}).status_code, 502)

    def test_only_admins(self):
        _, auth = new_device(self.admin, "pc")
        client = TestClient(self.app)
        self.assertEqual(client.get("/api/settings/llm", headers=auth).status_code, 403)


if __name__ == "__main__":
    unittest.main()
