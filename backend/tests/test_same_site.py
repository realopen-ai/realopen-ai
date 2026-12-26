"""Other websites open in the browser must not control the app."""

import os
import subprocess
import sys
import uuid
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest
from fastapi import FastAPI, WebSocket
from fastapi.testclient import TestClient
from starlette.datastructures import Headers
from starlette.websockets import WebSocketDisconnect

from app.api import sandboxes
from app.core import same_site
from app.core.same_site import SameSiteMiddleware, from_another_site


@pytest.mark.parametrize(
    "headers,refused",
    [
        # Not a browser, or a request the browser itself calls same-origin.
        ({"host": "localhost"}, False),
        (
            {"origin": "https://ai.home", "host": "backend:8000", "sec-fetch-site": "same-origin"},
            False,
        ),
        # The app under each of its addresses; nginx drops the port.
        ({"origin": "http://localhost:8080", "host": "localhost"}, False),
        ({"origin": "http://127.0.0.1:5173", "host": "localhost:8000"}, False),
        ({"origin": "http://[::1]:5173", "host": "localhost:8000"}, False),
        ({"origin": "http://192.168.1.5:5173", "host": "192.168.1.5:5173"}, False),
        ({"origin": "https://AI.home", "host": "ai.home"}, False),
        ({"origin": "https://ai.home", "host": "backend", "x-forwarded-host": "ai.home"}, False),
        ({"origin": "http://localhost:5173", "host": "backend:8000"}, False),  # CORS_ORIGINS
        # Everything else.
        ({"origin": "https://evil.example", "host": "localhost"}, True),
        (
            {"origin": "https://evil.example", "host": "localhost", "sec-fetch-site": "cross-site"},
            True,
        ),
        ({"origin": "https://localhost.evil.example", "host": "localhost"}, True),
        ({"origin": "https://127.0.0.1.evil.example", "host": "127.0.0.1"}, True),
        ({"origin": "http://localhost@evil.example", "host": "localhost"}, True),
        ({"origin": "null", "host": "localhost"}, True),
        # A project running in the sandbox.
        ({"origin": "http://localhost:6767", "host": "localhost:8000"}, True),
        (
            {"origin": "http://127.0.0.1:6969", "host": "localhost", "sec-fetch-site": "same-site"},
            True,
        ),
        ({"origin": "http://localhost:99999", "host": "localhost"}, False),
        ({"origin": "", "host": ""}, True),
        ({"origin": "http://[bad", "host": "localhost"}, True),
    ],
)
def test_who_sent_it(headers, refused):
    assert from_another_site(Headers(headers)) is refused


@pytest.fixture
def client():
    app = FastAPI()
    app.add_middleware(SameSiteMiddleware)
    done = []

    @app.post("/do")
    async def do():
        done.append("post")
        return "done"

    @app.get("/read")
    async def read():
        return "read"

    @app.websocket("/terminal")
    async def terminal(websocket: WebSocket):
        await websocket.accept()
        done.append("terminal")
        await websocket.send_text("$ ")

    client = TestClient(app, base_url="http://localhost")
    client.done = done
    return client


def test_another_website_can_neither_act_nor_open_the_terminal(client):
    evil = {"origin": "https://evil.example"}
    answer = client.post("/do", headers=evil)
    assert answer.status_code == 403
    assert answer.json() == {"detail": "This request came from another website."}
    with pytest.raises(WebSocketDisconnect), client.websocket_connect("/terminal", headers=evil):
        pass
    assert client.done == []


def test_the_app_itself_works_as_before(client):
    own = {"origin": "http://localhost:5173"}
    assert client.post("/do", headers=own).status_code == 200
    assert client.post("/do").status_code == 200
    assert client.get("/read", headers={"origin": "https://evil.example"}).status_code == 200
    with client.websocket_connect("/terminal", headers=own) as terminal:
        assert terminal.receive_text() == "$ "


def test_the_real_app_is_protected():
    from app.main import app

    assert SameSiteMiddleware in [item.cls for item in app.user_middleware]


@pytest.mark.parametrize(
    "host",
    ["", "localhost:8000", "app.localhost", "127.0.0.1:8000", "[::1]:8000", "192.168.1.5"]
    + ["backend:8000", "my-mac.local:8000", "host.docker.internal", "ai.home", "AI.Lan."]
    + ["a1b2.ngrok-free.app", "mac.tail1234.ts.net", "ai.example.com", "chat.example.com"],
)
def test_the_app_answers_to_its_own_names(client, monkeypatch, host):
    monkeypatch.setattr(same_site.settings, "ALLOWED_HOSTS", ["ai.example.com"])
    monkeypatch.setattr(same_site.settings, "CORS_ORIGINS", ["https://chat.example.com"])
    assert client.get("/read", headers={"host": host}).status_code == 200


