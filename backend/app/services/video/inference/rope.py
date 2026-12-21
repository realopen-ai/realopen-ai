"""13B causal temporal positions, retaining the port's FP32/prefix layout."""

import math


def temporal_positions(frames, fps=24):
    return [max(0, index * 8 - 7) / fps for index in range(frames)]


def causal_rope(frames, height, width, dim, fps=24):
    import mlx.core as mx

    t = mx.array(temporal_positions(frames, fps), dtype=mx.float32) / 20
    h = mx.arange(height, dtype=mx.float32) * 32 / 2048
    w = mx.arange(width, dtype=mx.float32) * 32 / 2048
    coords = mx.stack(
        [
            mx.broadcast_to(t[:, None, None], (frames, height, width)).reshape(-1),
            mx.broadcast_to(h[None, :, None], (frames, height, width)).reshape(-1),
            mx.broadcast_to(w[None, None, :], (frames, height, width)).reshape(-1),
        ],
        axis=-1,
    )
    frequencies = 10000 ** mx.linspace(0, 1, dim // 6, dtype=mx.float32)
    angles = (
        ((coords[:, :, None] * 2 - 1) * frequencies * (math.pi / 2))
        .transpose(0, 2, 1)
        .reshape(frames * height * width, -1)
    )
    cos, sin = mx.repeat(mx.cos(angles), 2, -1), mx.repeat(mx.sin(angles), 2, -1)
    if dim % 6:
        cos = mx.concatenate([mx.ones((len(coords), dim % 6)), cos], axis=-1)
        sin = mx.concatenate([mx.zeros((len(coords), dim % 6)), sin], axis=-1)
    return cos, sin
