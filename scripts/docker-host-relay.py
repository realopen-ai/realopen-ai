#!/usr/bin/env python3
"""Let the app's containers reach Ollama and the host runtime on Linux.

Both listen on 127.0.0.1 only. Docker Desktop passes host.docker.internal on to
that address, but Docker Engine on Linux points it at the address of its bridge,
where nothing listens. This relay listens there. It serves only containers in
the app's own network: others, such as coding sandboxes, are turned away.
"""

import asyncio
import ipaddress
import json
import subprocess
import sys
import time

NETWORK = "label=com.docker.compose.network=realopen-net"
PORTS = (11434, 8766)


def docker(*command):
    return subprocess.run(
        ["docker", *command], capture_output=True, text=True, timeout=10
    ).stdout


def subnets(*networks):
    """Address ranges and gateways of Docker networks."""
    if not networks:
        return []
    return [
        entry
        for network in json.loads(docker("network", "inspect", *networks) or "[]")
        for entry in (network.get("IPAM") or {}).get("Config") or []
    ]


class AppNetwork:
    """The network appears after this relay starts and may get other addresses."""

    def __init__(self):
        self.ranges = []
        self.checked = float("-inf")

    async def includes(self, address):
        address = ipaddress.ip_address(address)
        if not self._known(address) and time.monotonic() - self.checked > 2:
            self.checked = time.monotonic()
            try:
                self.ranges = await asyncio.to_thread(self._read)
            except (OSError, ValueError, subprocess.SubprocessError):
                return False
        return self._known(address)

    def _known(self, address):
        return any(address in network for network in self.ranges)

    @staticmethod
    def _read():
        names = docker("network", "ls", "--quiet", "--filter", NETWORK).split()
        return [ipaddress.ip_network(entry["Subnet"]) for entry in subnets(*names)]


async def copy(reader, writer):
    try:
        while data := await reader.read(65536):
            writer.write(data)
            await writer.drain()
        if writer.can_write_eof():
            writer.write_eof()
    except OSError:
        writer.close()


def handler(port, allowed):
    async def relay(reader, writer):
        upstream = None
        try:
            if not await allowed.includes(writer.get_extra_info("peername")[0]):
                return
            source, upstream = await asyncio.open_connection("127.0.0.1", port)
            await asyncio.gather(copy(reader, upstream), copy(source, writer))
        except OSError:
            pass  # the service is not running; the app shows that itself
        finally:
            for side in (writer, upstream):
                if side:
                    side.close()

    return relay


async def main():
    gateways = [entry["Gateway"] for entry in subnets("bridge") if entry.get("Gateway")]
    allowed = AppNetwork()
    servers = []
    for gateway in gateways:
        for port in PORTS:
            try:
                servers.append(
                    await asyncio.start_server(handler(port, allowed), gateway, port)
                )
                print(f"Relaying {gateway}:{port} to 127.0.0.1:{port}", flush=True)
            except OSError as exc:
                # An earlier relay, or a service that listens on every address.
                print(f"Not relaying {gateway}:{port}: {exc}", flush=True)
    if not servers:
        return
    await asyncio.gather(*(server.serve_forever() for server in servers))


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        sys.exit(0)
