"""Graphical entry point for the Windows distribution."""

import os
import sys
from pathlib import Path

from client.__main__ import main

if __name__ == "__main__":
    config = Path(sys.executable).with_name("server.txt")
    if config.is_file():
        os.environ.setdefault("HLXC_SERVER", config.read_text("utf-8-sig").strip())
    main()
