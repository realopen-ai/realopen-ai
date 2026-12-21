"""Small real-MLX checks; run with the experiment interpreter and Metal access."""

import tempfile
import unittest
from pathlib import Path

import mlx.core as mx
import numpy as np
from low_memory import (
    BoundedConv,
    LowMemoryPipeline,
    TensorSource,
    load,
    pad_conditioning_image,
)
from ltx_mlx.models.vae import CausalConv3d
from mlx import nn


class LoaderTests(unittest.TestCase):
    def test_quantized_linear_preserves_shape_and_approximates_output(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "tiny.safetensors"
            mx.random.seed(7)
            weights = mx.random.normal((32, 64)).astype(mx.float32) * 0.1
            bias = mx.zeros((32,))
            mx.save_safetensors(
                str(path), {"linear.weight": weights, "linear.bias": bias}
            )

            class Model(nn.Module):
                def __init__(self):
                    super().__init__()
                    self.linear = nn.Linear(64, 32)

            x = mx.random.normal((3, 64)).astype(mx.bfloat16)
            expected = x @ weights.astype(mx.bfloat16).T
            errors = {}
            for bits in (4, 8):
                with self.subTest(bits=bits):
                    model = load(
                        Model(),
                        TensorSource([path]),
                        {
                            "linear.weight": "linear.weight",
                            "linear.bias": "linear.bias",
                        },
                        bits=bits,
                    )
                    self.assertIsInstance(model.linear, nn.QuantizedLinear)
                    self.assertEqual(model.linear.bits, bits)
                    actual = model.linear(x)
                    errors[bits] = float(
                        mx.sqrt(mx.mean((actual - expected) ** 2))
                        / mx.sqrt(mx.mean(expected**2))
                    )
                    self.assertEqual(actual.shape, (3, 32))
                    self.assertLess(errors[bits], 0.2)
            self.assertLess(errors[8], errors[4])

    def test_bf16_tensor_roundtrip_and_missing_weight_rejected(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "tiny.safetensors"
            original = mx.arange(12).reshape(3, 4).astype(mx.bfloat16)
            mx.save_safetensors(str(path), {"weight": original})
            source = TensorSource([path])
            np.testing.assert_array_equal(
                np.array(source.read("weight").astype(mx.float32)),
                np.array(original.astype(mx.float32)),
            )
            with self.assertRaisesRegex(ValueError, "Weight mismatch"):
                load(nn.Linear(4, 3), source, {"weight": "weight"})

    def test_conv_layout_transpose(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "tiny.safetensors"
            value = (
                mx.arange(2 * 3 * 2 * 2 * 2).reshape(2, 3, 2, 2, 2).astype(mx.bfloat16)
            )
            mx.save_safetensors(str(path), {"conv.weight": value})

            class Model(nn.Module):
                def __init__(self):
                    super().__init__()
                    self.unit = nn.Module()
                    self.unit.conv = nn.Conv3d(3, 2, 2, bias=False)

            model = load(
                Model(),
                TensorSource([path]),
                {"unit.conv.weight": "conv.weight"},
                conv=True,
            )
            np.testing.assert_array_equal(
                np.array(model.unit.conv.weight.astype(mx.float32)),
                np.array(value.transpose(0, 2, 3, 4, 1).astype(mx.float32)),
            )

    def test_temporal_chunks_keep_neighbour_frames_and_boundaries(self):
        mx.random.seed(9)
        for frames in (1, 2, 7):
            module = CausalConv3d(3, 4)
            x = mx.random.normal((1, frames, 8, 8, 3)).astype(mx.bfloat16)
            expected = module(x)
            actual = BoundedConv(module)(x)
            mx.eval(expected, actual)
            np.testing.assert_allclose(
                np.array(actual.astype(mx.float32)),
                np.array(expected.astype(mx.float32)),
                atol=0.01,
                rtol=0.01,
            )

    def test_conditioning_image_one_pixel_fit_remainders(self):
        for h, w in [(480, 767), (479, 768), (479, 767), (480, 768)]:
            with self.subTest(height=h, width=w):
                image = np.arange(h * w * 3, dtype=np.uint8).reshape(h, w, 3)
                padded = pad_conditioning_image(image, 480, 768)
                self.assertEqual(padded.shape, (480, 768, 3))
                np.testing.assert_array_equal(padded[:h, :w], image)
                np.testing.assert_array_equal(padded[-1, -1], image[-1, -1])
        with self.assertRaisesRegex(ValueError, "target canvas"):
            pad_conditioning_image(np.zeros((480, 760, 3), dtype=np.uint8), 480, 768)

    def test_video_prefix_is_encoded_jointly_and_all_prefix_tokens_stay_frozen(self):
        from types import SimpleNamespace

        pipe = LowMemoryPipeline.__new__(LowMemoryPipeline)
        pipe.dtype = mx.bfloat16
        pipe._rope_cache = {}
        pipe.latent_mean = mx.zeros((128,)).astype(mx.bfloat16)
        pipe.latent_std = mx.ones((128,)).astype(mx.bfloat16)
        pipe.tokenizer = SimpleNamespace(
            encode=lambda prompt: (mx.ones((1, 2), dtype=mx.int32), mx.ones((1, 2)))
        )
        pipe.t5 = lambda *args, **kwargs: mx.zeros((1, 2, 4096)).astype(mx.bfloat16)
        pipe._get_rope = lambda *args: None
        encoded = []
        steps = []

        def encode(pixels):
            encoded.append(pixels.shape)
            return mx.full((1, 3, 1, 1, 128), 2, dtype=mx.bfloat16)

        def transformer(latents, *args, conditioning_mask, **kwargs):
            np.testing.assert_array_equal(
                np.array(latents[:, :3].astype(mx.float32)), 2
            )
            np.testing.assert_array_equal(
                np.array(conditioning_mask.astype(mx.float32)), [[1, 1, 1, 0, 0]]
            )
            steps.append(True)
            return mx.ones_like(latents)

        def decode(latents, **kwargs):
            # Official decoder injects a small amount of noise after denoising.
            values = np.array(latents[:, :3].astype(mx.float32))
            self.assertLess(float(np.max(np.abs(values - 1.95))), 0.15)
            self.assertGreater(float(np.std(values)), 0.01)
            return mx.zeros((1, 33, 32, 32, 3))

        pipe.vae_encoder = encode
        pipe.transformer = transformer
        pipe.vae = decode
        result = pipe.generate(
            "continue",
            video=np.zeros((17, 32, 32, 3), dtype=np.uint8),
            num_frames=33,
            height=32,
            width=32,
            num_steps=4,
            seed=42,
        )
        self.assertEqual(encoded, [(1, 17, 32, 32, 3)])
        self.assertEqual(len(steps), 4)
        self.assertEqual(result.shape, (33, 32, 32, 3))

    def test_video_tail_keeps_order_and_closes_reader(self):
        from unittest.mock import patch

        from video_conditioning import read_video_tail

        class Reader:
            closed = False

            def get_meta_data(self):
                return {"fps": 24}

            def __iter__(self):
                for i in range(25):
                    yield np.full((4, 4, 3), i, dtype=np.uint8)

            def close(self):
                self.closed = True

        reader = Reader()
        with patch("imageio.v2.get_reader", return_value=reader):
            video, count = read_video_tail("unused.mp4", 17, 4, 4)
        self.assertTrue(reader.closed)
        self.assertEqual(count, 25)
        self.assertEqual(video.shape, (17, 4, 4, 3))
        self.assertEqual(video[:, 0, 0, 0].tolist(), list(range(8, 25)))
        with self.assertRaisesRegex(ValueError, "8k"):
            read_video_tail("unused.mp4", 16, 4, 4)

    def test_chunked_residual_preserves_two_convolution_context(self):
        from low_memory import TemporalResidual
        from ltx_mlx.models.vae import ResBlock3d

        mx.random.seed(17)
        for frames in (1, 2, 11):
            module = ResBlock3d(8)
            x = mx.random.normal((1, frames, 4, 4, 8))
            temb = mx.random.normal((1, 32))
            expected = module(x, temb)
            actual = TemporalResidual(module)(x, temb)
            mx.eval(expected, actual)
            np.testing.assert_allclose(
                np.array(actual), np.array(expected), atol=1e-5, rtol=1e-5
            )

    def test_chunked_final_decoder_head_preserves_values(self):
        from low_memory import LowMemoryDecoder
        from ltx_mlx.models.vae import LTXVideoDecoder, RMSNormNoBias, TimestepEmbedder

        class TinyDecoder(LowMemoryDecoder):
            def __init__(self):
                nn.Module.__init__(self)
                self.conv_in = nn.Identity()
                self.up_blocks = []
                self.norm_out = RMSNormNoBias(128)
                self.timestep_scale_multiplier = mx.ones(())
                self.last_time_embedder = TimestepEmbedder(256)
                self.last_scale_shift_table = mx.zeros((2, 128))
                self.conv_out = CausalConv3d(128, 48)
                self.patch_size = 4
                self.patch_size_t = 1

        mx.random.seed(19)
        module = TinyDecoder()
        x = mx.random.normal((1, 11, 3, 5, 128))
        for temb in (None, mx.array([0.05])):
            expected = LTXVideoDecoder.__call__(module, x, temb)
            actual = module(x, temb)
            mx.eval(expected, actual)
            np.testing.assert_allclose(
                np.array(actual), np.array(expected), atol=1e-5, rtol=1e-5
            )


if __name__ == "__main__":
    unittest.main()
