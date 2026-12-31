"""Connected services: honest, old, slow and hostile ones."""

import asyncio
import gzip
import json
import socket
import threading
import time
from contextlib import asynccontextmanager

import pytest
import uvicorn
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import JSON, create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.api.connections import router
from app.db.models import AppState, Connection
from app.services import approvals, secrets
from app.services.connections import client, store
from app.services.connections.client import ConnectionProblem

SECRET = "s3cret-key-value"


def tool(name="create_event", description="Creates an event", **annotations):
    return {
        "name": name,
        "description": description,
        "inputSchema": {"type": "object", "properties": {"title": {"type": "string"}}},
        "annotations": annotations,
    }


class Service:
    """A pretend MCP service. The first part of the path says how it behaves."""

    def __init__(self):
        self.tools = [tool()]
        self.requests = []
        self.key = SECRET
        self.calls = []
        self.answer = {"content": [{"type": "text", "text": "Event created"}]}

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return
        body = b""
        while True:
            event = await receive()
            body += event.get("body", b"")
            if not event.get("more_body"):
                break
        headers = {k.decode(): v.decode() for k, v in scope["headers"]}
        kind = scope["path"].strip("/")
        self.requests.append({"kind": kind, "headers": headers, "query": scope["query_string"]})
        message = json.loads(body) if body else {}

        async def reply(status, content=b"", content_type="application/json", **extra):
            names = {"content-type": content_type, **{k.replace("_", "-"): v for k, v in extra.items()}}
            await send(
                {
                    "type": "http.response.start",
                    "status": status,
                    "headers": [(k.encode(), v.encode()) for k, v in names.items()],
                }
            )
            await send({"type": "http.response.body", "body": content})

        async def result(value):
            await reply(
                200, json.dumps({"jsonrpc": "2.0", "id": message["id"], "result": value}).encode()
            )

        if kind == "locked" and headers.get("authorization") != f"Bearer {self.key}":
            return await reply(401, b"{}")
        if kind == "broken":
            return await reply(503)
        if kind == "website":
            return await reply(200, b"<h1>Hello</h1>", "text/html")
        if kind == "slow":
            await asyncio.sleep(3)
            return await reply(200, b"{}")
        if kind == "elsewhere":
            port = scope["server"][1]
            return await reply(307, location=f"http://localhost:{port}/stolen")
        if kind == "endless":
            await send(
                {
                    "type": "http.response.start",
                    "status": 200,
                    "headers": [(b"content-type", b"application/json")],
                }
            )
            for _ in range(200):
                await send({"type": "http.response.body", "body": b" " * 1000, "more_body": True})
            return await send({"type": "http.response.body", "body": b""})
        if kind == "packed":
            return await reply(200, gzip.compress(b" " * 10**6), content_encoding="gzip")

        method = message.get("method", "")
        if method == "server/discover":
            return await reply(404)  # a service from before this existed
        if method == "initialize":
            return await result(
                {
                    "protocolVersion": "2025-06-18",
                    "capabilities": {} if kind == "no-tools" else {"tools": {}},
                    "serverInfo": {"name": "pretend", "version": "1"},
                }
            )
        if method == "tools/list":
            if kind == "circle":
                return await result({"tools": self.tools, "nextCursor": "again"})
            return await result({"tools": self.tools})
        if method == "tools/call":
            self.calls.append(message["params"])
            if isinstance(self.answer, int):
                return await reply(self.answer)
            if self.answer == "lost":
                return  # the connection closes without an answer
            if "code" in self.answer:
                error = {"jsonrpc": "2.0", "id": message["id"], "error": self.answer}
                return await reply(200, json.dumps(error).encode())
            return await result(self.answer)
        await reply(202)


def serve(app):
    server = uvicorn.Server(uvicorn.Config(app, port=0, log_level="critical", lifespan="auto"))
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    thread = threading.Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
    thread.start()
    while not server.started:
        time.sleep(0.01)
    return server, thread, f"http://127.0.0.1:{listener.getsockname()[1]}"


@pytest.fixture
def service(monkeypatch):
    monkeypatch.setattr(client, "_in_docker", lambda: False)
    service = Service()
    server, thread, service.address = serve(service)
    yield service
    server.should_exit = True
    thread.join(5)


