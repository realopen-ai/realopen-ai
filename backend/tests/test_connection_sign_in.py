"""Signing in to a service through the browser, with a pretend service."""

import base64
import hashlib
import json
import logging
import time
from urllib.parse import parse_qs, parse_qsl, urlencode, urlsplit

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.services.connections import client, sign_in, store
from tests.test_connections import Service, api, serve  # noqa: F401  (a fixture)

HERE = "http://localhost:5173"


class SignInService(Service):
    """Gives access to who signs in, and answers only with that access."""

    def __init__(self):
        super().__init__()
        self.codes, self.valid, self.renewals = {}, set(), {}
        self.registered, self.revoked, self.count = [], [], 0
        self.lifetime, self.registers, self.renews = 3600, True, True

    def access(self):
        self.count += 1
        token, renewal = f"access-{self.count}", f"renewal-{self.count}"
        self.valid.add(token)
        self.renewals[renewal] = token
        return {
            "access_token": token,
            "refresh_token": renewal,
            "token_type": "Bearer",
            "expires_in": self.lifetime,
        }

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return
        path = scope["path"]
        if path == "/mcp":
            headers = {k.decode(): v.decode() for k, v in scope["headers"]}
            if headers.get("authorization", "").removeprefix("Bearer ") not in self.valid:
                return await self.say(send, 401, {}, (b"www-authenticate", b"Bearer"))
            return await super().__call__(scope, receive, send)
        body = b""
        while True:
            event = await receive()
            body += event.get("body", b"")
            if not event.get("more_body"):
                break
        if path.startswith("/.well-known/oauth-protected-resource"):
            return await self.say(
                send,
                200,
                {"resource": f"{self.address}/mcp", "authorization_servers": [self.address]},
            )
        if path == "/.well-known/oauth-authorization-server":
            found = {
                "issuer": self.address,
                "authorization_endpoint": f"{self.address}/authorize",
                "token_endpoint": f"{self.address}/token",
                "revocation_endpoint": f"{self.address}/revoke",
                "response_types_supported": ["code"],
                "code_challenge_methods_supported": ["S256"],
                "token_endpoint_auth_methods_supported": ["none"],
            }
            if self.registers:
                found["registration_endpoint"] = f"{self.address}/register"
            return await self.say(send, 200, found)
        if path == "/register":
            self.registered.append(json.loads(body))
            return await self.say(
                send, 201, {**self.registered[-1], "client_id": f"app-{len(self.registered)}"}
            )
        form = dict(parse_qsl(body.decode()))
        if path == "/revoke":
            self.revoked.append(form["token"])
            return await self.say(send, 200, {})
        if path == "/token" and form["grant_type"] == "authorization_code":
            asked = self.codes.pop(form["code"], None)
            proof = hashlib.sha256(form["code_verifier"].encode()).digest()
            if asked and asked["code_challenge"] == base64.urlsafe_b64encode(proof).decode().strip(
                "="
            ):
                return await self.say(send, 200, self.access())
        if path == "/token" and form["grant_type"] == "refresh_token" and self.renews:
            old = self.renewals.pop(form["refresh_token"], None)
            if old:
                self.valid.discard(old)
                return await self.say(send, 200, self.access())
        return await self.say(send, 400, {"error": "invalid_grant"})

    @staticmethod
    async def say(send, status, value, *headers):
        await send(
            {
                "type": "http.response.start",
                "status": status,
                "headers": [(b"content-type", b"application/json"), *headers],
            }
        )
        await send({"type": "http.response.body", "body": json.dumps(value).encode()})

    def answer_to(self, address, **answer):
        """What the browser brings back after the user has decided."""
        asked = {name: values[0] for name, values in parse_qs(urlsplit(address).query).items()}
        if not answer:
            code = f"code-{len(self.codes)}-{time.time()}"
            self.codes[code] = asked
            answer = {"code": code}
        answer = {"state": asked["state"], **answer}
        return f"{urlsplit(asked['redirect_uri']).path}?{urlencode(answer)}".removeprefix("/api")


@pytest.fixture
def service(monkeypatch):
    monkeypatch.setattr(client, "_in_docker", lambda: False)
    sign_in._open.clear()
    service = SignInService()
    server, thread, service.address = serve(service)
    yield service
    server.should_exit = True
    thread.join(5)
    sign_in._open.clear()


@pytest.fixture
def browser(api):  # noqa: F811
    """The app at its real path, because the cookie is only for that one."""
    outer = FastAPI()
    outer.mount("/api", api.app)
    with TestClient(outer, base_url=HERE, follow_redirects=False) as opened:
        yield opened


