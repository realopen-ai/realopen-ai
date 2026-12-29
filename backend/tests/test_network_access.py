"""The Docker version is open to this computer only, until someone allows the network."""

import importlib.util
import json
from pathlib import Path
import re
import subprocess

import httpx
import pytest
from fastapi import FastAPI
import yaml

from app.api import network
from app.config import settings

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("network_access", ROOT / "scripts/network_access.py")
host = importlib.util.module_from_spec(spec)
spec.loader.exec_module(host)
spec = importlib.util.spec_from_file_location("tunnel", ROOT / "scripts/tunnel.py")
tunnel = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tunnel)
ENV = "APP_NAME=RealOpen-AI\nNGROK_AUTHTOKEN=a-secret\n"


def test_nothing_is_published_to_the_network_by_default():
    for name in ("docker-compose.yml", "docker-compose.dev.yml", "docker-compose.monitoring.yml"):
        for service in yaml.safe_load((ROOT / name).read_text())["services"].values():
            for port in service.get("ports", []):
                assert re.match(r"(127\.0\.0\.1|\$\{APP_BIND:-127\.0\.0\.1\}):", port), port
    assert "\nAPP_BIND=127.0.0.1\n" in (ROOT / ".env.example").read_text()


def test_the_tunnel_only_reaches_the_port_with_the_password():
    services = yaml.safe_load((ROOT / "docker-compose.yml").read_text())["services"]
    assert services["ngrok"]["command"].split()[:2] == ["http", "nginx:8081"]
    assert not any(port.endswith(":8081") for port in services["nginx"]["ports"])
    assert "./data/tunnel:/etc/nginx/tunnel:ro" in services["nginx"]["volumes"]


def test_the_tunnel_password_is_new_each_time_and_only_kept_hashed(tmp_path):
    first = tunnel.write_password(tmp_path / "tunnel")
    kept = {path.name: path.read_text() for path in (tmp_path / "tunnel").iterdir()}
    assert set(kept) == {"users", "cookie.map", "cookie.token"}
    assert not any(first in text for text in kept.values())
    assert first != tunnel.write_password(tmp_path / "tunnel")
    assert all((tmp_path / "tunnel" / name).read_text() != text for name, text in kept.items())


def test_no_tunnel_without_a_token_or_a_running_app(tmp_path, monkeypatch, capsys):
    monkeypatch.delenv("NGROK_AUTHTOKEN", raising=False)
    calls = []

    def compose(root, *args, **options):
        calls.append(args[0])
        return subprocess.CompletedProcess(args, 0, "postgres\n", "")

    monkeypatch.setattr(tunnel, "compose", compose)
    (tmp_path / ".env").write_text("NGROK_AUTHTOKEN=\n")
    assert tunnel.on(tmp_path) == 1 and not calls
    (tmp_path / ".env").write_text("NGROK_AUTHTOKEN=a-secret\n")
    assert tunnel.on(tmp_path) == 1 and calls == ["ps"]
    assert "make up" in capsys.readouterr().err
    assert not (tmp_path / "data").exists()


class Docker:
    """Answers like Docker for one installation in *root*."""

    def __init__(self, root, service="nginx", bind="127.0.0.1", port="80"):
        self.root, self.service, self.bind, self.port = root, service, bind, port
        self.broken, self.published = [], []

    def __call__(self, args, **options):
        out = ""
        if args[1] == "ps":
            assert f"working_dir={self.root}" in args[-1]
            out = "postgres\npage\n" if self.service else ""
        elif args[1] == "container":
            files = f"{self.root}/docker-compose.yml,{self.root}/docker-compose.dev.yml"
            labels = {
                "com.docker.compose.project": "realopen-ai",
                "com.docker.compose.project.config_files": files,
            }
            entry = [{"HostIp": self.bind, "HostPort": self.port}]
            page = {"com.docker.compose.service": self.service, **labels}
            database = {"com.docker.compose.service": "postgres", **labels}
            out = json.dumps(
                [
                    {"Config": {"Labels": database}, "NetworkSettings": {"Ports": {}}},
                    {
                        "Config": {"Labels": page},
                        "NetworkSettings": {"Ports": {host.PAGES[self.service]: entry}},
                    },
                ]
            )
        elif args[1] == "compose":
            bind = options["env"]["APP_BIND"]
            self.published.append((bind, args[-1], args.count("-f"), "--no-deps" in args))
            if bind in self.broken:
                raise subprocess.CalledProcessError(1, args, stderr="a-secret")
            self.bind = bind
        return subprocess.CompletedProcess(args, 0, stdout=out)


