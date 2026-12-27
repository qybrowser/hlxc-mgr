"""In a source checkout, load just the SDK launch modules from the sibling repository."""

import os
from pathlib import Path

if not Path(__file__).with_name("launcher.py").exists():
    __path__.append(
        str(
            Path(os.getenv("HLXC_QIYUAN_ROOT", Path(__file__).resolve().parents[4] / "qiyuanbrowser")) / "sdk"
        )
    )
