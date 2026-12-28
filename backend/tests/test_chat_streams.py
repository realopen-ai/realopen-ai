import asyncio

import pytest

from app.services.chat.streams import ActiveChatStream, start_stream, stop_stream
from app.services.chat import streams as chat_streams


@pytest.mark.asyncio
async def test_stream_continues_after_subscriber_disconnects():
    release = asyncio.Event()

    async def source():
        yield 'data: {"event":"message","message":{"content":"one"}}\n\n'
        await release.wait()
        yield 'data: {"event":"done"}\n\n'
        yield "data: [DONE]\n\n"

    stream = await start_stream("disconnect-test", source())
    subscriber = stream.subscribe()
    first = await anext(subscriber)
    assert first.startswith("id: 1\n")
    await subscriber.aclose()

    release.set()
    await asyncio.wait_for(stream.task, timeout=1)
    assert stream.done is True
    assert len(stream.events) == 3


@pytest.mark.asyncio
async def test_explicit_stop_cancels_the_backend_owned_task():
    interrupted = asyncio.Event()

    async def source():
        try:
            yield 'data: {"event":"message","message":{"content":"partial"}}\n\n'
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            interrupted.set()
            yield 'data: {"event":"interrupted"}\n\n'
            yield "data: [DONE]\n\n"

    stream = await start_stream("stop-test", source())
    await asyncio.sleep(0)
    assert await stop_stream("stop-test") is True
    await asyncio.wait_for(stream.task, timeout=1)

    assert interrupted.is_set()
    assert any('"interrupted"' in event for event in stream.events)
    assert stream.events[-1].endswith("data: [DONE]\n\n")


@pytest.mark.asyncio
async def test_generation_done_tracks_persisted_reconnect_checkpoint():
    stream = ActiveChatStream(conversation_id="checkpoint")
    await stream.publish('data: {"event":"message","message":{"content":"# Hi"}}\n\n')
    await stream.publish('data: {"event":"generation_done","generationDuration":1}\n\n')
    await stream.publish('data: {"event":"tool_call","tool_call":{"id":"1"}}\n\n')
    await stream.finish()

    assert stream.persisted_through == 2
    resumed = [event async for event in stream.subscribe(stream.persisted_through)]
    assert len(resumed) == 1
    assert '"event":"tool_call"' in resumed[0]


@pytest.mark.asyncio
async def test_coder_round_checkpoint_advances_the_durable_reconnect_cursor():
    stream = ActiveChatStream(conversation_id="coder-checkpoint")
    await stream.publish('data: {"event":"thinking","thinking":"coder round"}\n\n')
    await stream.publish(
        'data: {"event":"persistence_checkpoint","agent":"coder","round":1}\n\n'
    )
    await stream.publish(
        'data: {"event":"thinking_start","agent":"coder","round":2}\n\n'
    )
    await stream.finish()

    assert stream.persisted_through == 2
    resumed = [event async for event in stream.subscribe(stream.persisted_through)]
    assert len(resumed) == 1
    assert '"round":2' in resumed[0]


@pytest.mark.asyncio
async def test_idle_heartbeats_do_not_finish_or_pollute_the_buffer_and_later_rounds_arrive(
    monkeypatch,
):
    monkeypatch.setattr(chat_streams, "HEARTBEAT_SECONDS", 0.01)
    stream = ActiveChatStream(conversation_id="slow-summary")
    subscriber = stream.subscribe()
    assert await asyncio.wait_for(anext(subscriber), 1) == ": keep-alive\n\n"
    assert await asyncio.wait_for(anext(subscriber), 1) == ": keep-alive\n\n"
    assert not stream.done and stream.events == []
    await stream.publish(
        'data: {"event":"thinking","thinking":"Continue after summary timeout"}\n\n'
    )
    assert (await anext(subscriber)).startswith("id: 1\n")
    await stream.publish("data: [DONE]\n\n")
    await stream.finish()
    assert (await anext(subscriber)).endswith("data: [DONE]\n\n")
    with pytest.raises(StopAsyncIteration):
        await anext(subscriber)


@pytest.mark.asyncio
async def test_subscriber_cancel_during_idle_wait_does_not_cancel_agent_task(
    monkeypatch,
):
    release = asyncio.Event()

    async def source():
        await release.wait()
        yield "data: [DONE]\n\n"

    stream = await start_stream("idle-disconnect", source())
    subscriber = stream.subscribe()
    pending = asyncio.create_task(anext(subscriber))
    await asyncio.sleep(0)
    pending.cancel()
    with pytest.raises(asyncio.CancelledError):
        await pending
    assert not stream.task.done()
    release.set()
    await stream.task
    assert stream.done


@pytest.mark.asyncio
async def test_closing_the_app_saves_the_answers_being_written(monkeypatch):
    monkeypatch.setattr(chat_streams, "_active", {})
    saved = []

    async def answer(name):
        try:
            yield "data: {}\n\n"
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            await asyncio.sleep(0.01)  # writing to the database takes a moment
            saved.append(name)

    async def finished():
        yield "data: [DONE]\n\n"

    running = [await start_stream(name, answer(name)) for name in ("one", "two")]
    done = await start_stream("done", finished())
    await done.task
    await asyncio.sleep(0)

    await chat_streams.shutdown()

    assert sorted(saved) == ["one", "two"]
    assert all(stream.done for stream in running)
    assert not done.cancel_requested


@pytest.mark.asyncio
async def test_an_answer_that_does_not_stop_cannot_hold_up_closing(monkeypatch):
    monkeypatch.setattr(chat_streams, "_active", {})
    monkeypatch.setattr(chat_streams, "SHUTDOWN_SECONDS", 0.01)
    release = asyncio.Event()

    async def stuck():
        try:
            yield "data: {}\n\n"
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            await release.wait()

    stream = await start_stream("stuck", stuck())
    await asyncio.sleep(0)
    await asyncio.wait_for(chat_streams.shutdown(), 1)
    assert not stream.done
    release.set()
    await stream.task


@pytest.mark.asyncio
async def test_heartbeats_fill_the_silence_without_interrupting_the_source(monkeypatch):
    monkeypatch.setattr(chat_streams, "HEARTBEAT_SECONDS", 0.01)

    async def source():
        async with asyncio.timeout(5):  # only works when one task reads it all
            yield "one"
            await asyncio.sleep(0.05)
            yield "two"

    chunks = [chunk async for chunk in chat_streams.with_heartbeats(source())]
    assert [c for c in chunks if c != ": keep-alive\n\n"] == ["one", "two"]
    assert ": keep-alive\n\n" in chunks


@pytest.mark.asyncio
async def test_heartbeats_pass_on_errors_and_close_the_source():
    closed = asyncio.Event()

    async def waiting():
        try:
            yield "one"
            await asyncio.Event().wait()
        finally:
            closed.set()

    async def failing():
        yield "one"
        raise RuntimeError("broken")

    relay = chat_streams.with_heartbeats(waiting())
    assert await anext(relay) == "one"
    await relay.aclose()
    assert closed.is_set()

    with pytest.raises(RuntimeError, match="broken"):
        [chunk async for chunk in chat_streams.with_heartbeats(failing())]
