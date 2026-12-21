"""Independent scalar/NumPy reference math; no model downloads or PyTorch required."""

import json
import math
import tempfile
import unittest
from pathlib import Path

import mlx.core as mx
import numpy as np
from compatibility import (
    CompatibleT5Bias,
    CompatibleT5FFN,
    CompatibleTokenizer,
    correct_vae,
    reference_rope,
)
from experiment_config import CHECKPOINT_TIMESTEPS, checkpoint_timesteps
from low_memory import BoundedConv, StreamedT5
from ltx_mlx.models.vae import CausalConv3d, RMSNormNoBias, SpaceToDepthDownsample


def floats(value):
    return np.array(value.astype(mx.float32))


class CompatibilityTests(unittest.TestCase):
    def test_causal_and_noncausal_convolution_match_independent_numpy(self):
        rng = np.random.default_rng(4)
        x = rng.normal(size=(1, 9, 3, 3, 2)).astype(np.float32)
        for causal in (True, False):
            module = correct_vae(CausalConv3d(2, 3), encoder=causal)
            w, bias = floats(module.conv.weight), floats(module.conv.bias)
            temporal = (2, 0) if causal else (1, 1)
            padded = np.pad(x, ((0, 0), temporal, (0, 0), (0, 0), (0, 0)), mode="edge")
            padded = np.pad(padded, ((0, 0), (0, 0), (1, 1), (1, 1), (0, 0)))
            expected = np.empty((1, 9, 3, 3, 3), dtype=np.float32)
            for t in range(9):
                for h in range(3):
                    for k in range(3):
                        patch = padded[0, t : t + 3, h : h + 3, k : k + 3]
                        expected[0, t, h, k] = (
                            np.sum(w * patch[None], axis=(1, 2, 3, 4)) + bias
                        )
            actual = module(mx.array(x))
            np.testing.assert_allclose(floats(actual), expected, atol=1e-5)
            np.testing.assert_allclose(
                floats(BoundedConv(module)(mx.array(x))), expected, atol=1e-5
            )
            if causal:
                changed = x.copy()
                changed[:, 5:] += 100
                np.testing.assert_array_equal(
                    floats(module(mx.array(changed)))[:, :5], floats(actual)[:, :5]
                )

    def test_joint_encoder_compression_is_causal_17_to_3(self):
        blocks = [
            correct_vae(SpaceToDepthDownsample(2, 2, (2, 1, 1)), encoder=True)
            for _ in range(3)
        ]

        def encode(x):
            for block in blocks:
                x = block(x)
            return floats(x)

        x = np.random.default_rng(1).normal(size=(1, 17, 2, 2, 2)).astype(np.float32)
        first = encode(mx.array(x))
        self.assertEqual(first.shape, (1, 3, 2, 2, 2))
        x[:, 9:] += 100
        np.testing.assert_array_equal(encode(mx.array(x))[:, :2], first[:, :2])

    def test_t5_buckets_match_scalar_reference(self):
        positions = np.arange(-300, 301)
        expected = []
        for position in positions:
            n = abs(int(position))
            bucket = (
                n
                if n < 8
                else min(15, 8 + int(math.log(n / 8) / math.log(128 / 8) * 8))
            )
            expected.append(bucket + (16 if position > 0 else 0))
        np.testing.assert_array_equal(
            np.array(CompatibleT5Bias._bucket(mx.array(positions))), expected
        )

    def test_t5_gelu_new_matches_tanh_reference(self):
        model = CompatibleT5FFN(3, 3)
        model.wi_0.weight = mx.eye(3)
        model.wi_1.weight = mx.eye(3)
        model.wo.weight = mx.eye(3)
        x = np.array([[-2.0, 0.5, 3.0]], dtype=np.float32)
        gelu = 0.5 * x * (1 + np.tanh(math.sqrt(2 / math.pi) * (x + 0.044715 * x**3)))
        np.testing.assert_allclose(floats(model(mx.array(x))), gelu * x, atol=1e-6)

    def test_rope_matches_official_coordinate_order_and_suffix_padding(self):
        cos, sin = map(floats, reference_rope(3, 2, 2, dim=14))
        expected = []
        for t in range(3):
            for h in range(2):
                for w in range(2):
                    coordinates = [t * 8 / 24 / 20, h * 32 / 2048, w * 32 / 2048]
                    angles = [
                        (coordinate * 2 - 1) * frequency * math.pi / 2
                        for frequency in (1.0, 10000.0)
                        for coordinate in coordinates
                    ]
                    expected.append(angles)
        for actual, function, suffix in ((cos, np.cos, 1), (sin, np.sin, 0)):
            values = np.repeat(
                function(np.array(expected, dtype=np.float32)), 2, axis=1
            )
            values = np.pad(values, ((0, 0), (0, 2)), constant_values=suffix)
            # The reference pipeline stores RoPE in BF16.
            np.testing.assert_allclose(actual, values, atol=0.008)
            np.testing.assert_array_equal(actual[:, -2:], suffix)

    def test_pixel_norm_epsilon_matches_checkpoint_reference(self):
        module = correct_vae(RMSNormNoBias(2), encoder=True)
        x = np.array([[1e-5, 2e-5]], dtype=np.float32)
        expected = x / np.sqrt(np.mean(x * x, axis=-1, keepdims=True) + 1e-8)
        np.testing.assert_allclose(floats(module(mx.array(x))), expected, atol=1e-7)

    def test_schedule_only_uses_supported_values(self):
        self.assertEqual(checkpoint_timesteps(8), list(CHECKPOINT_TIMESTEPS))
        self.assertTrue(set(checkpoint_timesteps(4)).issubset(CHECKPOINT_TIMESTEPS))
        with self.assertRaises(ValueError):
            checkpoint_timesteps(5)

    def test_tokenizer_preserves_eos_when_truncated(self):
        from types import SimpleNamespace

        tokenizer = CompatibleTokenizer.__new__(CompatibleTokenizer)
        tokenizer.sp = SimpleNamespace(Encode=lambda _: list(range(10, 30)))
        tokenizer.eos_id, tokenizer.pad_id, tokenizer.max_length = 1, 0, 8
        ids, _ = tokenizer.encode("long prompt")
        self.assertEqual(int(ids[0, -1]), 1)

    def test_text_cache_is_exact_and_precision_specific(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "models" / "text_encoder"
            path.mkdir(parents=True)
            config = {
                "vocab_size": 8,
                "d_model": 4,
                "num_heads": 1,
                "d_kv": 4,
                "d_ff": 8,
                "num_layers": 0,
            }
            (path / "config.json").write_text(json.dumps(config))
            mx.save_safetensors(
                str(path / "model-01.safetensors"),
                {
                    "shared.weight": mx.arange(32).reshape(8, 4).astype(mx.bfloat16),
                    "encoder.block.0.layer.0.SelfAttention.relative_attention_bias.weight": mx.zeros(
                        (32, 1)
                    ).astype(mx.bfloat16),
                    "encoder.final_layer_norm.weight": mx.ones((4,)).astype(
                        mx.bfloat16
                    ),
                },
            )
            ids, mask = mx.array([[1, 2]]), mx.ones((1, 2))
            model = StreamedT5(path, bits=8)
            first = floats(model(ids, mask))
            # A hit must not read weights again.
            model.source.read = lambda _: self.fail("Cache hit read model weights")
            np.testing.assert_array_equal(floats(model(ids, mask)), first)
            StreamedT5(path, bits=4)(ids, mask)
            self.assertEqual(len(list((Path(folder) / "cache/text").glob("*.npy"))), 2)
            StreamedT5(path, bits=8, compatible=False)(ids, mask)
            self.assertEqual(len(list((Path(folder) / "cache/text").glob("*.npy"))), 3)


if __name__ == "__main__":
    unittest.main()
