"""Managed, serialized host inference; ML frameworks never enter the API process."""

from contextlib import aclosing
import json
from pathlib import Path
import platform
import sys
import subprocess
from functools import lru_cache

import httpx
import os
from app.config import settings
from app.services.images import diffusion
from app.services.dependencies.pip_persistence import runtime_tag

from app.services.video.inference.catalog import (
    MODEL,
    MODELS,
    PROFILES,
    REVISION,
    CONFIG_REVISION,
    backend,
    selection,
)

HERE = Path(__file__).parent
REQUIREMENTS = HERE / "video-generation-requirements.txt"


def requirements(profile=None):
    return HERE / (
        "video-cuda-requirements.txt"
        if backend(profile or settings.HARDWARE_PROFILE) == "cuda"
        else "video-generation-requirements.txt"
    )


@lru_cache(maxsize=1)
def hardware():
    ram = (
        os.sysconf("SC_PHYS_PAGES") * os.sysconf("SC_PAGE_SIZE") / 1024**3
        if hasattr(os, "sysconf")
        else 0
    )
    vram = 0
    try:
        result = subprocess.run(
            ["nvidia-smi", "--query-gpu=memory.total", "--format=csv,noheader,nounits"],
            capture_output=True,
            text=True,
            timeout=5,
            check=True,
        )
        vram = float(result.stdout.splitlines()[0].strip()) / 1024
    except (OSError, ValueError, IndexError, subprocess.SubprocessError):
        pass
    return {"ram": ram, "vram": vram}


def reason(profile, model):
    if profile not in PROFILES:
        return "Video generation is not enabled for this hardware profile."
    _, spec = selection(model, profile)
    if profile.startswith("apple_") and (
        platform.system() != "Darwin" or platform.machine() != "arm64"
    ):
        return "This profile requires an Apple Silicon host runtime."
    if profile.startswith("nvidia_") and (
        platform.system() != "Linux" or hardware()["vram"] < (30 if spec["key"] == "13b-dev" else 7)
    ):
        return "This model requires a compatible NVIDIA Linux/WSL2 runtime with sufficient VRAM."
    if hardware()["ram"] < spec["min_ram"] - 1:
        return f"This model requires at least {spec['min_ram']} GB system memory."
    return ""


def root():
    return settings.get_data_dir() / "video-generation" / runtime_tag()


def eligible(profile=None, model=None):
    profile = profile or settings.HARDWARE_PROFILE
    try:
        selected, _ = selection(model, profile)
        return not reason(profile, selected)
    except ValueError:
        return False


def manifest_path(model):
    return root() / (
        "installed.json" if model == MODEL else f"installed-{MODELS[model]['key']}.json"
    )


def installed(model=None, profile=None):
    profile = profile or settings.HARDWARE_PROFILE
    try:
        selected, spec = selection(model)
        manifest = json.loads(manifest_path(selected).read_text())
        base = (root() / "models").resolve()
        files = manifest["files"]
        return (
            (root() / "runtime/bin/python").is_file()
            and (root() / ".runtime-ready").read_text() == requirements(profile).read_text()
            and manifest["revision"] == REVISION
            and manifest.get("model", MODEL) == selected
            and {spec["checkpoint"], "text_encoder/config.json", "tokenizer/spiece.model"}.issubset(
                files
            )
            and any(
                name.startswith("text_encoder/model-") and name.endswith(".safetensors")
                for name in files
            )
            and (
                backend(profile) != "cuda"
                or (
                    manifest.get("config_revision") == CONFIG_REVISION
                    and all(
                        (root() / "cuda-config" / name).is_file()
                        for name in (
                            "transformer/config.json",
                            "vae/config.json",
                            "scheduler/scheduler_config.json",
                        )
                    )
                )
            )
            and all(
                (base / name).resolve().is_relative_to(base)
                and (base / name).is_file()
                and (base / name).stat().st_size == size
                for name, size in files.items()
            )
        )
    except (OSError, ValueError, KeyError, TypeError):
        return False


def local_status(profile=None, model=None):
    profile = profile or settings.HARDWARE_PROFILE
    candidates = PROFILES.get(profile, ())
    selected, _ = selection(model, profile if candidates else None)
    choices = []
    for ident in candidates:
        spec = MODELS[ident]
        message = reason(profile, ident)
        choices.append(
            {
                "id": ident,
                "label": spec["label"],
                "default": ident == candidates[0],
                "eligible": not message,
                "installed": installed(ident, profile),
                "reason": message,
                "continuation": profile.startswith("apple_") and ident == MODEL,
                "steps": spec["steps"],
                "precision": "INT8" if backend(profile) == "cuda" else "Q8",
                "evidence": "local"
                if profile.startswith("apple_") and ident == MODEL
                else "public",
            }
        )
    return {
        "eligible": eligible(profile, selected),
        "installed": installed(selected, profile),
        "model": selected,
        "models": choices,
    }


