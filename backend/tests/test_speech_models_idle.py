"""The speech models leave the memory when nobody speaks or listens."""

import asyncio
import gc
import time
from types import SimpleNamespace
import weakref

import pytest

from app.config import settings
from app.voice import idle
from app.voice.asr import mlx_engine, qwen3
from app.voice.tts import pocket


class Model:
    def transcribe(self, *_args, **_kwargs):
        return "hello"


SPEC = SimpleNamespace(model="m", revision="main", language="English", voice="mary")
ENGINES = [
    (mlx_engine.MlxQwen3AsrEngine, mlx_engine, "_SESSION_CACHE", "_load_session_sync"),
    (qwen3.Qwen3AsrEngine, qwen3, "_MODEL_CACHE", "_load_model_sync"),
    (pocket.PocketTtsEngine, pocket, "_MODEL_CACHE", "_load_model"),
]


@pytest.fixture(params=ENGINES, ids=["mlx", "qwen", "pocket"])
def case(request, monkeypatch):
    kind, module, cache, load = request.param
    monkeypatch.setattr(idle, "_engines", weakref.WeakSet())
    monkeypatch.setattr(idle, "_last_use", 0.0)
    monkeypatch.setattr(module, cache, {})
    monkeypatch.setattr(module, "_LOAD_FAILURES", {})
    loads = []

    def loaded(self):
        model = Model()
        model.source = "test"
        loads.append(weakref.ref(model))
        return model

    monkeypatch.setattr(kind, load, loaded)
    return SimpleNamespace(engine=kind(SPEC), other=kind(SPEC), loads=loads, module=module)


def wait(monkeypatch, seconds):
    now = time.monotonic() + seconds
    monkeypatch.setattr(idle.time, "monotonic", lambda: now)


def test_unused_models_are_freed_and_load_again(case, monkeypatch):
    async def run():
        await case.engine.warm_up()
        await case.other.warm_up()
        assert len(case.loads) == 1  # shared
        await asyncio.sleep(0.01)  # the running step still holds the loaded model
        wait(monkeypatch, settings.VOICE_UNLOAD_IDLE_SEC - 5)
        assert not idle.release_idle()
        wait(monkeypatch, 10)
        assert idle.release_idle()
        gc.collect()
        assert case.loads[0]() is None  # really gone, not only forgotten
        assert not case.engine.status()["loaded"]
        assert not idle.release_idle()  # nothing left
        await case.engine.warm_up()
        assert len(case.loads) == 2 and case.engine.status()["loaded"]

    asyncio.run(run())


def test_nothing_is_freed_during_work(case, monkeypatch):
    async def run():
        await case.engine.warm_up()
        wait(monkeypatch, 10_000)
        lock = getattr(case.module, "_SYNTHESIS_LOCK", None) or case.engine._lock
        async with lock:
            assert not idle.release_idle()
        # The time counts from the end of the work.
        assert not idle.release_idle()
        wait(monkeypatch, 10_000)
        assert idle.release_idle()

    asyncio.run(run())


def test_an_open_recording_keeps_the_model(case, monkeypatch):
    if case.module is pocket:
        pytest.skip("speaks only")

    async def run():
        await case.engine.start_stream()
        wait(monkeypatch, 10_000)
        assert not idle.release_idle()
        await case.engine.cancel()
        wait(monkeypatch, 10_000)
        assert idle.release_idle()

    asyncio.run(run())


def test_zero_keeps_them(monkeypatch):
    monkeypatch.setattr(settings, "VOICE_UNLOAD_IDLE_SEC", 0)
    asyncio.run(asyncio.wait_for(idle.monitor(), 1))
