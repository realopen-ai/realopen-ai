"""The relay that leads the app's containers to services of a Linux computer."""

import asyncio
import importlib.util
import ipaddress
from pathlib import Path

import pytest

_spec = importlib.util.spec_from_file_location(
    "docker_host_relay",
    Path(__file__).resolve().parents[2] / "scripts/docker-host-relay.py",
)
relay = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(relay)


async def _ask(allowed):
    async def answer(reader, writer):
        writer.write(b"got " + await reader.read())
        await writer.drain()
        writer.close()

    service = await asyncio.start_server(answer, "127.0.0.1", 0)
    port = service.sockets[0].getsockname()[1]
    door = await asyncio.start_server(relay.handler(port, allowed), "127.0.0.1", 0)
    async with service, door:
        reader, writer = await asyncio.open_connection(*door.sockets[0].getsockname()[:2])
        writer.write(b"hello")
        writer.write_eof()
        try:
            return await asyncio.wait_for(reader.read(), 5)
        except ConnectionResetError:
            return b""
        finally:
            writer.close()


@pytest.mark.parametrize("subnet, answer", [("127.0.0.0/8", b"got hello"), ("172.30.0.0/16", b"")])
@pytest.mark.asyncio
async def test_only_the_apps_own_containers_get_through(monkeypatch, subnet, answer):
    monkeypatch.setattr(
        relay.AppNetwork, "_read", staticmethod(lambda: [ipaddress.ip_network(subnet)])
    )
    assert await _ask(relay.AppNetwork()) == answer


@pytest.mark.asyncio
async def test_nobody_gets_through_when_docker_does_not_answer(monkeypatch):
    def fail():
        raise OSError("no docker")

    monkeypatch.setattr(relay.AppNetwork, "_read", staticmethod(fail))
    assert await _ask(relay.AppNetwork()) == b""


@pytest.mark.asyncio
async def test_a_network_that_appears_later_is_noticed(monkeypatch):
    found = []
    monkeypatch.setattr(relay.AppNetwork, "_read", staticmethod(lambda: list(found)))
    network = relay.AppNetwork()
    assert not await network.includes("172.30.0.5")
    found.append(ipaddress.ip_network("172.30.0.0/16"))
    network.checked -= 3
    assert await network.includes("172.30.0.5")


def test_no_network_means_no_addresses(monkeypatch):
    monkeypatch.setattr(relay, "docker", lambda *_: "")
    assert relay.AppNetwork._read() == []
