"""Managed, isolated image inference. No torch imports in the API process."""

import asyncio
import base64
import hashlib
import json
import os
import secrets
import signal
import math
import re
import sys
from contextlib import aclosing
from pathlib import Path

import httpx
from filelock import FileLock, Timeout

from app.config import settings
from app.services.dependencies.pip_persistence import runtime_tag
from app.voice.hf_cache import ensure_hf_env, hf_home

HERE = Path(__file__).parent
REQUIREMENTS = HERE / "image-generation-requirements.txt"


INPAINTING_VERSION = 3


def specifications(profile=None):
    module = settings.get_modules().get("image_generation")
    if module is None:
        return {}
    models = module.get_models_for_profile(profile or settings.HARDWARE_PROFILE)
    result = {
        m.id: {"repo": m.id.split(":", 1)[1], **m.generation}
        for m in models
        if m.id.startswith(("diffusers:", "mflux:"))
    }

    if (profile or settings.HARDWARE_PROFILE) in {"apple_medium", "apple_large", "apple_xlarge"}:
        from app.services.images.klein_image import MODEL, SPEC

        result[MODEL] = SPEC.copy()
    return result


def specification(model, profile=None):
    spec = specifications(profile).get(model)
    if (
        not spec
        and model.startswith("diffusers:")
        and (profile or settings.HARDWARE_PROFILE).startswith(("apple_", "nvidia_"))
    ):
        module = settings.get_modules().get("image_generation")
        if module:
            for models in module.get_all_profile_models().values():
                match = next((entry for entry in models if entry.id == model), None)
                if match:
                    spec = {"repo": model.split(":", 1)[1], **match.generation}
                    break
    if not spec:
        raise ValueError("Choose an image generation model supported by this hardware profile.")
    if not re.fullmatch(r"[0-9a-f]{40}", spec.get("revision", "")):
        raise ValueError("Image model configuration must pin an immutable revision.")
    for dimension in ("width", "height"):
        value = spec.get(dimension)
        if type(value) is not int or value % 8 or not 64 <= value <= 2048:
            raise ValueError("Image dimensions must be multiples of 8 between 64 and 2048.")
    if type(spec.get("steps")) is not int or not 1 <= spec["steps"] <= 50:
        raise ValueError("Image generation requires between 1 and 50 inference steps.")
    guidance = spec.get("guidance_scale")
    if (
        not isinstance(guidance, (int, float))
        or not math.isfinite(guidance)
        or not 0 <= guidance <= 20
    ):
        raise ValueError("Image guidance must be a finite number between 0 and 20.")
    return spec


def capabilities(model, profile=None):
    spec = specification(model, profile)
    apple = model.startswith("mflux:")
    from app.services.images.klein_image import MODEL

    klein = model == MODEL
    return {
        "img2img": not klein,
        "inpainting": not klein,
        "multi_reference": klein,
        "max_references": 3 if klein else 0,
        "min_dimension": 256,
        "max_dimension": 1024,
        "dimension_step": 16 if apple else 8,
        "max_pixels": 768 * 1024
        if (profile or settings.HARDWARE_PROFILE) in {"apple_medium", "nvidia_small"}
        else 1024 * 1024,
        "min_steps": 1,
        "max_steps": 20,
        "upscalers": ["none", "span", "realesrgan"] if apple else ["none"],
        "defaults": {
            "width": spec["width"],
            "height": spec["height"],
            "steps": spec["steps"],
            "upscaler": "span" if apple else "none",
        },
    }