def start(browser, service, ident=None, **more):
    place = f"/api/connections/{ident}/sign-in" if ident else "/api/connections/sign-in"
    body = {"origin": HERE, **more}
    if not ident:
        body |= {"name": "Notes", "url": f"{service.address}/mcp"}
    return browser.post(place, json=body)


def open_page(browser, started):
    response = browser.get(started["open"])
    assert response.status_code == 303
    return response.headers["location"]


def signed_in(browser, service, ident=None):
    started = start(browser, service, ident).json()
    answer = browser.get("/api" + service.answer_to(open_page(browser, started)))
    assert answer.status_code == 200, state(browser, started)
    return state(browser, started)["connection"]


def state(browser, started):
    return browser.get(f"/api/connections/sign-in/{started['id']}").json()


def folders(tmp_path):
    return [*(tmp_path / "tool_secrets" / "connections-sign-in").glob("*")]


def test_a_service_that_asks_for_a_sign_in_says_where(browser, service):
    body = {"name": "Notes", "url": f"{service.address}/mcp"}
    response = browser.post("/api/connections", json=body)
    assert (response.status_code, response.json()) == (200, {"sign_in": "127.0.0.1"})
    assert browser.get("/api/connections").json() == {"connections": []}
    service.registers = False
    response = browser.post("/api/connections", json=body)
    assert (response.status_code, response.json()["detail"]) == (400, client.NEEDS_KEY)


def test_signing_in_adds_the_service_and_keeps_the_access_private(browser, service, tmp_path):
    started = start(browser, service, language="fr").json()
    assert started["site"] == "127.0.0.1"
    assert state(browser, started) == {"state": "waiting"}
    address = open_page(browser, started)
    assert "code_challenge_method=S256" in address
    answer = browser.get("/api" + service.answer_to(address))
    assert "Vous êtes connecté" in answer.text and answer.headers["cache-control"] == "no-store"

    found = state(browser, started)
    assert found["state"] == "done" and found["connection"]["signed_in"]
    assert [t["permission"] for t in found["connection"]["tools"]] == ["ask"]
    shown = json.dumps(found) + browser.get("/api/connections").text
    assert "access-1" not in shown and "renewal-1" not in shown
    [folder] = folders(tmp_path)
    files = [*folder.iterdir()]
    assert files and all(file.stat().st_mode & 0o777 == 0o600 for file in files)

    # The page leaves the sign-in when it has seen the end. The access stays.
    browser.delete(f"/api/connections/sign-in/{started['id']}")
    checked = browser.post(f"/api/connections/{found['connection']['id']}/check").json()
    assert checked["error"] is None and folders(tmp_path) == [folder]


def test_the_answer_counts_once(browser, service):
    started = start(browser, service).json()
    answer = "/api" + service.answer_to(open_page(browser, started))
    assert [browser.get(answer).status_code for _ in range(2)] == [200, 200]
    assert len(browser.get("/api/connections").json()["connections"]) == 1
    assert service.count == 1


def test_an_answer_from_another_browser_is_refused(browser, service):
    started = start(browser, service).json()
    answer = "/api" + service.answer_to(open_page(browser, started))
    browser.cookies.clear()
    assert browser.get(answer).status_code == 400
    assert service.count == 0
    assert browser.get("/api/connections").json() == {"connections": []}


@pytest.mark.parametrize(
    "answer, problem",
    [
        ({"error": "access_denied"}, sign_in.DECLINED),
        ({"code": "made-up"}, sign_in.FAILED),
        ({"error": "server_error"}, None),
    ],
)
def test_a_sign_in_that_did_not_work(browser, service, tmp_path, answer, problem):
    started = start(browser, service).json()
    page = browser.get("/api" + service.answer_to(open_page(browser, started), **answer))
    assert page.status_code == 400
    found = state(browser, started)
    assert found["state"] == "failed" and (problem is None or found["error"] == problem)
    assert browser.get("/api/connections").json() == {"connections": []}
    assert folders(tmp_path) == []


def test_unknown_and_late_answers(browser, service, tmp_path):
    assert browser.get("/api/connections/sign-in/x/callback?state=é&code=1").status_code == 400
    assert browser.get("/api/connections/sign-in/x/open").status_code == 400
    started = start(browser, service).json()
    answer = "/api" + service.answer_to(open_page(browser, started))
    sign_in._open[started["id"]].until = time.time() - 1
    assert browser.get(answer).status_code == 400
    assert state(browser, started) == {"state": "failed", "error": sign_in.EXPIRED}
    start(browser, service)
    assert len(folders(tmp_path)) == 1  # the old one is gone


