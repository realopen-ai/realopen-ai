"""Checkpoint-specific corrections to the pinned MLX port.

Reference: Lightricks/LTX-Video revision
50f0aef1297574a4b29acbdb874e3a363a6d5f2e (Apache-2.0).
See causal_conv3d.py, pixel_norm.py and transformer3d.py in that repository.
T5 bucketing and gelu_new follow the downloaded T5 configuration.
"""

import math

import mlx.core as mx
import numpy as np
from ltx_mlx.models.text_encoder import T5FFN, T5RelativePositionBias, T5Tokenizer
from ltx_mlx.models.vae import CausalConv3d
from mlx import nn


class CompatibleConv(CausalConv3d):
    """Encoder sees past frames only; checkpoint decoder is noncausal."""

    def __call__(self, x):
        padding = self.kernel_t - 1
        left = padding if self.causal else padding // 2
        right = 0 if self.causal else padding // 2
        parts = [mx.repeat(x[:, :1], left, axis=1), x]
        if right:
            parts.append(mx.repeat(x[:, -1:], right, axis=1))
        return self.conv(mx.concatenate(parts, axis=1))


def correct_vae(module, *, encoder):
    # Preserve names and weights so strict checkpoint loading remains possible.
    from ltx_mlx.models.vae import RMSNormNoBias

    for _, child in module.named_modules():
        if isinstance(child, CausalConv3d):
            child.__class__ = CompatibleConv
            child.causal = encoder
        elif isinstance(child, RMSNormNoBias):
            child.eps = 1e-8  # Official PixelNorm default, not RMSNorm's 1e-6.
    return module


class CompatibleTokenizer(T5Tokenizer):
    def encode(self, text):
        ids = self.sp.Encode(text.strip())[: self.max_length - 1] + [self.eos_id]
        padding = self.max_length - len(ids)
        return (
            mx.array([ids + [self.pad_id] * padding], dtype=mx.int32),
            mx.array([[1] * len(ids) + [0] * padding], dtype=mx.int32),
        )


class CompatibleT5Bias(T5RelativePositionBias):
    @staticmethod
    def _bucket(relative_position, num_buckets=32):
        half = num_buckets // 2
        distance = mx.abs(relative_position)
        exact = half // 2
        large = exact + (
            mx.log(mx.maximum(distance, 1).astype(mx.float32) / exact)
            / math.log(128 / exact)
            * (half - exact)
        ).astype(mx.int32)
        return (relative_position > 0).astype(mx.int32) * half + mx.where(
            distance < exact, distance, mx.minimum(large, half - 1)
        )


class CompatibleT5FFN(T5FFN):
    def __call__(self, x):
        return self.wo(nn.gelu_approx(self.wi_0(x)) * self.wi_1(x))


def correct_t5(block):
    block.layer_1_DenseReluDense.__class__ = CompatibleT5FFN
    return block


def reference_rope(frames, height, width, dim=2048, fps=24):
    """Diagnostic alternative; this layout/precision corrupts output with the pinned port."""
    t, h, w = np.meshgrid(
        np.arange(frames, dtype=np.float32) * (8 / fps) / 20,
        np.arange(height, dtype=np.float32) * 32 / 2048,
        np.arange(width, dtype=np.float32) * 32 / 2048,
        indexing="ij",
    )
    coords = np.stack([t, h, w], axis=-1).reshape(-1, 3)
    frequencies = np.power(10000, np.linspace(0, 1, dim // 6, dtype=np.float32))
    frequencies *= np.float32(math.pi / 2)
    angles = ((coords[:, :, None] * 2 - 1) * frequencies).transpose(0, 2, 1)
    angles = angles.reshape(len(coords), -1)
    cos, sin = np.repeat(np.cos(angles), 2, -1), np.repeat(np.sin(angles), 2, -1)
    if dim % 6:
        cos = np.pad(cos, ((0, 0), (0, dim % 6)), constant_values=1)
        sin = np.pad(sin, ((0, 0), (0, dim % 6)))
    return mx.array(cos).astype(mx.bfloat16), mx.array(sin).astype(mx.bfloat16)
