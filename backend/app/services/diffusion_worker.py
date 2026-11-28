"""Standalone Diffusers worker. Only the managed environment imports ML packages."""

import base64
from PIL import Image

import io
import json
import os
import sys


def emit(event, **data):
    print(json.dumps({"event": event, **data}), flush=True)


def report_step(pipeline, index, timestep, kwargs):
    # Schedulers may add warm-up timesteps beyond num_inference_steps.
    emit(
        "progress",
        stage="Generating image",
        completed=index + 1,
        total=len(pipeline.scheduler.timesteps),
    )
    return kwargs


def main(request):
    # Set before importing the hub, Transformers, or Diffusers. Generation is offline.
    os.environ["HF_HOME"] = request["hf_home"]
    os.environ["HF_HUB_OFFLINE"] = "0" if request["operation"] == "install" else "1"
    os.environ["HF_HUB_DISABLE_TELEMETRY"] = "1"
    spec = request["spec"]
    if request["operation"] == "install":
        from huggingface_hub import snapshot_download

        emit("status", message="Downloading image model weights")
        # Public curated repositories must not inherit an expired account token.
        snapshot = snapshot_download(
            spec["repo"],
            revision=spec["revision"],
            token=False,
            allow_patterns=[
                "model_index.json",
                "scheduler/*",
                "tokenizer/*",
                "tokenizer_2/*",
                "**/*.json",
                "**/*.fp16.safetensors",
            ],
            ignore_patterns=["onnx/*", "openvino/*"],
        )
        from pathlib import Path

        root = Path(snapshot)
        files = {
            str(path.relative_to(root)): path.stat().st_size
            for path in root.rglob("*")
            if path.is_file()
        }
        if not any(name.endswith(".fp16.safetensors") for name in files):
            raise RuntimeError("The model download is incomplete. Retry installation.")
        emit("done", manifest={"snapshot": snapshot, "files": files})
        return

    import torch
    from diffusers import (
        AutoPipelineForText2Image,
        AutoPipelineForImage2Image,
        AutoPipelineForInpainting,
    )

    device = request["device"]
    if device == "cuda" and not torch.cuda.is_available():
        raise RuntimeError(
            "CUDA is unavailable. Install a compatible NVIDIA driver and rerun image generation setup."
        )
    if device == "mps" and not torch.backends.mps.is_available():
        raise RuntimeError(
            "Metal acceleration is unavailable. Image generation requires native Apple Silicon execution."
        )
    emit("status", message="Loading image model")
    pipeline = (
        AutoPipelineForInpainting
        if request.get("mask")
        else AutoPipelineForImage2Image
        if request.get("image")
        else AutoPipelineForText2Image
    )
    pipe = pipeline.from_pretrained(
        spec["repo"],
        revision=spec["revision"],
        variant="fp16",
        dtype=torch.float16,
        local_files_only=True,
        use_safetensors=True,
    )
    pipe.set_progress_bar_config(disable=True)
    if spec.get("offload") and device == "cuda":
        pipe.enable_model_cpu_offload()
    else:
        pipe.to(device)
    pipe.vae.enable_slicing()
    steps = spec["steps"]
    seed = request["seed"]
    image_options = {}
    if request.get("image"):
        # The host normalizes source orientation, mode and dimensions before inference.
        with Image.open(io.BytesIO(base64.b64decode(request["image"], validate=True))) as source:
            image_options = {"image": source.convert("RGB"), "strength": request["strength"]}
    if request.get("mask"):
        with Image.open(io.BytesIO(base64.b64decode(request["mask"], validate=True))) as mask_image:
            image_options["mask_image"] = mask_image.convert("L")
    with torch.inference_mode():
        result = pipe(
            prompt=request["prompt"],
            **image_options,
            width=spec["width"],
            height=spec["height"],
            num_inference_steps=steps,
            guidance_scale=spec["guidance_scale"],
            generator=torch.Generator(device="cpu").manual_seed(seed),
            callback_on_step_end=report_step,
        )
    if getattr(result, "nsfw_content_detected", None) and any(result.nsfw_content_detected):
        raise RuntimeError(
            "The image model declined this request. Please try a different description."
        )
    buffer = io.BytesIO()
    output = result.images[0].convert("RGB")
    if request.get("mask"):
        output = Image.composite(output, image_options["image"], image_options["mask_image"])
    output.save(buffer, format="PNG")
    if buffer.tell() > 20 * 1024 * 1024:
        raise RuntimeError(
            "The generated image exceeds the supported size. Try a smaller resolution."
        )
    emit(
        "done",
        image=base64.b64encode(buffer.getvalue()).decode(),
        seed=seed,
        width=spec["width"],
        height=spec["height"],
    )


if __name__ == "__main__":
    try:
        main(json.loads(sys.stdin.readline()))
    except Exception as exc:
        import traceback

        traceback.print_exc(file=sys.stderr)
        name = type(exc).__name__
        message = str(exc)
        if "out of memory" in message.lower():
            message = "There is not enough free GPU memory. Close other model tasks and retry."
        elif name in {"LocalEntryNotFoundError", "OfflineModeIsEnabled", "OSError"}:
            message = "The image model is not ready. Rerun installation in Settings → Modules → Image Generation."
        elif name in {"ModuleNotFoundError", "ImportError"}:
            message = "The image generation runtime is incomplete. Rerun image generation setup."
        elif name != "RuntimeError":
            message = f"Image generation could not finish ({name}). Check the image worker log."
        emit(
            "error",
            message=message[:500],
            code="runtime" if name in {"ModuleNotFoundError", "ImportError"} else "generation",
        )
        sys.exit(1)
