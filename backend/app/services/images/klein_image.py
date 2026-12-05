"""Explicit MLX Klein backend, reusing pinned local Ollama weights offline."""

import asyncio
import base64
import io
import json
import os
from pathlib import Path
import secrets
import tempfile
from contextlib import aclosing

from PIL import Image, ImageOps

from app.services.images import apple_image, input as image_input

MODEL = "mflux:black-forest-labs/FLUX.2-klein-4B"
SOURCE_SHA = "50a0c0ab15ac55078483105dc0aa5d0e3ba6a5103309f511adb85f3e3ab186e3"
SPEC = {
    "repo": "black-forest-labs/FLUX.2-klein-4B",
    "revision": SOURCE_SHA[:40],
    "width": 768,
    "height": 768,
    "steps": 4,
    "guidance_scale": 1.0,
}
MAX_REFERENCES = 3


def assets():
    return apple_image.root() / "klein-model"


def installed():
    try:
        manifest = json.loads((assets() / "installed.json").read_text())
        return (
            apple_image.runtime_ready("mlx")
            and manifest["version"] == 1
            and manifest["source_sha256"] == SOURCE_SHA
            and bool(manifest["files"])
            and all(
                (assets() / name).resolve().is_relative_to(assets().resolve())
                and (assets() / name).is_file()
                and (assets() / name).stat().st_size == size
                for name, size in manifest["files"].items()
            )
        )
    except (OSError, ValueError, KeyError, TypeError):
        return False


def normalize_references(references):
    if not isinstance(references, list) or not 1 <= len(references) <= MAX_REFERENCES:
        raise ValueError("Choose one to three reference images, in the order used in your prompt.")
    result = []
    for encoded in references:
        # Preserve each image's aspect ratio. Avoid large reference token sequences.
        data = image_input.prepare(encoded)
        with Image.open(io.BytesIO(data)) as picture:
            if min(picture.size) < 16:
                raise ValueError("Reference images must be at least 16 pixels on each side.")
            picture.thumbnail((512, 512), Image.Resampling.LANCZOS)
            if min(picture.size) < 16:
                raise ValueError("Choose a less narrow reference image.")
            width, height = (n - n % 16 for n in picture.size)
            picture = ImageOps.fit(picture, (width, height), method=Image.Resampling.LANCZOS)
            result.append(image_input._png(picture.convert("RGB")))
    return result


async def local_events(
    operation,
    model,
    *,
    prompt="",
    seed=None,
    timeout=600,
    profile=None,
    references=None,
    options=None,
    **kwargs,
):
    from app.services.images import diffusion
    from app.config import settings

    if model != MODEL or not (profile or settings.HARDWARE_PROFILE).startswith("apple_"):
        raise ValueError("Klein MLX references require Apple Silicon.")
    if kwargs.get("image") is not None or kwargs.get("mask") is not None:
        raise ValueError(
            "Use Klein's numbered reference images instead of an edit mask or change strength."
        )
    if operation not in {"install", "generate"}:
        raise ValueError("Unsupported Klein operation.")
    if not apple_image.runtime_ready("mlx"):
        raise RuntimeError("Set up the Apple Silicon image runtime before preparing Klein.")
    chosen = diffusion.generation_options(model, options, profile)
    if operation == "generate" and not installed():
        raise RuntimeError("Prepare the local Klein model in Studio first.")
    if operation == "generate":
        references = await asyncio.to_thread(normalize_references, references) if references else []
    yield {"event": "status", "message": "Waiting for the image worker"}
    lock = None
    try:
        async with asyncio.timeout(timeout):
            lock = await diffusion._lock()
            if operation == "install":
                if installed():
                    yield {"event": "done"}
                    return
                payload = {
                    "operation": "prepare",
                    "model_root": str(assets()),
                    "ollama_root": str(
                        Path(
                            os.environ.get("OLLAMA_MODELS", str(Path.home() / ".ollama/models"))
                        ).expanduser()
                    ),
                }
                async with aclosing(
                    diffusion._process(
                        [
                            apple_image.python("mlx"),
                            "-I",
                            Path(__file__).with_name("klein_image_worker.py"),
                        ],
                        payload,
                        timeout=timeout,
                    )
                ) as stream:
                    done = False
                    async for event in stream:
                        if event.get("event") == "error":
                            raise RuntimeError(event["message"])
                        done |= event.get("event") == "done"
                        yield event
                    if not done:
                        raise RuntimeError("Klein preparation did not finish. Please retry.")
                return
            seed = secrets.randbelow(2**32) if seed is None else seed
            with tempfile.TemporaryDirectory(prefix="klein-job-", dir=apple_image.root()) as folder:
                folder = Path(folder)
                paths = []
                for index, data in enumerate(references):
                    path = folder / f"reference-{index + 1}.png"
                    path.write_bytes(data)
                    paths.append(str(path))
                original = folder / "original.png"
                payload = {
                    "operation": "generate",
                    "model_root": str(assets()),
                    "references": paths,
                    "output": str(original),
                    "prompt": prompt,
                    "seed": seed,
                    **chosen,
                }
                async with aclosing(
                    diffusion._process(
                        [
                            apple_image.python("mlx"),
                            "-I",
                            Path(__file__).with_name("klein_image_worker.py"),
                        ],
                        payload,
                        timeout=timeout,
                    )
                ) as stream:
                    done = False
                    async for event in stream:
                        if event.get("event") == "error":
                            raise RuntimeError(event["message"])
                        if event.get("event") == "done":
                            done = True
                        else:
                            yield event
                    if not done:
                        raise RuntimeError("Klein exited before completing the image.")
                output = original
                if chosen["upscaler"] != "none":
                    output = folder / "enhanced.png"
                    async with aclosing(
                        apple_image._stage(
                            "upscale",
                            {
                                "operation": "upscale",
                                "upscaler": chosen["upscaler"],
                                "input": str(original),
                                "output": str(output),
                            },
                            timeout,
                        )
                    ) as stream:
                        async for event in stream:
                            yield event
                scale = 1 if chosen["upscaler"] == "none" else 4
                yield {
                    "event": "done",
                    "image": base64.b64encode(output.read_bytes()).decode(),
                    "original_data": base64.b64encode(original.read_bytes()).decode(),
                    "width": chosen["width"] * scale,
                    "height": chosen["height"] * scale,
                    "seed": seed,
                    "upscaler": chosen["upscaler"],
                    "provider": "MLX",
                }
    except TimeoutError:
        raise RuntimeError(
            "Klein timed out. Try smaller images or close other model tasks."
        ) from None
    finally:
        if lock:
            lock.release()
