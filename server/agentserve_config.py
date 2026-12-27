"""Where the 电商智能客服 (agentServe) service is and the administrator API Key it accepts.

Server-side only: executing PCs never see the key. Environment variables win over var/agentserve.env.
The key is created in agentServe's 系统设置 → API Key page.
"""

import os

from core.catalog import ROOT


def _file():
    values = {}
    try:
        with (ROOT / "var" / "agentserve.env").open(encoding="utf-8-sig") as config:
            for line in config:
                name, _, value = line.partition("=")
                values[name.strip()] = value.strip().strip(chr(34) + chr(39))
    except OSError:
        pass
    return values


def settings():
    """(base_url, api_key); either may be empty when the service is not configured."""
    stored = _file()
    url = os.environ.get("AGENTSERVE_URL") or stored.get("AGENTSERVE_URL") or ""
    key = os.environ.get("AGENTSERVE_API_KEY") or stored.get("AGENTSERVE_API_KEY") or ""
    return url.strip().rstrip("/"), key.strip()