@pytest.mark.parametrize(
    "headers",
    [
        {"host": "evil.example:8000"},
        {"host": "127.0.0.1.evil.example"},
        {"host": "localhost.evil.example"},
        {"host": "evilngrok.io"},
        {"host": "backend", "x-forwarded-host": "evil.example"},
    ],
)
def test_a_website_that_points_its_name_here_gets_nothing(client, headers):
    """To the browser, such a page is the same site as the app."""
    page = {**headers, "origin": f"http://{headers['host']}", "sec-fetch-site": "same-origin"}
    for answer in (client.get("/read", headers=headers), client.post("/do", headers=page)):
        assert answer.status_code == 403
        assert "ALLOWED_HOSTS" in answer.json()["detail"]
    with pytest.raises(WebSocketDisconnect), client.websocket_connect("/terminal", headers=page):
        pass
    assert client.done == []


def test_the_host_runtime_is_protected(tmp_path):
    """In a process of its own: importing it prepares the voice engines."""
    script = Path(__file__).resolve().parents[2] / "scripts/host-runtime-server.py"
    check = f"""
import runpy, sys
sys.path.insert(0, {str(script.parent)!r})
app = runpy.run_path({str(script)!r}, run_name="host_runtime")["app"]
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect
client = TestClient(app, base_url="http://host.docker.internal:8766")
evil = {{"origin": "https://evil.example"}}
assert client.get("/health").status_code == 200
assert client.post("/v1/sandboxes/status", json={{}}).status_code == 422
assert client.post("/v1/sandboxes/status", json={{}}, headers=evil).status_code == 403
try:
    with client.websocket_connect("/v1/sandboxes/any/terminal", headers=evil):
        print("OPENED")
except WebSocketDisconnect:
    print("REFUSED")
"""
    env = {**os.environ, "REALOPEN_DATA_DIR": str(tmp_path)}
    result = subprocess.run(
        [sys.executable, "-c", check], env=env, capture_output=True, text=True, timeout=60
    )
    assert result.stdout.split()[-1:] == ["REFUSED"], result.stderr[-2000:]


def test_a_hanging_docker_does_not_hold_up_the_host_runtime(tmp_path):
    script = Path(__file__).resolve().parents[2] / "scripts/host-runtime-server.py"
    check = f"""
import asyncio, runpy, sys, threading, time
sys.path.insert(0, {str(script.parent)!r})
health = runpy.run_path({str(script)!r}, run_name="host_runtime")["health"]
asked, answer = [], threading.Event()
class Docker:
    def ping(self):
        asked.append(1)
        return answer.wait(30)
health.__globals__["_sandboxes"] = Docker
async def main():
    start = time.monotonic()
    states = await asyncio.gather(*(health() for _ in range(3)))
    assert not any(state["docker"] for state in states) and time.monotonic() - start < 10
    assert (await health())["ready"] and len(asked) == 1
    answer.set()
    assert (await health())["docker"]
    print("FAST")
asyncio.run(main())
"""
    env = {**os.environ, "REALOPEN_DATA_DIR": str(tmp_path)}
    result = subprocess.run(
        [sys.executable, "-c", check], env=env, capture_output=True, text=True, timeout=60
    )
    assert result.stdout.split()[-1:] == ["FAST"], result.stderr[-2000:]


@pytest.mark.asyncio
async def test_a_preview_under_the_address_of_the_app_is_kept_apart(monkeypatch):
    async def page(*args):
        html = b"<script>fetch('/api/conversations')</script>"
        headers = {
            "content-type": "text/html",
            "content-security-policy": "none",
            "set-cookie": "a=b",
        }
        return httpx.Response(200, content=html, headers=headers)

    monkeypatch.setattr(sandboxes, "get_one", AsyncMock())
    monkeypatch.setattr(sandboxes.sandbox_host, "preview_get", page)
    request = SimpleNamespace(url=SimpleNamespace(query=""))
    answer = await sandboxes.preview(uuid.uuid4(), 6767, "", request, None)
    policy = answer.headers["content-security-policy"]
    assert policy.startswith("sandbox ") and "allow-same-origin" not in policy
    assert answer.headers["content-type"] == "text/html"
    assert "set-cookie" not in answer.headers
