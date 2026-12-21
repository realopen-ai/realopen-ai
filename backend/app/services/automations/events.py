"""Notify connected clients when new automation chats become available."""

import asyncio
from collections.abc import AsyncIterator

_subscribers: set[asyncio.Queue[None]] = set()


def notify_chats_changed() -> None:
    for queue in _subscribers:
        if not queue.full():
            queue.put_nowait(None)


async def subscribe() -> AsyncIterator[str]:
    queue: asyncio.Queue[None] = asyncio.Queue(maxsize=1)
    _subscribers.add(queue)
    try:
        # Reconnecting clients resync chats created while disconnected.
        yield "data: {}\n\n"
        while True:
            try:
                await asyncio.wait_for(queue.get(), timeout=15.0)
                yield "data: {}\n\n"
            except TimeoutError:
                yield ": keep-alive\n\n"
    finally:
        _subscribers.discard(queue)
