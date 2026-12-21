"""CUDA LTX inference with phase-separated text encoding and bounded offload.

Uses weight-only INT8, avoiding a dependency on architecture-specific FP8 kernels.
These paths are based on upstream pipelines and public reports, not local GPU timings.
"""

import base64
import gc
import io
import json
from pathlib import Path
import tempfile

from catalog import offload_policy
from runtime_config import CHECKPOINT_TIMESTEPS, DECODE_NOISE_SCALE, DECODE_TIMESTEP


def generate_frames(root, request, spec, emit):
    import torch
    from PIL import Image
    from transformers import T5EncoderModel, T5Tokenizer, QuantoConfig as TextQuantization
    from diffusers import (
        AutoencoderKLLTXVideo,
        LTXVideoTransformer3DModel,
        LTXImageToVideoPipeline,
        LTXConditionPipeline,
        FlowMatchEulerDiscreteScheduler,
        QuantoConfig,
    )

    if not torch.cuda.is_available():
        raise RuntimeError("CUDA is unavailable in the video runtime. Check the NVIDIA driver.")
    free, total = torch.cuda.mem_get_info()
    reserve = max(2 * 1024**3, int(total * 0.1))
    if free < reserve + 1024**3:
        raise RuntimeError("Free more GPU memory before generating video.")
    torch.cuda.set_per_process_memory_fraction(max(0.1, min(0.9, (free - reserve) / total)))
    torch.set_num_threads(min(4, __import__("os").cpu_count() or 1))
    dtype = torch.bfloat16 if torch.cuda.is_bf16_supported() else torch.float16
    models = root / "models"
    emit(event="status", stage="text", message="Encoding motion prompt · INT8 T5")
    tokenizer = T5Tokenizer.from_pretrained(models / "tokenizer", local_files_only=True)
    encoder = (
        T5EncoderModel.from_pretrained(
            models / "text_encoder",
            torch_dtype=dtype,
            local_files_only=True,
            low_cpu_mem_usage=True,
            quantization_config=TextQuantization(weights="int8"),
        )
        .eval()
        .to("cuda")
    )
    texts = (
        [request["prompt"], "blurry, distorted, inconsistent motion"]
        if spec["guidance"] > 1
        else [request["prompt"]]
    )
    tokens = tokenizer(
        texts, padding="max_length", max_length=256, truncation=True, return_tensors="pt"
    )
    with torch.inference_mode():
        embeddings = (
            encoder(tokens.input_ids.to("cuda"), attention_mask=tokens.attention_mask.to("cuda"))[0]
            .to(dtype)
            .cpu()
        )
    del encoder
    gc.collect()
    torch.cuda.empty_cache()

    emit(event="status", stage="loading", message="Loading INT8 video transformer and tiled VAE")
    # Separate local config directories prevent one selected architecture changing another.
    with tempfile.TemporaryDirectory(prefix="ltx-cuda-config-") as directory:
        config = Path(directory)
        transformer_config = json.loads((root / "cuda-config/transformer/config.json").read_text())
        transformer_config.update(
            num_layers=spec["layers"],
            attention_head_dim=spec["head_dim"],
            cross_attention_dim=spec["dim"],
        )
        (config / "transformer").mkdir()
        (config / "transformer/config.json").write_text(json.dumps(transformer_config))
        checkpoint = models / spec["checkpoint"]
        transformer = LTXVideoTransformer3DModel.from_single_file(
            str(checkpoint),
            config=str(config / "transformer"),
            local_files_only=True,
            torch_dtype=dtype,
            quantization_config=QuantoConfig(weights_dtype="int8"),
        )
        vae = AutoencoderKLLTXVideo.from_single_file(
            str(checkpoint),
            config=str(root / "cuda-config/vae"),
            local_files_only=True,
            torch_dtype=dtype,
        )
    scheduler = FlowMatchEulerDiscreteScheduler.from_config(
        json.loads((root / "cuda-config/scheduler/scheduler_config.json").read_text())
    )
    pipeline_type = LTXImageToVideoPipeline if spec["layers"] == 28 else LTXConditionPipeline
    pipeline = pipeline_type(
        transformer=transformer,
        vae=vae,
        scheduler=scheduler,
        text_encoder=None,
        tokenizer=tokenizer,
    )
    pipeline.vae.enable_tiling()
    pipeline.vae.enable_slicing()
    policy = offload_policy(request.get("profile", "nvidia_medium"), total / 1024**3)
    if policy == "sequential":
        pipeline.enable_sequential_cpu_offload()
    else:
        pipeline.enable_model_cpu_offload()
    emit(event="status", stage="loading", message=f"Video runtime ready · {policy} CPU offload")

    def progress(pipe, step, timestep, values):
        emit(
            event="progress",
            stage="sampling",
            step=step + 1,
            steps=spec["steps"],
            message=f"Generating frame motion · {step + 1}/{spec['steps']}",
        )
        return values

    image = Image.open(io.BytesIO(base64.b64decode(request["image"], validate=True))).convert("RGB")
    options = dict(
        image=image,
        prompt_embeds=embeddings[0:1].to("cuda"),
        prompt_attention_mask=tokens.attention_mask[0:1].to("cuda"),
        width=768,
        height=480,
        num_frames=25 if request["seconds"] == 1 else 49,
        frame_rate=24,
        num_inference_steps=spec["steps"],
        guidance_scale=spec["guidance"],
        decode_timestep=DECODE_TIMESTEP,
        decode_noise_scale=DECODE_NOISE_SCALE,
        generator=torch.Generator(device="cpu").manual_seed(request["seed"]),
        callback_on_step_end=progress,
        output_type="np",
    )
    if spec["guidance"] > 1:
        options.update(
            negative_prompt_embeds=embeddings[1:2].to("cuda"),
            negative_prompt_attention_mask=tokens.attention_mask[1:2].to("cuda"),
        )
    else:
        options["timesteps"] = [value * 1000 for value in CHECKPOINT_TIMESTEPS]
    try:
        with torch.inference_mode():
            output = pipeline(**options).frames[0]
        import numpy as np

        return (np.clip(output, 0, 1) * 255).astype(np.uint8)
    finally:
        pipeline.maybe_free_model_hooks()
        del pipeline, transformer, vae
        gc.collect()
        torch.cuda.empty_cache()
