"""Isolated Apple image stages. Heavy dependencies never enter the API process."""

import gc
import hashlib
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import time
from types import SimpleNamespace

SOURCE_SHA = "e5924b423618390e72ba478997307fa1a7e8d85aaa755c6e2dd57bbeb6430034"
SOURCE_REPO = "lesliemore/z-image-turbo-nsfw-v2-GGUF"
SOURCE_REVISION = "7567e753c45bdd16ea9c1c052af97c27a8a4a071"
BASE_REPO = "Tongyi-MAI/Z-Image-Turbo"
BASE_REVISION = "f332072aa78be7aecdf3ee76d5c247082da564a6"
RECIPE = {
    "version": 1,
    "source_sha256": SOURCE_SHA,
    "mflux": "0.24.0",
    "mlx": "0.32.2",
    "bits": 8,
    "group_size": 64,
    "mode": "affine",
    "float_dtype": "bfloat16",
}
QUANTO_PACKAGES = (
    "torch==2.15.0",
    "transformers==4.57.6",
    "optimum-quanto==0.2.7",
    "accelerate==1.12.0",
    "safetensors==0.7.0",
    "huggingface-hub==0.36.0",
)
QUANTO_RECIPE = {
    "format": "optimum-quanto",
    "weights": "int8",
    "activations": None,
    "exclude": "lm_head",
    "source_repo": BASE_REPO,
    "source_revision": BASE_REVISION,
    "packages": QUANTO_PACKAGES,
}
UPSCALERS = {
    "span": {
        "file": "4x-spanx4_ch48.safetensors",
        "sha256": "80abb88a936bccaeb89076e2dc0cb71871fcb7c725bb479c0cc7a95e1e5e3362",
        "url": "https://github.com/OpenModelDB/model-hub/releases/download/span/4x-spanx4_ch48.safetensors",
    },
    "realesrgan": {
        "file": "RealESRGAN_x4plus.pth",
        "sha256": "4fa0d38905f75ac06eb49a7951b426670021be3018265fd191d2125df9d682f1",
        "url": "https://github.com/xinntao/Real-ESRGAN/releases/download/v0.1.0/RealESRGAN_x4plus.pth",
    },
}