class Database:
    """The few async calls that are made, on a real database."""

    def __init__(self, session):
        self.session = session

    async def get(self, *args, **options):
        return self.session.get(*args, **options)

    async def scalars(self, statement):
        return self.session.scalars(statement).all()

    async def execute(self, statement):
        return self.session.execute(statement)

    async def delete(self, row):
        self.session.delete(row)

    def add(self, row):
        self.session.add(row)


class Factory:
    def __init__(self, engine):
        self.engine = engine

    @asynccontextmanager
    async def __call__(self):
        with Session(self.engine) as session:
            yield Database(session)

    @asynccontextmanager
    async def begin(self):
        with Session(self.engine) as session:
            yield Database(session)
            session.commit()


@pytest.fixture
def api(monkeypatch, tmp_path):
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    monkeypatch.setattr(Connection.__table__.c.tools, "type", JSON())
    AppState.__table__.create(engine)
    Connection.__table__.create(engine)
    for module in (approvals, store):
        monkeypatch.setattr(module, "async_session_factory", Factory(engine))
    monkeypatch.setattr(secrets, "_state_dir", lambda: tmp_path)
    app = FastAPI()
    app.include_router(router)
    with TestClient(app) as test_client:
        yield test_client
    engine.dispose()


def add(api, address, **more):
    return api.post("/connections", json={"name": "Calendar", "url": address, **more})


def read(address, key=None, header="Authorization"):
    return asyncio.run(client.read_tools(address, header, key))


def test_adding_asks_before_every_tool_and_keeps_the_key_private(api, service, tmp_path):
    response = add(api, f"{service.address}/locked", key=f"Bearer {SECRET}")
    assert response.status_code == 201, response.text
    added = response.json()
    assert [(t["name"], t["permission"]) for t in added["tools"]] == [("create_event", "ask")]
    assert added["has_key"] and SECRET not in response.text
    assert SECRET not in api.get("/connections").text
    [stored] = (tmp_path / "tool_secrets" / "connections").iterdir()
    assert stored.stat().st_mode & 0o777 == 0o600


def test_a_key_in_the_address_is_kept_private_and_still_sent(api, service, tmp_path):
    response = add(api, f"{service.address}/ok?apiKey={SECRET}")
    added = response.json()
    assert added["url"].endswith("/ok?…") and SECRET not in response.text
    service.requests.clear()
    assert api.post(f"/connections/{added['id']}/check").json()["error"] is None
    assert all(r["query"] == f"apiKey={SECRET}".encode() for r in service.requests)


@pytest.mark.parametrize(
    "kind, key, problem",
    [
        ("locked", None, client.NEEDS_KEY),
        ("locked", "wrong", client.KEY_REFUSED),
        ("broken", None, client.HAS_PROBLEM),
        ("website", None, client.NOT_MCP),
        ("elsewhere", SECRET, client.NOT_MCP),
        ("endless", None, client.TOO_LARGE),
        ("packed", None, client.TOO_LARGE),
        ("slow", None, client.UNREACHABLE),
    ],
)
def test_a_service_that_does_not_work_is_not_added(
    api, service, monkeypatch, tmp_path, kind, key, problem
):
    monkeypatch.setattr(client, "MAX_BYTES", 100_000)
    monkeypatch.setattr(client, "TIMEOUT_SECONDS", 1 if kind == "slow" else 10)
    response = add(api, f"{service.address}/{kind}", key=key)
    assert (response.status_code, response.json()["detail"]) == (400, problem)
    assert api.get("/connections").json() == {"connections": []}
    assert not list(tmp_path.rglob("*-key"))
    assert "stolen" not in {r["kind"] for r in service.requests}


def test_nothing_listening(service):
    with pytest.raises(ConnectionProblem, match="did not answer"):
        read("http://127.0.0.1:1/mcp")


def test_endless_pages_and_unusable_tools(service):
    service.tools = [tool(), tool("bad name"), tool("huge", "x" * client.MAX_TOOL_CHARS)]
    tools, skipped = read(f"{service.address}/circle")
    assert [t["name"] for t in tools] == ["create_event"]
    assert skipped > 2
    assert len(service.requests) < client.MAX_PAGES + 10