async def status(model=None):
    if diffusion.host_url():
        try:
            async with httpx.AsyncClient(timeout=15) as client:
                response = await client.get(
                    diffusion.host_url() + "/v1/video/status",
                    params={
                        "profile": settings.HARDWARE_PROFILE,
                        **({"model": model} if model else {}),
                    },
                )
                response.raise_for_status()
                value = response.json()
                return {
                    "eligible": value.get("eligible") is True,
                    "installed": value.get("installed") is True,
                    "model": value.get("model", model or MODEL),
                    "models": value.get("models", []),
                }
        except (httpx.HTTPError, ValueError):
            return {
                "eligible": False,
                "installed": False,
                "model": model or selection(profile=settings.HARDWARE_PROFILE)[0]
                if settings.HARDWARE_PROFILE in PROFILES
                else MODEL,
                "models": [],
            }
    return local_status(model=model)


async def events(operation, **payload):
    if not diffusion.host_url():
        async with aclosing(local_events(operation, **payload)) as stream:
            async for event in stream:
                yield event
        return
    async with httpx.AsyncClient(timeout=httpx.Timeout(1800, connect=10)) as client:
        async with client.stream(
            "POST",
            diffusion.host_url() + "/v1/video/" + operation,
            json={**payload, "profile": settings.HARDWARE_PROFILE},
        ) as response:
            response.raise_for_status()
            async for line in response.aiter_lines():
                if len(line) > 24_000_000:
                    raise RuntimeError("Video runtime response is too large.")
                if line:
                    yield json.loads(line)


async def local_events(operation, profile=None, model=None, **payload):
    profile = profile or settings.HARDWARE_PROFILE
    selected, spec = selection(model, profile)
    if not eligible(profile, selected):
        raise ValueError(reason(profile, selected))
    if operation == "continue" and (not profile.startswith("apple_") or selected != MODEL):
        raise ValueError("Video continuation requires the LTX-Video 2B MLX runtime.")
    yield {"event": "status", "stage": "waiting", "message": "Waiting for the model runtime"}
    lock = await diffusion._lock()
    try:
        python = root() / "runtime/bin/python"
        if operation == "install":
            root().mkdir(parents=True, exist_ok=True)
            if not python.is_file():
                async with aclosing(
                    diffusion._process(
                        [sys.executable, "-m", "venv", root() / "runtime"],
                        process_group=True,
                        label="Video",
                    )
                ) as stream:
                    async for event in stream:
                        yield event
            async with aclosing(
                diffusion._process(
                    [python, "-m", "pip", "install", "-r", requirements(profile)],
                    timeout=1800,
                    process_group=True,
                    label="Video",
                )
            ) as stream:
                async for event in stream:
                    yield event
        elif operation not in {"generate", "continue"} or not installed(selected, profile):
            raise ValueError("Install the Video Generation module in Models before generating.")
        request = {
            **payload,
            "model": selected,
            "backend": backend(profile),
            "profile": profile,
            "operation": operation,
            "root": str(root()),
        }
        if operation == "install":
            request["reuse"] = str(settings.get_data_dir() / "experiments/ltx-video-2b")
        done = False
        async with aclosing(
            diffusion._process(
                [python, "-I", HERE / "inference/worker.py"],
                request,
                timeout=1800
                if operation == "install"
                else 1830
                if spec["key"] == "13b-dev"
                else 930,
                process_group=True,
                label="Video",
            )
        ) as stream:
            async for event in stream:
                if event.get("event") == "error":
                    if event.get("code") == "runtime":
                        (root() / ".runtime-ready").unlink(missing_ok=True)
                    raise RuntimeError(event.get("message", "Video generation failed."))
                if event.get("event") == "done":
                    done = True
                    if operation == "install":
                        (root() / ".runtime-ready").write_text(requirements(profile).read_text())
                yield event
        if not done:
            raise RuntimeError("The video worker exited without a result.")
    finally:
        lock.release()


async def install_events(*, index_offset=0, total_models=1, model=None):
    selected, _ = selection(model, settings.HARDWARE_PROFILE)
    common = {
        "model": selected,
        "module": "video_generation",
        "provider": "ltx",
        "kind": "video_model",
        "index": index_offset,
        "total_models": total_models,
    }
    yield {**common, "event": "pull_start"}
    try:
        async with aclosing(events("install", model=selected)) as stream:
            async for event in stream:
                if event.get("event") != "done":
                    yield {
                        **common,
                        "event": "pull_status",
                        "status": event.get("message", "Preparing video runtime"),
                    }
        yield {**common, "event": "pull_done"}
    except (OSError, RuntimeError, ValueError, httpx.HTTPError):
        yield {
            **common,
            "event": "pull_error",
            "error": "Video model setup failed. Check the runtime log and retry.",
        }