def service_module(name):
    import importlib.util

    names = {
        "image_segmentation_worker": "segmentation_worker",
        "image_blending_worker": "blending_worker",
    }
    target = names.get(name, name)
    spec = importlib.util.spec_from_file_location(target, Path(__file__).with_name(target + ".py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def emit(event, **data):
    print(json.dumps({"event": event, **data}), flush=True)


def sha256(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as f:
        while block := f.read(4 * 1024**2):
            h.update(block)
    return h.hexdigest()


file_sha256 = sha256


def write_json(path, data):
    temporary = path.with_suffix(path.suffix + ".part")
    temporary.write_text(json.dumps(data, indent=2) + "\n")
    temporary.replace(path)


def conversion_ready(folder):
    try:
        manifest = json.loads((folder / "conversion.json").read_text())
        return (
            manifest["recipe"] == RECIPE
            and bool(manifest["files"])
            and all(
                Path(name).name == name and sha256(folder / name) == digest
                for name, digest in manifest["files"].items()
            )
        )
    except (OSError, ValueError, KeyError, TypeError):
        return False


def encoder_ready(folder):
    try:
        manifest = json.loads((folder / "conversion.json").read_text())
        return (
            manifest["recipe"] == json.loads(json.dumps(QUANTO_RECIPE))
            and {"config.json", "quanto_qmap.json", "model.safetensors"}.issubset(manifest["files"])
            and all(
                Path(name).name == name
                and (folder / name).stat().st_size == item["size"]
                and sha256(folder / name) == item["sha256"]
                for name, item in manifest["files"].items()
            )
        )
    except (OSError, ValueError, KeyError, TypeError):
        return False


def link_tree(source, target):
    target.mkdir(parents=True, exist_ok=True)
    for source_file in source.rglob("*"):
        if not source_file.is_file():
            continue
        dest = target / source_file.relative_to(source)
        dest.parent.mkdir(parents=True, exist_ok=True)
        if dest.exists():
            continue
        try:
            os.link(source_file, dest)
        except OSError:
            shutil.copy2(source_file, dest)


def prepare(root, reuse):
    from huggingface_hub import hf_hub_download

    root.mkdir(parents=True, exist_ok=True)
    # Optional migration of checksum-verified local experiments; never required by production.
    if reuse:
        tests = Path(reuse)
        bundle = tests / "z-image-turbo-nsfw-v2-q8"
        if encoder_ready(bundle / "text-encoder-quanto-int8"):
            emit("status", message="Reusing verified local text encoder")
            link_tree(bundle / "text-encoder-quanto-int8", root / "text-encoder-quanto-int8")
        converted = tests / "mflux-z-image/transformer-mlx-q8"
        if conversion_ready(converted):
            emit("status", message="Reusing verified local MLX image weights")
            link_tree(converted, root / "transformer-mlx-q8")
        for key, item in UPSCALERS.items():
            source = tests / "upscaling/weights" / item["file"]
            if source.is_file() and sha256(source) == item["sha256"]:
                dest = root / "upscalers" / item["file"]
                dest.parent.mkdir(exist_ok=True)
                if not dest.exists():
                    try:
                        os.link(source, dest)
                    except OSError:
                        shutil.copy2(source, dest)
    files = [
        "model_index.json",
        "scheduler/scheduler_config.json",
        "transformer/config.json",
        "text_encoder/config.json",
        "text_encoder/generation_config.json",
        "tokenizer/merges.txt",
        "tokenizer/tokenizer.json",
        "tokenizer/tokenizer_config.json",
        "tokenizer/vocab.json",
        "vae/config.json",
        "vae/diffusion_pytorch_model.safetensors",
    ]
    emit("status", message="Preparing image model configuration and decoder")
    for name in files:
        dest = root / "base" / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        # Pins still apply to locally cached Hub files; no account credentials are sent.
        source = hf_hub_download(BASE_REPO, name, revision=BASE_REVISION, token=False)
        if not dest.is_file() or sha256(dest) != sha256(source):
            shutil.copy2(source, dest)
    if not conversion_ready(root / "transformer-mlx-q8"):
        emit("status", message="Downloading Q8 image model")
        name = "z_image_nsfw_v2-Q8_0.gguf"
        dest = root / "transformer-gguf" / name
        dest.parent.mkdir(exist_ok=True)
        if not dest.exists() or sha256(dest) != SOURCE_SHA:
            source = hf_hub_download(SOURCE_REPO, name, revision=SOURCE_REVISION, token=False)
            shutil.copy2(source, dest)
        if sha256(dest) != SOURCE_SHA:
            raise RuntimeError("Image model checksum mismatch. Retry installation.")
    import urllib.request

    for key, item in UPSCALERS.items():
        dest = root / "upscalers" / item["file"]
        dest.parent.mkdir(exist_ok=True)
        if dest.exists() and sha256(dest) == item["sha256"]:
            continue
        emit("status", message=f"Downloading {key.upper()} upscaler")
        temp = dest.with_suffix(dest.suffix + ".part")
        try:
            with (
                urllib.request.urlopen(item["url"], timeout=60) as response,
                temp.open("wb") as out,
            ):
                shutil.copyfileobj(response, out)
            if sha256(temp) != item["sha256"]:
                raise RuntimeError("Upscaler checksum mismatch. Retry installation.")
            temp.replace(dest)
        finally:
            temp.unlink(missing_ok=True)
    emit("done")


def prepare_encoder(root):
    if encoder_ready(root / "text-encoder-quanto-int8"):
        emit("done")
        return
    from huggingface_hub import hf_hub_download

    source = root / "base/text_encoder"
    source.mkdir(parents=True, exist_ok=True)
    names = [
        "model.safetensors.index.json",
        *[f"model-{i:05d}-of-00003.safetensors" for i in range(1, 4)],
    ]
    staging = Path(tempfile.mkdtemp(prefix=".encoder-", dir=root))
    try:
        emit("status", message="Downloading text encoder for INT8 conversion")
        for name in names:
            shutil.copy2(
                hf_hub_download(
                    BASE_REPO, "text_encoder/" + name, revision=BASE_REVISION, token=False
                ),
                source / name,
            )
        quantize_worker(source, staging)
        if not encoder_ready(staging):
            raise RuntimeError("Text encoder verification failed.")
        target = root / "text-encoder-quanto-int8"
        if target.exists():
            shutil.rmtree(target)
        staging.replace(target)
    finally:
        shutil.rmtree(staging, ignore_errors=True)
        for name in names:
            (source / name).unlink(missing_ok=True)
    emit("done")


def encode(root, request):
    import torch
    from optimum.quanto import QuantizedModelForCausalLM
    from transformers import AutoTokenizer
    from safetensors.torch import save_file

    torch.set_num_threads(4)
    emit("status", message="Understanding your image description")
    wrapped = QuantizedModelForCausalLM.from_pretrained(
        str(root / "text-encoder-quanto-int8"), local_files_only=True
    )
    model = wrapped._wrapped.eval().to("mps")
    tokenizer = AutoTokenizer.from_pretrained(str(root / "base/tokenizer"), local_files_only=True)
    formatted = tokenizer.apply_chat_template(
        [{"role": "user", "content": request["prompt"]}],
        tokenize=False,
        add_generation_prompt=True,
        enable_thinking=True,
    )
    inputs = tokenizer(formatted, return_tensors="pt")
    if inputs.input_ids.shape[1] > 512:
        raise ValueError("Please shorten the image description to about 300 words.")
    inputs = {k: v.to("mps") for k, v in inputs.items()}
    with torch.inference_mode():
        hidden = model(**inputs, output_hidden_states=True, use_cache=False).hidden_states[-2][0]
        embedding = hidden[inputs["attention_mask"][0].bool()]
        if not torch.isfinite(embedding).all():
            raise RuntimeError("Text encoder produced invalid values.")
        save_file({"prompt_embeds": embedding.contiguous().cpu()}, request["embedding"])
    emit("done")


def source_to_diffusers(name):
    for old, new in (
        ("final_layer.", "all_final_layer.2-1."),
        ("x_embedder.", "all_x_embedder.2-1."),
        (".attention.out.bias", ".attention.to_out.0.bias"),
        (".attention.k_norm.weight", ".attention.norm_k.weight"),
        (".attention.q_norm.weight", ".attention.norm_q.weight"),
        (".attention.out.weight", ".attention.to_out.0.weight"),
        ("model.diffusion_model.", ""),
    ):
        name = name.replace(old, new)
    return name


def convert(args):
    import gguf
    import mlx.core as mx
    import numpy as np
    from mlx.utils import tree_flatten
    from mflux.models.z_image.model.z_image_transformer.transformer import (
        ZImageTransformer,
    )
    from mflux.models.z_image.weights.z_image_weight_mapping import ZImageWeightMapping
    from mflux.models.common.weights.mapping.weight_mapper import WeightMapper

    target = args.experiment / "transformer-mlx-q8"
    if conversion_ready(target):
        print("Existing MLX conversion verified.", flush=True)
        return
    source = args.bundle / "transformer-gguf/z_image_nsfw_v2-Q8_0.gguf"
    if sha256(source) != SOURCE_SHA:
        raise RuntimeError("Source GGUF checksum mismatch.")
    if shutil.disk_usage(args.experiment).free < 8 * 1024**3:
        raise RuntimeError(
            "Conversion needs at least 8 GiB of free disk space for its quantized output."
        )
    staging = Path(tempfile.mkdtemp(prefix=".converting-", dir=args.experiment))
    started = time.monotonic()
    try:
        with mx.stream(mx.cpu):
            model = ZImageTransformer()
            shapes = {name: tuple(value.shape) for name, value in tree_flatten(model.parameters())}
            del model
            gc.collect()
            mapping = WeightMapper._build_flat_mapping(
                ZImageWeightMapping.get_transformer_mapping(), 4, 30
            )
            reader = gguf.GGUFReader(str(source))
            seen = set()
            skipped = []
            buffer = {}
            buffer_bytes = 0
            files = {}
            shard_number = 0

            def flush():
                nonlocal buffer, buffer_bytes, shard_number
                if not buffer:
                    return
                shard_number += 1
                path = staging / f"transformer-{shard_number:03d}.safetensors"
                mx.save_safetensors(str(path), buffer)
                files[path.name] = sha256(path)
                buffer = {}
                buffer_bytes = 0
                mx.clear_cache()
                gc.collect()

            for index, tensor in enumerate(reader.tensors, 1):
                name = source_to_diffusers(tensor.name)
                if name == "norm_final.weight":
                    skipped.append(name)
                    continue
                data = gguf.quants.dequantize(tensor.data, tensor.tensor_type)
                pieces = [(name, data)]
                if ".attention.qkv.weight" in name:
                    pieces = [
                        (
                            name.replace(".attention.qkv.weight", f".attention.to_{part}.weight"),
                            value,
                        )
                        for part, value in zip(("q", "k", "v"), np.split(data, 3, axis=0))
                    ]
                for key, values in pieces:
                    targets = mapping.get(key)
                    if not targets:
                        raise ValueError(f"Unmapped source weight: {key}")
                    for destination, transform in targets:
                        if destination in seen:
                            raise ValueError(f"Duplicate destination weight: {destination}")
                        array = mx.array(values).astype(mx.bfloat16)
                        if transform:
                            array = transform(array)
                        if destination in ("x_pad_token", "cap_pad_token") and array.ndim == 1:
                            array = array[None, :]
                        if tuple(array.shape) != shapes.get(destination):
                            raise ValueError(
                                f"Shape mismatch {destination}: {array.shape}, expected {shapes.get(destination)}"
                            )
                        seen.add(destination)
                        if destination.endswith(".weight") and array.ndim == 2:
                            q, scales, biases = mx.quantize(array, group_size=64, bits=8)
                            mx.eval(q, scales, biases)
                            prefix = destination[: -len("weight")]
                            additions = {
                                destination: q,
                                prefix + "scales": scales,
                                prefix + "biases": biases,
                            }
                        else:
                            mx.eval(array)
                            additions = {destination: array}
                        buffer.update(additions)
                        buffer_bytes += sum(value.nbytes for value in additions.values())
                        if buffer_bytes >= 256 * 1024**2:
                            flush()
                del data, pieces, array, additions
                if index % 25 == 0:
                    print(
                        f"Converted {index}/{len(reader.tensors)} source tensors",
                        flush=True,
                    )
            if seen != set(shapes):
                raise ValueError(f"Missing weights: {sorted(set(shapes) - seen)}")
            flush()
            write_json(
                staging / "conversion.json",
                {
                    "recipe": RECIPE,
                    "files": files,
                    "parameter_count": len(seen),
                    "skipped": skipped,
                    "conversion_seconds": time.monotonic() - started,
                    "note": "GGUF Q8 dequantization followed by MLX affine Q8; not bit-identical.",
                },
            )
        superseded = None
        if target.exists():
            superseded = target.with_name(target.name + f".old-{time.time_ns()}")
            target.rename(superseded)
        try:
            staging.replace(target)
        except BaseException:
            if superseded is not None:
                superseded.replace(target)
            raise
        if superseded is not None:
            shutil.rmtree(superseded)
        print(
            f"Converted {len(seen)} model parameters in {time.monotonic() - started:.1f}s. Saved {len(files)} shards.",
            flush=True,
        )
    finally:
        if staging.exists():
            shutil.rmtree(staging)


def quantize_worker(source, destination):
    # CPU conversion avoids competing with the app for Metal memory. No downloads.
    os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ["TRANSFORMERS_OFFLINE"] = "1"
    os.environ["HF_HUB_DISABLE_TELEMETRY"] = "1"
    import torch
    from optimum.quanto import QuantizedModelForCausalLM, qint8
    from transformers import AutoModelForCausalLM

    torch.set_num_threads(min(4, os.cpu_count() or 1))
    print("Loading the original encoder on CPU for conversion…", flush=True)
    model = AutoModelForCausalLM.from_pretrained(
        source,
        dtype=torch.float16,
        device_map="cpu",
        low_cpu_mem_usage=True,
        local_files_only=True,
    ).eval()
    print("Quantizing encoder linear weights to INT8…", flush=True)
    # The tied embedding/output weights stay floating-point; activations do too.
    quantized = QuantizedModelForCausalLM.quantize(model, weights=qint8, exclude="lm_head")
    print("Saving INT8 encoder and Quanto reload map…", flush=True)
    quantized.save_pretrained(destination)
    del quantized, model
    import gc

    gc.collect()
    print("Checking offline reload and hidden-state output…", flush=True)
    reloaded = QuantizedModelForCausalLM.from_pretrained(destination, local_files_only=True)
    with torch.inference_mode():
        result = reloaded(
            input_ids=torch.tensor([[1, 2, 3]]),
            output_hidden_states=True,
            use_cache=False,
        )
    if not torch.isfinite(result.hidden_states[-2]).all():
        raise RuntimeError("The quantized encoder produced invalid hidden states.")
    files = {
        path.name: {"size": path.stat().st_size, "sha256": file_sha256(path)}
        for path in Path(destination).iterdir()
        if path.is_file()
    }
    (Path(destination) / "conversion.json").write_text(
        json.dumps(
            {
                "recipe": QUANTO_RECIPE,
                "files": files,
                "load_with": "optimum.quanto.QuantizedModelForCausalLM.from_pretrained",
                "pipeline_component": "Use the returned object's _wrapped Qwen3 model as text_encoder.",
            },
            indent=2,
        )
        + "\n"
    )
    print(
        f"INT8 encoder saved and reload verified ({sum(f['size'] for f in files.values()) / 1e9:.2f} GB).",
        flush=True,
    )


def upscale_tiled(model, image, device, dtype, tile, pad, progress=None):
    """Keep the full input/output on CPU; only a contextual tile occupies GPU memory."""
    import torch

    _, _, height, width = image.shape
    scale = model.scale
    output = torch.empty((1, 3, height * scale, width * scale), dtype=torch.float32)
    count = ((height + tile - 1) // tile) * ((width + tile - 1) // tile)
    done = 0
    for y in range(0, height, tile):
        for x in range(0, width, tile):
            x1, y1 = min(x + tile, width), min(y + tile, height)
            left, top = max(x - pad, 0), max(y - pad, 0)
            right, bottom = min(x1 + pad, width), min(y1 + pad, height)
            patch = image[:, :, top:bottom, left:right].to(device=device, dtype=dtype)
            with torch.inference_mode():
                enlarged = model(patch)
            if not torch.isfinite(enlarged).all():
                raise RuntimeError("Upscaler produced non-finite pixels. Retry with --fp32.")
            cropped = enlarged[
                :,
                :,
                (y - top) * scale : (y1 - top) * scale,
                (x - left) * scale : (x1 - left) * scale,
            ]
            output[:, :, y * scale : y1 * scale, x * scale : x1 * scale] = cropped.float().cpu()
            del patch, enlarged, cropped
            done += 1
            if progress:
                progress(done, count)
    return output.clamp_(0, 1)


def generate(root, request):
    import mlx.core as mx
    from mlx import nn
    from mlx.utils import tree_flatten
    from mflux.models.common.compute_precision import ComputePrecision
    from mflux.models.common.config import ModelConfig
    from mflux.models.common.vae.block_decoder import VAEBlockDecoder
    from mflux.models.common.weights.loading.safetensors_reader import SafetensorsReader
    from mflux.models.common.weights.mapping.weight_mapper import WeightMapper
    from mflux.models.z_image.variants.z_image import ZImage
    from mflux.models.z_image.z_image_initializer import ZImageInitializer
    from mflux.models.z_image.model.z_image_transformer.transformer import (
        ZImageTransformer,
    )
    from mflux.models.z_image.model.z_image_vae.vae import VAE
    from mflux.models.z_image.weights.z_image_weight_mapping import ZImageWeightMapping

    converted = root / "transformer-mlx-q8"
    args = SimpleNamespace(bundle=root, reference=Path(request["embedding"]).parent)
    mx.set_cache_limit(256 * 1024**2)

    class CachedPromptZImage(ZImage):
        def __init__(self):
            nn.Module.__init__(self)
            ZImageInitializer._init_config(self, ModelConfig.z_image_turbo())
            self.small_text_encoder = False
            self.ssd_stream = False
            self.text_encoder = None
            self.bits = 8
            self.lora_paths = []
            self.lora_scales = []
            self.float32 = False
            self.compute_precision = ComputePrecision()
            self.transformer = ZImageTransformer()
            # Structuring is lazy; all initialized random parameters are replaced
            # and strict-loaded before any transformer evaluation.
            nn.quantize(self.transformer, group_size=64, bits=8)
            expected = dict(tree_flatten(self.transformer.parameters()))
            weights = {}
            manifest = json.loads((converted / "conversion.json").read_text())
            for name in manifest["files"]:
                weights.update(mx.load(str(converted / name)))
            if set(weights) != set(expected):
                raise RuntimeError(
                    f"Quantized parameter mismatch: missing {set(expected) - set(weights)}, extra {set(weights) - set(expected)}"
                )
            for name, value in weights.items():
                if value.shape != expected[name].shape:
                    raise ValueError(f"Quantized shape mismatch: {name}")
            self.transformer.load_weights(list(weights.items()), strict=True)
            del expected, weights
            self.transformer.set_float32(False)
            self.vae = VAE()
            self.vae.decode_mode = VAEBlockDecoder.LOW_MEMORY
            raw = SafetensorsReader.read_directory(args.bundle / "base/vae")
            mapped = WeightMapper.apply_mapping(
                raw, ZImageWeightMapping.get_vae_mapping(), num_blocks=4
            )
            self.vae.load_weights(tree_flatten(mapped), strict=True)
            del raw, mapped
            cached = mx.load(request["embedding"])["prompt_embeds"]
            self.cached_prompt = cached.astype(mx.bfloat16)
            mx.eval(self.transformer.parameters(), self.vae.parameters(), self.cached_prompt)

        def _encode_prompts(self, *, prompt, negative_prompt, guidance):
            return self.cached_prompt, None

    emit("status", message="Loading MLX image model")
    model = CachedPromptZImage()

    if request.get("mask"):
        service_module("apple_inpaint_worker").generate(model, root, request, emit)
        return

    class Progress:
        def call_in_loop(self, t, seed, prompt, latents, config, time_steps):
            if not bool(mx.all(mx.isfinite(latents)).item()):
                raise RuntimeError("Image model produced invalid values.")
            emit(
                "progress",
                stage="Generating image",
                completed=t - config.init_time_step + 1,
                total=config.num_inference_steps - config.init_time_step,
            )

    model.callbacks.register(Progress())
    result = model.generate_image(
        seed=request["seed"],
        prompt=request["prompt"],
        width=request["width"],
        height=request["height"],
        num_inference_steps=request["steps"],
        guidance=0.0,
        **(
            {"image_path": request["source"], "image_strength": 1.0 - request["strength"]}
            if request.get("source")
            else {}
        ),
    )
    output = result.image.convert("RGB")
    output.save(request["output"])
    emit("done")


def upscale(root, request):
    import numpy as np
    import torch
    from PIL import Image, ImageOps
    from spandrel import ImageModelDescriptor, ModelLoader

    torch.set_num_threads(4)
    item = UPSCALERS[request["upscaler"]]
    weights = root / "upscalers" / item["file"]
    if sha256(weights) != item["sha256"]:
        raise RuntimeError("Upscaler weights are incomplete. Repair image generation setup.")
    if weights.suffix == ".safetensors":
        from safetensors.torch import load_file

        state = load_file(str(weights))
    else:
        state = torch.load(weights, map_location="cpu", weights_only=True)
        state = state.get("params_ema", state.get("params", state))
    model = ModelLoader().load_from_state_dict(state)
    if not isinstance(model, ImageModelDescriptor) or model.scale != 4:
        raise RuntimeError("Invalid upscaling model.")
    del state
    model.to(device="mps", dtype=torch.float16).eval()
    with Image.open(request["input"]) as original:
        if original.width * original.height > 2048**2 or max(original.size) > 2048:
            raise ValueError(
                "Upscaling supports originals up to 2048 pixels per side and 4 megapixels."
            )
        picture = ImageOps.exif_transpose(original).convert("RGB")
    tensor = (
        torch.from_numpy(np.asarray(picture, dtype=np.float32) / 255).permute(2, 0, 1).unsqueeze(0)
    )
    result = upscale_tiled(
        model,
        tensor,
        "mps",
        torch.float16,
        256,
        32,
        lambda done, total: emit("progress", stage="Upscaling image", completed=done, total=total),
    )
    pixels = result.squeeze(0).permute(1, 2, 0).mul(255).round().byte().numpy()
    Image.fromarray(pixels).save(request["output"])
    emit("done", width=picture.width * 4, height=picture.height * 4)


def main(request):
    online = request["operation"] in {
        "prepare",
        "prepare_encoder",
        "convert",
        "prepare_inpainting",
        "prepare_segmenter",
    }
    os.environ.update(
        HF_HOME=request["hf_home"],
        HF_HUB_OFFLINE="0" if online else "1",
        HF_HUB_DISABLE_TELEMETRY="1",
    )
    root = Path(request["root"])
    operation = request["operation"]
    if operation == "prepare":
        prepare(root, request.get("reuse"))
    elif operation == "prepare_encoder":
        prepare_encoder(root)
    elif operation == "convert":
        convert(SimpleNamespace(bundle=root, experiment=root))
        emit("done")
    elif operation == "prepare_inpainting":
        service_module("apple_inpaint_worker").prepare(root, request.get("reuse"), emit)
    elif operation == "prepare_segmenter":
        service_module("image_segmentation_worker").prepare(root, emit)
    elif operation == "segment_inpaint":
        service_module("image_segmentation_worker").segment(root, request, emit)
    elif operation == "blend_inpaint":
        emit("status", message="Matching the edited background while preserving object colours")
        metrics = service_module("image_blending_worker").main(request)
        emit("done", blending=metrics)
    elif operation == "encode":
        encode(root, request)
    elif operation == "generate":
        generate(root, request)
    elif operation == "upscale":
        upscale(root, request)
    else:
        raise ValueError("Unknown image worker operation.")


if __name__ == "__main__":
    try:
        main(json.loads(sys.stdin.readline()))
    except Exception as exc:
        import traceback

        traceback.print_exc(file=sys.stderr)
        message = str(exc)
        if "out of memory" in message.lower():
            message = "Not enough free memory. Close other model tasks and retry."
        elif isinstance(exc, (ImportError, ModuleNotFoundError)):
            message = (
                "Image generation runtime is incomplete. Repair it in Image Generation settings."
            )
        emit(
            "error",
            message=message[:500],
            code="runtime" if isinstance(exc, (ImportError, ModuleNotFoundError)) else "generation",
        )
        sys.exit(1)
