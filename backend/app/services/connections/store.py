"""The services the user connected, and what each of their tools may do.

A tool runs without a question only when the user allowed exactly its current
definition: that choice is kept by the approvals, under a key that changes with
the definition. Keys and the part of an address after "?", where some services
expect their key, are kept as secrets and never sent to the page.
"""

import json
import uuid
from datetime import datetime, timedelta, timezone
from urllib.parse import urlsplit, urlunsplit

from sqlalchemy import select

from app.db.models import Connection
from app.db.session import async_session_factory
from app.services import approvals
from app.services.approvals import Approval, visible
from app.services.connections import client, github, sign_in
from app.services.connections.client import ConnectionProblem
from app.services.secrets import clear_secret, get_secret, set_secret

SECRETS = "connections"
NOT_SAVED = "Could not store the credential"
# A service may change its tools at any time, so they are looked at again before
# a call when the last look is older than this.
FRESH = timedelta(minutes=10)


class ToolsChanged(Exception):
    """The user decided on a definition that is no longer the current one."""


def approval(row: Connection, tool: dict) -> Approval:
    key = json.dumps(["connection", str(row.id), tool["name"], tool["fingerprint"]])
    return Approval(row.name, tool["title"], key)


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _full_address(row: Connection) -> str:
    query = get_secret(SECRETS, f"{row.id}-query") or ""
    return urlunsplit(urlsplit(row.url)._replace(query=query))


async def _allowed() -> set[str]:
    return {item["id"] for item in await approvals.list_always()}


def _view(row: Connection, allowed: set[str]) -> dict:
    def permission(tool):
        if tool.get("off"):
            return "off"
        return "allowed" if approvals.ident(approval(row, tool)) in allowed else "ask"

    return {
        "id": str(row.id),
        "name": row.name,
        "url": row.url + ("?…" if get_secret(SECRETS, f"{row.id}-query") else ""),
        "key_header": row.key_header,
        "has_key": get_secret(SECRETS, f"{row.id}-key") is not None,
        "signed_in": sign_in.current(row.id) is not None,
        # What the app may read is chosen there, and not by signing in.
        "repositories_url": github.REPOSITORIES
        if sign_in.current(row.id) and github.is_github(row.url)
        else None,
        "access_ended": row.error == client.SIGN_IN_AGAIN,
        "enabled": row.enabled,
        "error": row.error,
        "checked_at": row.checked_at.isoformat() + "Z",
        "skipped_tools": row.skipped_tools,
        "tools": [
            {
                "id": tool["fingerprint"],
                "name": tool["name"],
                "title": visible(tool["title"]),
                "description": visible(tool["description"]),
                "read_only": tool["read_only"],
                "changed": bool(tool.get("changed")),
                "permission": permission(tool),
            }
            for tool in row.tools
        ],
    }


async def list_all() -> list[dict]:
    allowed = await _allowed()
    async with async_session_factory() as db:
        rows = await db.scalars(select(Connection).order_by(Connection.created_at, Connection.id))
        return [_view(row, allowed) for row in rows]


async def _get(db, ident: uuid.UUID, **options) -> Connection:
    row = await db.get(Connection, ident, **options)
    if row is None:
        raise LookupError
    return row


async def add(name: str, url: str, header: str, key: str | None) -> dict:
    """Connects first: only a service that answers is kept.

    When it asks for a sign-in that the app can do, the site of it is returned.
    """
    url = client.check_address(url)
    try:
        tools, skipped = await client.read_tools(url, header, key)
    except ConnectionProblem as problem:
        if key is None and problem.status in (401, 403, 429) and (site := await sign_in.offered(url)):
            return {"sign_in": site}
        raise
    return await _save(name, url, header, key, tools, skipped)


async def _save(name, url, header, key, tools, skipped, item=None) -> dict:
    parts = urlsplit(url)
    row = Connection(
        id=uuid.uuid4(),
        name=name,
        url=urlunsplit(parts._replace(query="")),
        key_header=header,
        enabled=True,
        tools=tools,
        skipped_tools=skipped,
        checked_at=_now(),
        created_at=_now(),
    )
    try:
        for field, value in (("key", key), ("query", parts.query)):
            if value and not set_secret(SECRETS, f"{row.id}-{field}", value):
                raise ConnectionProblem(NOT_SAVED)
        if item and not await sign_in.use(row.id, item):
            raise ConnectionProblem(NOT_SAVED)
        view = _view(row, set())
        async with async_session_factory.begin() as db:
            db.add(row)
    except BaseException:
        _forget_secrets(row.id)
        raise
    return view


