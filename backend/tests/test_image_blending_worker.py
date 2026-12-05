"""Quality-relevant colour anchors and protected-area invariants for blending."""

import importlib.util
import unittest

import numpy as np
from pathlib import Path

spec = importlib.util.spec_from_file_location(
    "blend", Path(__file__).resolve().parents[1] / "app/services/images/blending_worker.py"
)
blend = importlib.util.module_from_spec(spec)
spec.loader.exec_module(blend)


@unittest.skipUnless(importlib.util.find_spec("cv2"), "Run in isolated blend Python")
class BlendTests(unittest.TestCase):
    def test_foreground_colours_exact_and_background_cast_corrected(self):
        source = np.full((96, 96, 3), [130, 120, 110], dtype=np.uint8)
        raw = np.full_like(source, [100, 110, 100])
        raw[28:68, 38:58] = [210, 20, 30]
        allowed = np.zeros((96, 96), dtype=bool)
        allowed[12:84, 20:76] = True
        foreground = np.zeros_like(allowed)
        foreground[25:71, 35:61] = True
        result, metrics, _ = blend.blend(source, raw, allowed, foreground=foreground)
        np.testing.assert_array_equal(result[foreground], raw[foreground])
        np.testing.assert_array_equal(result[~allowed], source[~allowed])
        self.assertEqual(metrics["foreground_changed_pixels"], 0)
        self.assertGreater(result[13, 24, 0], raw[13, 24, 0])
        self.assertGreater(result[13, 24, 0], 125)

    def test_canvas_edge_and_full_selection(self):
        source = np.full((32, 48, 3), 100, dtype=np.uint8)
        raw = np.full_like(source, 80)
        mask = np.zeros((32, 48), dtype=bool)
        mask[:16, :24] = True
        result, _, _ = blend.blend(source, raw, mask, foreground=np.zeros_like(mask))
        np.testing.assert_array_equal(result[~mask], source[~mask])
        full, metrics, _ = blend.blend(source, raw, np.ones_like(mask))
        np.testing.assert_array_equal(full, raw)
        self.assertEqual(metrics["mode"], "full-image")

    @unittest.skipUnless(importlib.util.find_spec("cv2"), "Run in isolated blend Python")
    def test_automatic_foreground_keeps_opaque_object_colours(self):
        source = np.full((128, 128, 3), [170, 165, 150], dtype=np.uint8)
        raw = np.full_like(source, [150, 145, 130])
        raw[30:98, 48:80] = [210, 10, 20]
        allowed = np.zeros((128, 128), dtype=bool)
        allowed[12:116, 28:100] = True
        result, metrics, foreground = blend.blend(source, raw, allowed)
        self.assertTrue(foreground[50:80, 52:76].all())
        np.testing.assert_array_equal(result[foreground], raw[foreground])
        np.testing.assert_array_equal(result[~allowed], source[~allowed])
        self.assertGreater(metrics["background_pixels"], 0)


if __name__ == "__main__":
    unittest.main()
