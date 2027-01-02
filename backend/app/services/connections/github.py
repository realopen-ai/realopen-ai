"""Signing in to GitHub with a short code.

GitHub does not let an app register itself, so the project has one registered app.
Its ID is public, and this way of signing in needs no secret: the user enters a
code at github.com, and the app asks until that is done.
"""

import time
from urllib.parse import urlsplit

HOST = "api.githubcopilot.com"
CLIENT_ID = "Iv23li5dA1x8KiVN38fm"
LOGIN = "https://github.com/login"
API = "https://api.github.com"
# Where the user chooses which repositories the app may read.
REPOSITORIES = "https://github.com/apps/realopen-ai/installations/new"
TIMEOUT_SECONDS = 20


class Declined(Exception):
    pass


class Expired(Exception):
    pass


def is_github(url: str) -> bool:
    return urlsplit(url).hostname == HOST


def _client():
    """What the library needs to renew the access."""
    from mcp.client.oauth import RegisteredClient

    return RegisteredClient(
        issuer=f"{LOGIN}/oauth", client_id=CLIENT_ID, token_endpoint_auth_method="none"
    )


def settings():
    from mcp.client.oauth import ServerSettings

    return ServerSettings(client=_client())


async def _ask(address: str, **values) -> dict:
    import httpx2

    async with httpx2.AsyncClient(timeout=TIMEOUT_SECONDS) as http:
        response = await http.post(
            address,
            data={"client_id": CLIENT_ID, **values},
            headers={"Accept": "application/json"},
        )
        response.raise_for_status()
        found = response.json()
        return found if isinstance(found, dict) else {}


async def start() -> dict:
    """The code for the user, and the one that the app asks with."""
    found = await _ask(f"{LOGIN}/device/code")
    return {
        "code": str(found["user_code"]),
        "device": str(found["device_code"]),
        "interval": max(int(found.get("interval", 5)), 1),
        "seconds": int(found.get("expires_in", 900)),
    }


async def look(device: str, interval: int) -> tuple[dict | None, int]:
    """The access once the user has entered the code, and how long to wait until then."""
    found = await _ask(
        f"{LOGIN}/oauth/access_token",
        device_code=device,
        grant_type="urn:ietf:params:oauth:grant-type:device_code",
    )
    if found.get("access_token"):
        return found, interval
    problem = found.get("error")
    if problem == "authorization_pending":
        return None, interval
    if problem == "slow_down":
        return None, max(int(found.get("interval", 0)), interval + 5)
    if problem == "access_denied":
        raise Declined
    if problem in ("expired_token", "incorrect_device_code", "bad_verification_code"):
        raise Expired
    raise ValueError(f"GitHub answered {str(problem)[:60]!r}")


async def keep(auth, found: dict) -> None:
    from mcp.client.oauth import AuthorizationServerMetadata, Tokens

    now = time.time()
    await auth.set_tokens(
        Tokens(
            access_token=found["access_token"],
            refresh_token=found.get("refresh_token"),
            issued_at=now,
            expires_at=now + int(found["expires_in"]) if found.get("expires_in") else None,
            authorization_server=AuthorizationServerMetadata(
                issuer=f"{LOGIN}/oauth", token_endpoint=f"{LOGIN}/oauth/access_token"
            ),
            client=_client(),
        )
    )


async def revoke(tokens) -> None:
    """GitHub offers this outside of what the library knows."""
    import httpx2

    values = [value for value in (tokens.access_token, tokens.refresh_token) if value]
    async with httpx2.AsyncClient(timeout=TIMEOUT_SECONDS) as http:
        response = await http.post(f"{API}/credentials/revoke", json={"credentials": values})
        response.raise_for_status()
