"""Windows shell identity, shared by source and packaged desktop launches."""

import ctypes
import sys
from pathlib import Path


def prepare_taskbar():
    if sys.platform == "win32":
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("HLXC.Operations.Workbench")


def set_window_icon(window):
    if sys.platform == "win32":
        from System.Drawing import Icon

        path = Path(__file__).with_name("workbench.ico")
        window.native.Icon = Icon(str(path))
        window.native.ShowIcon = True
