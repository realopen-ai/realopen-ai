"""Phase-separated, block-streamed LTX 2B inference for a 16 GB memory target.

Affine quantized weights change model numerics. No parity with BF16 is claimed.
Checkpoint-specific corrections are defined in compatibility.py.
Single-image and temporal-prefix conditioning share the corrected sampling path.
"""

import gc
import hashlib
import json
import os
import struct
from itertools import pairwise
from pathlib import Path

import mlx.core as mx
import numpy as np
from compatibility import (
    CompatibleT5Bias,
    CompatibleTokenizer,
    correct_t5,
    correct_vae,
)
from catalog import MODELS
from runtime_config import (
    CHECKPOINT_TIMESTEPS,
    COMPATIBILITY_PROFILE,
    DECODE_NOISE_SCALE,
    DECODE_TIMESTEP,
    checkpoint_timesteps,
)
from ltx_mlx.models.text_encoder import (
    T5Block,
    T5LayerNorm,
    T5RelativePositionBias,
    _map_hf_key,
)
from ltx_mlx.models.transformer import LTXBlock, LTXVideoTransformer
from ltx_mlx.models.vae import LTXVideoDecoder, LTXVideoEncoder
from ltx_mlx.pipeline import LTXPipeline
from mlx import nn
from mlx.utils import tree_flatten, tree_unflatten


def release():
    mx.synchronize()
    gc.collect()
    mx.clear_cache()


class TensorSource:
    """Read only requested tensors, never materializing the full checkpoint."""

    def __init__(self, paths):
        self.entries = {}
        self.config = None
        for path in paths:
            path = Path(path)
            with path.open("rb") as handle:
                length = struct.unpack("<Q", handle.read(8))[0]
                header = json.loads(handle.read(length))
            config = (header.get("__metadata__") or {}).get("config")
            if config is not None:
                self.config = json.loads(config)
            for name, entry in header.items():
                if name == "__metadata__":
                    continue
                if name in self.entries:
                    raise ValueError(f"Duplicate tensor: {name}")
                self.entries[name] = (path, 8 + length, entry)

    def read(self, name):
        path, offset, entry = self.entries[name]
        start, end = entry["data_offsets"]
        dtype = {"F32": np.float32, "BF16": np.uint16, "F16": np.float16}[entry["dtype"]]
        with path.open("rb") as handle:
            handle.seek(offset + start)
            raw = handle.read(end - start)
        values = np.frombuffer(raw, dtype=dtype).reshape(entry["shape"])
        # Quantization/loading on CPU avoids an extra FP32 Metal copy.
        with mx.stream(mx.cpu):
            tensor = mx.array(values)
            if entry["dtype"] == "BF16":
                tensor = tensor.view(mx.bfloat16)
            tensor = tensor.astype(mx.bfloat16)
            mx.eval(tensor)
        return tensor


def load(module, source, mapping, bits=4, conv=False, defaults=()):
    expected = {key: tuple(value.shape) for key, value in tree_flatten(module.parameters())}
    if set(mapping) != set(expected) - set(defaults):
        raise ValueError(
            f"Weight mismatch: missing {set(expected) - set(mapping)}, extra {set(mapping) - set(expected)}"
        )
    quantized = set()
    replacements = []
    for name, child in module.named_modules():
        if not name:
            continue
        if isinstance(child, nn.Linear) and child.weight.shape[-1] % 64 == 0:
            out_dim, in_dim = child.weight.shape
            replacements.append(
                (
                    name,
                    nn.QuantizedLinear(
                        in_dim, out_dim, bias="bias" in child, group_size=64, bits=bits
                    ),
                )
            )
            quantized.add(name + ".weight")
        elif (
            isinstance(child, nn.Embedding)
            and child.weight.shape[0] > 256
            and child.weight.shape[-1] % 64 == 0
        ):
            rows, dims = child.weight.shape
            replacements.append((name, nn.QuantizedEmbedding(rows, dims, group_size=64, bits=bits)))
            quantized.add(name + ".weight")
    if replacements:
        module.update_modules(tree_unflatten(replacements))
    for target, original in mapping.items():
        value = source.read(original)
        if conv and target.endswith(".conv.weight") and value.ndim == 5:
            value = value.transpose(0, 2, 3, 4, 1)
        if tuple(value.shape) != expected[target]:
            raise ValueError(f"Shape mismatch: {target}")
        with mx.stream(mx.cpu):
            if target in quantized:
                weight, scales, biases = mx.quantize(value, group_size=64, bits=bits)
                mx.eval(weight, scales, biases)
                prefix = target[: -len("weight")]
                updates = [
                    (target, weight),
                    (prefix + "scales", scales),
                    (prefix + "biases", biases),
                ]
            else:
                mx.eval(value)
                updates = [(target, value)]
            module.update(tree_unflatten(updates))
        del value, updates
    mx.eval(module.parameters())
    return module


