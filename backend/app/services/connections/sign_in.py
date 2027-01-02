"""Signing in to a service through the browser, instead of with a key.

The library does the exchange with the service (OAuth 2.1 with PKCE) and renews
the access. Here is what belongs to the app: who started a sign-in, which browser
may finish it, and where the access is kept.

Each sign-in gets a folder of its own next to the keys. A connection points to the
folder of its latest one, so that a sign-in that fails or is left open changes
nothing. Like the keys, these folders are not part of backups.
"""

import asyncio
import logging
import secrets as random
import shutil
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

from app.services import secrets
from app.services.connections.client import ConnectionProblem, check_address, reachable
from app.services.safe_paths import confined_path

logger = logging.getLogger(__name__)

SCOPE = "connections"
APP_NAME = "RealOpen-AI"
PATH = "/api/connections/sign-in"
LIFETIME_SECONDS = 600
REVOKE_SECONDS = 10
MAX_OPEN = 20
_USER = "local"

OWN_COMPUTER_ONLY = (
    "Signing in only works in a browser on the computer that runs the app. Open the app there."
)
NO_SIGN_IN = "This app cannot sign in to this service. Use a key instead."
NOT_ANSWERED = "The sign-in page of the service did not answer. Try again later."
DECLINED = "The service did not give access. Sign in again if this was a mistake."
FAILED = "The sign-in did not work. Start it again."
EXPIRED = "This sign-in is no longer open. Start it again."


@dataclass
class SignIn:
    """One sign-in, from the click until the page has shown how it ended."""

    id: str
    url: str
    origin: str
    browser: str  # only the browser with this value may finish it
    name: str
    connection: uuid.UUID | None
    language: str
    until: float
    address: str = ""
    state: str = ""
    site: str = ""
    error: str | None = None
    result: dict | None = None
    busy: bool = False


# In memory: after a restart the user starts again.
_open: dict[str, SignIn] = {}


def _folders() -> Path:
    return confined_path(secrets._state_dir(), Path("tool_secrets") / f"{SCOPE}-sign-in")


def _folder(ident: str) -> Path:
    return confined_path(_folders(), Path(ident))


def current(connection) -> str | None:
    """The sign-in that a connection uses."""
    return secrets.get_secret(SCOPE, f"{connection}-sign-in")


def _app(ident: str | None, origin: str | None = None):
    from mcp.client.oauth import FileOAuthStore, InMemoryOAuthStore, OAuthApp

    for name in ("httpx2", "httpcore2", "mcp"):  # these log whole addresses
        logging.getLogger(name).setLevel(logging.CRITICAL)
    return OAuthApp(
        APP_NAME,
        store=FileOAuthStore(_folder(ident), encryption_key=None)
        if ident
        else InMemoryOAuthStore(),
        redirect_uri=f"{origin}{PATH}/{{issuer_hash}}/callback" if origin else None,
    )


def auth(connection, url: str):
    """What adds the access to requests, or None without a sign-in."""
    ident = current(connection)
    return _app(ident).auth(reachable(url)[0], user_id=_USER) if ident else None


def check_origin(origin: str) -> str:
    """Most services only send the answer to the user's own computer."""
    try:
        parts = urlsplit(origin)
        parts.port
    except ValueError as error:
        raise ConnectionProblem(OWN_COMPUTER_ONLY) from error
    if parts.scheme != "http" or parts.hostname not in ("localhost", "127.0.0.1", "::1"):
        raise ConnectionProblem(OWN_COMPUTER_ONLY)
    return f"http://{parts.netloc.rpartition('@')[2]}"


def _problem(error: Exception) -> ConnectionProblem:
    from mcp.client.oauth import AuthorizationFailedError, OAuthUnavailableError

    if isinstance(error, (OAuthUnavailableError, TimeoutError)):
        return ConnectionProblem(NOT_ANSWERED)
    if isinstance(error, AuthorizationFailedError):
        return ConnectionProblem(DECLINED if error.reason == "access_denied" else FAILED)
    return ConnectionProblem(NO_SIGN_IN)


async def offered(url: str) -> str | None:
    """The site where the user signs in, when this app can register itself there."""
    from mcp.client.oauth import OAuthError

    try:
        async with asyncio.timeout(30):
            found = await _app(None).auth(reachable(url)[0], user_id=_USER).discover()
    except (OAuthError, TimeoutError):
        return None
    server = found.authorization_server
    # Without other fields the library has only guessed the addresses.
    published = bool(server.model_extra)
    if not (published and server.registration_endpoint and server.authorization_endpoint):
        return None
    return urlsplit(server.authorization_endpoint).hostname


