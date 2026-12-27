"""Worker side of long-running and stoppable runs.

The client runs each worker in its own temporary folder (the worker's current directory).
It creates STOP there when a person stops the run, and reads progress.json on every heartbeat
to show the run's live state (for example, whether the shop is online) in the workbench.
"""

import json
import os
import time
from pathlib import Path

STOP_FILE = "STOP"
PROGRESS_FILE = "progress.json"


def stopping(folder=None) -> bool:
    return (Path(folder or ".") / STOP_FILE).exists()


def wait(seconds: float, folder=None) -> bool:
    """Sleep up to `seconds`; return True as soon as a stop is requested."""
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if stopping(folder):
            return True
        time.sleep(min(0.5, max(0.0, deadline - time.monotonic())))
    return stopping(folder)


def report(online: bool | None, message: str, folder=None):
    """Publish the run's live state. `online` is False while the account needs a person (login, slider)."""
    path = Path(folder or ".") / PROGRESS_FILE
    part = path.with_suffix(".part")
    part.write_text(json.dumps({"online": online, "message": message[:200]}, ensure_ascii=False), "utf-8")
    os.replace(part, path)


def read_progress(folder):
    try:
        data = json.loads((Path(folder) / PROGRESS_FILE).read_text("utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    online = data.get("online")
    return {
        "online": online if isinstance(online, bool) else None,
        "message": str(data.get("message") or "")[:200],
    }