@pytest.fixture
def docker(tmp_path, monkeypatch):
    (tmp_path / ".env").write_text(ENV)
    fake = Docker(tmp_path.resolve())
    monkeypatch.setattr(host.subprocess, "run", fake)
    monkeypatch.setattr(host, "_candidates", lambda: ["192.168.1.5", "127.0.0.1", "8.8.8.8", "x"])
    return fake


def test_the_network_is_opened_and_closed_again(docker, tmp_path):
    access = host.NetworkAccess(tmp_path)
    assert access.status()["available"] and not access.status()["open"]
    state = access.change(True)
    assert state["open"] and state["addresses"] == ["http://192.168.1.5"] and not state["error"]
    assert (tmp_path / ".env").read_text() == ENV + "APP_BIND=0.0.0.0\n"
    state = access.change(False)
    assert not state["open"] and state["addresses"] == []
    assert (tmp_path / ".env").read_text() == ENV + "APP_BIND=127.0.0.1\n"
    # Only the container of the page is made again, from the files used at the start.
    assert docker.published == [("0.0.0.0", "nginx", 2, True), ("127.0.0.1", "nginx", 2, True)]


def test_development_opens_the_page_with_its_port(docker, tmp_path):
    docker.service, docker.port = "frontend", "5173"
    assert host.NetworkAccess(tmp_path).change(True)["addresses"] == ["http://192.168.1.5:5173"]


def test_a_failed_change_is_undone_and_shows_no_secret(docker, tmp_path):
    docker.broken = ["0.0.0.0"]
    access = host.NetworkAccess(tmp_path)
    state = access.change(True)
    assert not state["open"] and state["error"] == host.FAILED
    assert (tmp_path / ".env").read_text() == ENV
    assert [bind for bind, *_ in docker.published] == ["0.0.0.0", "127.0.0.1"]


def test_without_a_running_app_nothing_changes(docker, tmp_path):
    docker.service = None
    access = host.NetworkAccess(tmp_path)
    assert not access.status()["available"]
    assert "not running" in access.change(True)["error"]
    assert (tmp_path / ".env").read_text() == ENV


@pytest.fixture
def client(monkeypatch):
    calls = []

    def answer(request):
        calls.append((request.method, request.content))
        if request.method == "GET":
            return httpx.Response(200, json={"available": True, "open": True})
        return httpx.Response(202, json={"changing": True})

    real = httpx.AsyncClient
    monkeypatch.setattr(
        network.httpx, "AsyncClient", lambda **_: real(transport=httpx.MockTransport(answer))
    )
    app = FastAPI()
    app.include_router(network.router, prefix="/api")
    return real(transport=httpx.ASGITransport(app=app), base_url="http://test"), calls


@pytest.mark.asyncio
async def test_the_app_passes_the_choice_on(client, monkeypatch):
    web, calls = client
    monkeypatch.setattr(settings, "REALOPEN_RUNTIME", "docker")
    assert (await web.get("/api/network-access")).json()["open"]
    assert (await web.put("/api/network-access", json={"open": True})).status_code == 202
    assert calls[-1] == ("POST", b'{"open":true}')
    assert (await web.put("/api/network-access", json={"open": "yes"})).status_code == 422
    monkeypatch.setattr(settings, "REALOPEN_RUNTIME", "native")
    assert not (await web.get("/api/network-access")).json()["available"]
    assert (await web.put("/api/network-access", json={"open": True})).status_code == 409
