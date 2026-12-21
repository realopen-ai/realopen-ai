"""Analytic Poisson and preservation checks without inference."""

import importlib.util
import unittest
from pathlib import Path

spec = importlib.util.spec_from_file_location(
    "poisson", Path(__file__).resolve().parents[1] / "compare_inpaint_poisson.py"
)
poisson = importlib.util.module_from_spec(spec)
spec.loader.exec_module(poisson)
try:
    import numpy as np
except ImportError:
    np = None


@unittest.skipIf(np is None, "Requires existing NumPy")
class PoissonTests(unittest.TestCase):
    def test_rectangle_inverse_matches_laplacian(self):
        rng = np.random.default_rng(42)
        image = rng.normal(size=(9, 13, 3))
        eigen = (
            4
            - 2 * np.cos(np.pi * np.arange(1, 10) / 10)[:, None]
            - 2 * np.cos(np.pi * np.arange(1, 14) / 14)[None, :]
        )
        rhs = poisson.laplacian(image, np.ones((9, 13), dtype=bool))
        np.testing.assert_allclose(poisson.rectangle_inverse(rhs, eigen), image, atol=1e-12)

    def test_colour_cast_corrected_without_old_object_gradients(self):
        source = np.full((48, 64, 3), [120, 130, 140], dtype=np.uint8)
        # Old object must not appear: destination interior differs from background.
        source[15:30, 20:40] = [0, 255, 0]
        raw = np.full_like(source, [100, 120, 135])
        raw[17:28, 24:36] = [200, 40, 50]
        mask = np.zeros((48, 64), dtype=bool)
        mask[5:43, 5:59] = True
        result, metrics = poisson.poisson_blend(source, raw, mask)
        np.testing.assert_array_equal(result[~mask], source[~mask])
        np.testing.assert_array_equal(result[20, 28], [220, 50, 55])
        np.testing.assert_array_equal(result[10, 10], [120, 130, 140])
        self.assertLess(max(metrics["relative_residual_rgb"]), 2e-6)

    def test_linear_boundary_correction_on_irregular_domain(self):
        yy, xx = np.mgrid[:36, :44]
        correction = xx + yy
        raw = np.full((36, 44, 3), 50, dtype=np.uint8)
        source = (raw + correction[:, :, None]).astype(np.uint8)
        mask = ((xx - 20) ** 2 + (yy - 17) ** 2) < 13**2
        mask[15:19, 18:22] = False
        result, metrics = poisson.poisson_blend(source, raw, mask)
        np.testing.assert_array_equal(result, source)
        self.assertLess(max(metrics["relative_residual_rgb"]), 2e-6)

    def test_zero_correction_and_rejected_domains(self):
        image = np.full((20, 20, 3), 80, dtype=np.uint8)
        mask = np.zeros((20, 20), dtype=bool)
        mask[4:16, 4:16] = True
        result, metrics = poisson.poisson_blend(image, image, mask)
        np.testing.assert_array_equal(result, image)
        self.assertEqual(metrics["iterations"], 0)
        with self.assertRaises(ValueError):
            poisson.poisson_blend(image, image, np.ones((20, 20), dtype=bool))
        with self.assertRaises(RuntimeError):
            rng = np.random.default_rng(4)
            raw = rng.integers(0, 256, size=image.shape, dtype=np.uint8)
            mask[8:12, 8:12] = False
            poisson.poisson_blend(image, raw, mask, max_iterations=1)


if __name__ == "__main__":
    unittest.main()
