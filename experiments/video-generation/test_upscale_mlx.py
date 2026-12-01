"""Independent reference math for latent upscaling and refinement controls."""

import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

import mlx.core as mx
import numpy as np
from latent_upscaler import (
    LatentUpscaler,
    TiledConv3d,
    VolumeGroupNorm,
    adain,
    pixel_shuffle,
)
from low_memory import LowMemoryPipeline
from mlx import nn
from upscale_pipeline import FIRST_PASS, SECOND_PASS, refine_latents


def floats(x):
    return np.array(x.astype(mx.float32))


class UpscaleTests(unittest.TestCase):
    def test_temporal_convolution_matches_untiled_including_boundaries(self):
        model = TiledConv3d(2, 3, 3, padding=1)
        normal = nn.Conv3d(2, 3, 3, padding=1)
        normal.weight, normal.bias = model.weight, model.bias
        x = mx.random.normal((1, 5, 3, 4, 2))
        np.testing.assert_allclose(floats(model(x)), floats(normal(x)), atol=1e-6)

    def test_groupnorm_uses_full_video_volume(self):
        x = np.random.default_rng(3).normal(size=(1, 3, 2, 2, 4)).astype(np.float32)
        x[:, 2] += 7
        model = VolumeGroupNorm(4, groups=2)
        # Reference channels-first grouping: B,G,C/G,F,H,W.
        ref = x.transpose(0, 4, 1, 2, 3).reshape(1, 2, 2, 3, 2, 2)
        mean = ref.mean(axis=(2, 3, 4, 5), keepdims=True)
        variance = ((ref - mean) ** 2).mean(axis=(2, 3, 4, 5), keepdims=True)
        ref = (
            ((ref - mean) / np.sqrt(variance + 1e-5))
            .reshape(1, 4, 3, 2, 2)
            .transpose(0, 2, 3, 4, 1)
        )
        np.testing.assert_allclose(floats(model(mx.array(x))), ref, atol=1e-6)

    def test_pixel_shuffle_channel_order_matches_scalar_reference(self):
        x = np.arange(1 * 2 * 2 * 3 * 8).reshape(1, 2, 2, 3, 8).astype(np.float32)
        ref = np.empty((1, 2, 4, 6, 2), dtype=np.float32)
        for f in range(2):
            for h in range(2):
                for w in range(3):
                    for c in range(2):
                        for ph in range(2):
                            for pw in range(2):
                                ref[0, f, h * 2 + ph, w * 2 + pw, c] = x[
                                    0, f, h, w, c * 4 + ph * 2 + pw
                                ]
        np.testing.assert_array_equal(floats(pixel_shuffle(mx.array(x))), ref)

    def test_adain_matches_unbiased_reference_channel_statistics(self):
        rng = np.random.default_rng(7)
        x = rng.normal(size=(1, 3, 4, 4, 4)).astype(np.float32)
        r = rng.normal(size=(1, 3, 2, 2, 4)).astype(np.float32) * 3 + 2
        expected = (x - x.mean(axis=(1, 2, 3), keepdims=True)) / x.std(
            axis=(1, 2, 3), ddof=1, keepdims=True
        ) * r.std(axis=(1, 2, 3), ddof=1, keepdims=True) + r.mean(
            axis=(1, 2, 3), keepdims=True
        )
        np.testing.assert_allclose(
            floats(adain(mx.array(x), mx.array(r))), expected, atol=2e-6
        )
        self.assertTrue(
            np.isfinite(floats(adain(mx.zeros(x.shape), mx.array(r)))).all()
        )

    def test_network_doubles_space_preserving_time(self):
        model = LatentUpscaler(in_channels=4, mid_channels=32, blocks=1)
        output = model(mx.random.normal((1, 3, 2, 3, 4)))
        self.assertEqual(output.shape, (1, 3, 4, 6, 4))
        self.assertTrue(np.isfinite(floats(output)).all())

    def test_refinement_noises_input_and_freezes_clean_image_tokens(self):
        initial = mx.full((1, 2, 1, 2, 128), 2.0)
        prefix = mx.full((1, 2, 128), 5.0)
        steps = []

        def transformer(x, t, text, f, h, w, **kwargs):
            np.testing.assert_array_equal(floats(x[:, :2]), 5.0)
            np.testing.assert_array_equal(
                floats(kwargs["conditioning_mask"]), [[1, 1, 0, 0]]
            )
            steps.append(float(t[0]) / 1000)
            if len(steps) == 1:
                future = floats(x[:, 2:])
                self.assertGreater(float(future.std()), 0.5)
                self.assertLess(
                    abs(float(future.mean()) - (1 - SECOND_PASS[0]) * 2), 0.25
                )
            return mx.ones_like(x)

        pipe = SimpleNamespace(
            dtype=mx.float32,
            transformer=transformer,
            _get_rope=lambda *args: None,
            _rope_cache={},
        )
        result = refine_latents(
            pipe, initial, prefix, mx.zeros((1, 2, 4)), mx.ones((1, 2))
        )
        self.assertEqual(result.shape, initial.shape)
        np.testing.assert_array_equal(floats(result[:, 0]), 5.0)
        np.testing.assert_allclose(steps, SECOND_PASS, atol=1e-7)

    def test_capture_saves_normalized_latents_before_decoder_noise(self):
        pipe = LowMemoryPipeline.__new__(LowMemoryPipeline)
        pipe.dtype, pipe._rope_cache = mx.float32, {}
        pipe.latent_mean, pipe.latent_std = mx.full((128,), 10.0), mx.full((128,), 2.0)
        pipe.tokenizer = SimpleNamespace(
            encode=lambda _: (mx.ones((1, 2)), mx.ones((1, 2)))
        )
        pipe.t5 = lambda *args, **kwargs: mx.zeros((1, 2, 4))
        pipe._get_rope = lambda *args: None
        pipe.vae_encoder = lambda _: mx.full((1, 1, 1, 1, 128), 14.0)
        pipe.transformer = lambda x, *args, **kwargs: mx.zeros_like(x)
        pipe.vae = lambda *args, **kwargs: mx.zeros((1, 9, 32, 32, 3))
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "latents.safetensors"
            pipe.generate(
                "test",
                image=np.zeros((32, 32, 3), dtype=np.uint8),
                num_frames=9,
                height=32,
                width=32,
                timesteps=FIRST_PASS,
                latent_output=path,
            )
            saved = mx.load(str(path))["latents"]
            self.assertEqual(saved.shape, (1, 2, 1, 1, 128))
            np.testing.assert_array_equal(floats(saved[:, 0]), 2.0)


if __name__ == "__main__":
    unittest.main()
