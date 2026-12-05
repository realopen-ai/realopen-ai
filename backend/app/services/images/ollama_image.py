"""Ollama image generation adapter for the verified legacy native image API.

Discovery uses advertised capabilities, never model-name keywords. Ollama 0.32.6
removed this API; installed weights and a usable runtime are separate states.
"""

import asyncio
import json
import re
import secrets
from contextlib import aclosing

import httpx

from app.config import settings
from app.services.images import diffusion, input as image_input


def name(model):
    value = model.removeprefix("ollama:")
    if not value or len(value) > 200 or any(c.isspace() for c in value):
        raise ValueError("Choose an installed Ollama image model.")
    return value if ":" in value.rsplit("/", 1)[-1] else value + ":latest"


def limits(profile=None):
    return {
        "img2img": False,
        "inpainting": False,
        "multi_reference": False,
        "min_dimension": 256,
        "max_dimension": 1024,
        "dimension_step": 16,
        "max_pixels": 768 * 1024
        if (profile or settings.HARDWARE_PROFILE) in {"apple_medium", "nvidia_small"}
        else 1024**2,
        "min_steps": 1,
        "max_steps": 20,
        "upscalers": ["none"],
        "defaults": {"width": 512, "height": 512, "steps": 4, "upscaler": "none"},
    }


def generation_options(options=None, profile=None):
    caps = limits(profile)
    if options is not None and (
        not isinstance(options, dict) or set(options) - {"width", "height", "steps", "upscaler"}
    ):
        raise ValueError("Choose supported image settings.")
    values = {**caps["defaults"], **(options or {})}
    if any(
        type(values[k]) is not int or not 256 <= values[k] <= 1024 or values[k] % 16
        for k in ("width", "height")
    ):
        raise ValueError("Ollama image dimensions must be multiples of 16 between 256 and 1024.")
    if values["width"] * values["height"] > caps["max_pixels"]:
        raise ValueError("This resolution exceeds the hardware profile's image memory budget.")
    if type(values["steps"]) is not int or not 1 <= values["steps"] <= 20:
        raise ValueError("Choose between 1 and 20 inference steps.")
    if values["upscaler"] != "none":
        raise ValueError(
            "Choose Original for this Ollama model; automatic upscaling is not supported by this backend."
        )
    return values


def runtime_reason(version):
    match = re.fullmatch(r"(\d+)\.(\d+)\.(\d+)", str(version))
    if not match:
        return (
            "This Ollama build's image API has not been verified. Select a supported image backend."
        )
    if tuple(map(int, match.groups())) >= (0, 32, 6):
        return f"Ollama {version} is not supported for image generation. Ollama removed this feature in 0.32.6. Your model is downloaded; choose an MLX or Diffusers model, or use a compatible Ollama version."
    return None


async def _details(client, ident, version, digest=None):
    response = await client.post("/api/show", json={"model": name(ident)})
    response.raise_for_status()
    info = response.json()
    if not isinstance(info, dict):
        raise ValueError("Invalid Ollama model metadata.")
    capabilities = info.get("capabilities")
    if not isinstance(capabilities, list) or "image" not in capabilities:
        return None
    reason = runtime_reason(version)
    if info.get("remote_host"):
        reason = "Select a local Ollama image model. Remote image generation is not enabled."
    return {
        "id": "ollama:" + ident if ident.startswith(("mflux:", "diffusers:", "ollama:")) else ident,
        "title": ident + " · Ollama",
        "backend": "ollama",
        "installed": True,
        "available": reason is None,
        "unavailable_reason": reason,
        "runtime_version": version,
        "model_digest": digest,
        **limits(),
    }


async def models(profile=None):
    try:
        async with (
            asyncio.timeout(10),
            httpx.AsyncClient(base_url=settings.OLLAMA_BASE_URL.rstrip("/"), timeout=8) as client,
        ):
            tags, version_response = await asyncio.gather(
                client.get("/api/tags"), client.get("/api/version")
            )
            tags.raise_for_status()
            version_response.raise_for_status()
            inventory, runtime = tags.json(), version_response.json()
            if (
                not isinstance(inventory, dict)
                or not isinstance(runtime, dict)
                or not isinstance(inventory.get("models"), list)
            ):
                return []
            version = runtime.get("version")
            semaphore = asyncio.Semaphore(4)

            async def describe(tag):
                ident = tag.get("name")
                if not isinstance(ident, str):
                    return None
                async with semaphore:
                    try:
                        return await _details(client, ident, version, tag.get("digest"))
                    except (httpx.HTTPError, ValueError, TypeError):
                        return None

            entries = await asyncio.gather(
                *(describe(tag) for tag in inventory["models"] if isinstance(tag, dict))
            )
            return [{**entry, **limits(profile)} for entry in entries if entry is not None]
    except (TimeoutError, httpx.HTTPError, ValueError, TypeError):
        return []