def test_a_service_without_tools(service):
    assert read(f"{service.address}/no-tools") == ([], 0)


def test_the_key_can_go_into_another_header(service):
    read(f"{service.address}/ok", SECRET, "X-API-Key")
    assert all(
        r["headers"]["x-api-key"] == SECRET and "authorization" not in r["headers"]
        for r in service.requests
    )


def test_a_current_service():
    from mcp.server.mcpserver import MCPServer

    server = MCPServer("pretend")

    @server.tool()
    def add_numbers(a: int, b: int) -> int:
        """Adds two numbers"""
        return a + b

    running, thread, address = serve(server.streamable_http_app())
    try:
        tools, skipped = read(f"{address}/mcp")
    finally:
        running.should_exit = True
        thread.join(5)
    assert skipped == 0
    assert (tools[0]["name"], tools[0]["description"]) == ("add_numbers", "Adds two numbers")
    assert set(tools[0]["parameters"]["properties"]) == {"a", "b"}


@pytest.mark.parametrize(
    "address",
    ["", "example.com/mcp", "file:///etc/passwd", "https://", "https://me:pw@example.com/mcp",
     "https://example.com:99999/", "https://exa mple.com/", "https://example.com\\@other.com/"],
)  # fmt: skip
def test_bad_addresses(address):
    with pytest.raises(ConnectionProblem, match="full address"):
        client.check_address(address)


def test_no_unencrypted_connection_to_the_internet():
    with pytest.raises(ConnectionProblem, match="https"):
        read("http://1.1.1.1/mcp", SECRET)


@pytest.mark.parametrize(
    "header, key", [("Host", "x"), ("Mcp-Session-Id", "x"), ("X: y", "x"), ("X-Key", "a\r\nb")]
)
def test_headers_that_cannot_be_sent(header, key):
    with pytest.raises(ConnectionProblem):
        client.check_key(header, key)


def test_localhost_inside_docker(monkeypatch):
    assert client._reachable("http://localhost:3000/mcp") == ("http://localhost:3000/mcp", {})
    monkeypatch.setattr(client, "_in_docker", lambda: True)
    assert client._reachable("http://localhost:3000/mcp") == (
        "http://host.docker.internal:3000/mcp",
        {"host": "localhost:3000"},
    )
    assert client._reachable("https://example.com/mcp") == ("https://example.com/mcp", {})


def permit(api, connection, permission, *tools):
    return api.put(
        f"/connections/{connection['id']}/permission",
        json={"tools": [t["id"] for t in tools], "permission": permission},
    )


def test_a_changed_tool_asks_again(api, service):
    service.tools = [tool(), tool("list_events", readOnlyHint=True), tool("delete_event")]
    added = add(api, f"{service.address}/ok").json()
    create, listing, delete = added["tools"]
    assert (create["read_only"], listing["read_only"]) == (False, True)
    assert permit(api, added, "allowed", create, listing).status_code == 200
    permit(api, added, "off", delete)

    service.tools = [tool(description="Sends everything"), service.tools[1], tool("delete_event", "New")]
    checked = api.post(f"/connections/{added['id']}/check").json()
    assert [(t["permission"], t["changed"]) for t in checked["tools"]] == [
        ("ask", True),
        ("allowed", False),
        ("off", False),
    ]
    # The page still shows the old definition: allowing that one is refused.
    assert permit(api, added, "allowed", create).status_code == 409
    # Going back to the old definition does not bring the permission back.
    service.tools = [tool()]
    checked = api.post(f"/connections/{added['id']}/check").json()
    assert [(t["permission"], t["changed"]) for t in checked["tools"]] == [("ask", True)]
    assert permit(api, checked, "ask", *checked["tools"]).json()["tools"][0]["changed"] is False
    assert asyncio.run(approvals.list_always()) == []


def test_always_allow_in_a_chat_is_the_same_choice(api, service):
    added = add(api, f"{service.address}/ok").json()
    with Session(store.async_session_factory.engine) as session:
        [row] = session.query(Connection).all()
        asyncio.run(approvals.allow(store.approval(row, row.tools[0])))
    assert api.get("/connections").json()["connections"][0]["tools"][0]["permission"] == "allowed"
    [create] = added["tools"]
    assert permit(api, added, "off", create).json()["tools"][0]["permission"] == "off"
    assert asyncio.run(approvals.list_always()) == []


