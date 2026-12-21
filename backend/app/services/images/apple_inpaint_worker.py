"""Pinned 33-channel Lite ControlNet inpainting for isolated MLX workers."""

import gc
import hashlib
import importlib.metadata
import os
from pathlib import Path
import shutil

ADAPTER = {
    "repo": "alibaba-pai/Z-Image-Turbo-Fun-Controlnet-Union-2.1",
    "revision": "5155fc56d17821007d6f62ac192c09e0f0e72016",
    "file": "Z-Image-Turbo-Fun-Controlnet-Union-2.1-lite-2602-8steps.safetensors",
    "sha256": "3ea098db9bd145be525c7e2366920b6d76c5ffd46b3d7aa8169bbc943fdaee35",
    "bytes": 2016627488,
}


def sha256(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as f:
        while chunk := f.read(4 * 1024**2):
            h.update(chunk)
    return h.hexdigest()


def prepare(root, reuse, emit):
    target = root / "inpaint" / ADAPTER["file"]
    target.parent.mkdir(parents=True, exist_ok=True)
    if (
        target.is_file()
        and target.stat().st_size == ADAPTER["bytes"]
        and sha256(target) == ADAPTER["sha256"]
    ):
        emit("done")
        return
    emit("status", message="Preparing the image editing model")
    if reuse:
        for candidate in Path(reuse).rglob(ADAPTER["file"]):
            if (
                candidate.stat().st_size == ADAPTER["bytes"]
                and sha256(candidate) == ADAPTER["sha256"]
            ):
                staging = target.with_suffix(".part")
                staging.unlink(missing_ok=True)
                try:
                    os.link(candidate, staging)
                except OSError:
                    shutil.copyfile(candidate, staging)
                staging.replace(target)
                emit("done")
                return
    from huggingface_hub import hf_hub_download

    path = Path(
        hf_hub_download(
            repo_id=ADAPTER["repo"],
            filename=ADAPTER["file"],
            revision=ADAPTER["revision"],
            token=False,
        )
    )
    if path.stat().st_size != ADAPTER["bytes"] or sha256(path) != ADAPTER["sha256"]:
        raise RuntimeError("Image editing model download failed its integrity check. Retry setup.")
    staging = target.with_suffix(".part")
    shutil.copyfile(path, staging)
    staging.replace(target)
    emit("done")


def control_layout(keys):
    """Lite has 3 main + 2 refiner blocks, feeding base blocks 0, 10 and 20."""
    groups = []
    for prefix in ("control_layers.", "control_noise_refiner."):
        indices = sorted({int(k.split(".")[1]) for k in keys if k.startswith(prefix)})
        if indices != list(range(len(indices))):
            raise ValueError("Noncontiguous adapter blocks.")
        groups.append(indices)
    if len(groups[0]) != 3 or len(groups[1]) != 2:
        raise ValueError("This experiment requires the pinned Lite 3+2 architecture.")
    return {
        "control_layers_places": [0, 10, 20],
        "control_refiner_layers_places": [0, 1],
        "control_in_dim": 33,
    }


def load_controlnet(path, transformer, bits):
    import mlx.core as mx
    from mlx import nn
    from mlx.utils import tree_flatten
    from mflux.models.z_image.variants.controlnet.transformer_controlnet import (
        ZImageControlNet,
        ZImageControlNetConfig,
    )
    from mflux.models.z_image.weights.z_image_controlnet_weight_definition import (
        ZImageControlnetWeightDefinition,
    )
    from mflux.models.z_image.weights.z_image_controlnet_weight_mapping import (
        ZImageControlnetWeightMapping,
    )
    from mflux.models.common.weights.mapping.weight_mapper import WeightMapper

    raw = mx.load(str(path))
    layout = control_layout(raw)
    control = ZImageControlNet(ZImageControlNetConfig(**layout))
    flat_mapping = WeightMapper._build_flat_mapping(
        ZImageControlnetWeightMapping.get_controlnet_mapping(), 15, 30
    )
    if set(raw) - set(flat_mapping):
        raise ValueError(f"Unmapped adapter tensors: {sorted(set(raw) - set(flat_mapping))}")
    mapped = WeightMapper.apply_mapping(
        raw, ZImageControlnetWeightMapping.get_controlnet_mapping(), num_blocks=15
    )
    weights = dict(tree_flatten(mapped))
    expected = dict(tree_flatten(control.parameters()))
    if set(weights) != set(expected) or any(
        weights[k].shape != expected[k].shape for k in expected
    ):
        raise ValueError("Lite ControlNet tensor names/shapes mismatch; refusing partial loading.")
    control.load_weights(list(weights.items()), strict=True)
    if bits:
        nn.quantize(
            control,
            bits=bits,
            group_size=64,
            class_predicate=ZImageControlnetWeightDefinition.quantization_predicate,
        )
    mx.eval(control.parameters())
    del raw, mapped, weights, expected
    gc.collect()
    mx.clear_cache()
    # Attach shared Q8 base modules only AFTER quantizing the adapter, avoiding double quantization.
    control = ZImageControlNet.from_transformer(control, transformer)
    control.set_float32(False)
    return control, layout


def latent_edit_mask(mask):
    import numpy as np

    width, height = mask.size
    # Max occupancy preserves even a small painted area in each latent cell.
    return (np.array(mask).reshape(height // 8, 8, width // 8, 8).max(axis=(1, 3)) >= 128).astype(
        np.float32
    )


def conditioning(vae, source, mask):
    import mlx.core as mx
    import numpy as np
    from mflux.models.common.vae.vae_util import VAEUtil
    from mflux.models.z_image.latent_creator.z_image_latent_creator import ZImageLatentCreator
    from mflux.utils.image_util import ImageUtil

    width, height = source.size
    if mask.size != source.size or width % 16 or height % 16:
        raise ValueError(
            "Image editing requires matching source/mask and dimensions divisible by 16."
        )
    keep = mx.array((np.array(mask) < 128).astype(np.float32)).reshape(1, 1, height, width)
    image = ImageUtil.to_array(source)
    masked = VAEUtil.encode(vae, image * keep.astype(image.dtype))
    latent = ZImageLatentCreator.pack_latents(masked, height, width)
    small = (
        mx.array(1 - latent_edit_mask(mask))
        .reshape(1, 1, height // 8, width // 8)
        .astype(latent.dtype)
    )
    return mx.concatenate([mx.zeros_like(latent), small, latent], axis=0)


def generate(model, root, request, emit):
    import mlx.core as mx
    from PIL import Image
    from mflux.models.common.config import ModelConfig
    from mflux.models.common.config.config import Config
    from mflux.models.common.vae.vae_util import VAEUtil
    from mflux.models.z_image.latent_creator.z_image_latent_creator import ZImageLatentCreator
    from mflux.utils.image_util import ImageUtil

    if (
        importlib.metadata.version("mflux") != "0.24.0"
        or importlib.metadata.version("mlx") != "0.32.2"
    ):
        raise RuntimeError(
            "Repair image generation setup to install the supported editing runtime."
        )
    path = root / "inpaint" / ADAPTER["file"]
    if not path.is_file() or sha256(path) != ADAPTER["sha256"]:
        raise RuntimeError(
            "The image editing model is missing or incomplete. Repair Image Generation setup."
        )
    width, height = request["width"], request["height"]
    with Image.open(request["source"]) as im:
        source = im.convert("RGB")
    with Image.open(request["mask"]) as im:
        mask = im.convert("L")
    if source.size != (width, height) or mask.size != source.size:
        raise ValueError("Image editing source/mask dimensions differ from the requested output.")
    strength = float(request["strength"])
    if not 0.1 <= strength <= 1 or int(request["steps"] * strength) < 1:
        raise ValueError("Increase change strength or steps to perform at least one editing step.")
    emit("status", message="Preparing guided image editing")
    transformer, vae, prompt = model.transformer, model.vae, model.cached_prompt
    control, _ = load_controlnet(path, transformer, 8)
    context = conditioning(vae, source, mask)
    mx.eval(context)
    mx.clear_cache()
    config = Config(
        width=width,
        height=height,
        guidance=0.0,
        scheduler="linear",
        model_config=ModelConfig.z_image_turbo(),
        num_inference_steps=request["steps"],
        image_path=request["source"],
        image_strength=1 - strength,
    )
    noise = ZImageLatentCreator.create_noise(request["seed"], height, width)
    encoded = VAEUtil.encode(vae, ImageUtil.to_array(source))
    clean = ZImageLatentCreator.pack_latents(encoded, height, width)
    edit = (
        mx.array(latent_edit_mask(mask)).reshape(1, 1, height // 8, width // 8).astype(clean.dtype)
    )
    mx.eval(clean, edit)
    del encoded
    mx.clear_cache()
    sigma = config.scheduler.sigmas[config.init_time_step]
    latents = (1 - sigma) * clean + sigma * noise
    mx.eval(latents, context)
    for index, t in enumerate(config.time_steps):
        residuals = control(
            x=latents,
            t=t,
            sigmas=config.scheduler.sigmas,
            cap_feats=prompt,
            control_context=context,
            conditioning_scale=0.65,
        )
        prediction = transformer(
            timestep=t,
            x=latents,
            cap_feats=prompt,
            sigmas=config.scheduler.sigmas,
            controlnet_block_samples=residuals,
        )
        latents = config.scheduler.step(noise=prediction, timestep=t, latents=latents)
        # Keep the original noisy source outside the selection at every step.
        # ControlNet guides the edited content; this anchors surrounding geometry.
        sigma = config.scheduler.sigmas[t + 1]
        reference = (1 - sigma) * clean + sigma * noise
        latents = edit * latents + (1 - edit) * reference
        mx.eval(latents)
        if not bool(mx.all(mx.isfinite(latents)).item()):
            raise RuntimeError(
                "Image editing produced invalid values. Retry with a different seed."
            )
        emit(
            "progress",
            stage="Editing selected area",
            completed=index + 1,
            total=request["steps"] - config.init_time_step,
        )
    model.transformer = None
    del transformer, control, residuals, prediction, context, prompt
    gc.collect()
    mx.clear_cache()
    image = ImageUtil.to_pil(
        VAEUtil.decode(vae, ZImageLatentCreator.unpack_latents(latents, height, width))
    )
    image.convert("RGB").save(request["output"])
    emit("done")
