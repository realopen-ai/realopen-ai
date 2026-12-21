"""Managed Apple Silicon pipeline: Quanto conditioning → MLX → SPAN.

Every heavy stage is a separate process. The API never imports ML frameworks.
"""

import asyncio
import base64
import json
import shutil
import secrets
import sys
import tempfile
from contextlib import aclosing
from pathlib import Path

from app.config import settings
from app.voice.hf_cache import hf_home

HERE = Path(__file__).parent
MODEL = "mflux:lesliemore/z-image-turbo-nsfw-v2-GGUF"
REVISION = "7567e753c45bdd16ea9c1c052af97c27a8a4a071"
STAGES = ("encoder", "mlx", "upscale", "blend")


def root():
    from app.services.images import diffusion

    return diffusion.environment() / "apple"


def assets():
    return root() / "models"


def python(stage):
    return root() / stage / "bin/python"


def requirements(stage):
    return HERE / f"apple-{stage}-requirements.txt"


def runtime_ready(stage):
    try:
        return (
            python(stage).is_file()
            and (root() / stage / ".runtime-ready").read_text() == requirements(stage).read_text()
        )
    except OSError:
        return False


def installed():
    try:
        if not all(runtime_ready(stage) for stage in STAGES):
            return False
        manifest = json.loads((assets() / "installed.json").read_text())
        if (
            manifest["version"] != 1
            or manifest.get("revision") != REVISION
            or not manifest["files"]
            or not any(name.startswith("inpaint/") for name in manifest["files"])
            or "segmenter/model.safetensors" not in manifest["files"]
        ):
            return False
        return all(
            bool(Path(name).parts)
            and (assets() / name).resolve().is_relative_to(assets().resolve())
            and (
                Path(name).parts[0].startswith("transformer-mlx-q8.old-")
                or ((assets() / name).is_file() and (assets() / name).stat().st_size == size)
            )
            for name, size in manifest["files"].items()
        )
    except (OSError, ValueError, KeyError, TypeError):
        return False


async def _stage(stage, payload, timeout):
    from app.services.images import diffusion

    request = {"hf_home": str(hf_home()), "root": str(assets()), **payload}
    async with aclosing(
        diffusion._process(
            [python(stage), "-I", HERE / "apple_image_worker.py"],
            request,
            timeout=timeout,
        )
    ) as stream:
        done = False
        async for event in stream:
            if event.get("event") == "error":
                if event.get("code") == "runtime":
                    (root() / stage / ".runtime-ready").unlink(missing_ok=True)
                raise RuntimeError(event.get("message", "Image processing failed."))
            if event.get("event") == "done":
                done = True
            else:
                yield event
        if not done:
            raise RuntimeError(
                "The image worker exited without completing its stage. Please retry."
            )


