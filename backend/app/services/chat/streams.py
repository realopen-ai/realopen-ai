"""Connection-independent buffering for live chat SSE streams."""

from __future__ import annotations

import asyncio
import json
import time
from dataclasses import dataclass, field
from typing import AsyncIterator
from uuid import uuid4

HEARTBEAT_SECONDS = 15.0
FINISHED_RETENTION_SECONDS = 600.0
SHUTDOWN_SECONDS = 5.0


@dataclass
class ActiveChatStream:
    conversation_id: str
    stream_id: str = field(default_factory=lambda: str(uuid4()))
    events: list[str] = field(default_factory=list)
    # Sequence number of the latest durable snapshot boundary. chat.py
    # persists the assistant blocks before yielding generation_done or a
    # delegated coder's persistence_checkpoint event.
    persisted_through: int = 0
    done: bool = False
    cancel_requested: bool = False
    replaceable: bool = True
    task: asyncio.Task | None = None
    finished_at: float | None = None
    condition: asyncio.Condition = field(default_factory=asyncio.Condition)

    async def publish(self, chunk: str) -> None:
        async with self.condition:
            sequence = len(self.events) + 1
            framed = f"id: {sequence}\n{chunk}" if chunk.startswith("data:") else chunk
            self.events.append(framed)
            if chunk.startswith("data: "):
                payload = chunk.split("\n", 1)[0][6:]
                try:
                    if json.loads(payload).get("event") in {
                        "generation_done",
                        "persistence_checkpoint",
                    }:
                        self.persisted_through = sequence
                except (json.JSONDecodeError, AttributeError):
                    pass
            self.condition.notify_all()

    async def finish(self) -> None:
        async with self.condition:
            self.done = True
            self.finished_at = time.monotonic()
            self.condition.notify_all()

    async def subscribe(self, after: int = 0) -> AsyncIterator[str]:
        cursor = max(0, after)
        while True:
            heartbeat = False
            async with self.condition:
                while cursor >= len(self.events) and not self.done:
                    try:
                        await asyncio.wait_for(self.condition.wait(), HEARTBEAT_SECONDS)
                    except TimeoutError:
                        heartbeat = True
                        break
                batch = self.events[cursor:]
                finished = self.done
            if heartbeat and not batch and not finished:
                # Transport-only: never buffer, number or persist heartbeats.
                yield ": keep-alive\n\n"
            for event in batch:
                cursor += 1
                yield event
            if finished and cursor >= len(self.events):
                return


_active: dict[str, ActiveChatStream] = {}


async def start_stream(
    conversation_id: str,
    source: AsyncIterator[str],
    *,
    replace_existing: bool = True,
    replaceable: bool = True,
) -> ActiveChatStream:
    now = time.monotonic()
    # Scheduled chats may never be opened, so expire their replay buffers
    # even if nobody requests those conversation IDs again.
    expired = [
        ident
        for ident, stream in _active.items()
        if stream.finished_at is not None and now - stream.finished_at > FINISHED_RETENTION_SECONDS
    ]
    for ident in expired:
        _active.pop(ident)
    previous = _active.get(conversation_id)
    if previous and not previous.done and previous.task:
        if not replace_existing or not previous.replaceable:
            await source.aclose()
            raise ValueError("A response is already running in this conversation.")
        previous.cancel_requested = True
        previous.task.cancel()

    stream = ActiveChatStream(conversation_id=conversation_id, replaceable=replaceable)
    _active[conversation_id] = stream

    async def pump() -> None:
        try:
            async for chunk in source:
                await stream.publish(chunk)
        finally:
            try:
                await source.aclose()
            finally:
                await stream.finish()

    stream.task = asyncio.create_task(pump())
    return stream


def get_stream(conversation_id: str) -> ActiveChatStream | None:
    stream = _active.get(conversation_id)
    if stream and stream.finished_at is not None and time.monotonic() - stream.finished_at > FINISHED_RETENTION_SECONDS:
        _active.pop(conversation_id, None)
        return None
    return stream


async def with_heartbeats(source: AsyncIterator[str]) -> AsyncIterator[str]:
    """Relay an unbuffered stream, with a sign of life while it is silent.

    One task reads the whole source, which a timeout must not interrupt. Closing
    this stream cancels it, so the source still notices that the reader left.
    """
    chunks: asyncio.Queue[str | None] = asyncio.Queue()

    async def pump() -> None:
        try:
            async for chunk in source:
                chunks.put_nowait(chunk)
        finally:
            try:
                await source.aclose()
            finally:
                chunks.put_nowait(None)

    task = asyncio.create_task(pump())
    try:
        while True:
            try:
                chunk = await asyncio.wait_for(chunks.get(), HEARTBEAT_SECONDS)
            except TimeoutError:
                yield ": keep-alive\n\n"
                continue
            if chunk is None:
                break
            yield chunk
        await task
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)


async def stop_stream(conversation_id: str) -> bool:
    stream = _active.get(conversation_id)
    if not stream or stream.done or not stream.task:
        return False
    stream.cancel_requested = True
    stream.task.cancel()
    return True


async def shutdown() -> None:
    """Stop the running answers, which saves what they have written so far.

    The server ends the process right after the app has closed, so nothing else
    would give them the time to do it.
    """
    tasks = []
    for stream in _active.values():
        if not stream.done and stream.task:
            stream.cancel_requested = True
            stream.task.cancel()
            tasks.append(stream.task)
    if tasks:
        await asyncio.wait(tasks, timeout=SHUTDOWN_SECONDS)
