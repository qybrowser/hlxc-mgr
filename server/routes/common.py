from fastapi import HTTPException


def require(value, message="记录不存在", status=404):
    if not value:
        raise HTTPException(status, message)
    return value


def module_for(catalog, key, revision):
    m = require(catalog.modules.get(key), "流程未安装", 409)
    require(m.revision == revision, "流程版本已变更，请刷新", 409)
    return m
