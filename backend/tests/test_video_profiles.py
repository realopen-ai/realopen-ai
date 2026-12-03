"""Profile/model routing and isolated worker contracts; no claimed CUDA timings."""

import base64
from contextlib import nullcontext
import importlib.util
import io
import json
from pathlib import Path
import sys
from types import SimpleNamespace

import numpy as np
from PIL import Image
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.config import Settings
from app.api import video as api
from app.services import video_runtime as runtime
from app.services.video_inference.catalog import MODEL, DISTILLED, DEV, MODELS, selection
from app.services.video_inference.rope import temporal_positions


@pytest.mark.parametrize(
    "profile,expected",
    [
        ("apple_medium", MODEL),
        ("apple_large", MODEL),
        ("apple_xlarge", DISTILLED),
        ("nvidia_medium", MODEL),
        ("nvidia_large", DISTILLED),
        ("nvidia_xlarge", DISTILLED),
    ],
)
def test_profile_defaults_match_module_setup_plan(profile, expected):
    assert selection(profile=profile)[0] == expected
    settings = Settings(HARDWARE_PROFILE=profile)
    assert (
        settings.get_modules()["video_generation"].get_models_for_profile(profile)[0].id == expected
    )


@pytest.mark.parametrize(
    "profile,model",
    [
        ("apple_medium", DISTILLED),
        ("apple_xlarge", DEV),
        ("nvidia_large", DEV),
        ("nvidia_small", MODEL),
        ("cpu_large", MODEL),
        ("apple_medium", "../escape"),
    ],
)
def test_disallowed_models_never_resolve(profile, model):
    with pytest.raises(ValueError):
        selection(model, profile)


def test_real_hardware_capacity_overrides_profile_label(monkeypatch):
    monkeypatch.setattr(runtime.platform, "system", lambda: "Darwin")
    monkeypatch.setattr(runtime.platform, "machine", lambda: "arm64")
    monkeypatch.setattr(runtime, "hardware", lambda: {"ram": 16, "vram": 0})
    assert runtime.eligible("apple_medium", MODEL)
    assert not runtime.eligible("apple_xlarge", DISTILLED)
    monkeypatch.setattr(runtime, "hardware", lambda: {"ram": 48, "vram": 0})
    assert runtime.eligible("apple_xlarge", DISTILLED)
    monkeypatch.setattr(runtime.platform, "system", lambda: "Linux")
    monkeypatch.setattr(runtime, "hardware", lambda: {"ram": 64, "vram": 12})
    assert runtime.eligible("nvidia_medium", DISTILLED)
    assert not runtime.eligible("nvidia_xlarge", DEV)
    monkeypatch.setattr(runtime, "hardware", lambda: {"ram": 64, "vram": 32})
    assert runtime.eligible("nvidia_xlarge", DEV)
    assert not runtime.eligible("nvidia_small", MODEL)


def test_catalogue_defaults_evidence_and_independent_readiness(monkeypatch):
    monkeypatch.setattr(runtime.platform, "system", lambda: "Darwin")
    monkeypatch.setattr(runtime.platform, "machine", lambda: "arm64")
    monkeypatch.setattr(runtime, "hardware", lambda: {"ram": 64, "vram": 0})
    monkeypatch.setattr(runtime, "installed", lambda model, *args: model == MODEL)
    report = runtime.local_status("apple_xlarge")
    assert report["model"] == DISTILLED and report["eligible"] and not report["installed"]
    choices = {m["id"]: m for m in report["models"]}
    assert choices[DISTILLED]["default"] and choices[DISTILLED]["evidence"] == "public"
    assert choices[MODEL]["installed"] and choices[MODEL]["evidence"] == "local"
    assert runtime.local_status("apple_xlarge", MODEL)["installed"]


def test_13b_causal_frame_coordinates_keep_first_frame_zero():
    assert temporal_positions(4) == [0, 1 / 24, 9 / 24, 17 / 24]
    assert MODELS[DISTILLED]["layers"] == 48 and MODELS[DISTILLED]["head_dim"] == 128
    assert MODELS[MODEL]["layers"] == 28 and MODELS[MODEL]["head_dim"] == 64


