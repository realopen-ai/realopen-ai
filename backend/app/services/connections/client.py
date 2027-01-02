"""Talks to a connected service over MCP, the Model Context Protocol.

The library takes some memory, so it is imported on first use only. A service is
a stranger: how long it may take and how much it may send are both limited.
"""

import asyncio
import hashlib
import ipaddress
import json
import logging
import re
import socket
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

logger = logging.getLogger(__name__)

TIMEOUT_SECONDS = 30
CALL_SECONDS = 120
MAX_BYTES = 8 * 1024 * 1024
MAX_TOOL_CHARS = 64 * 1024
MAX_TOOLS = 500
MAX_PAGES = 50
DEFAULT_HEADER = "Authorization"

_TOOL_NAME = re.compile(r"[A-Za-z0-9_./-]{1,128}")
_HEADER_NAME = re.compile(r"[A-Za-z0-9!#$%&'*+.^_`|~-]{1,64}")
_KEY = re.compile(r"[\x20-\x7e]{1,8192}")
# Closed connection, timeout, internal error, unreadable and unexpected answers:
# the library uses these codes itself when no answer came.
_NO_ANSWER = {-32000, -32001, -32603, -32700, -32600}
# Set by the connection itself.
_RESERVED_HEADERS = {
    *("host", "connection", "content-length", "content-type", "content-encoding"),
    *("transfer-encoding", "accept", "accept-encoding", "upgrade", "te", "trailer"),
}

BAD_ADDRESS = "Enter the full address of the service, such as https://example.com/mcp."
PLAIN_HTTP = (
    "Use an https:// address. An http:// address only works on your own computer or network."
)
BAD_KEY = "This key contains characters that cannot be sent. Copy it again."
BAD_HEADER = "This header name cannot be used."
NEEDS_KEY = "This service needs a key."
SIGN_IN_AGAIN = "The access to this service has ended. Sign in again under Brain → Connections."
KEY_REFUSED = "The service refused this key."
NOT_ALLOWED = "Your sign-in does not allow this at the service."
UNREACHABLE = "The service did not answer. Check the address and your connection."
HAS_PROBLEM = "The service has a problem right now. Try again later."
NOT_MCP = "No MCP service was found at this address. Check it in the instructions of the service."
TOO_LARGE = "The service sent more data than the app accepts."


class ConnectionProblem(Exception):
    """Why a service could not be used, in words for the user."""

    # The last answer of the service, when there was one.
    status = 0


class Unanswered(ConnectionProblem):
    """The request was sent, but whether it was done is not known."""


def check_address(url: str) -> str:
    url = url.strip()
    try:
        parts = urlsplit(url)
        parts.port
    except ValueError as error:
        raise ConnectionProblem(BAD_ADDRESS) from error
    if (
        parts.scheme not in ("http", "https")
        or not parts.hostname
        # A name and password would be shown together with the address.
        or "@" in parts.netloc
        or re.search(r"[\s\\\x00-\x1f\x7f]", url)
    ):
        raise ConnectionProblem(BAD_ADDRESS)
    return urlunsplit(parts._replace(fragment=""))


def check_key(header: str, key: str | None) -> None:
    if not _HEADER_NAME.fullmatch(header) or (
        header.lower() in _RESERVED_HEADERS or header.lower().startswith("mcp-")
    ):
        raise ConnectionProblem(BAD_HEADER)
    if key is not None and not _KEY.fullmatch(key):
        raise ConnectionProblem(BAD_KEY)


def _is_own(address: str) -> bool:
    ip = ipaddress.ip_address(address.split("%")[0])
    return not (getattr(ip, "ipv4_mapped", None) or ip).is_global


async def _check_unencrypted(host: str, port: int) -> None:
    """Others on the way could read a key sent without encryption."""
    try:
        found = await asyncio.get_running_loop().getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except OSError as error:
        raise ConnectionProblem(UNREACHABLE) from error
    if not all(_is_own(item[4][0]) for item in found):
        raise ConnectionProblem(PLAIN_HTTP)


