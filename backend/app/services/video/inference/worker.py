"""Isolated Apple Silicon worker; stdout is a bounded NDJSON protocol."""

import base64
import contextlib
import io
import json
import os
from pathlib import Path
import sys
import threading
import time

OUTPUT = sys.stdout
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from catalog import MODEL as MODEL_ID, CONFIG_REPO, CONFIG_REVISION, selection  # noqa: E402

MODEL = "Lightricks/LTX-Video"
REVISION = "8984fa25007f376c1a299016d0957a37a2f797bb"
CHECKPOINT = "ltxv-2b-0.9.8-distilled.safetensors"
MIN_AVAILABLE_MEMORY = 1024**3


def emit(**event):
    print(json.dumps(event), file=OUTPUT, flush=True)


def prepare(root, reuse, model=MODEL_ID, backend="mlx"):
    selected, spec = selection(model)
    checkpoint = spec["checkpoint"]
    from huggingface_hub import HfApi, hf_hub_download
    import hashlib
    import shutil

    files = {}
    for item in (
        HfApi(token=False).model_info(MODEL, revision=REVISION, files_metadata=True).siblings
    ):
        name = item.rfilename
        if name != checkpoint and not name.startswith(("text_encoder/", "tokenizer/")):
            continue
        target = root / "models" / name
        emit(event="status", message=f"Checking cached weights: {name}")
        if reuse and item.lfs and not target.exists():
            source = Path(reuse) / "models" / name
            if source.is_file() and source.stat().st_size == item.size:
                with source.open("rb") as handle:
                    digest = hashlib.file_digest(handle, "sha256").hexdigest()
                if digest == item.lfs.sha256:
                    target.parent.mkdir(parents=True, exist_ok=True)
                    try:
                        os.link(source, target)
                    except OSError:
                        shutil.copyfile(source, target)
        emit(event="status", message=f"Preparing {name}")
        target = Path(
            hf_hub_download(MODEL, name, revision=REVISION, local_dir=root / "models", token=False)
        )
        files[name] = target.stat().st_size
    if backend == "cuda":
        for name in (
            "transformer/config.json",
            "vae/config.json",
            "scheduler/scheduler_config.json",
        ):
            hf_hub_download(
                CONFIG_REPO,
                name,
                revision=CONFIG_REVISION,
                local_dir=root / "cuda-config",
                token=False,
            )
    marker = root / ("installed.json" if selected == MODEL_ID else f"installed-{spec['key']}.json")
    temporary = marker.with_suffix(".part")
    temporary.write_text(
        json.dumps(
            {
                "revision": REVISION,
                "model": selected,
                "files": files,
                "config_revision": CONFIG_REVISION if backend == "cuda" else None,
            }
        )
    )
    temporary.replace(marker)
    emit(event="done")


class Progress(io.TextIOBase):
    def write(self, value):
        if value.strip():
            sys.stderr.write(value + "\n")
            if value.startswith("T5"):
                emit(event="status", stage="text", message=value.strip())
            elif value.startswith("Video continuation step"):
                step = int(value.split()[3].split("/")[0])
                emit(
                    event="progress",
                    stage="sampling",
                    step=step,
                    steps=8,
                    message=f"Generating frame motion · {step}/8",
                )
            elif "VAE:" in value:
                emit(
                    event="status",
                    stage="decode" if "decoder" in value else "encode",
                    message="Decoding video" if "decoder" in value else "Encoding starting frame",
                )
        return len(value)


