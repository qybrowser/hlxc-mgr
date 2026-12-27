from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from unittest import TestCase
from unittest.mock import patch, Mock
import os
from unittest import skipUnless

import httpx

from client import session as desktop


class DesktopLoginTest(TestCase):
    def test_worker_shares_validated_login_and_disconnects(self):
        calls = []
        claimed = Event()

        def handler(request):
            path = request.url.path
            calls.append((path, request.headers.get("Authorization")))
            if path == "/api/state":
                return httpx.Response(200, json={"device": 1, "user": {"user_type": "client"}})
            if path == "/api/agent/browsers":
                return httpx.Response(200, json=[])
            if path == "/api/agent/claim":
                claimed.set()
            return httpx.Response(200, content=b"null")

        client = httpx.Client
        with TemporaryDirectory() as directory, patch.object(desktop, "app_data", return_value=Path(directory)), patch.object(
            httpx, "Client", side_effect=lambda **kw: client(transport=httpx.MockTransport(handler), **kw)
        ):
            session = desktop.DesktopLogin("http://127.0.0.1:12345")
            self.assertFalse(calls)
            try:
                self.assertTrue(session.activate("test-login"))
                self.assertTrue(claimed.wait(4))
                self.assertFalse(session.activate("another"))
            finally:
                self.assertTrue(session.disconnect())
        self.assertEqual(calls[0][0], "/api/state")
        self.assertNotIn("/api/auth/logout", [p for p, _ in calls])
        self.assertEqual({auth for _, auth in calls}, {"Bearer test-login"})


    @skipUnless(os.name == "nt", "Windows DPAPI")
    def test_restart_offline_expiry_and_logout(self):
        url = "http://127.0.0.1:12345"
        token = "1." + "f" * 64
        response = httpx.Response(200, json={"device": 1, "user": {"user_type": "client"}})
        original = httpx.Client
        with TemporaryDirectory() as root, patch.object(desktop, "app_data", return_value=Path(root)), patch.object(
            httpx, "Client", side_effect=lambda **kw: original(transport=httpx.MockTransport(lambda _: response), **kw)
        ), patch.object(desktop, "serve", side_effect=lambda http, catalog, outbox, stop, rescan=None: stop.wait(10)):
            first = desktop.DesktopLogin(url)
            self.assertEqual(first.restore(), {})
            self.assertTrue(first.activate(token))
            self.assertTrue(first.disconnect())
            for file in Path(root).glob("desktop.db*"):
                self.assertNotIn(token.encode(), file.read_bytes())
            self.assertEqual(desktop.DesktopLogin(url + "1").restore(), {})
            next_session = desktop.DesktopLogin(url)
            next_session._window = Mock()
            next_session._window.get_current_url.return_value = "https://example.invalid/client"
            self.assertEqual(next_session.restore(), {})
            next_session._window.get_current_url.return_value = url + "/client?desktop=1"
            response = httpx.Response(503)
            self.assertEqual(next_session.restore(), {"retry":True})
            response = httpx.Response(200, json={"device": 1, "user": {"user_type": "client"}})
            self.assertEqual(next_session.restore(), {"token":token})
            thread = next_session._thread
            self.assertEqual(next_session.restore(), {"token":token})
            self.assertIs(thread,next_session._thread)
            self.assertTrue(next_session.forget(token))
            self.assertFalse(thread.is_alive())
            self.assertEqual(desktop.DesktopLogin(url).restore(), {})
            cache = first._cache
            cache.save(token)
            cache.forget("stale")
            self.assertEqual(cache.load(), token)
            response = httpx.Response(401)
            self.assertEqual(first.restore(), {"expired":True})
            self.assertIsNone(cache.load())