class StreamedT5:
    def __init__(self, folder, bits=4, compatible=True):
        self.compatible = compatible
        self.bits = bits
        self.folder = Path(folder)
        self.config = json.loads((self.folder / "config.json").read_text())
        self.source = TensorSource(sorted(self.folder.glob("model-*.safetensors")))

    def __call__(self, ids, mask=None):
        c = self.config
        identity = {
            "profile": COMPATIBILITY_PROFILE if self.compatible else "legacy-t5-v2",
            "bits": self.bits,
            "config": c,
            "shards": [
                (str(p.resolve()), p.stat().st_size, p.stat().st_mtime_ns)
                for p in sorted(self.folder.glob("model-*.safetensors"))
            ],
        }
        key = hashlib.sha256(json.dumps(identity, sort_keys=True).encode())
        key.update(np.array(ids).tobytes())
        if mask is not None:
            key.update(np.array(mask).tobytes())
        cache = self.folder.parent.parent / "cache" / "text" / (key.hexdigest() + ".npy")
        if cache.is_file():
            data = np.load(cache, allow_pickle=False)
            if data.dtype != np.uint16 or data.shape != (*ids.shape, c["d_model"]):
                raise ValueError("Invalid cached text embedding; remove its cache file")
            print("T5: reusing matching cached text embedding", flush=True)
            return mx.array(data).view(mx.bfloat16)
        print(
            f"T5: streaming {self.bits}-bit embeddings and one encoder block at a time",
            flush=True,
        )

        class Embeddings(nn.Module):
            def __init__(self):
                super().__init__()
                self.shared = nn.Embedding(c["vocab_size"], c["d_model"])

        embedding = load(
            Embeddings(),
            self.source,
            {"shared.weight": "shared.weight"},
            bits=self.bits,
        )
        x = embedding.shared(ids)
        mx.eval(x)
        del embedding
        release()
        bias_type = CompatibleT5Bias if self.compatible else T5RelativePositionBias
        bias_module = bias_type(c.get("relative_attention_num_buckets", 32), c["num_heads"])
        load(
            bias_module,
            self.source,
            {
                "embedding.weight": "encoder.block.0.layer.0.SelfAttention.relative_attention_bias.weight"
            },
        )
        bias = bias_module(x.shape[1])
        attn_mask = (
            None if mask is None else mx.where(mask[:, None, None, :] == 0, -float("inf"), 0.0)
        )
        mx.eval(bias)
        del bias_module
        for index in range(c["num_layers"]):
            block = T5Block(c["d_model"], c["num_heads"], c["d_kv"], c["d_ff"])
            if self.compatible:
                block = correct_t5(block)
            prefix = f"blocks.{index}."
            mapping = {
                _map_hf_key(name)[len(prefix) :]: name
                for name in self.source.entries
                if _map_hf_key(name) and _map_hf_key(name).startswith(prefix)
            }
            load(block, self.source, mapping, bits=self.bits)
            x = block(x, mask=attn_mask, pos_bias=bias)
            mx.eval(x)
            del block
            release()
            print(f"T5 block {index + 1}/{c['num_layers']}", flush=True)
        norm = T5LayerNorm(c["d_model"])
        load(norm, self.source, {"weight": "encoder.final_layer_norm.weight"})
        x = norm(x)
        mx.eval(x)
        del norm
        release()
        cache.parent.mkdir(parents=True, exist_ok=True)
        temporary = cache.with_name(cache.name + f".{os.getpid()}.tmp")
        try:
            with temporary.open("wb") as handle:
                np.save(handle, np.array(x.view(mx.uint16)), allow_pickle=False)
            temporary.replace(cache)
        finally:
            temporary.unlink(missing_ok=True)
        return x