def generate(root, request):
    if type(request.get("seconds")) is not int or request["seconds"] not in (1, 2):
        raise ValueError("Native video calls are limited to one or two seconds.")
    selected, spec = selection(request.get("model"))
    import psutil
    import numpy as np
    from PIL import Image
    import imageio.v2 as imageio
    import tempfile

    memory = psutil.virtual_memory()
    rss_budget = (
        min(11 * 1024**3, memory.available - MIN_AVAILABLE_MEMORY)
        if selected == MODEL_ID and request.get("backend", "mlx") == "mlx"
        else max(0, memory.available - max(MIN_AVAILABLE_MEMORY, memory.total * 0.12))
    )
    started = time.monotonic()
    swap = psutil.swap_memory().sout
    finished = threading.Event()

    def guard():
        process = psutil.Process()
        while not finished.wait(0.25):
            reason = None
            if psutil.virtual_memory().available < MIN_AVAILABLE_MEMORY:
                reason = "Available memory fell below 1 GiB. Unload other models and close memory-heavy apps before retrying."
            elif process.memory_info().rss > rss_budget:
                reason = "The video worker exceeded its available-memory budget."
            elif psutil.swap_memory().sout - swap > 1024**3:
                reason = "Video generation stopped to prevent excessive swapping."
            elif time.monotonic() - started > (1800 if spec["key"] == "13b-dev" else 900):
                reason = "Video generation exceeded its time limit."
            if reason:
                emit(event="error", message=reason)
                os._exit(1)

    if psutil.virtual_memory().available < MIN_AVAILABLE_MEMORY:
        emit(event="error", message="Free at least 1 GiB of available memory before generating.")
        raise SystemExit(1)
    threading.Thread(target=guard, daemon=True).start()
    try:
        continuing = request.get("operation") == "continue"
        video = None
        image = None
        if continuing:
            if request.get("backend", "mlx") != "mlx" or selected != MODEL_ID:
                raise ValueError("Continuation requires the 2B MLX model.")
            from video_conditioning import decode_prefix

            video = decode_prefix(request["video"])
        else:
            image = np.array(
                Image.open(io.BytesIO(base64.b64decode(request["image"], validate=True))).convert(
                    "RGB"
                )
            )
        if request.get("backend", "mlx") == "cuda":
            from cuda_pipeline import generate_frames

            frames = generate_frames(root, request, spec, emit)
        else:
            import mlx.core as mx
            from low_memory import LowMemoryPipeline

            mx.set_memory_limit(
                min(10 * 1024**3 if selected == MODEL_ID else rss_budget, int(memory.total * 0.65))
            )
            mx.set_cache_limit(256 * 1024**2)
            with contextlib.redirect_stdout(Progress()):
                pipeline = LowMemoryPipeline(
                    str(root / "models"), checkpoint=spec["checkpoint"], bits=8
                )
                frames = pipeline.generate(
                    request["prompt"],
                    width=768,
                    height=480,
                    num_frames=(17 if continuing else 1) + request["seconds"] * 24,
                    num_steps=spec["steps"],
                    seed=request["seed"],
                    image=image,
                    **({"video": video} if continuing else {}),
                )
        if continuing:
            # Every conditioning frame is already present in the source clip.
            frames = frames[17:]
            if len(frames) != request["seconds"] * 24:
                raise ValueError("The continuation returned an invalid frame count.")
        if not continuing and request.get("exact_frames") is True:
            frames = frames[: request["seconds"] * 24]
            if len(frames) != request["seconds"] * 24:
                raise ValueError("The worker returned an invalid frame count.")
        emit(event="status", stage="upscale", message="Upscaling to 720p with Lanczos")
        # Export incrementally rather than materializing a second, larger frame array.
        with tempfile.TemporaryDirectory(prefix="ltx-export-") as directory:
            target = Path(directory) / "video.mp4"
            with imageio.get_writer(
                target,
                fps=24,
                codec="libx264",
                quality=8,
                macro_block_size=1,
                ffmpeg_params=["-threads", "2", "-pix_fmt", "yuv420p", "-movflags", "+faststart"],
            ) as writer:
                for frame in frames:
                    writer.append_data(
                        np.asarray(
                            Image.fromarray(frame).resize((1152, 720), Image.Resampling.LANCZOS)
                        )
                    )
            if target.stat().st_size > 16 * 1024**2:
                raise RuntimeError("Video output exceeded its size limit.")
            emit(event="done", video=base64.b64encode(target.read_bytes()).decode())
    finally:
        finished.set()


def main():
    request = json.loads(sys.stdin.readline(30_000_000))
    root = Path(request["root"])
    if request["operation"] == "install":
        os.environ["HF_HUB_OFFLINE"] = "0"
        prepare(
            root,
            request.get("reuse"),
            request.get("model", MODEL_ID),
            request.get("backend", "mlx"),
        )
    else:
        os.environ["HF_HUB_OFFLINE"] = "1"
        generate(root, request)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        import traceback

        traceback.print_exc(file=sys.stderr)
        emit(
            event="error",
            code="runtime" if isinstance(exc, ModuleNotFoundError) else "failed",
            message="Video processing failed. Check the runtime log and retry.",
        )
        sys.exit(1)