def _in_docker() -> bool:
    return Path("/.dockerenv").exists()


def reachable(url: str) -> tuple[str, dict[str, str]]:
    """Inside Docker, "localhost" is the container and not the user's computer."""
    parts = urlsplit(url)
    if parts.hostname not in ("localhost", "127.0.0.1", "::1") or not _in_docker():
        return url, {}
    port = f":{parts.port}" if parts.port else ""
    # The service only answers to the name that it knows.
    return urlunsplit(parts._replace(netloc=f"host.docker.internal{port}")), {"host": parts.netloc}


async def _limited(stream, seen: dict):
    received = 0
    async for chunk in stream:
        received += len(chunk)
        if received > MAX_BYTES:
            seen["too_large"] = True
            raise ValueError(TOO_LARGE)
        yield chunk


def _causes(error):
    yield error
    for inner in (*getattr(error, "exceptions", ()), error.__cause__):
        if inner is not None:
            yield from _causes(inner)


def _access_problem(seen: dict, error: BaseException) -> str | None:
    """Why the access of a sign-in was not enough, if that is what went wrong."""
    from mcp.client.oauth import AuthorizationRequiredError

    needed = [cause for cause in _causes(error) if isinstance(cause, AuthorizationRequiredError)]
    if seen.get("status") == 403 or any(x.reason == "insufficient_scope" for x in needed):
        return NOT_ALLOWED
    return SIGN_IN_AGAIN if needed or seen.get("status") == 401 else None


def _problem(seen: dict, key: str | None, error: BaseException) -> str:
    import httpx2
    from mcp.client.oauth import OAuthUnavailableError

    status = seen.get("status", 0)
    if seen.get("too_large"):
        return TOO_LARGE
    if status in (401, 403):
        return KEY_REFUSED if key else NEEDS_KEY
    if status == 429 or status >= 500:
        return HAS_PROBLEM
    if isinstance(error, TimeoutError) or any(
        isinstance(cause, (httpx2.TransportError, OAuthUnavailableError))
        for cause in _causes(error)
    ):
        return UNREACHABLE
    return NOT_MCP


@asynccontextmanager
async def connect(
    url: str, header: str, key: str | None, *, auth=None, seconds: float | None = None
):
    """An open session, with a key or with the *auth* of a sign-in.

    Failures inside become a ConnectionProblem.
    """
    seconds = seconds or TIMEOUT_SECONDS
    check_key(header, key)
    parts = urlsplit(check_address(url))
    address, headers = reachable(url)
    if parts.scheme == "http" and not headers:
        await _check_unencrypted(parts.hostname, parts.port or 80)

    import httpx2
    from httpx2 import AsyncByteStream
    from mcp import Client
    from mcp.client.streamable_http import streamable_http_client

    # These write whole addresses to the log, which can contain a key.
    for name in ("httpx2", "httpcore2", "mcp"):
        logging.getLogger(name).setLevel(logging.CRITICAL)

    seen: dict = {}

    class Limited(AsyncByteStream):
        def __init__(self, stream):
            self.stream = stream

        async def __aiter__(self):
            async for chunk in _limited(self.stream, seen):
                yield chunk

        async def aclose(self):
            await self.stream.aclose()

    async def check(response):
        # Only messages count, not the closing of a session after them.
        if response.request.method == "POST":
            seen["status"] = response.status_code
        # A few packed bytes can unpack to gigabytes, and none were asked for.
        if response.headers.get("content-encoding", "identity").lower() != "identity":
            seen["too_large"] = True
            raise ValueError(TOO_LARGE)
        response.stream = Limited(response.stream)

    if key:
        # Most services expect the word Bearer, and people copy it along.
        plain = re.sub(r"^bearer\s+", "", key, flags=re.IGNORECASE)
        headers[header] = f"Bearer {plain}" if header.lower() == "authorization" else key
    headers["accept-encoding"] = "identity"
    try:
        async with asyncio.timeout(seconds):
            async with (
                httpx2.AsyncClient(
                    headers=headers,
                    timeout=seconds,
                    event_hooks={"response": [check]},
                    auth=auth,
                ) as http,
                Client(
                    streamable_http_client(
                        address, http_client=http, keep_open_on_network_error=True
                    ),
                    cache=None,
                    # Would ask for every tool again, and fail an action that was done.
                    validate_tool_results=False,
                ) as client,
            ):
                yield client
    except ConnectionProblem:
        raise
    except Exception as error:
        refused = _access_problem(seen, error) if auth is not None else None
        problem = refused or _problem(seen, key, error)
        logger.warning(
            "Could not use the service at %s: %s (%s)",
            parts.hostname,
            problem,
            type(error).__name__,
        )
        raised = ConnectionProblem(problem)
        # Without access nothing was done, whatever was answered before.
        raised.status = 401 if refused else seen.get("status", 0)
        raise raised from None