def dit_key(name):
    key = name.removeprefix("model.diffusion_model.")
    for old, new in [
        ("patchify_proj.", "proj_in."),
        (
            "adaln_single.emb.timestep_embedder.linear_1.",
            "time_embed.timestep_embedder_linear_1.",
        ),
        (
            "adaln_single.emb.timestep_embedder.linear_2.",
            "time_embed.timestep_embedder_linear_2.",
        ),
        ("adaln_single.linear.", "time_embed.linear."),
        ("transformer_blocks.", "blocks."),
        (".q_norm.", ".norm_q."),
        (".k_norm.", ".norm_k."),
        (".to_out.0.", ".to_out."),
        (".ff.net.0.proj.", ".ff.proj_in."),
        (".ff.net.2.", ".ff.proj_out."),
    ]:
        key = key.replace(old, new)
    return key


class StreamedBlock:
    def __init__(self, source, index, bits=4):
        self.bits = bits
        self.source, self.index = source, index
        self.config = source.config["transformer"]

    def __call__(self, x, *args, **kwargs):
        prefix = f"blocks.{self.index}."
        c = self.config
        dim = c["num_attention_heads"] * c["attention_head_dim"]
        block = LTXBlock(
            dim,
            c["num_attention_heads"],
            c["attention_head_dim"],
            c["cross_attention_dim"],
            c["norm_eps"],
        )
        mapping = {
            dit_key(name)[len(prefix) :]: name
            for name in self.source.entries
            if name.startswith("model.diffusion_model.") and dit_key(name).startswith(prefix)
        }
        load(
            block,
            self.source,
            mapping,
            bits=self.bits,
            defaults=("norm1.weight", "norm2.weight"),
        )
        x = block(x, *args, **kwargs)
        mx.eval(x)
        del block
        release()
        return x


class StreamedDiT:
    inner_dim = 2048

    def __init__(self, source, bits=4):
        self.bits = bits
        self.source = source
        self.config = source.config["transformer"]
        self.inner_dim = self.config["num_attention_heads"] * self.config["attention_head_dim"]
        self.model = None

    def __call__(self, *args, **kwargs):
        if self.model is None:
            print(
                f"DiT: streaming one {self.bits}-bit transformer block at a time",
                flush=True,
            )
            c = self.config
            model = LTXVideoTransformer(
                inner_dim=self.inner_dim,
                num_heads=c["num_attention_heads"],
                head_dim=c["attention_head_dim"],
                cross_dim=c["cross_attention_dim"],
                num_layers=0,
            )
            mapping = {
                dit_key(name): name
                for name in self.source.entries
                if name.startswith("model.diffusion_model.")
                and not dit_key(name).startswith("blocks.")
            }
            load(model, self.source, mapping, bits=self.bits)
            model.blocks = [
                StreamedBlock(self.source, index, self.bits)
                for index in range(self.config["num_layers"])
            ]
            self.model = model
        return self.model(*args, **kwargs)

    def clear(self):
        self.model = None
        release()


class EvaluatedBlock:
    def __init__(self, block):
        self.block = block

    def __call__(self, *args, **kwargs):
        result = self.block(*args, **kwargs)
        mx.eval(result)
        mx.clear_cache()
        return result


