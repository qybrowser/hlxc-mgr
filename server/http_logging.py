import logging
import time

log = logging.getLogger(__name__)


async def log_requests(request, call_next):
    start = time.monotonic()
    status = 500
    try:
        response = await call_next(request)
        status = response.status_code
        return response
    except Exception:
        log.exception("接口执行异常")
        raise
    finally:
        if request.url.path.startswith("/api/"):
            route = getattr(request.scope.get("route"), "path", "/api/*")
            log.log(
                logging.WARNING if status >= 400 else logging.INFO,
                "%s %s status=%s %.0fms",
                request.method,
                route,
                status,
                (time.monotonic() - start) * 1000,
            )