def generation_options(model, options=None, profile=None):
    # Host validation must use the caller's hardware profile, not a container's default.
    spec = specification(model, profile)
    apple = model.startswith("mflux:")
    limits = capabilities(model, profile)
    if options is not None and (
        not isinstance(options, dict) or set(options) - {"width", "height", "steps", "upscaler"}
    ):
        raise ValueError("Choose supported image settings.")
    values = {
        "width": spec["width"],
        "height": spec["height"],
        "steps": spec["steps"],
        "upscaler": "span" if apple else "none",
        **(options or {}),
    }
    for key in ("width", "height"):
        value = values[key]
        if type(value) is not int or not 256 <= value <= 1024 or value % limits["dimension_step"]:
            raise ValueError(
                f"Image dimensions must be multiples of {limits['dimension_step']} between 256 and 1024."
            )
    if values["width"] * values["height"] > limits["max_pixels"]:
        raise ValueError(
            "This resolution exceeds the selected hardware profile's memory budget. Try 768 × 768 or 768 × 1024."
        )
    if type(values["steps"]) is not int or not 1 <= values["steps"] <= limits["max_steps"]:
        raise ValueError("Choose between 1 and 20 inference steps.")
    if values["upscaler"] not in limits["upscalers"]:
        raise ValueError("Choose an enhancement supported by the selected model.")
    return values


def environment():
    return settings.get_data_dir() / "image-generation" / runtime_tag()


def python_path():
    return environment() / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")


def marker(model, profile=None):
    spec = specification(model, profile)
    digest = hashlib.sha256(json.dumps(spec, sort_keys=True).encode()).hexdigest()
    return environment() / f"{digest}.installed"


def runtime_ready():
    try:
        return (
            python_path().is_file()
            and (environment() / ".runtime-ready").read_text() == REQUIREMENTS.read_text()
        )
    except OSError:
        return False


def installed(model, profile=None):
    from app.services.images import klein_image

    if model == klein_image.MODEL:
        return (profile or settings.HARDWARE_PROFILE).startswith(
            "apple_"
        ) and klein_image.installed()
    if model.startswith("mflux:"):
        from app.services.images import apple_image

        return bool(specifications(profile).get(model)) and apple_image.installed()
    try:
        if not runtime_ready():
            return False
        manifest = json.loads(marker(model, profile).read_text())
        root = Path(manifest["snapshot"])
        cache = hf_home().resolve()
        if not root.resolve().is_relative_to(cache):
            return False
        return bool(manifest["files"]) and all(
            (root / name).resolve().is_relative_to(cache) and (root / name).stat().st_size == size
            for name, size in manifest["files"].items()
        )
    except (ValueError, OSError, KeyError, TypeError):
        return False


def cached_specification(model, profile=None):
    spec = specification(model, profile)
    manifest = json.loads(marker(model, profile).read_text())
    # Load the validated local snapshot directly. No Hub metadata lookup during inference.
    return {**spec, "repo": manifest["snapshot"]}


def host_url():
    return (settings.MODEL_RUNTIME_URL or settings.VOICE_RUNTIME_URL).rstrip("/")


async def is_installed(model):
    if host_url():
        try:
            async with httpx.AsyncClient(timeout=10) as client:
                response = await client.get(
                    f"{host_url()}/v1/images/status",
                    params={"model": model, "profile": settings.HARDWARE_PROFILE},
                )
                response.raise_for_status()
                return bool(response.json()["installed"])
        except (httpx.HTTPError, ValueError, KeyError):
            return False
    return installed(model)