async def _install():
    from app.services.images import diffusion

    for stage in STAGES:
        if runtime_ready(stage):
            continue
        yield {"event": "status", "message": f"Preparing isolated {stage} environment"}
        if not python(stage).is_file():
            async with aclosing(
                diffusion._process([sys.executable, "-m", "venv", root() / stage])
            ) as stream:
                async for event in stream:
                    yield event
        async with aclosing(
            diffusion._process([python(stage), "-m", "pip", "install", "-r", requirements(stage)])
        ) as stream:
            async for event in stream:
                yield event
        marker = root() / stage / ".runtime-ready"
        temporary = marker.with_suffix(".part")
        temporary.write_text(requirements(stage).read_text())
        temporary.replace(marker)
    for stage, operation in (
        ("mlx", "prepare"),
        ("encoder", "prepare_encoder"),
        ("mlx", "convert"),
        ("mlx", "prepare_inpainting"),
        ("mlx", "prepare_segmenter"),
    ):
        async with aclosing(
            _stage(
                stage,
                {
                    "operation": operation,
                    "reuse": str(settings.get_data_dir() / "model-tests"),
                },
                1800,
            )
        ) as stream:
            async for event in stream:
                yield event
    # Only superseded trees in the managed conversion directory are eligible.
    for obsolete in assets().glob("transformer-mlx-q8.old-*"):
        if obsolete.is_dir() and not obsolete.is_symlink():
            await asyncio.to_thread(shutil.rmtree, obsolete)
    files = {
        str(path.relative_to(assets())): path.stat().st_size
        for path in assets().rglob("*")
        if path.is_file()
        and path.name != "installed.json"
        and not path.name.endswith(".part")
        and not any(".old-" in part or part.startswith(".encoder-") for part in path.parts)
    }
    manifest = assets() / "installed.json"
    temporary = manifest.with_suffix(".part")
    temporary.write_text(json.dumps({"version": 1, "revision": REVISION, "files": files}))
    temporary.replace(manifest)
    yield {"event": "done"}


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
):
    from app.services.images import diffusion

    if not (profile or settings.HARDWARE_PROFILE).startswith("apple_"):
        raise ValueError("MLX image generation requires an Apple Silicon hardware profile.")
    spec = diffusion.specification(model, profile)
    if model != MODEL or spec["revision"] != REVISION:
        raise ValueError("Choose the supported MLX image model.")
    if operation == "generate":
        chosen = diffusion.generation_options(model, options, profile)
        spec = {**spec, **chosen}
        upscaler = chosen["upscaler"]
    if upscaler not in {"none", "span", "realesrgan"}:
        raise ValueError("Choose SPAN or RealESRGAN for upscaling.")
    if operation == "install" and installed():
        yield {"event": "done", "already_installed": True}
        return
    yield {"event": "status", "message": "Waiting for the image worker"}
    lock = None
    try:
        async with asyncio.timeout(5400 if operation == "install" else timeout):
            lock = await diffusion._lock()
            if operation == "install":
                async with aclosing(_install()) as stream:
                    async for event in stream:
                        yield event
                return
            if not installed():
                raise RuntimeError(
                    "Install or repair the image model in Brain → Tools → Image Generation first."
                )
            seed = secrets.randbelow(2**32) if seed is None else seed
            with tempfile.TemporaryDirectory(prefix="image-job-", dir=root()) as folder:
                folder = Path(folder)
                original = folder / "original.png"
                output = folder / "upscaled.png"
                if operation == "generate":
                    source = None
                    mask_path = None
                    if mask is not None and image is None:
                        raise ValueError("Inpainting requires a source image.")
                    if image is not None:
                        from app.services.images.input import normalize, validate_strength

                        strength = validate_strength(strength, spec["steps"])
                        if working is None:
                            working = await asyncio.to_thread(
                                normalize, image, mask, (spec["width"], spec["height"])
                            )
                        if working.mask is not None:
                            mask_path = folder / "mask.png"
                            mask_path.write_bytes(working.mask)
                        source = folder / "source.png"
                        source.write_bytes(working.source)
                    embedding = folder / "prompt.safetensors"
                    for stage, payload in (
                        (
                            "encoder",
                            {
                                "operation": "encode",
                                "prompt": prompt,
                                "embedding": str(embedding),
                            },
                        ),
                        (
                            "mlx",
                            {
                                "operation": "generate",
                                "prompt": prompt,
                                "embedding": str(embedding),
                                "output": str(original),
                                "width": spec["width"],
                                "height": spec["height"],
                                "steps": spec["steps"],
                                "seed": seed,
                                **(
                                    {
                                        "source": str(source),
                                        "strength": strength,
                                        **({"mask": str(mask_path)} if mask_path else {}),
                                    }
                                    if source
                                    else {}
                                ),
                            },
                        ),
                    ):
                        async with aclosing(_stage(stage, payload, timeout)) as stream:
                            async for event in stream:
                                yield event
                    from app.services.images.input import full_selection

                    if mask_path is not None and not await asyncio.to_thread(
                        full_selection, working.mask
                    ):
                        foreground = folder / "foreground.png"
                        async with aclosing(
                            _stage(
                                "mlx",
                                {
                                    "operation": "segment_inpaint",
                                    "input": str(original),
                                    "mask": str(mask_path),
                                    "output": str(foreground),
                                },
                                120,
                            )
                        ) as stream:
                            async for event in stream:
                                yield event
                        blended = folder / "blended.png"
                        async with aclosing(
                            _stage(
                                "blend",
                                {
                                    "operation": "blend_inpaint",
                                    "foreground_mask": str(foreground),
                                    "input": str(original),
                                    "source": str(source),
                                    "mask": str(mask_path),
                                    "output": str(blended),
                                },
                                120,
                            )
                        ) as stream:
                            async for event in stream:
                                yield event
                        blended.replace(original)
                elif operation == "upscale":
                    data = base64.b64decode(image or "", validate=True)
                    if not data or len(data) > 20 * 1024**2:
                        raise ValueError("Upload an image under 20 MiB.")
                    original.write_bytes(data)
                else:
                    raise ValueError("Unknown image operation.")
                from PIL import Image

                with Image.open(original) as source:
                    width, height = source.size
                if width > 2048 or height > 2048 or width * height > 2048**2:
                    raise ValueError(
                        "Upscale the original image, up to 2048 pixels per side and 4 megapixels."
                    )
                if upscaler == "none":
                    output = original
                else:
                    yield {
                        "event": "status",
                        "message": f"Enhancing detail with {upscaler.upper()}",
                    }
                    async with aclosing(
                        _stage(
                            "upscale",
                            {
                                "operation": "upscale",
                                "upscaler": upscaler,
                                "input": str(original),
                                "output": str(output),
                            },
                            timeout,
                        )
                    ) as stream:
                        async for event in stream:
                            yield event
                data = output.read_bytes()
                if not data or len(data) > 20 * 1024**2:
                    raise RuntimeError("The upscaled image exceeds 20 MiB.")
                yield {
                    "event": "done",
                    "image": base64.b64encode(data).decode(),
                    "original_data": base64.b64encode(original.read_bytes()).decode(),
                    "width": width * (1 if upscaler == "none" else 4),
                    "height": height * (1 if upscaler == "none" else 4),
                    "original_width": width,
                    "original_height": height,
                    "upscaler": upscaler,
                    "seed": seed,
                    "provider": "MLX",
                }
    except TimeoutError:
        raise RuntimeError(
            "Image processing timed out. Close other model tasks and retry."
        ) from None
    finally:
        if lock is not None:
            lock.release()