def _fingerprint(definition: dict) -> str:
    text = json.dumps(definition, sort_keys=True, ensure_ascii=True)
    return hashlib.sha256(text.encode()).hexdigest()


def _describe(tool) -> dict | None:
    """What is kept of a tool, or None when it cannot be offered to a model."""
    if not _TOOL_NAME.fullmatch(tool.name):
        return None
    full = tool.model_dump(mode="json", by_alias=True, exclude_none=True)
    # Everything that says what the tool does. Any change to it asks the user again.
    definition = {
        name: full[name]
        for name in ("name", "title", "description", "inputSchema", "annotations")
        if name in full
    }
    if len(json.dumps(definition)) > MAX_TOOL_CHARS:
        return None
    hints = definition.get("annotations", {})
    return {
        "name": tool.name,
        "title": tool.title or hints.get("title") or tool.name,
        "description": tool.description or "",
        "parameters": definition.get("inputSchema", {}),
        "read_only": hints.get("readOnlyHint") is True,
        "fingerprint": _fingerprint(definition),
    }


async def read_tools(url: str, header: str, key: str | None, auth=None) -> tuple[list[dict], int]:
    """The tools of a service, and how many of them cannot be used."""
    async with connect(url, header, key, auth=auth) as client:
        if client.server_capabilities.tools is None:
            return [], 0
        tools: dict[str, dict] = {}
        skipped = 0
        cursor = None
        for _ in range(MAX_PAGES):
            page = await client.list_tools(cursor=cursor)
            for tool in page.tools:
                described = _describe(tool)
                if described is None or tool.name in tools or len(tools) >= MAX_TOOLS:
                    skipped += 1
                else:
                    tools[tool.name] = described
            cursor = page.next_cursor
            if not cursor or len(tools) >= MAX_TOOLS:
                break
        return list(tools.values()), skipped


def _text(result) -> str:
    """What a model can read of an answer."""
    parts = []
    for block in result.content:
        if block.type == "text":
            parts.append(block.text)
        elif block.type == "resource_link":
            parts.append(f"{block.title or block.name}: {block.uri}")
        elif block.type == "resource" and getattr(block.resource, "text", None) is not None:
            parts.append(block.resource.text)
        else:
            parts.append(f"[{block.type} left out: only text can be read]")
    if not parts and result.structured_content is not None:
        parts.append(json.dumps(result.structured_content, ensure_ascii=False))
    return "\n".join(parts)


async def call_tool(
    url: str, header: str, key: str | None, name: str, arguments: dict, auth=None
) -> tuple[bool, str]:
    """Run a tool once. Whether it succeeded, and what the service said."""
    sent = False
    try:
        async with connect(url, header, key, auth=auth, seconds=CALL_SECONDS) as session:
            from mcp.shared.exceptions import MCPError

            sent = True
            try:
                result = await session.call_tool(name, arguments)
            except MCPError as error:
                if error.code in _NO_ANSWER:
                    raise
                return False, error.message
            return not result.is_error, _text(result)
    except ConnectionProblem as problem:
        if sent and not 400 <= problem.status < 500:
            raise Unanswered(str(problem)) from None
        raise
