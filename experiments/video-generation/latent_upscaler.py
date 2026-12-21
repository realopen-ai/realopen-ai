"""BF16 MLX port of Lightricks' spatial-only LatentUpsampler (0.9.8).

Reference revision: 50f0aef1297574a4b29acbdb874e3a363a6d5f2e.
GroupNorm spans the complete temporal/spatial volume, not individual tiles.
"""

import mlx.core as mx
from low_memory import TensorSource, load, release
from mlx import nn


class TiledConv3d(nn.Conv3d):
    def __call__(self, x):
        parts = []
        for index in range(x.shape[1]):
            start, end = max(0, index - 1), min(x.shape[1], index + 2)
            value = super().__call__(x[:, start:end])[
                :, index - start : index - start + 1
            ]
            mx.eval(value)
            parts.append(value)
            mx.clear_cache()
        return mx.concatenate(parts, axis=1)


class VolumeGroupNorm(nn.Module):
    def __init__(self, channels, groups=32):
        super().__init__()
        self.groups = groups
        self.weight, self.bias = mx.ones((channels,)), mx.zeros((channels,))

    def __call__(self, x):
        grouped = x.astype(mx.float32).reshape(*x.shape[:-1], self.groups, -1)
        axes = (1, 2, 3, 5)
        mean = mx.mean(grouped, axis=axes, keepdims=True)
        variance = mx.mean((grouped - mean) ** 2, axis=axes, keepdims=True)
        normalized = ((grouped - mean) * mx.rsqrt(variance + 1e-5)).reshape(x.shape)
        return (normalized * self.weight + self.bias).astype(x.dtype)


class ResBlock(nn.Module):
    def __init__(self, channels):
        super().__init__()
        self.conv1 = TiledConv3d(channels, channels, 3, padding=1)
        self.norm1 = VolumeGroupNorm(channels)
        self.conv2 = TiledConv3d(channels, channels, 3, padding=1)
        self.norm2 = VolumeGroupNorm(channels)

    def __call__(self, x):
        h = nn.silu(self.norm1(self.conv1(x)))
        result = nn.silu(x + self.norm2(self.conv2(h)))
        mx.eval(result)
        mx.clear_cache()
        return result


def pixel_shuffle(x):
    b, f, h, w, channels = x.shape
    return (
        x.reshape(b, f, h, w, channels // 4, 2, 2)
        .transpose(0, 1, 2, 5, 3, 6, 4)
        .reshape(b, f, h * 2, w * 2, channels // 4)
    )


class LatentUpscaler(nn.Module):
    def __init__(self, in_channels=128, mid_channels=512, blocks=4):
        super().__init__()
        self.initial_conv = TiledConv3d(in_channels, mid_channels, 3, padding=1)
        self.initial_norm = VolumeGroupNorm(mid_channels)
        self.res_blocks = [ResBlock(mid_channels) for _ in range(blocks)]
        self.upsampler = nn.Conv2d(mid_channels, 4 * mid_channels, 3, padding=1)
        self.post_upsample_res_blocks = [ResBlock(mid_channels) for _ in range(blocks)]
        self.final_conv = TiledConv3d(mid_channels, in_channels, 3, padding=1)

    def __call__(self, x):
        x = nn.silu(self.initial_norm(self.initial_conv(x)))
        for block in self.res_blocks:
            x = block(x)
        b, f, h, w, c = x.shape
        # Spatial shuffle is framewise; subsequent normalization is volumetric.
        x = self.upsampler(x.reshape(b * f, h, w, c))
        x = pixel_shuffle(x.reshape(b, f, h, w, -1))
        mx.eval(x)
        for block in self.post_upsample_res_blocks:
            x = block(x)
        result = self.final_conv(x)
        mx.eval(result)
        return result


class UpscalerSource(TensorSource):
    def read(self, name):
        value = super().read(name)
        if name.endswith("weight") and value.ndim == 5:
            value = value.transpose(0, 2, 3, 4, 1)
        elif name.endswith("weight") and value.ndim == 4:
            value = value.transpose(0, 2, 3, 1)
        return value


def load_upscaler(path):
    source = UpscalerSource([path])
    config = source.config or {}
    if (
        config.get("in_channels") != 128
        or config.get("mid_channels") != 512
        or config.get("num_blocks_per_stage") != 4
        or config.get("dims") != 3
        or not config.get("spatial_upsample", True)
        or config.get("temporal_upsample", False)
    ):
        raise ValueError("Unsupported upscaler checkpoint configuration")
    model = LatentUpscaler()
    mapping = {
        name.replace("upsampler.0.", "upsampler."): name for name in source.entries
    }
    load(model, source, mapping)
    return model


def adain(latents, reference):
    x, r = latents.astype(mx.float32), reference.astype(mx.float32)
    axes = (1, 2, 3)
    mean, r_mean = mx.mean(x, axes, keepdims=True), mx.mean(r, axes, keepdims=True)
    n, rn = x.shape[1] * x.shape[2] * x.shape[3], r.shape[1] * r.shape[2] * r.shape[3]
    sd = mx.sqrt(mx.sum((x - mean) ** 2, axes, keepdims=True) / (n - 1))
    r_sd = mx.sqrt(mx.sum((r - r_mean) ** 2, axes, keepdims=True) / (rn - 1))
    return ((x - mean) / mx.maximum(sd, 1e-8) * r_sd + r_mean).astype(latents.dtype)


def upscale_normalized(pipe, latents, path):
    pipe.transformer.clear()
    model = load_upscaler(path)
    raw = latents * pipe.latent_std + pipe.latent_mean
    mx.eval(raw)
    value = model(raw)
    value = (value - pipe.latent_mean) / pipe.latent_std
    value = adain(value, latents)
    mx.eval(value)
    del model, raw
    release()
    return value
