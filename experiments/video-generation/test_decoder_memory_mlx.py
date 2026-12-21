"""Nested decoder tiles preserve numerics and bound actual convolution inputs."""

import unittest

import mlx.core as mx
import numpy as np
from low_memory import BoundedConv, TemporalResidual
from ltx_mlx.models.vae import ResBlock3d
from mlx import nn


class DecoderMemoryTests(unittest.TestCase):
    def test_inner_convolutions_are_bounded_inside_residual_halos(self):
        for frames in (1, 2, 9):
            mx.random.seed(27)
            module = ResBlock3d(8)
            x = mx.random.normal((1, frames, 4, 5, 8))
            temb = mx.random.normal((1, 32))
            expected = module(x, temb)
            mx.eval(expected)
            seen = []

            class RecordingConv(nn.Module):
                def __init__(self, original, calls):
                    super().__init__()
                    self.original = original
                    self.calls = calls

                def __call__(self, value):
                    self.calls.append(value.shape[1])
                    return self.original(value)

            for name in ("conv1", "conv2"):
                conv = getattr(module, name)
                conv.conv = RecordingConv(conv.conv, seen)
                setattr(module, name, BoundedConv(conv))
            actual = TemporalResidual(module, chunk=1)(x, temb)
            np.testing.assert_allclose(
                np.array(actual), np.array(expected), atol=1e-5, rtol=1e-5
            )
            self.assertTrue(seen)
            self.assertEqual(max(seen), 3)

    def test_bounded_convolution_produces_only_one_frame_per_kernel_call(self):
        from ltx_mlx.models.vae import CausalConv3d

        module = CausalConv3d(3, 4)
        x = mx.random.normal((1, 9, 5, 7, 3))
        expected = module(x)
        result = BoundedConv(module)(x)
        self.assertEqual(result.shape, (1, 9, 5, 7, 4))
        np.testing.assert_allclose(np.array(result), np.array(expected), atol=1e-6)


if __name__ == "__main__":
    unittest.main()
