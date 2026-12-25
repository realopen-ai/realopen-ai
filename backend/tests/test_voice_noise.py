"""Noise must not become a spoken message such as "Yes." or "The."."""

from types import SimpleNamespace

import pytest

from app.voice.asr import may_be_noise
from app.voice.asr import mlx_engine, qwen3

PCM = b"\x01\x00" * 16000


class Model:
    """Writes `forced` when told the language, `free` when it may choose."""

    def __init__(self, forced, free, error=None):
        self.forced, self.free, self.error = forced, free, error
        self.languages = []

    # mlx_qwen3_asr.Session
    def init_streaming(self, language=None, **_):
        return SimpleNamespace(text="", language=language)

    def feed_audio(self, samples, state):
        return state

    def finish_streaming(self, state):
        self.languages.append(state.language)
        return SimpleNamespace(text=self.forced)

    # both packages
    def transcribe(self, audio, context="", language=None):
        self.languages.append(language)
        if language is None and self.error:
            raise self.error
        result = SimpleNamespace(text=self.forced if language else self.free)
        return [result] if isinstance(audio, tuple) else result


def engine_with(model, runtime, language="English"):
    spec = SimpleNamespace(model="m", revision="main", language=language)
    if runtime == "mlx":
        engine = mlx_engine.MlxQwen3AsrEngine(spec)
        engine._session, engine._streaming_api = model, True
    else:
        engine = qwen3.Qwen3AsrEngine(spec)
        engine._loaded = qwen3._LoadedModel(qwen_asr=model, torch=None, source="s")
    return engine


async def transcript(engine):
    await engine.start_stream()
    await engine.feed_audio(PCM)
    return await engine.finish_stream()


@pytest.mark.asyncio
@pytest.mark.parametrize("runtime", ["mlx", "transformers"])
@pytest.mark.parametrize(
    "forced,free,expected,languages",
    [
        ("The.", "", "", ["English", None]),
        ("Yes.", "", "", ["English", None]),
        # A real short answer stays as it was written in the configured language.
        ("No.", "Não.", "No.", ["English", None]),
        # A sentence is never checked: it would only be slower.
        ("What time is it in Paris?", "", "What time is it in Paris?", ["English"]),
        ("", "", "", ["English"]),
    ],
)
async def test_short_words_need_speech(runtime, forced, free, expected, languages):
    model = Model(forced, free)
    assert await transcript(engine_with(model, runtime)) == expected
    assert model.languages == languages


@pytest.mark.asyncio
@pytest.mark.parametrize("runtime", ["mlx", "transformers"])
async def test_a_failed_check_keeps_the_words(runtime):
    model = Model("Yes.", "", error=RuntimeError("out of memory"))
    assert await transcript(engine_with(model, runtime)) == "Yes."


def test_no_second_look_without_a_fixed_language():
    assert not may_be_noise("Yes.", None)
    assert may_be_noise("Yes.", "English")