class BoundedConv(nn.Module):
    """Exact temporal convolution chunks with real neighbouring-frame halos."""

    def __init__(self, original):
        super().__init__()
        self.original = original

    def __call__(self, x):
        padding = self.original.kernel_t - 1
        causal = getattr(self.original, "causal", False)
        left, right = (padding, 0) if causal else (padding // 2, padding // 2)
        parts = []
        for index in range(x.shape[1]):
            # Gather exactly one output's receptive field, including replicated
            # boundary frames. The inner convolution has zero temporal padding.
            indices = mx.clip(mx.arange(index - left, index + right + 1), 0, x.shape[1] - 1)
            value = self.original.conv(mx.take(x, indices, axis=1))
            mx.eval(value)
            parts.append(value)
            mx.clear_cache()
        result = mx.concatenate(parts, axis=1)
        mx.eval(result)
        return result


class TemporalResidual(nn.Module):
    """Bound pointwise activations too; two radius-one convolutions need a two-frame halo."""

    def __init__(self, original, chunk=4):
        super().__init__()
        self.original, self.chunk = original, chunk

    def __call__(self, x, *args, **kwargs):
        parts = []
        for index in range(0, x.shape[1], self.chunk):
            stop = min(index + self.chunk, x.shape[1])
            start, end = max(0, index - 2), min(x.shape[1], stop + 2)
            value = self.original(x[:, start:end], *args, **kwargs)
            # Gather into an owned output tile rather than retain a halo view.
            value = mx.take(value, mx.arange(index - start, stop - start), axis=1)
            mx.eval(value)
            parts.append(value)
            mx.clear_cache()
        result = mx.concatenate(parts, axis=1)
        mx.eval(result)
        return result


class LowMemoryDecoder(LTXVideoDecoder):
    """Keep final normalization/modulation/activation within temporal tiles."""

    def __call__(self, x, temb=None):
        x = self.conv_in(x)
        if temb is not None:
            temb = temb * self.timestep_scale_multiplier
        for block in self.up_blocks:
            x = block(x, temb)
        mx.eval(x)
        shift = scale = None
        if temb is not None and self.last_time_embedder is not None:
            t = self.last_time_embedder(temb).reshape(x.shape[0], 2, 128)
            t = t + self.last_scale_shift_table[None, :, :]
            shift, scale = t[:, 0:1, None, None, :], t[:, 1:2, None, None, :]
        parts = []
        # conv_out has radius one; normalization/modulation are pointwise.
        chunk = getattr(self, "temporal_chunk", 4)
        for index in range(0, x.shape[1], chunk):
            stop = min(index + chunk, x.shape[1])
            start, end = max(0, index - 1), min(x.shape[1], stop + 1)
            h = self.norm_out(x[:, start:end])
            if shift is not None:
                h = h * (1 + scale) + shift
            h = self.conv_out(nn.silu(h))
            h = mx.take(h, mx.arange(index - start, stop - start), axis=1)
            mx.eval(h)
            parts.append(h)
            mx.clear_cache()
        x = mx.concatenate(parts, axis=1)
        mx.eval(x)
        b, d, h, w, _ = x.shape
        p, pt = self.patch_size, self.patch_size_t
        x = x.reshape(b, d, h, w, 3, pt, p, p).transpose(0, 1, 5, 2, 7, 3, 6, 4)
        result = x.reshape(b, d * pt, h * p, w * p, 3)
        mx.eval(result)
        return result


class StagedVAE:
    def __init__(self, source, encoder, dit, compatible=True):
        self.source, self.encoder, self.dit = source, encoder, dit
        self.compatible = compatible

    def __call__(self, *args, **kwargs):
        self.dit.clear()
        label = "encoder" if self.encoder else "decoder"
        print(f"VAE: loading only {label}", flush=True)
        module = LTXVideoEncoder() if self.encoder else LowMemoryDecoder()
        if self.compatible:
            module = correct_vae(module, encoder=self.encoder)
        prefix = f"vae.{label}."
        mapping = {
            name[len(prefix) :]: name for name in self.source.entries if name.startswith(prefix)
        }
        # Convolution weights remain BF16; changing convolution precision is not
        # equivalent to affine quantization of linear/embedding layers.
        load(module, self.source, mapping, conv=True)
        from ltx_mlx.models.vae import CausalConv3d, ResBlock3d

        # Wrap inner convolutions before their parent residuals, so residual
        # halos never become a multi-frame convolution workspace.
        convs = [
            (name, BoundedConv(child))
            for name, child in module.named_modules()
            if name and isinstance(child, CausalConv3d) and child.conv.stride == (1, 1, 1)
        ]
        module.update_modules(tree_unflatten(convs))
        high_resolution = bool(args) and args[0].shape[-3] * args[0].shape[-2] > 15 * 24
        chunk = 1 if high_resolution else 4
        residuals = [
            (name, TemporalResidual(child, chunk=chunk))
            for name, child in module.named_modules()
            if name and isinstance(child, ResBlock3d)
        ]
        module.update_modules(tree_unflatten(residuals))
        if not self.encoder:
            module.temporal_chunk = chunk
            module.up_blocks = [EvaluatedBlock(block) for block in module.up_blocks]
        result = module(*args, **kwargs)
        mx.eval(result)
        del module, convs, residuals
        release()
        return result


def pad_conditioning_image(image, height, width):
    """Repair one-pixel fit rounding without stretching or cropping the image."""
    missing_h = height - image.shape[0]
    missing_w = width - image.shape[1]
    if missing_h not in (0, 1) or missing_w not in (0, 1):
        raise ValueError("Conditioning image does not match the target canvas")
    if missing_h or missing_w:
        return np.pad(image, ((0, missing_h), (0, missing_w), (0, 0)), mode="edge")
    return image


def frames_to_uint8(decoded):
    """Convert one RGB frame at a time instead of copying the full float video."""
    frames = np.empty(tuple(decoded.shape[1:]), dtype=np.uint8)
    for index in range(decoded.shape[1]):
        frame = np.array(decoded[0, index].astype(mx.float32))
        frames[index] = (np.clip((frame + 1) / 2, 0, 1) * 255).astype(np.uint8)
    return frames


class LowMemoryPipeline(LTXPipeline):
    def __init__(self, *args, bits=4, **kwargs):
        if bits not in (4, 8):
            raise ValueError("Quantization bits must be 4 or 8")
        self.quant_bits = bits
        super().__init__(*args, **kwargs)

    def _get_rope(self, seq_len, num_frames, height, width, frame_rate=24):
        if not self._is_13b:
            return super()._get_rope(seq_len, num_frames, height, width, frame_rate)
        key = (seq_len, num_frames, height, width, frame_rate)
        if key not in self._rope_cache:
            from rope import causal_rope

            self._rope_cache[key] = causal_rope(
                num_frames, height, width, self.transformer.inner_dim, frame_rate
            )
        return self._rope_cache[key]

    def generate(self, prompt, *, video=None, image=None, **kwargs):
        if video is not None and image is not None:
            raise ValueError("Use either image or video conditioning, not both")
        if image is not None:
            from PIL import Image, ImageOps

            height, width = kwargs.get("height", 480), kwargs.get("width", 768)
            # Explicit center crop avoids soft conditioning on blurred padding.
            fitted = ImageOps.fit(Image.fromarray(image), (width, height), Image.Resampling.LANCZOS)
            video = np.array(fitted)[None]
        if video is None:
            # Empty prefix shares the same checkpoint sampler and decoder path.
            video = np.empty(
                (0, kwargs.get("height", 480), kwargs.get("width", 768), 3),
                dtype=np.uint8,
            )
        return self._generate_video_prefix(prompt, video=video, **kwargs)

    def _generate_video_prefix(
        self,
        prompt,
        video,
        num_frames=89,
        height=480,
        width=768,
        num_steps=8,
        timesteps=None,
        seed=42,
        latent_output=None,
    ):
        from ltx_mlx.scheduler import euler_step
        from video_conditioning import validate_overlap

        if len(video):
            validate_overlap(len(video))
        validate_overlap(num_frames)
        if video.dtype != np.uint8 or video.shape != (len(video), height, width, 3):
            raise ValueError("Video prefix must be RGB uint8 on the target canvas")
        if height % 32 or width % 32 or min(height, width) <= 0:
            raise ValueError("Video dimensions must be positive multiples of 32")
        if len(video) >= num_frames:
            raise ValueError("Video prefix must leave room for new frames")
        selected = checkpoint_timesteps(num_steps) if timesteps is None else list(timesteps)
        if (
            not selected
            or selected[0] != 1.0
            or any(value not in CHECKPOINT_TIMESTEPS for value in selected)
            or any(a <= b for a, b in pairwise(selected))
        ):
            raise ValueError("Timesteps must descend from 1.0 using checkpoint-supported values")
        sigmas = np.array(selected + [0.0], dtype=np.float32)
        lat_h, lat_w = height // 32, width // 32
        lat_t = (num_frames - 1) // 8 + 1
        prefix_t = (len(video) - 1) // 8 + 1 if len(video) else 0
        tokens = lat_t * lat_h * lat_w
        prefix_tokens = prefix_t * lat_h * lat_w
        ids, attention_mask = self.tokenizer.encode(prompt)
        text = self.t5(ids, mask=attention_mask)
        mx.eval(text)
        rope = self._get_rope(tokens, lat_t, lat_h, lat_w)
        prefix = mx.zeros((1, 0, 128), dtype=self.dtype)
        if len(video):
            print(
                f"Jointly encoding {len(video)} conditioning frames into {prefix_t} latent frames",
                flush=True,
            )
            pixels = mx.array(video[None]).astype(self.dtype) / 127.5 - 1
            prefix = self.vae_encoder(pixels)
            mx.eval(prefix)
            if prefix.shape != (1, prefix_t, lat_h, lat_w, 128):
                raise ValueError(f"Unexpected video encoder shape: {prefix.shape}")
            prefix = prefix.reshape(1, prefix_tokens, 128)
            if self.latent_mean is not None:
                prefix = (prefix - self.latent_mean[None, None, :]) / self.latent_std[None, None, :]
            mx.eval(prefix)
            del pixels
            release()
        mx.random.seed(seed)
        noise = mx.random.normal((1, tokens, 128)).astype(self.dtype)
        latents = mx.concatenate([prefix, noise[:, prefix_tokens:] * sigmas[0]], axis=1)
        mask = mx.concatenate(
            [
                mx.ones((1, prefix_tokens), dtype=self.dtype),
                mx.zeros((1, tokens - prefix_tokens), dtype=self.dtype),
            ],
            axis=1,
        )
        mx.eval(latents, mask)
        del noise
        for index in range(len(sigmas) - 1):
            print(f"Video continuation step {index + 1}/{len(sigmas) - 1}", flush=True)
            current, following = float(sigmas[index]), float(sigmas[index + 1])
            prediction = self.transformer(
                latents,
                mx.array([current * 1000]),
                text,
                lat_t,
                lat_h,
                lat_w,
                rope=rope,
                encoder_attention_mask=attention_mask,
                conditioning_mask=mask,
            )
            updated = euler_step(prediction, current, following, latents)
            # Freeze every prefix token after every step, not only frame zero.
            latents = mx.concatenate([prefix, updated[:, prefix_tokens:]], axis=1)
            mx.eval(latents)
            del prediction, updated
            mx.clear_cache()
        if latent_output is not None:
            mx.eval(latents)
            mx.save_safetensors(
                str(latent_output),
                {"latents": latents.reshape(1, lat_t, lat_h, lat_w, 128)},
            )
        latents = (
            latents * (1 - DECODE_NOISE_SCALE)
            + mx.random.normal(latents.shape).astype(self.dtype) * DECODE_NOISE_SCALE
        )
        if self.latent_mean is not None:
            latents = latents * self.latent_std[None, None, :] + self.latent_mean[None, None, :]
        latents = latents.reshape(1, lat_t, lat_h, lat_w, 128)
        mx.eval(latents)
        del text, prefix, mask, rope, ids, attention_mask
        self._rope_cache.clear()
        release()
        decoded = self.vae(latents, temb=mx.array([DECODE_TIMESTEP]).astype(self.dtype))
        mx.eval(decoded)
        frames = frames_to_uint8(decoded)
        if frames.shape != (num_frames, height, width, 3):
            raise ValueError(f"Unexpected decoded video shape: {frames.shape}")
        del latents, decoded
        release()
        return frames

    def _encode_image(self, image, lat_h, lat_w):
        # Upstream fit checks only left/top padding; a one-pixel right/bottom
        # remainder can otherwise bypass padding and violate VAE patch sizes.
        image = pad_conditioning_image(
            image,
            lat_h * self.VAE_SPATIAL_COMPRESSION,
            lat_w * self.VAE_SPATIAL_COMPRESSION,
        )
        return super()._encode_image(image, lat_h, lat_w)

    def _load_all(self):
        self.tokenizer = CompatibleTokenizer(
            str(self.model_dir / "tokenizer/spiece.model"), max_length=256
        )
        self.t5 = StreamedT5(self.model_dir / "text_encoder", self.quant_bits)
        source = TensorSource([self._ckpt])
        config = source.config or {}
        spec = next(
            (item for item in MODELS.values() if item["checkpoint"] == Path(self._ckpt).name), None
        )
        if not spec or spec["steps"] != 8:
            raise ValueError("Choose a supported distilled checkpoint for MLX")
        expected = {
            "transformer": {
                "num_layers": spec["layers"],
                "num_attention_heads": 32,
                "attention_head_dim": spec["head_dim"],
                "standardization_norm": "rms_norm",
                "norm_eps": 1e-6,
                "norm_elementwise_affine": False,
                "positional_embedding_max_pos": [20, 2048, 2048],
            },
            "vae": {
                "causal_decoder": False,
                "norm_layer": "pixel_norm",
                "timestep_conditioning": True,
                "patch_size": 4,
            },
        }
        if (
            config.get("allowed_inference_steps") != list(CHECKPOINT_TIMESTEPS)
            or any(
                config.get(section, {}).get(key) != value
                for section, fields in expected.items()
                for key, value in fields.items()
            )
            or config.get("transformer", {}).get("causal_temporal_positioning", False)
            != (spec["layers"] == 48)
            or config.get("vae", {}).get("spatial_padding_mode", "zeros") != "zeros"
        ):
            raise ValueError(
                "Checkpoint configuration is incompatible with the selected distilled adapter"
            )
        self.transformer = StreamedDiT(source, self.quant_bits)
        self.vae_encoder = StagedVAE(source, True, self.transformer)
        self.vae = StagedVAE(source, False, self.transformer)
        self.latent_mean = source.read("vae.per_channel_statistics.mean-of-means")
        self.latent_std = source.read("vae.per_channel_statistics.std-of-means")
        self._is_13b = spec["layers"] == 48
        print(
            "Low-memory pipeline ready; weights load only in their active phase.",
            flush=True,
        )