def _forget_secrets(ident: uuid.UUID) -> None:
    for field in ("key", "query", "sign-in"):
        clear_secret(SECRETS, f"{ident}-{field}")


async def start_sign_in(name: str, url: str, origin: str, language: str) -> sign_in.SignIn:
    return await sign_in.start(url, origin, language, name, None)


async def start_sign_in_again(
    ident: uuid.UUID, origin: str, language: str
) -> sign_in.SignIn:
    async with async_session_factory() as db:
        row = await _get(db, ident)
        address, name = _full_address(row), row.name
    return await sign_in.start(address, origin, language, name, ident)


async def finish_sign_in(item: sign_in.SignIn, browser: str, issuer_hash: str, query: str) -> None:
    await _finish(item, lambda: sign_in.finish(item, browser, issuer_hash, query))


async def follow_sign_in(item: sign_in.SignIn) -> None:
    """With a code nobody comes back, so the service is asked while the page waits."""
    if item.result or item.error or item.busy:
        return
    try:
        found = await sign_in.look(item)
    except ConnectionProblem as problem:
        item.error = str(problem)
        return
    if found:
        await _finish(item, lambda: sign_in.keep(item, found))


async def _finish(item: sign_in.SignIn, get_access) -> None:
    """Use the access only after the service has answered with it."""
    if item.result or item.error or item.busy:
        return  # the page of the answer was loaded again
    item.busy = True
    try:
        await get_access()
        access = sign_in.unsaved_auth(item)
        tools, skipped = await client.read_tools(item.url, client.DEFAULT_HEADER, None, access)
        sign_in.find(item.id)  # the user may have stopped it meanwhile
        if item.connection is None:
            item.result = await _save(
                item.name, item.url, client.DEFAULT_HEADER, None, tools, skipped, item
            )
            return
        ident = item.connection
        async with async_session_factory() as db:
            await _get(db, ident)  # it may have been removed meanwhile
        if not await sign_in.use(ident, item):
            raise ConnectionProblem(NOT_SAVED)
        clear_secret(SECRETS, f"{ident}-key")
        item.result = await _keep_tools(ident, tools, skipped, key_header=client.DEFAULT_HEADER)
    except ConnectionProblem as problem:
        item.error = str(problem)
    except LookupError:
        item.error = sign_in.EXPIRED
    except BaseException:
        item.error = sign_in.FAILED
        raise
    finally:
        item.busy = False
        used = item.connection and sign_in.current(item.connection) == item.id
        if not item.result and not used:
            await sign_in.discard(item)


async def _keep_tools(ident: uuid.UUID, tools: list[dict], skipped: int, **changes) -> dict:
    """Replace the tools, but not the user's choices for the ones that stayed the same."""
    allowed = await _allowed()
    outdated = []
    async with async_session_factory.begin() as db:
        row = await _get(db, ident, with_for_update=True)
        before = {tool["name"]: tool for tool in row.tools}
        current = {tool["name"]: tool["fingerprint"] for tool in tools}
        for tool in tools:
            old = before.get(tool["name"])
            if old is None:
                continue
            same = old["fingerprint"] == tool["fingerprint"]
            was_allowed = approvals.ident(approval(row, old)) in allowed
            tool["off"] = bool(old.get("off"))
            tool["changed"] = not tool["off"] and (
                bool(old.get("changed")) or (was_allowed and not same)
            )
        for old in row.tools:
            if current.get(old["name"]) != old["fingerprint"]:
                outdated.append(approvals.ident(approval(row, old)))
        row.tools, row.skipped_tools = tools, skipped
        row.error, row.checked_at = None, _now()
        for name, value in changes.items():
            setattr(row, name, value)
        view = _view(row, allowed)
    for old in outdated:
        await approvals.forget_always(old)
    return view


async def _note_problem(ident: uuid.UUID, problem: ConnectionProblem) -> dict:
    async with async_session_factory.begin() as db:
        row = await _get(db, ident, with_for_update=True)
        row.error, row.checked_at = str(problem), _now()
        return _view(row, await _allowed())


