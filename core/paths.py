"""Per-user desktop storage. Server credentials stay in the server installation."""

import os
from pathlib import Path


def app_data():
    base = os.environ.get("APPDATA") or os.environ.get("XDG_DATA_HOME")
    return (Path(base) if base else Path.home() / ".local" / "share") / "hlxc_mgr"
