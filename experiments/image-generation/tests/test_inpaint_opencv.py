"""Actual OpenCV checks: RGB order, off-centre placement, outside restoration."""

import importlib.util
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

spec = importlib.util.spec_from_file_location(
    "opencv_compare", Path(__file__).resolve().parents[1] / "compare_inpaint_opencv.py"
)
comparison = importlib.util.module_from_spec(spec)
spec.loader.exec_module(comparison)
try:
    import cv2
    import numpy as np
    from PIL import Image
except ImportError:
    cv2 = None


@unittest.skipIf(cv2 is None, "Run in isolated OpenCV experiment environment")
class OpenCVTests(unittest.TestCase):
    def test_offcentre_clone_stays_aligned_and_rgb_is_correct(self):
        source = np.full((96, 128, 3), 100, dtype=np.uint8)
        prediction = source.copy()
        prediction[30:45, 20:35] = [220, 50, 70]
        mask = np.zeros((96, 128), dtype=bool)
        mask[10:70, 8:60] = True
        before = prediction.copy()
        for mode in ("normal", "mixed"):
            final, _, metrics = comparison.opencv_clone(source, prediction, mask, mode)
            self.assertEqual(metrics["centre"], [34, 40])
            self.assertGreater(int(final[35, 25, 0]), 200)
            self.assertLess(int(final[35, 25, 1]), 70)
            self.assertLess(int(final[35, 25, 2]), 90)
            np.testing.assert_array_equal(final[~mask], source[~mask])
            np.testing.assert_array_equal(final[48, 64], source[48, 64])
            np.testing.assert_array_equal(prediction, before)

    def test_restores_all_pixels_outside_irregular_mask(self):
        source = np.full((48, 64, 3), 100, dtype=np.uint8)
        yy, xx = np.mgrid[:48, :64]
        mask = (xx - 25) ** 2 + (yy - 23) ** 2 < 14**2
        fake = np.full_like(source, 200)
        with patch.object(cv2, "seamlessClone", return_value=fake):
            final, raw, metrics = comparison.opencv_clone(source, source, mask, "normal")
        self.assertGreater(metrics["unrestricted_outside_mask_changed_pixels"], 0)
        self.assertEqual(metrics["outside_mask_changed_pixels_after_restore"], 0)
        np.testing.assert_array_equal(final[~mask], source[~mask])
        self.assertTrue((raw == 200).all())

    def test_full_comparison_writes_five_methods_and_preserves_review(self):
        with tempfile.TemporaryDirectory() as tmp:
            run = Path(tmp)
            case = run / "full-expand8"
            (case / "prediction").mkdir(parents=True)
            source = np.full((96, 96, 3), 120, dtype=np.uint8)
            raw = source.copy()
            raw[28:68, 38:58] = [200, 20, 20]
            mask = np.zeros((96, 96), dtype=np.uint8)
            mask[24:72, 32:64] = 255
            Image.fromarray(source).save(run / "source.png")
            Image.fromarray(raw).save(case / "mapped-raw.png")
            Image.fromarray(mask).save(run / "mask.png")
            comparison.margin_tool.expanded_mask(Image.fromarray(mask), 8).save(
                case / "generation-mask-original.png"
            )
            plan = {"run": str(run), "cases": [case.name], "margin": 8, "prompt": "<bottle>"}
            output = run / "comparison"
            comparison.process(plan, output)
            report = json.loads((output / "report.json").read_text())
            self.assertEqual(len(report["results"]), 5)
            self.assertTrue(
                all(r["outside_allowed_changed_pixels"] == 0 for r in report["results"])
            )
            self.assertIn("&lt;bottle&gt;", (output / "index.html").read_text())
            (output / "opencv-review.csv").write_text("manual scores")
            comparison.process(plan, output)
            self.assertEqual((output / "opencv-review.csv").read_text(), "manual scores")


if __name__ == "__main__":
    unittest.main()