async def _process(command, payload=None, timeout=1800, *, process_group=False, label="Image"):
    """Bounded subprocess, killed on disconnect, task cancellation, or timeout."""
    process = None
    env = {
        **os.environ,
        "PYTHONNOUSERSITE": "1",
        "HF_HOME": str(ensure_hf_env()),
        "HF_HUB_DISABLE_TELEMETRY": "1",
        "PYTHONUNBUFFERED": "1",
    }
    env.pop("PYTHONPATH", None)
    env.pop("VIRTUAL_ENV", None)
    log_dir = settings.get_data_dir() / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    with (log_dir / ("video-generation.log" if label == "Video" else "image-generation.log")).open(
        "ab"
    ) as log:
        try:
            process = await asyncio.create_subprocess_exec(
                *map(str, command),
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=log,
                env=env,
                limit=32 * 1024 * 1024,
                start_new_session=process_group,
            )
            if payload is not None:
                process.stdin.write((json.dumps(payload) + "\n").encode())
                await process.stdin.drain()
            process.stdin.close()
            async with asyncio.timeout(timeout):
                while line := await process.stdout.readline():
                    try:
                        event = json.loads(line)
                    except (ValueError, UnicodeError):
                        log.write(line)
                        log.flush()
                        yield {
                            "event": "status",
                            "message": f"Preparing {label.lower()} generation",
                        }
                        continue
                    if isinstance(event, dict):
                        yield event
                code = await process.wait()
                if code:
                    log.write(f"\n{label} worker exited with status {code}\n".encode())
                    log.flush()
                    if code < 0:
                        raise RuntimeError(
                            f"The {label.lower()} worker was stopped unexpectedly (signal {-code}). Close other model tasks to free memory and retry."
                        )
                    raise RuntimeError(
                        f"The {label.lower()} worker failed. Check data/logs/{label.lower()}-generation.log for details."
                    )
        except TimeoutError:
            raise RuntimeError(
                "Image generation timed out. Retry with a smaller model or increase its timeout."
            ) from None
        finally:
            if process is not None:
                if process_group:
                    from contextlib import suppress

                    # The encoder may outlive a worker stopped by its memory guard.
                    with suppress(ProcessLookupError):
                        os.killpg(process.pid, signal.SIGKILL)
                elif process.returncode is None:
                    process.kill()
                if process.returncode is None:
                    await process.wait()


async def _lock():
    # Hardware is shared across backend/Python runtimes. Keep this lock outside
    # the platform-keyed environment so mounted API/host runtimes coordinate.
    directory = environment().parent
    directory.mkdir(parents=True, exist_ok=True)
    lock = FileLock(directory / ".worker.lock", timeout=0)
    while True:
        try:
            lock.acquire()
            return lock
        except Timeout:
            await asyncio.sleep(0.2)


