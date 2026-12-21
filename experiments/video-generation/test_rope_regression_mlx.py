"""Guard the empirically working RoPE path while retaining checkpoint sampling."""

import unittest
from types import SimpleNamespace

import mlx.core as mx
import numpy as np
from experiment_config import COMPATIBILITY_PROFILE, checkpoint_timesteps
from low_memory import LowMemoryPipeline
from ltx_mlx.models.transformer import compute_rope


class RopeRegressionTests(unittest.TestCase):
    def test_default_matches_pinned_port_float32_and_cache(self):
        pipe = LowMemoryPipeline.__new__(LowMemoryPipeline)
        pipe.transformer = SimpleNamespace(inner_dim=2048)
        pipe._rope_cache = {}
        actual = pipe._get_rope(18, 3, 2, 3)
        expected = compute_rope(
            18, 2048, 3, 2, 3, rope_interpolation_scale=(8 / 24, 32, 32)
        )
        for value, reference in zip(actual, expected, strict=True):
            self.assertEqual(value.dtype, mx.float32)
            np.testing.assert_array_equal(np.array(value), np.array(reference))
        np.testing.assert_array_equal(np.array(actual[0][:, :2]), 1.0)
        np.testing.assert_array_equal(np.array(actual[1][:, :2]), 0.0)
        self.assertIs(pipe._get_rope(18, 3, 2, 3), actual)
        self.assertIsNot(pipe._get_rope(18, 3, 2, 3, frame_rate=30), actual)

    def test_new_profile_keeps_eight_checkpoint_steps(self):
        self.assertEqual(COMPATIBILITY_PROFILE, "ltx-2b-098-legacy-rope-v4")
        self.assertEqual(
            checkpoint_timesteps(),
            [1.0, 0.9937, 0.9875, 0.9812, 0.975, 0.9094, 0.725, 0.4219],
        )


if __name__ == "__main__":
    unittest.main()
