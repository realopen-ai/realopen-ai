"""Refuses requests that another website makes through the user's browser.

The app has no sign-in because it runs on the user's own computer, but every page
open in the browser can reach that computer too. CORS only stops such a page from
reading answers: it can still send a form, and it can open a WebSocket, which
would give it the sandbox terminal.

A page can also let its own name point to this computer (DNS rebinding). To the
browser it is then the same site as the app and may read everything, so the app
only answers to names that a stranger cannot point here.
"""

import ipaddress
from urllib.parse import urlsplit

from starlette.datastructures import Headers
from starlette.responses import JSONResponse

from app.config import settings

READ_ONLY = {"GET", "HEAD", "OPTIONS"}
# Sandbox previews run here: code from the model and from packages, not the app.
PREVIEW_PORTS = {6767, 6969}
# Names of home networks, and of tunnels that manage the addresses themselves.
OWN_NAMES = (
    *(".localhost", ".local", ".internal", ".lan", ".home", ".home.arpa", ".localdomain"),
    *(".ngrok.io", ".ngrok.app", ".ngrok.dev", ".ngrok-free.app", ".ngrok-free.dev"),
    *(".ts.net", ".trycloudflare.com"),
)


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


def _from_preview(origin: str) -> bool:
    try:
        return urlsplit(origin).port in PREVIEW_PORTS
    except ValueError:
        return False


def _is_known(host: str) -> bool:
    if "." not in host or host.endswith(OWN_NAMES):
        return True
    try:
        ipaddress.ip_address(host)
        return True  # nobody else's name
    except ValueError:
        pass
    return host in {_host(name) for name in (*settings.ALLOWED_HOSTS, *settings.CORS_ORIGINS)}


def to_unknown_name(headers: Headers) -> bool:
    return not all(_is_known(_host(headers.get(name, ""))) for name in ("host", "x-forwarded-host"))


def from_another_site(headers: Headers) -> bool:
    origin = headers.get("origin")
    # Only browsers send these two, and a page can change neither.
    if origin is None or headers.get("sec-fetch-site") in ("same-origin", "none"):
        return False
    if _from_preview(origin):
        return True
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
        if kind not in ("http", "websocket"):
            return await self.app(scope, receive, send)
        headers = Headers(scope=scope)
        if to_unknown_name(headers):
            detail = "The app does not know this address. Add its name to ALLOWED_HOSTS in .env."
        elif (kind == "websocket" or scope["method"] not in READ_ONLY) and from_another_site(
            headers
        ):
            detail = "This request came from another website."
        else:
            return await self.app(scope, receive, send)
        if kind == "websocket":
            await receive()  # websocket.connect
            return await send({"type": "websocket.close", "code": 1008})
        response = JSONResponse({"detail": detail}, 403)
        await response(scope, receive, send)