async def local_events(
    operation,
    model,
    *,
    prompt="",
    seed=None,
    timeout=600,
    profile=None,
    image=None,
    upscaler="span",
    options=None,
    strength=0.6,
    mask=None,
    working=None,
    references=None,
):
    from app.services.images import klein_image

    if references and model != klein_image.MODEL:
        raise ValueError("Select Klein MLX to combine numbered reference images.")
    if model == klein_image.MODEL:
        async with aclosing(
            klein_image.local_events(
                operation,
                model,
                prompt=prompt,
                seed=seed,
                timeout=timeout,
                profile=profile,
                references=references,
                options=options,
                image=image,
                mask=mask,
            )
        ) as stream:
            async for event in stream:
                yield event
        return
    if mask is not None and (operation != "generate" or image is None):
        raise ValueError("Inpainting requires a source image.")
    if operation == "generate" and image is not None:
        from app.services.images.input import normalize, validate_strength

        chosen = generation_options(model, options, profile)
        strength = validate_strength(strength, chosen["steps"])
        if working is None:
            working = await asyncio.to_thread(
                normalize, image, mask, (chosen["width"], chosen["height"])
            )
        image = base64.b64encode(working.source).decode()
        mask = base64.b64encode(working.mask).decode() if working.mask is not None else None
    if model.startswith("mflux:"):
        from app.services.images import apple_image

        async with aclosing(
            apple_image.local_events(
                operation,
                model,
                prompt=prompt,
                seed=seed,
                timeout=timeout,
                profile=profile,
                image=image,
                upscaler=upscaler,
                options=options,
                strength=strength,
                mask=mask,
                working=working,
            )
        ) as stream:
            async for event in stream:
                yield event
        return
    if operation not in {"install", "generate"}:
        raise ValueError("Upscaling requires the Apple Silicon image pipeline.")
    spec = specification(model, profile)
    overrides = generation_options(model, options, profile) if operation == "generate" else {}
    if operation == "install" and installed(model, profile):
        yield {"event": "done", "already_installed": True}
        return
    yield {"event": "status", "message": "Waiting for the image worker"}
    try:
        async with asyncio.timeout(timeout if operation == "generate" else 1800):
            lock = await _lock()
    except TimeoutError:
        raise RuntimeError(
            "The image worker is busy. Wait for the current task to finish and retry."
        ) from None
    try:
        if operation == "install":
            if not runtime_ready():
                yield {
                    "event": "status",
                    "message": "Preparing isolated image generation environment",
                }
                if not python_path().exists():
                    async with aclosing(
                        _process([sys.executable, "-m", "venv", environment()])
                    ) as stream:
                        async for event in stream:
                            yield event
                # Install the host's CUDA build explicitly; never install CUDA wheels on macOS.
                if (profile or settings.HARDWARE_PROFILE).startswith("nvidia"):
                    async with aclosing(
                        _process(
                            [
                                python_path(),
                                "-m",
                                "pip",
                                "install",
                                "torch>=2.6,<3",
                                "--index-url",
                                "https://download.pytorch.org/whl/cu128",
                            ]
                        )
                    ) as stream:
                        async for event in stream:
                            yield event
                async with aclosing(
                    _process([python_path(), "-m", "pip", "install", "-r", REQUIREMENTS])
                ) as stream:
                    async for event in stream:
                        yield event
                marker_path = environment() / ".runtime-ready"
                temporary = marker_path.with_suffix(".part")
                temporary.write_text(REQUIREMENTS.read_text())
                temporary.replace(marker_path)
        elif not installed(model, profile):
            raise RuntimeError(
                "Install this image model in Settings → Modules → Image Generation first."
            )
        payload = {
            "operation": operation,
            "spec": {**cached_specification(model, profile), **overrides}
            if operation == "generate"
            else spec,
            "hf_home": str(hf_home()),
            "device": "mps"
            if (profile or settings.HARDWARE_PROFILE).startswith("apple")
            else "cuda",
            "prompt": prompt,
            **({"image": image, "strength": strength} if image is not None else {}),
            **({"mask": mask} if mask is not None else {}),
            "seed": secrets.randbelow(2**32) if seed is None else seed,
        }
        done = False
        manifest = None
        async with aclosing(
            _process(
                [python_path(), "-I", HERE / "diffusion_worker.py"],
                payload,
                timeout=1800 if operation == "install" else timeout,
            )
        ) as stream:
            async for event in stream:
                if event["event"] == "error":
                    if event.get("code") == "runtime":
                        (environment() / ".runtime-ready").unlink(missing_ok=True)
                    raise RuntimeError(event["message"])
                if event["event"] == "done":
                    done = True
                    manifest = event.get("manifest")
                yield event
        if not done:
            raise RuntimeError("The image worker exited without a result. Please retry.")
        if operation == "install":
            if not manifest:
                raise RuntimeError(
                    "Model download did not return its files. Please retry installation."
                )
            marker_path = marker(model, profile)
            temporary = marker_path.with_suffix(".part")
            temporary.write_text(json.dumps(manifest))
            temporary.replace(marker_path)
    finally:
        lock.release()


