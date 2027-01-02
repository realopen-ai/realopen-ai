"""Signing in to GitHub with a code, with a pretend GitHub."""

import json
import time
from urllib.parse import parse_qsl

import pytest

from app.services.connections import client, github, sign_in
from tests.test_connection_sign_in import (  # noqa: F401  (fixtures)
    SignInService,
    browser,
    folders,
    start,
    state,
)
from tests.test_connections import api, serve  # noqa: F401  (a fixture)


class GitHub(SignInService):
    """Hands out a code, and access once it was entered."""

    def __init__(self):
        super().__init__()
        self.answer_to_app = {"error": "authorization_pending"}
        self.asked = 0
        self.forms = []

    async def __call__(self, scope, receive, send):
        path = scope.get("path", "")
        if path not in (
            *("/login/device/code", "/login/oauth/access_token", "/credentials/revoke"),
            *("/.well-known/oauth-authorization-server/login/oauth",),
        ) and not path.startswith("/.well-known/oauth-protected-resource"):
            return await super().__call__(scope, receive, send)
        body = (await receive()).get("body", b"")
        here = f"{self.address}/login/oauth"
        if "protected-resource" in path:
            found = {"resource": f"{self.address}/mcp", "authorization_servers": [here]}
            return await self.say(send, 200, found)
        if path.startswith("/.well-known"):
            return await self.say(
                send,
                200,
                {
                    "issuer": here,
                    "authorization_endpoint": f"{here}/authorize",
                    "token_endpoint": f"{here}/access_token",
                    "response_types_supported": ["code"],
                },
            )
        if path == "/credentials/revoke":
            self.revoked += json.loads(body)["credentials"]
            return await self.say(send, 202, {})
        form = dict(parse_qsl(body.decode()))
        self.forms.append(form)
        assert form["client_id"] == github.CLIENT_ID and "client_secret" not in form
        if path == "/login/device/code":
            return await self.say(
                send,
                200,
                {
                    "device_code": "device-1",
                    "user_code": "AB12-CD34",
                    "expires_in": 900,
                    "interval": 5,
                },
            )
        if form["grant_type"] == "refresh_token":
            old = self.renewals.pop(form["refresh_token"], None) if self.renews else None
            self.valid.discard(old)
            # GitHub answers 200 even when it refuses.
            return await self.say(
                send, 200, self.access() if old else {"error": "bad_refresh_token"}
            )
        self.asked += 1
        entered = self.answer_to_app == "entered"
        return await self.say(send, 200, self.access() if entered else self.answer_to_app)


@pytest.fixture
def service(monkeypatch):
    sign_in._open.clear()
    service = GitHub()
    server, thread, service.address = serve(service)
    monkeypatch.setattr(client, "_in_docker", lambda: False)
    monkeypatch.setattr(github, "HOST", "127.0.0.1")
    monkeypatch.setattr(github, "LOGIN", f"{service.address}/login")
    monkeypatch.setattr(github, "API", service.address)
    yield service
    server.should_exit = True
    thread.join(5)
    sign_in._open.clear()


def after_the_wait(browser, started):  # noqa: F811
    sign_in._open[started["id"]].next_look = 0
    return state(browser, started)


def sign_in_at_github(browser, service, ident=None):  # noqa: F811
    started = start(browser, service, ident).json()
    service.answer_to_app = "entered"
    found = after_the_wait(browser, started)
    assert found["state"] == "done", found
    return found["connection"]


def test_only_the_service_of_github_uses_a_code():
    assert github.is_github("https://api.githubcopilot.com/mcp/")
    assert not github.is_github("https://api.githubcopilot.com.example.com/mcp/")
    assert not github.is_github("https://example.com/api.githubcopilot.com")


def test_signing_in_with_a_code(browser, service, tmp_path):  # noqa: F811
    asked = browser.post(
        "/api/connections", json={"name": "GitHub", "url": f"{service.address}/mcp"}
    )
    assert asked.json() == {"sign_in": "github.com"}
    # A phone works too: nobody has to come back to the app.
    started = start(browser, service, origin="http://192.168.1.5").json()
    assert (started["code"], started["site"]) == ("AB12-CD34", "github.com")
    assert started["open"] == f"{service.address}/login/device"
    assert "device-1" not in json.dumps(started)

    assert state(browser, started) == {"state": "waiting"} and service.asked == 0  # too early
    for _ in range(3):
        after_the_wait(browser, started)
    assert service.asked == 3
    state(browser, started)
    assert service.asked == 3

    service.answer_to_app = "entered"
    found = after_the_wait(browser, started)
    assert found["state"] == "done" and found["connection"]["signed_in"]
    assert found["connection"]["repositories_url"] == github.REPOSITORIES
    assert "access-1" not in json.dumps(found)
    assert browser.delete(f"/api/connections/sign-in/{started['id']}").status_code == 204
    checked = browser.post(f"/api/connections/{found['connection']['id']}/check").json()
    assert checked["error"] is None and len(folders(tmp_path)) == 1


def test_github_can_ask_for_more_patience(browser, service):  # noqa: F811
    started = start(browser, service).json()
    service.answer_to_app = {"error": "slow_down", "interval": 12}
    assert after_the_wait(browser, started) == {"state": "waiting"}
    item = sign_in._open[started["id"]]
    assert item.interval == 12 and item.next_look > time.time() + 10


@pytest.mark.parametrize(
    "answer, problem",
    [
        ({"error": "access_denied"}, sign_in.DECLINED),
        ({"error": "expired_token"}, sign_in.EXPIRED),
        ({"error": "bad_verification_code"}, sign_in.EXPIRED),
    ],
)
def test_a_code_that_was_not_accepted(browser, service, answer, problem):  # noqa: F811
    started = start(browser, service).json()
    service.answer_to_app = answer
    assert after_the_wait(browser, started) == {"state": "failed", "error": problem}
    assert browser.get("/api/connections").json() == {"connections": []}


def test_an_unclear_answer_is_asked_again(browser, service):  # noqa: F811
    started = start(browser, service).json()
    service.answer_to_app = {"error": "something_new"}
    assert after_the_wait(browser, started) == {"state": "waiting"}
    service.answer_to_app = "entered"
    assert after_the_wait(browser, started)["state"] == "done"


def test_renewing_needs_no_secret(browser, service):  # noqa: F811
    service.lifetime = 1
    added = sign_in_at_github(browser, service)
    time.sleep(1.1)
    assert browser.post(f"/api/connections/{added['id']}/check").json()["error"] is None
    assert service.forms[-1]["grant_type"] == "refresh_token"


def test_signing_in_again_after_the_access_ended(browser, service, tmp_path):  # noqa: F811
    added = sign_in_at_github(browser, service)
    service.valid.clear()
    service.renews = False
    checked = browser.post(f"/api/connections/{added['id']}/check").json()
    assert checked["error"] == client.SIGN_IN_AGAIN
    service.renews = True
    assert sign_in_at_github(browser, service, added["id"])["error"] is None
    assert len(folders(tmp_path)) == 1


def test_removing_revokes_at_github(browser, service, tmp_path):  # noqa: F811
    added = sign_in_at_github(browser, service)
    assert browser.delete(f"/api/connections/{added['id']}").status_code == 204
    assert service.revoked == ["access-1", "renewal-1"]
    assert not [file for file in tmp_path.rglob("*") if file.is_file()]
