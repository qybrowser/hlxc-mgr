"""UTF-8 application logs, split on date or size with a seven day retention."""

import logging
import re
import sys
import threading
from datetime import date, datetime, timedelta

from .paths import app_data


def redact(value):
    value = re.sub(r"(?i)\b(?:https?|socks5|mysql(?:\+pymysql)?|rediss?)://[^\s'\"<>]+", "[URL]", value)
    value = re.sub(r"(?i)\bBearer\s+\S+", "Bearer ***", value)
    value = re.sub(
        r"""(?i)(\b(?:token|app_secret|password|lease|x-run-key|authorization|cookie)['"]?\s*[:=]\s*['"]?)[^'"\s,;]+""",
        r"\1***",
        value,
    )
    return re.sub(r"\b\d+\.[0-9a-f]{64}\b", "***", value)


class AppLog(logging.Handler):
    def __init__(self, directory, role, limit=5 * 1024 * 1024, today=date.today):
        super().__init__()
        directory.mkdir(parents=True, exist_ok=True)
        self.path = directory / f"{role}.log"
        self.limit = limit
        self.today = today
        self.cleaned = None
        self.setFormatter(
            logging.Formatter("%(asctime)s [%(levelname)s] [%(name)s] %(message)s", "%Y-%m-%d %H:%M:%S")
        )

    def emit(self, record):
        try:
            current = self.today()
            path = self.path
            data = (redact(self.format(record)) + "\n").encode("utf-8", "replace")
            if path.exists():
                stat = path.stat()
                day = datetime.fromtimestamp(stat.st_mtime).date()
                if stat.st_size and (day != current or stat.st_size + len(data) > self.limit):
                    index = 1
                    archive = path.with_name(f"{path.stem}_{day}_{index}.log")
                    while archive.exists():
                        index += 1
                        archive = path.with_name(f"{path.stem}_{day}_{index}.log")
                    path.rename(archive)
            if self.cleaned != current:
                for candidate in path.parent.glob(f"{path.stem}_*.log"):
                    match = re.fullmatch(rf"{path.stem}_(\d{{4}}-\d\d-\d\d)_\d+\.log", candidate.name)
                    if match and match[1] < (current - timedelta(days=6)).isoformat():
                        candidate.unlink(missing_ok=True)
                self.cleaned = current
            with path.open("ab") as handle:
                handle.write(data)
        except Exception:
            self.handleError(record)


def log_catalog(catalog):
    for key, module in catalog.modules.items():
        logging.info("已加载流程 %s v%s revision=%s", key, module.spec.version, module.revision[:12])


def setup(role):
    root = logging.getLogger()
    handler = AppLog(app_data() / "logs", role)
    root.handlers[:] = [handler]
    root.setLevel(logging.INFO)
    for name in ("uvicorn", "uvicorn.error", "uvicorn.access"):
        logger = logging.getLogger(name)
        logger.handlers.clear()
        logger.propagate = True
    logging.getLogger("httpx").setLevel(logging.WARNING)
    logging.captureWarnings(True)

    def failed(kind, value, tb):
        root.critical("未处理异常", exc_info=(kind, value, tb))

    sys.excepthook = failed
    threading.excepthook = lambda args: failed(args.exc_type, args.exc_value, args.exc_traceback)
    root.info("%s 启动", role)
    return handler.path