async def events(operation, model, **kwargs):
    working = kwargs.pop("working", None)
    kwargs.setdefault("profile", settings.HARDWARE_PROFILE)
    if not host_url():
        async with aclosing(local_events(operation, model, working=working, **kwargs)) as stream:
            async for event in stream:
                yield event
        return
    try:
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(
                5460 if operation == "install" else float(kwargs.get("timeout", 600)) + 60,
                connect=10,
            )
        ) as client:
            if operation == "generate" and kwargs.get("image") is not None:
                response = await client.get(
                    f"{host_url()}/v1/images/status",
                    params={"model": model, "profile": kwargs["profile"]},
                )
                response.raise_for_status()
                capability = "inpainting" if kwargs.get("mask") is not None else "img2img"
                capabilities = response.json().get("capabilities", {})
                legacy_inpainting = (
                    kwargs.get("mask") is not None
                    and model.startswith("mflux:")
                    and capabilities.get("inpainting_version") != INPAINTING_VERSION
                )
                if capabilities.get(capability) is not True or legacy_inpainting:
                    raise RuntimeError(
                        "The image runtime is outdated. Restart RealOpen-AI (stop and rerun make native-dev), then retry. Your source and mask have been kept."
                    )
            async with client.stream(
                "POST",
                f"{host_url()}/v1/images/{operation}",
                json={"model": model, **kwargs},
            ) as response:
                response.raise_for_status()
                async for line in response.aiter_lines():
                    if line:
                        event = json.loads(line)
                        if event.get("event") == "error":
                            raise RuntimeError(event["message"])
                        yield event
    except httpx.HTTPError:
        raise RuntimeError(
            "Cannot reach the image worker. Restart the native runtime and retry."
        ) from None


async def generate(
    prompt,
    model,
    *,
    seed=None,
    timeout=600,
    on_progress=None,
    options=None,
    image=None,
    strength=0.6,
    mask=None,
    working=None,
    references=None,
):
    if not isinstance(prompt, str) or not prompt.strip() or len(prompt) > 4000:
        raise ValueError("Describe the image in 1–4000 characters.")
    if mask is not None and image is None:
        raise ValueError("Inpainting requires a source image.")
    if image is not None:
        from app.services.images.input import normalize

        chosen = generation_options(model, options)
        if working is None:
            working = await asyncio.to_thread(
                normalize, image, mask, (chosen["width"], chosen["height"])
            )
        image = base64.b64encode(working.source).decode()
        mask = base64.b64encode(working.mask).decode() if working.mask is not None else None
    result = None
    async with aclosing(
        events(
            "generate",
            model,
            prompt=prompt.strip(),
            **({"references": references} if references else {}),
            **({"image": image, "strength": strength} if image is not None else {}),
            **({"mask": mask} if mask is not None else {}),
            seed=seed,
            timeout=timeout,
            working=working,
            **({"options": options} if options is not None else {}),
        )
    ) as stream:
        async for event in stream:
            if on_progress:
                on_progress(event)
            if event["event"] == "done":
                result = event
    if not result or not result.get("image"):
        raise RuntimeError("The image worker returned no image. Please retry.")
    from app.services.images.input import validate_output

    chosen = generation_options(model, options)
    scale = 4 if model.startswith("mflux:") and chosen["upscaler"] != "none" else 1
    image, _ = await asyncio.to_thread(
        validate_output, result, (chosen["width"], chosen["height"]), seed, scale, working
    )
    result.pop("image")
    return {"image": image, "provider": "Diffusers", "model": model, **result}


def setup_entries(profile):
    module = settings.get_modules().get("image_generation")
    if module is None:
        return []
    return [
        {
            **m.to_dict(),
            "module": "image_generation",
            "provider": "mflux" if m.id.startswith("mflux:") else "diffusers",
            "kind": "image_model",
        }
        for m in module.get_models_for_profile(profile)
        if m.id.startswith(("diffusers:", "mflux:"))
    ]


async def install_events(profile, *, index_offset=0, total_models=None):
    entries = setup_entries(profile)
    for index, entry in enumerate(entries, index_offset):
        common = {
            "model": entry["id"],
            "module": "image_generation",
            "provider": entry["provider"],
            "kind": "image_model",
            "index": index,
            "total_models": total_models or len(entries),
        }
        yield {**common, "event": "pull_start"}
        try:
            async with aclosing(events("install", entry["id"], profile=profile)) as stream:
                async for event in stream:
                    if event["event"] == "status":
                        yield {
                            **common,
                            "event": "pull_status",
                            "status": event["message"],
                        }
            yield {**common, "event": "pull_done"}
        except (RuntimeError, ValueError, OSError) as exc:
            yield {**common, "event": "pull_error", "error": str(exc)}
