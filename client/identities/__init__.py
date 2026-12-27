from importlib import import_module


def identify(browser, platform):
    if platform not in ("boss", "pdd", "xiaohongshu", "douyin", "xianyu", "taobao"):
        browser.inspect("", None)
        return {"status": "unsupported"}
    adapter = import_module(f"{__name__}.{platform}")
    if platform == "douyin":
        identity = browser.inspect(adapter.ORIGIN, adapter.PROBE, path="/user/self")
    else:
        identity = browser.inspect(adapter.ORIGIN, adapter.PROBE)
    if not identity:
        return {"status": "waiting"}
    return {"status": "identified", "name": identity["name"], "external_id": identity["external_id"]}
