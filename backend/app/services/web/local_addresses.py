"""Keeps the page reader away from this computer and its network.

A web page can ask the model to read "http://localhost/api/…" or the page of the
router. Only an address that the user typed themselves is read there.
"""

import asyncio
from contextvars import ContextVar
import ipaddress
import re
import socket

import httpcore

_typed: ContextVar[frozenset[str]] = ContextVar("addresses_typed_by_the_user", default=frozenset())
_ADDRESS_RE = re.compile(r"\[[0-9a-f:.]+\](?::\d+)?|[\w.-]+(?:(?<=\w):\d+)?", re.IGNORECASE)
_DEFAULT_PORTS = ("", ":80", ":443")


def _addresses(text: str) -> list[str]:
    # The dots and dashes after a name are cut here: in the pattern, a long line
    # of dashes would take minutes.
    found = (address.rstrip(".-") for address in _ADDRESS_RE.findall(text))
    return [address for address in found if address]


def remember_typed(texts: list[str]) -> None:
    """Note the addresses in the user's own messages of this conversation."""
    _typed.set(
        frozenset(address.casefold() for text in texts for address in _addresses(text))
    )


def _was_typed(host: str, port: int) -> bool:
    host = f"[{host}]" if ":" in host else host
    names = {f"{host}:{port}"}
    if f":{port}" in _DEFAULT_PORTS:
        names.add(host)
    return not names.isdisjoint(_typed.get())


def _is_public(address: str) -> bool:
    ip = ipaddress.ip_address(address.split("%")[0])
    return (getattr(ip, "ipv4_mapped", None) or ip).is_global


class _PublicBackend(httpcore.AsyncNetworkBackend):
    """Connects to the very address that was checked, also after a redirect."""

    def __init__(self, backend):
        self._backend = backend

    async def connect_tcp(self, host, port, timeout=None, local_address=None, socket_options=None):
        async def connect(address):
            return await self._backend.connect_tcp(
                address, port, timeout, local_address, socket_options
            )

        if _was_typed(host.casefold(), port):
            return await connect(host)
        try:
            found = await asyncio.get_running_loop().getaddrinfo(
                host, port, type=socket.SOCK_STREAM
            )
        except OSError as error:
            raise httpcore.ConnectError(str(error)) from error
        # IPv4 first: a network without working IPv6 answers with a long silence.
        addresses = sorted({item[4][0] for item in found}, key=lambda ip: (":" in ip, ip))
        if not addresses or not all(map(_is_public, addresses)):
            raise httpcore.ConnectError(
                f"{host} is on the user's own computer or network. It is read only when "
                "the user gives this address."
            )
        for address in addresses[:-1]:
            try:
                return await connect(address)
            except (httpcore.ConnectError, httpcore.ConnectTimeout):
                continue
        return await connect(addresses[-1])

    async def connect_unix_socket(self, *args, **kwargs):
        raise httpcore.ConnectError("Socket files are not web pages.")

    async def sleep(self, seconds):
        await self._backend.sleep(seconds)


def public_only(client):
    """Restrict an httpx client; a configured proxy still resolves names itself."""
    pool = getattr(client._transport, "_pool", None)
    if pool is not None:
        pool._network_backend = _PublicBackend(pool._network_backend)
    return client
