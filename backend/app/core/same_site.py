"""Refuses requests that another website makes through the user's browser.

The app has no sign-in because it runs on the user's own computer, but every page
open in the browser can reach that computer too. CORS only stops such a page from
reading answers: it can still send a form, and it can open a WebSocket, which
would give it the sandbox terminal.
"""

import ipaddress
from urllib.parse import urlsplit

from starlette.datastructures import Headers
from starlette.responses import JSONResponse

from app.config import settings

READ_ONLY = {"GET", "HEAD", "OPTIONS"}


def _host(address: str) -> str:
    """Host name without port; all names of this computer are one."""
    try:
        host = (urlsplit(address if "//" in address else f"//{address}").hostname or "").rstrip(".")
    except ValueError:
        return ""
    try:
        if host.endswith(".localhost") or ipaddress.ip_address(host).is_loopback:
            return "localhost"
    except ValueError:  # a name, not an address
        pass
    return host


def from_another_site(headers: Headers) -> bool:
    origin = headers.get("origin")
    # Only browsers send these two, and a page can change neither.
    if origin is None or headers.get("sec-fetch-site") in ("same-origin", "none"):
        return False
    if origin in settings.CORS_ORIGINS:
        return False
    # A reverse proxy may put its own name in Host.
    own = {_host(headers.get("host", "")), _host(headers.get("x-forwarded-host", ""))}
    return _host(origin) not in own - {""}


class SameSiteMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        kind = scope["type"]
        checked = kind == "websocket" or (kind == "http" and scope["method"] not in READ_ONLY)
        if not checked or not from_another_site(Headers(scope=scope)):
            return await self.app(scope, receive, send)
        if kind == "websocket":
            await receive()  # websocket.connect
            return await send({"type": "websocket.close", "code": 1008})
        response = JSONResponse({"detail": "This request came from another website."}, 403)
        await response(scope, receive, send)
