import argparse
import os
from getpass import getpass
from urllib.parse import urlsplit

import httpx

from core.logging_setup import setup

from .session import DesktopLogin


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--server", default=os.getenv("HLXC_SERVER", "http://127.0.0.1:8765"))
    parser.add_argument("--headless", action="store_true")
    args = parser.parse_args()
    os.environ.pop("SSLKEYLOGFILE", None)
    url = args.server.rstrip("/")
    parsed = urlsplit(url)
    if parsed.scheme != "https" and not (
        parsed.scheme == "http" and parsed.hostname in ("127.0.0.1", "localhost", "::1")
    ):
        parser.error("远程服务请使用 HTTPS")
    setup("client")
    session = DesktopLogin(url)
    try:
        if args.headless:
            restored = session.restore()
            if restored.get("retry"):
                parser.error("服务暂不可用，已保留登录凭据，请稍后重试")
            if not restored.get("token"):
                response = httpx.post(
                    url + "/api/auth/client/login",
                    json={"username": input("客户端用户名: ").strip(), "password": getpass("密码: ")},
                    timeout=15,
                )
                if not response.is_success or not session.activate(response.json()["token"]):
                    parser.error("客户端登录失败")
            session._thread.join()
        else:
            from .branding import prepare_taskbar, set_window_icon

            prepare_taskbar()
            import webview

            from .window_layout import center_on_start

            session._window = webview.create_window(
                "智能运营工作台 · 客户端",
                url + "/client?desktop=1",
                js_api=session,
                width=1260,
                height=820,
                min_size=(960, 650),
                text_select=True,  # pywebview disables selection by default; users copy ids and messages
            )
            session._window.events.before_show += set_window_icon
            session._window.events.before_show += center_on_start
            webview.start(private_mode=True)
    except KeyboardInterrupt:
        pass
    finally:
        session.disconnect()


if __name__ == "__main__":
    main()
