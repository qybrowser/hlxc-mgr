"""Browser-only transport for the same Redis-backed server login."""

from fastapi import Request, Response


def cookie_name(request: Request):
    return f"hlxc_admin_{request.url.port or (443 if request.url.scheme == 'https' else 80)}"


def credential(request: Request):
    header = request.headers.get("authorization")
    if header is not None:
        return header
    # A browser does not add this custom header to cross-site form submissions.
    mode = request.headers.get("x-hlxc-web")
    if not mode or request.headers.get("sec-fetch-site", "same-origin") != "same-origin":
        return ""
    token = request.cookies.get(cookie_name(request), "")
    bootstrap = mode == "restore" and request.method == "GET" and request.url.path == "/api/state"
    # A stale tab cannot issue commands as a newly signed-in administrator.
    if bootstrap or mode == "server." + token.partition(".")[0]:
        return "Bearer " + token
    return ""


def remember(request: Request, response: Response, token: str):
    response.set_cookie(
        cookie_name(request), token, max_age=365 * 86400, path="/api/",
        httponly=True, secure=request.url.scheme == "https", samesite="strict",
    )


def clear(request: Request, response: Response):
    if "authorization" not in request.headers:
        response.delete_cookie(cookie_name(request), path="/api/", httponly=True,
                               secure=request.url.scheme == "https", samesite="strict")
