from datetime import datetime
from tempfile import SpooledTemporaryFile
from typing import Annotated
from urllib.parse import quote

from fastapi import Depends
from fastapi.responses import StreamingResponse
from starlette.background import BackgroundTask

from server.auth import actor
from server.exports.files import build
from server.record_pages import record_name
from server.routes.common import require


def register(app, db, catalog):
    @app.post("/api/records/{workflow}/export.zip")
    def export(workflow: str, device: Annotated[int, Depends(actor)]):
        require(workflow in db.outputs and workflow in catalog.modules)
        name = record_name(catalog.modules[workflow])
        filename = f"{name}_{datetime.now():%Y%m%d_%H%M%S}.zip"
        file = SpooledTemporaryFile(max_size=4 * 2**20)  # noqa: SIM115 - closed after streaming
        try:
            total = build(file, db, device, workflow)
            require(total, f"「{name}」暂无可导出的数据", 422)
            length = file.tell()
            file.seek(0)
        except BaseException:
            file.close()
            raise

        def chunks():
            with file:
                while chunk := file.read(128 * 1024):
                    yield chunk

        headers = {
            "Cache-Control": "private, no-store",
            "Content-Length": str(length),
            "Content-Disposition": "attachment; filename*=UTF-8''" + quote(filename, safe=""),
            "X-Content-Type-Options": "nosniff",
        }
        return StreamingResponse(
            chunks(), media_type="application/zip", headers=headers, background=BackgroundTask(file.close)
        )
