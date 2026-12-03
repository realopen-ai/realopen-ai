"""Managed, serialized host inference; ML frameworks never enter the API process."""

from contextlib import aclosing
import json
from pathlib import Path
import platform
import sys

import httpx
import os
from app.config import settings
from app.services import diffusion
from app.services.pip_persistence import runtime_tag

MODEL = "ltx:Lightricks/LTX-Video-2B-0.9.8"
REVISION = "8984fa25007f376c1a299016d0957a37a2f797bb"
HERE = Path(__file__).parent
REQUIREMENTS = HERE / "video-generation-requirements.txt"


def root():
    return settings.get_data_dir() / "video-generation" / runtime_tag()


def eligible(profile=None):
    return (
        platform.system() == "Darwin"
        and platform.machine() == "arm64"
        and os.sysconf("SC_PHYS_PAGES") * os.sysconf("SC_PAGE_SIZE") >= 15 * 1024**3
        and (profile or settings.HARDWARE_PROFILE)
        in {"apple_medium", "apple_large", "apple_xlarge"}
    )


def installed():
    try:
        manifest = json.loads((root() / "installed.json").read_text())
        base = (root() / "models").resolve()
        return (
            (root() / "runtime/bin/python").is_file()
            and (root() / ".runtime-ready").read_text() == REQUIREMENTS.read_text()
            and manifest["revision"] == REVISION
            and {
                "ltxv-2b-0.9.8-distilled.safetensors",
                "text_encoder/config.json",
                "tokenizer/spiece.model",
            }.issubset(manifest["files"])
            and any(
                name.startswith("text_encoder/model-") and name.endswith(".safetensors")
                for name in manifest["files"]
            )
            and all(
                (base / name).resolve().is_relative_to(base)
                and (base / name).is_file()
                and (base / name).stat().st_size == size
                for name, size in manifest["files"].items()
            )
        )
    except (OSError, ValueError, KeyError, TypeError):
        return False


async def status():
    if diffusion.host_url():
        try:
            async with httpx.AsyncClient(timeout=10) as client:
                response = await client.get(
                    diffusion.host_url() + "/v1/video/status",
                    params={"profile": settings.HARDWARE_PROFILE},
                )
                response.raise_for_status()
                value = response.json()
                return {
                    "eligible": value.get("eligible") is True,
                    "installed": value.get("installed") is True,
                }
        except (httpx.HTTPError, ValueError):
            return {"eligible": False, "installed": False}
    return {"eligible": eligible(), "installed": installed()}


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


async def local_events(operation, profile=None, **payload):
    if not eligible(profile):
        raise ValueError(
            "Video generation requires a supported Apple Silicon profile with at least 16 GB memory."
        )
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
                    [python, "-m", "pip", "install", "-r", REQUIREMENTS],
                    timeout=1800,
                    process_group=True,
                    label="Video",
                )
            ) as stream:
                async for event in stream:
                    yield event
        elif operation != "generate" or not installed():
            raise ValueError("Install the Video Generation module in Models before generating.")
        request = {**payload, "operation": operation, "root": str(root())}
        if operation == "install":
            request["reuse"] = str(settings.get_data_dir() / "experiments/ltx-video-2b")
        done = False
        async with aclosing(
            diffusion._process(
                [python, "-I", HERE / "video_inference/worker.py"],
                request,
                timeout=1800 if operation == "install" else 930,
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
                        (root() / ".runtime-ready").write_text(REQUIREMENTS.read_text())
                yield event
        if not done:
            raise RuntimeError("The video worker exited without a result.")
    finally:
        lock.release()


async def install_events(*, index_offset=0, total_models=1):
    common = {
        "model": MODEL,
        "module": "video_generation",
        "provider": "ltx",
        "kind": "video_model",
        "index": index_offset,
        "total_models": total_models,
    }
    yield {**common, "event": "pull_start"}
    try:
        async with aclosing(events("install")) as stream:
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