@pytest.mark.asyncio
async def test_host_payload_pins_selected_model_and_backend(monkeypatch, tmp_path):
    monkeypatch.setattr(runtime.settings, "HARDWARE_PROFILE", "nvidia_xlarge")
    monkeypatch.setattr(runtime, "root", lambda: tmp_path)
    monkeypatch.setattr(runtime, "eligible", lambda *args: True)
    monkeypatch.setattr(runtime, "installed", lambda *args: True)
    captured = []

    class Lock:
        def release(self):
            captured.append("released")

    async def lock():
        return Lock()

    async def process(command, payload, **kwargs):
        captured.append((payload, kwargs))
        yield {"event": "done", "video": "data"}

    monkeypatch.setattr(runtime.diffusion, "_lock", lock)
    monkeypatch.setattr(runtime.diffusion, "_process", process)
    assert [e async for e in runtime.local_events("generate", model=DEV, prompt="Motion")][-1][
        "event"
    ] == "done"
    payload, options = captured[0]
    assert payload["model"] == DEV and payload["backend"] == "cuda"
    assert options["timeout"] == 1830 and options["process_group"]
    assert captured[-1] == "released"


def test_api_saves_selected_model_and_rejects_forged_choice(monkeypatch):
    monkeypatch.setattr(api.settings, "HARDWARE_PROFILE", "apple_large")
    monkeypatch.setattr(type(api.settings), "is_module_enabled", lambda *args: True)

    async def status(model=None):
        return {"eligible": True, "installed": True, "model": model, "models": []}

    monkeypatch.setattr(runtime, "status", status)
    seen = []
    monkeypatch.setattr(
        api.video_jobs,
        "create",
        lambda operation, parameters, image: seen.append(parameters) or {"id": "job"},
    )
    image = io.BytesIO()
    Image.new("RGB", (64, 64)).save(image, "PNG")
    app = FastAPI()
    app.include_router(api.router, prefix="/api")
    with TestClient(app) as client:
        payload = {
            "prompt": "gentle movement",
            "image": base64.b64encode(image.getvalue()).decode(),
            "model": DISTILLED,
        }
        assert client.post("/api/studio/video/generate", json=payload).status_code == 202
        assert seen[0]["model"] == DISTILLED
        assert (
            client.post("/api/studio/video/generate", json={**payload, "model": DEV}).status_code
            == 422
        )


