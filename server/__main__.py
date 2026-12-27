import logging
import os

import uvicorn

from core.catalog import ROOT
from core.logging_setup import app_data, log_catalog, setup

from .api import create_app
from .connections import database_url
from .qiyuan.cloud_credentials import FILE as CLOUD_FILE


def main():
    setup("server")
    storage = ROOT / "var"
    storage.mkdir(exist_ok=True)
    os.environ.pop("SSLKEYLOGFILE", None)
    app = create_app(database_url(storage), initial_dir=storage)
    app.state.qiyuan.credentials_path = CLOUD_FILE
    log_catalog(app.state.catalog)
    for name, error in app.state.catalog.issues.items():
        logging.error("停用流程 %s %s", name, error)
    host, port = os.getenv("HLXC_HOST", "127.0.0.1"), int(os.getenv("HLXC_PORT", "8765"))
    print(f"管理后台 http://{'127.0.0.1' if host == '0.0.0.0' else host}:{port}  日志 {app_data() / 'logs'}", flush=True)
    uvicorn.run(
        app,
        host=host,
        port=port,
        access_log=False,
        log_config=None,
    )


if __name__ == "__main__":
    main()