def _forget(ident: str) -> None:
    shutil.rmtree(_folder(ident), ignore_errors=True)


def _tidy() -> None:
    """Drop what was left open. Folders in use are named by a connection."""
    for item in [item for item in _open.values() if item.until < time.time() and not item.busy]:
        del _open[item.id]
    used = {*_open}
    keys = confined_path(secrets._state_dir(), Path("tool_secrets") / SCOPE)
    for file in keys.glob("*-sign-in"):
        used.add(file.read_text(encoding="utf-8").strip())
    if _folders().is_dir():
        for folder in _folders().iterdir():
            if folder.name not in used:
                shutil.rmtree(folder, ignore_errors=True)


async def start(
    url: str, origin: str, language: str, name: str, connection: uuid.UUID | None
) -> SignIn:
    from mcp.client.oauth import OAuthError

    origin, url = check_origin(origin), check_address(url)
    _tidy()
    if len(_open) >= MAX_OPEN:
        raise ConnectionProblem(FAILED)
    item = SignIn(
        id=random.token_hex(16),
        url=url,
        origin=origin,
        browser=random.token_urlsafe(32),
        name=name,
        connection=connection,
        language=language,
        until=time.time() + LIFETIME_SECONDS,
    )
    _open[item.id] = item
    try:
        async with asyncio.timeout(60):
            request = await (
                _app(item.id, origin)
                .auth(reachable(url)[0], user_id=_USER)
                .start_authorization(session_id=item.browser)
            )
    except (OAuthError, TimeoutError) as error:
        logger.warning("Could not start a sign-in: %s", getattr(error, "reason", "timeout"))
        drop(item.id)
        raise _problem(error) from None
    except BaseException:
        drop(item.id)
        raise
    item.address, item.state = request.url, request.state
    item.site = urlsplit(request.url).hostname or ""
    return item


def find(ident: str) -> SignIn:
    item = _open.get(ident)
    if item is None or item.until < time.time():
        raise LookupError
    return item


def find_answered(state: str) -> SignIn:
    for item in _open.values():
        if item.state and random.compare_digest(item.state.encode(), state.encode()):
            return find(item.id)
    raise LookupError


def drop(ident: str) -> None:
    """Forget a sign-in. Access that a connection uses stays."""
    item = _open.pop(ident, None)
    if item and not item.result and not item.busy:
        _forget(ident)


async def discard(item: SignIn) -> None:
    """Give back access that no connection will use."""
    await _end(item.id, item.url)


async def finish(item: SignIn, browser: str, issuer_hash: str, query: str) -> None:
    """Get the access with the answer that the browser brought."""
    from mcp.client.oauth import OAuthError

    if not random.compare_digest(item.browser.encode(), browser.encode()):
        raise ConnectionProblem(FAILED)
    address = f"{item.origin}{PATH}/{issuer_hash}/callback?{query}"
    try:
        async with asyncio.timeout(60):
            await _app(item.id, item.origin).finish_authorization(
                address, user_id=_USER, session_id=browser
            )
    except (OAuthError, TimeoutError) as error:
        logger.warning("A sign-in failed: %s", getattr(error, "reason", "timeout"))
        raise _problem(error) from None


def unsaved_auth(item: SignIn):
    """The access of a sign-in that no connection uses yet."""
    return _app(item.id).auth(reachable(item.url)[0], user_id=_USER)


async def use(connection, item: SignIn) -> bool:
    """Let a connection use this sign-in, in place of an earlier one."""
    before = current(connection)
    if not secrets.set_secret(SCOPE, f"{connection}-sign-in", item.id):
        return False
    if before and before != item.id:
        await _end(before, item.url)
    return True


async def end(connection, url: str) -> None:
    """Delete the access of a connection, also at the service when it allows that."""
    ident = current(connection)
    if ident:
        secrets.clear_secret(SCOPE, f"{connection}-sign-in")
        await _end(ident, url)


async def _end(ident: str, url: str) -> None:
    try:
        async with asyncio.timeout(REVOKE_SECONDS):
            await _app(ident).auth(reachable(url)[0], user_id=_USER).delete_tokens()
    except Exception as error:  # deleted here in any case
        logger.warning("A service could not be told about the end: %s", type(error).__name__)
    finally:
        _forget(ident)