def test_stopping_a_sign_in(browser, service, tmp_path):
    started = start(browser, service).json()
    answer = "/api" + service.answer_to(open_page(browser, started))
    assert browser.delete(f"/api/connections/sign-in/{started['id']}").status_code == 204
    assert browser.get(answer).status_code == 400
    assert folders(tmp_path) == [] and service.count == 0


def test_stopping_while_the_service_answers(browser, service, tmp_path, monkeypatch):
    started = start(browser, service).json()
    read = client.read_tools

    async def read_and_stop(*args):
        found = await read(*args)
        sign_in.drop(started["id"])
        return found

    monkeypatch.setattr(client, "read_tools", read_and_stop)
    page = browser.get("/api" + service.answer_to(open_page(browser, started)))
    assert page.status_code == 400
    assert browser.get("/api/connections").json() == {"connections": []}
    assert folders(tmp_path) == [] and service.revoked


@pytest.mark.parametrize(
    "origin",
    ["http://192.168.1.5:5173", "https://example.com", "http://localhost.example.com", "x", "http://["],
)  # fmt: skip
def test_only_on_the_computer_of_the_app(browser, service, origin):
    response = start(browser, service, origin=origin)
    assert response.json()["detail"] == sign_in.OWN_COMPUTER_ONLY
    assert not service.registered


def test_access_is_renewed(browser, service):
    service.lifetime = 1
    added = signed_in(browser, service)
    time.sleep(1.1)
    for _ in range(2):
        assert browser.post(f"/api/connections/{added['id']}/check").json()["error"] is None
    assert service.count > 1


def test_access_that_ended(browser, service, tmp_path):
    added = signed_in(browser, service)
    service.valid.clear()
    service.renews = False
    checked = browser.post(f"/api/connections/{added['id']}/check").json()
    assert checked["error"] == client.SIGN_IN_AGAIN and checked["tools"]
    assert checked["access_ended"] and not added["access_ended"]

    service.renews = True
    again = signed_in(browser, service, added["id"])
    assert again["id"] == added["id"] and again["error"] is None
    assert len(folders(tmp_path)) == 1


def test_a_failed_second_sign_in_changes_nothing(browser, service, tmp_path):
    added = signed_in(browser, service)
    started = start(browser, service, added["id"]).json()
    browser.get("/api" + service.answer_to(open_page(browser, started), error="access_denied"))
    assert state(browser, started)["error"] == sign_in.DECLINED
    assert browser.post(f"/api/connections/{added['id']}/check").json()["error"] is None
    assert not service.revoked and len(folders(tmp_path)) == 1


def test_a_call_says_that_the_access_ended(browser, service):
    added = signed_in(browser, service)
    [connection] = browser.get("/api/connections").json()["connections"]
    fingerprint = connection["tools"][0]["id"]
    service.valid.clear()
    service.renews = False

    async def call():
        return await store.call(store.uuid.UUID(added["id"]), fingerprint, {})

    with pytest.raises(client.ConnectionProblem, match="Sign in again"):
        browser.portal.call(call)
    assert service.calls == []
    [connection] = browser.get("/api/connections").json()["connections"]
    assert connection["error"] == client.SIGN_IN_AGAIN


def test_removing_ends_the_access_everywhere(browser, service, tmp_path):
    added = signed_in(browser, service)
    assert browser.delete(f"/api/connections/{added['id']}").status_code == 204
    assert service.revoked
    assert not [file for file in tmp_path.rglob("*") if file.is_file()]


def test_a_key_replaces_the_sign_in(browser, service, tmp_path):
    added = signed_in(browser, service)
    service.valid.add("a-key")
    changed = browser.put(f"/api/connections/{added['id']}/key", json={"key": "a-key"})
    assert changed.status_code == 200, changed.text
    assert changed.json()["has_key"] and not changed.json()["signed_in"]
    assert service.revoked and folders(tmp_path) == []
    again = signed_in(browser, service, added["id"])
    assert again["signed_in"] and not again["has_key"]


def test_the_access_log_keeps_no_codes():
    def kept(path):
        record = logging.LogRecord(
            "uvicorn.access", 20, "", 0, "%s %s %s", ("127.0.0.1", "GET", path), None
        )
        return bool(logging.getLogger("uvicorn.access").filter(record))

    assert kept("/api/connections")
    assert not kept("/api/connections/sign-in/1a/callback?code=secret&state=x")
