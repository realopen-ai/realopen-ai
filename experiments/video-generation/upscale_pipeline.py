"""Three-step high-resolution refinement for the isolated latent-upscaling experiment."""

import mlx.core as mx
from experiment_config import DECODE_NOISE_SCALE, DECODE_TIMESTEP
from low_memory import release
from ltx_mlx.scheduler import euler_step

FIRST_PASS = [1.0, 0.9937, 0.9875, 0.9812, 0.975, 0.9094, 0.725]
SECOND_PASS = [0.9094, 0.725, 0.4219]


def refine_latents(pipe, initial, prefix, text, attention_mask, seed=43):
    b, f, h, w, channels = initial.shape
    if b != 1 or channels != 128 or prefix.shape != (1, h * w, 128):
        raise ValueError("Unexpected refinement or image-conditioning shape")
    tokens, prefix_tokens = f * h * w, h * w
    mx.random.seed(seed)
    noise = mx.random.normal((1, tokens, 128)).astype(pipe.dtype)
    initial = initial.reshape(1, tokens, 128)
    latents = SECOND_PASS[0] * noise + (1 - SECOND_PASS[0]) * initial
    latents = mx.concatenate([prefix, latents[:, prefix_tokens:]], axis=1)
    mask = mx.concatenate(
        [mx.ones((1, prefix_tokens)), mx.zeros((1, tokens - prefix_tokens))], axis=1
    ).astype(pipe.dtype)
    rope = pipe._get_rope(tokens, f, h, w)
    mx.eval(latents, mask)
    del noise, initial
    for index, (current, following) in enumerate(
        zip(SECOND_PASS, SECOND_PASS[1:] + [0.0], strict=True)
    ):
        print(f"High-resolution refinement {index + 1}/3", flush=True)
        prediction = pipe.transformer(
            latents,
            mx.array([current * 1000]),
            text,
            f,
            h,
            w,
            rope=rope,
            encoder_attention_mask=attention_mask,
            conditioning_mask=mask,
        )
        updated = euler_step(prediction, current, following, latents)
        latents = mx.concatenate([prefix, updated[:, prefix_tokens:]], axis=1)
        mx.eval(latents)
        del prediction, updated
        mx.clear_cache()
    pipe._rope_cache.clear()
    return latents.reshape(b, f, h, w, channels)


def decode_latents(pipe, latents, seed=44):
    mx.random.seed(seed)
    noisy = (
        latents * (1 - DECODE_NOISE_SCALE)
        + mx.random.normal(latents.shape).astype(pipe.dtype) * DECODE_NOISE_SCALE
    )
    denormalized = noisy * pipe.latent_std + pipe.latent_mean
    mx.eval(denormalized)
    del noisy
    pipe._rope_cache.clear()
    release()
    result = pipe.vae(denormalized, temb=mx.array([DECODE_TIMESTEP]).astype(pipe.dtype))
    mx.eval(result)
    return result