async def check(ident: uuid.UUID) -> dict:
    """Ask the service for its tools again. A failure is kept to show it."""
    async with async_session_factory() as db:
        row = await _get(db, ident)
        address, header = _full_address(row), row.key_header
    try:
        tools, skipped = await client.read_tools(
            address, header, get_secret(SECRETS, f"{ident}-key"), sign_in.auth(ident, address)
        )
    except ConnectionProblem as problem:
        return await _note_problem(ident, problem)
    return await _keep_tools(ident, tools, skipped)


async def change_key(ident: uuid.UUID, header: str, key: str | None) -> dict:
    """Tried first: the old key stays when the new one does not work."""
    async with async_session_factory() as db:
        address = _full_address(await _get(db, ident))
    tools, skipped = await client.read_tools(address, header, key)
    field = f"{ident}-key"
    if key is None:
        clear_secret(SECRETS, field)
    elif not set_secret(SECRETS, field, key):
        raise ConnectionProblem(NOT_SAVED)
    await sign_in.end(ident, address)
    return await _keep_tools(ident, tools, skipped, key_header=header)


async def update(ident: uuid.UUID, changes: dict) -> dict:
    async with async_session_factory.begin() as db:
        row = await _get(db, ident, with_for_update=True)
        for name, value in changes.items():
            setattr(row, name, value)
        return _view(row, await _allowed())


async def set_permission(ident: uuid.UUID, tool_ids: list[str], permission: str) -> dict:
    """Decide on tools by their exact definition, as the page showed it."""
    chosen = set(tool_ids)
    async with async_session_factory.begin() as db:
        row = await _get(db, ident, with_for_update=True)
        if not chosen <= {tool["fingerprint"] for tool in row.tools}:
            raise ToolsChanged
        decided = [approval(row, tool) for tool in row.tools if tool["fingerprint"] in chosen]
        # Before the change is saved, so that a failure never leaves too much allowed.
        for item in decided:
            if permission == "allowed":
                await approvals.allow(item)
            else:
                await approvals.forget_always(approvals.ident(item))
        row.tools = [
            {**tool, "off": permission == "off", "changed": False}
            if tool["fingerprint"] in chosen
            else tool
            for tool in row.tools
        ]
        return _view(row, await _allowed())


async def remove(ident: uuid.UUID) -> None:
    async with async_session_factory.begin() as db:
        row = await _get(db, ident, with_for_update=True)
        for tool in row.tools:
            await approvals.forget_always(approvals.ident(approval(row, tool)))
        address = _full_address(row)
        await db.delete(row)
    await sign_in.end(ident, address)
    _forget_secrets(ident)


async def usable(*, allowed_only: bool) -> list[tuple[Connection, dict]]:
    """The tools a request may use, each with its service."""
    async with async_session_factory() as db:
        rows = list(
            await db.scalars(
                select(Connection)
                .where(Connection.enabled.is_(True))
                .order_by(Connection.created_at, Connection.id)
            )
        )
    found = [(row, tool) for row in rows for tool in row.tools if not tool.get("off")]
    if allowed_only and found:
        allowed = await _allowed()
        found = [pair for pair in found if approvals.ident(approval(*pair)) in allowed]
    return found


async def _current(ident: uuid.UUID, fingerprint: str) -> tuple[Connection, dict]:
    async with async_session_factory() as db:
        row = await db.get(Connection, ident)
    if row is not None and row.enabled:
        for tool in row.tools:
            if tool["fingerprint"] == fingerprint and not tool.get("off"):
                return row, tool
    raise ToolsChanged


async def call(ident: uuid.UUID, fingerprint: str, arguments: dict) -> tuple[bool, str]:
    """Run exactly the tool that was offered, as long as it still is the same."""
    row, tool = await _current(ident, fingerprint)
    if _now() - row.checked_at > FRESH:
        checked = await check(ident)
        if checked["error"]:
            raise ConnectionProblem(checked["error"])
        row, tool = await _current(ident, fingerprint)
    address = _full_address(row)
    try:
        return await client.call_tool(
            address,
            row.key_header,
            get_secret(SECRETS, f"{ident}-key"),
            tool["name"],
            arguments,
            sign_in.auth(ident, address),
        )
    except ConnectionProblem as problem:
        if str(problem) == client.SIGN_IN_AGAIN:
            await _note_problem(ident, problem)
        raise