async def describe(model, profile=None):
    requested = name(model)
    for entry in await models(profile):
        if name(entry["id"]) == requested:
            return {**entry, "id": model}
    raise ValueError(
        "This Ollama image model is unavailable or does not advertise image generation. Start Ollama and select an installed image model."
    )


async def generate(
    prompt, model, *, seed=None, options=None, on_progress=None, timeout=600, **kwargs
):
    if (
        kwargs.get("image") is not None
        or kwargs.get("mask") is not None
        or kwargs.get("working") is not None
    ):
        raise ValueError(
            "This Ollama image API supports text-to-image only; choose an editing-capable model for reference images or masks."
        )
    if not isinstance(prompt, str) or not prompt.strip() or len(prompt) > 4000:
        raise ValueError("Describe the image in 1–4000 characters.")
    if seed is not None and (type(seed) is not int or not 0 <= seed < 2**32):
        raise ValueError("Choose a whole-number seed between 0 and 4294967295.")
    chosen = generation_options(options)
    info = await describe(model)
    if not info["available"]:
        raise RuntimeError(info["unavailable_reason"])
    actual_seed = secrets.randbelow(2**32) if seed is None else seed
    if on_progress:
        on_progress({"event": "status", "message": "Waiting for the image worker"})
    lock = None
    try:
        async with asyncio.timeout(timeout):
            lock = await diffusion._lock()
            if on_progress:
                on_progress({"event": "status", "message": "Generating with Ollama"})
            result = None
            payload = {
                "model": name(model),
                "prompt": prompt.strip(),
                "stream": True,
                "width": chosen["width"],
                "height": chosen["height"],
                "steps": chosen["steps"],
                "options": {"seed": actual_seed},
                "keep_alive": 0,
            }
            async with httpx.AsyncClient(timeout=httpx.Timeout(timeout, connect=10)) as client:
                async with client.stream(
                    "POST", settings.OLLAMA_BASE_URL.rstrip("/") + "/api/generate", json=payload
                ) as response:
                    if response.is_error:
                        raise RuntimeError(
                            "Ollama could not generate this image. Check that its runtime supports image generation."
                        )
                    # Byte-bounded decoding avoids unbounded aiter_lines buffers.
                    async with aclosing(_events(response)) as events:
                        async for event in events:
                            if isinstance(event.get("model"), str) and name(event["model"]) != name(
                                model
                            ):
                                raise RuntimeError(
                                    "Ollama returned a result for a different model."
                                )
                            if event.get("error"):
                                raise RuntimeError(str(event["error"])[:500])
                            completed, total = event.get("completed"), event.get("total")
                            if (
                                type(completed) is int
                                and type(total) is int
                                and 0 <= completed <= total
                                and total > 0
                            ):
                                if on_progress:
                                    on_progress(
                                        {
                                            "event": "progress",
                                            "stage": "Generating with Ollama",
                                            "completed": completed,
                                            "total": total,
                                        }
                                    )
                            if event.get("image"):
                                if result is not None:
                                    raise RuntimeError(
                                        "Ollama returned multiple image results unexpectedly."
                                    )
                                result = event
                            if event.get("done") is True:
                                if result is None:
                                    raise RuntimeError(
                                        "Ollama finished without returning an image."
                                    )
                                break
                        else:
                            raise RuntimeError("Ollama image generation ended before completion.")
            record = {
                "image": result["image"],
                "width": chosen["width"],
                "height": chosen["height"],
                "seed": actual_seed,
            }
            image, _ = await asyncio.to_thread(
                image_input.validate_output,
                record,
                (chosen["width"], chosen["height"]),
                actual_seed,
                1,
            )
            return {
                "image": image,
                "width": chosen["width"],
                "height": chosen["height"],
                "seed": actual_seed,
                "provider": "Ollama",
                "model": model,
                "model_digest": info["model_digest"],
            }
    except httpx.HTTPError:
        raise RuntimeError("Cannot reach Ollama. Start its runtime and retry.") from None
    except TimeoutError:
        raise RuntimeError(
            "Ollama image generation timed out. Close other model tasks and retry."
        ) from None
    finally:
        if lock is not None:
            lock.release()


def _event(line):
    try:
        value = json.loads(line)
    except (ValueError, UnicodeError) as exc:
        raise RuntimeError("Ollama returned an invalid image event.") from exc
    if not isinstance(value, dict):
        raise RuntimeError("Ollama returned an invalid image event.")
    return value


async def _events(response):
    buffer = bytearray()
    async for chunk in response.aiter_bytes():
        buffer.extend(chunk)
        if len(buffer) > 28_100_000:
            raise RuntimeError("Ollama's image response exceeded the supported size.")
        while b"\n" in buffer:
            line, _, rest = buffer.partition(b"\n")
            buffer = bytearray(rest)
            if line.strip():
                yield _event(line)
    if buffer.strip():
        yield _event(buffer)