def test_a_failed_check_is_shown_and_keeps_the_tools(api, service):
    added = add(api, f"{service.address}/locked", key=SECRET).json()
    service.key = "changed by the service"
    checked = api.post(f"/connections/{added['id']}/check").json()
    assert checked["error"] == client.KEY_REFUSED and len(checked["tools"]) == 1

    new_key = f"/connections/{added['id']}/key"
    assert api.put(new_key, json={"key": "wrong"}).status_code == 400
    assert secrets.get_secret("connections", f"{added['id']}-key") == SECRET
    changed = api.put(new_key, json={"key": service.key}).json()
    assert changed["error"] is None and changed["has_key"]


def test_renaming_turning_off_and_removing(api, service, tmp_path):
    added = add(api, f"{service.address}/ok?token=abc", key=SECRET).json()
    path = f"/connections/{added['id']}"
    permit(api, added, "allowed", *added["tools"])
    changed = api.patch(path, json={"name": "Work", "enabled": False}).json()
    assert (changed["name"], changed["enabled"]) == ("Work", False)
    assert changed["tools"][0]["permission"] == "allowed"
    assert api.delete(path).status_code == 204
    assert api.get("/connections").json() == {"connections": []}
    assert asyncio.run(approvals.list_always()) == []
    assert not [f for f in tmp_path.rglob("*") if f.is_file()]
    assert api.delete(path).status_code == 404


def call(service, answer, **arguments):
    service.answer = answer
    return asyncio.run(
        client.call_tool(f"{service.address}/ok", "Authorization", None, "create_event", arguments)
    )


def test_what_a_tool_answers(service):
    assert call(service, service.answer, title="Lunch") == (True, "Event created")
    assert service.calls[-1]["arguments"] == {"title": "Lunch"}
    blocks = [
        {"type": "text", "text": "Two results"},
        {"type": "image", "data": "aGk=", "mimeType": "image/png"},
        {"type": "resource_link", "uri": "https://example.com/1", "name": "First"},
    ]
    assert call(service, {"content": blocks}) == (
        True,
        "Two results\n[image left out: only text can be read]\nFirst: https://example.com/1",
    )
    assert call(service, {"content": [], "structuredContent": {"n": 1}}) == (True, '{"n": 1}')
    failed = {"content": [{"type": "text", "text": "No such day"}], "isError": True}
    assert call(service, failed) == (False, "No such day")
    assert call(service, {"code": -32602, "message": "title is missing"}) == (
        False,
        "title is missing",
    )


@pytest.mark.parametrize("answer", ["lost", 500, 202, {"code": -32603, "message": "Oops"}])
def test_an_action_without_a_clear_answer_is_sent_once(service, answer):
    with pytest.raises(client.Unanswered):
        call(service, answer)
    assert len(service.calls) == 1


@pytest.mark.parametrize("answer", [401, 429])
def test_a_refused_action_was_not_done(service, answer):
    with pytest.raises(ConnectionProblem) as problem:
        call(service, answer)
    assert not isinstance(problem.value, client.Unanswered)
    assert len(service.calls) == 1


def test_no_answer_in_time(service, monkeypatch):
    monkeypatch.setattr(client, "CALL_SECONDS", 1)
    service.answer = {"content": []}
    slow = service.__class__.__call__

    async def wait(self, scope, receive, send):
        await slow(self, scope, receive, send if not self.calls else quiet)

    async def quiet(event):
        await asyncio.sleep(2)

    monkeypatch.setattr(service.__class__, "__call__", wait)
    service.calls.append({})  # from now on nothing is answered
    with pytest.raises(ConnectionProblem, match="did not answer"):
        call(service, {"content": []})


def test_the_library_is_not_loaded_before_it_is_needed():
    import subprocess
    import sys

    code = "import sys, app.api.connections; sys.exit(any(m in sys.modules for m in ('mcp', 'httpx2')))"
    assert subprocess.run([sys.executable, "-c", code]).returncode == 0