@pytest.mark.parametrize(
    "model,vram,expected_policy,pipeline_name",
    [
        (MODEL, 12, "sequential", "image"),
        (DISTILLED, 24, "model", "condition"),
        (DEV, 32, "model", "condition"),
    ],
)
def test_cuda_worker_contracts_without_loading_large_models(
    monkeypatch, tmp_path, model, vram, expected_policy, pipeline_name
):
    """Exercise the real orchestration with explicit stand-ins for unavailable GPU libraries."""
    sys.path.insert(0, str(runtime.HERE / "video_inference"))
    spec = importlib.util.spec_from_file_location(
        "cuda_contract", runtime.HERE / "video_inference/cuda_pipeline.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    calls = {}

    class Tensor:
        def __init__(self, device="cpu"):
            self.device = device

        def to(self, device):
            return Tensor(device if device == "cuda" else self.device)

        def cpu(self):
            return Tensor()

        def __getitem__(self, key):
            return Tensor(self.device)

    class Encoder:
        @classmethod
        def from_pretrained(cls, *args, **kwargs):
            calls["text_quant"] = kwargs["quantization_config"]
            return cls()

        def eval(self):
            return self

        def to(self, *args):
            return self

        def __call__(self, *args, **kwargs):
            return [Tensor()]

    class Tokenizer:
        @classmethod
        def from_pretrained(cls, *args, **kwargs):
            return cls()

        def __call__(self, *args, **kwargs):
            return SimpleNamespace(input_ids=Tensor(), attention_mask=Tensor())

    class Component:
        @classmethod
        def from_single_file(cls, *args, **kwargs):
            if "quantization_config" in kwargs:
                calls["transformer_quant"] = kwargs["quantization_config"]
                calls["transformer_config"] = json.loads(
                    (Path(kwargs["config"]) / "config.json").read_text()
                )
            return cls()

        def enable_tiling(self):
            calls["tiling"] = True

        def enable_slicing(self):
            pass

    class Pipeline:
        def __init__(self, **kwargs):
            self.vae = kwargs["vae"]

        def enable_sequential_cpu_offload(self):
            calls["offload"] = "sequential"

        def enable_model_cpu_offload(self):
            calls["offload"] = "model"

        def __call__(self, **kwargs):
            calls["options"] = kwargs
            assert kwargs["prompt_embeds"].device == "cuda"
            if model == DEV:
                assert kwargs["negative_prompt_embeds"].device == "cuda"
            kwargs["callback_on_step_end"](self, 0, None, {})
            return SimpleNamespace(frames=np.zeros((1, 25, 2, 2, 3)))

        def maybe_free_model_hooks(self):
            calls["freed"] = True

    class ImagePipeline(Pipeline):
        def __init__(self, **kwargs):
            super().__init__(**kwargs)
            calls["pipeline"] = "image"

    class ConditionPipeline(Pipeline):
        def __init__(self, **kwargs):
            super().__init__(**kwargs)
            calls["pipeline"] = "condition"

    cuda = SimpleNamespace(
        is_available=lambda: True,
        mem_get_info=lambda: (int((vram - 1) * 1024**3), vram * 1024**3),
        set_per_process_memory_fraction=lambda fraction: calls.update(fraction=fraction),
        is_bf16_supported=lambda: True,
        empty_cache=lambda: None,
    )
    torch = SimpleNamespace(
        cuda=cuda,
        bfloat16="bf16",
        float16="fp16",
        set_num_threads=lambda n: None,
        inference_mode=nullcontext,
        Generator=lambda **kwargs: SimpleNamespace(manual_seed=lambda n: n),
    )
    monkeypatch.setitem(sys.modules, "torch", torch)
    monkeypatch.setitem(
        sys.modules,
        "transformers",
        SimpleNamespace(
            T5EncoderModel=Encoder, T5Tokenizer=Tokenizer, QuantoConfig=lambda **kwargs: kwargs
        ),
    )
    monkeypatch.setitem(
        sys.modules,
        "diffusers",
        SimpleNamespace(
            AutoencoderKLLTXVideo=Component,
            LTXVideoTransformer3DModel=Component,
            LTXImageToVideoPipeline=ImagePipeline,
            LTXConditionPipeline=ConditionPipeline,
            FlowMatchEulerDiscreteScheduler=SimpleNamespace(from_config=lambda c: c),
            QuantoConfig=lambda **kwargs: kwargs,
        ),
    )
    for name in ("transformer", "scheduler", "vae"):
        folder = tmp_path / "cuda-config" / name
        folder.mkdir(parents=True)
        (folder / ("scheduler_config.json" if name == "scheduler" else "config.json")).write_text(
            "{}"
        )
    image = io.BytesIO()
    Image.new("RGB", (2, 2)).save(image, "PNG")
    events = []
    result = module.generate_frames(
        tmp_path,
        {
            "image": base64.b64encode(image.getvalue()).decode(),
            "prompt": "move",
            "seconds": 1,
            "seed": 42,
            "profile": "nvidia_xlarge",
        },
        MODELS[model],
        lambda **event: events.append(event),
    )
    assert (
        result.dtype == np.uint8
        and calls["offload"] == expected_policy
        and calls["pipeline"] == pipeline_name
    )
    assert calls["transformer_quant"] == {"weights_dtype": "int8"} and calls["text_quant"] == {
        "weights": "int8"
    }
    assert calls["transformer_config"]["num_layers"] == MODELS[model]["layers"]
    assert calls["options"]["num_inference_steps"] == MODELS[model]["steps"]
    assert ("timesteps" in calls["options"]) == (model != DEV)
    assert calls["tiling"] and calls["freed"] and events[-1]["steps"] == MODELS[model]["steps"]


def test_settings_install_selected_optional_model_uses_shared_installer(monkeypatch):
    from app.api import modules

    monkeypatch.setattr(modules.settings, "HARDWARE_PROFILE", "apple_large")
    seen = []

    async def install_events(*, model=None):
        seen.append(model)
        yield {"event": "pull_done", "model": model}

    monkeypatch.setattr(runtime, "install_events", install_events)
    app = FastAPI()
    app.include_router(modules.router, prefix="/api")
    with TestClient(app) as client:
        response = client.post(
            "/api/modules/install", json={"module": "video_generation", "model": DISTILLED}
        )
        assert response.status_code == 200 and "install_complete" in response.text
        assert seen == [DISTILLED]
        assert (
            client.post(
                "/api/modules/install", json={"module": "video_generation", "model": DEV}
            ).status_code
            == 422
        )
