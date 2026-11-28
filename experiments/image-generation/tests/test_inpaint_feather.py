"""Synthetic preservation and distance checks; no models or downloads."""

import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "compare_inpaint_feather.py"
spec = importlib.util.spec_from_file_location("feather", SCRIPT)
feather = importlib.util.module_from_spec(spec)
spec.loader.exec_module(feather)
try:
    import numpy as np
    from PIL import Image
except ImportError:
    np = None


@unittest.skipIf(np is None, "Requires existing NumPy and Pillow installation")
class FeatherTests(unittest.TestCase):
    def test_distance_matches_brute_force(self):
        rng = np.random.default_rng(42)
        for _ in range(12):
            mask = rng.random((9, 11)) > 0.2
            outside = np.argwhere(~mask)
            expected = np.array(
                [
                    min(np.sum((outside - (y, x)) ** 2, axis=1)) ** 0.5
                    for y in range(9)
                    for x in range(11)
                ]
            ).reshape(mask.shape)
            np.testing.assert_allclose(feather.inward_distance(mask), expected)
        self.assertTrue(np.isinf(feather.inward_distance(np.ones((3, 3)))).all())
        np.testing.assert_array_equal(feather.inward_distance(np.zeros((3, 3))), 0)

    def test_alpha_is_inward_and_monotonic(self):
        mask = np.zeros((25, 25), dtype=bool)
        mask[2:23, 2:23] = True
        distance = feather.inward_distance(mask)
        previous = feather.inward_alpha(mask, distance, 0)
        np.testing.assert_array_equal(previous, mask * 255)
        for width in (2, 4, 8, 16):
            alpha = feather.inward_alpha(mask, distance, width)
            self.assertTrue((alpha[~mask] == 0).all())
            self.assertTrue((alpha <= previous).all())
            self.assertTrue((np.diff(alpha[2:13, 12].astype(int)) >= 0).all())
            previous = alpha

    def test_gallery_preserves_pixels_inputs_and_review(self):
        with tempfile.TemporaryDirectory() as tmp:
            run = Path(tmp)
            case = run / "control-42-0.65"
            case.mkdir()
            source = np.full((32, 32, 3), 50, dtype=np.uint8)
            raw = np.full_like(source, 200)
            mask = np.zeros((32, 32), dtype=np.uint8)
            mask[6:26, 6:26] = 255
            Image.fromarray(source).save(run / "source.png")
            Image.fromarray(mask).save(run / "mask.png")
            Image.fromarray(raw).save(case / "raw.png")
            (case / "report.json").write_text("{}")
            (run / "experiment.json").write_text(
                json.dumps(
                    {"jobs": [{"id": case.name, "method": "controlnet"}], "prompt": "<test>"}
                )
            )
            before = {p: feather.sha256(p) for p in run.rglob("*") if p.is_file()}
            plan = feather.make_plan(run, None, [2, 4])
            output = run / "comparison"
            feather.process(plan, output)
            for width in plan["widths"]:
                with Image.open(output / case.name / f"feather-{width}px.png") as image:
                    pixels = np.array(image)
                np.testing.assert_array_equal(pixels[mask == 0], source[mask == 0])
                if width == 0:
                    np.testing.assert_array_equal(pixels[mask > 0], raw[mask > 0])
            self.assertIn("&lt;test&gt;", (output / "index.html").read_text())
            (output / "review.csv").write_text("my manual scores")
            feather.process(plan, output)
            self.assertEqual((output / "review.csv").read_text(), "my manual scores")
            for path, digest in before.items():
                self.assertEqual(feather.sha256(path), digest)
            for widths in ([2, 2], [-1], [129]):
                with self.assertRaises(ValueError):
                    feather.make_plan(run, None, widths)
            with self.assertRaises(ValueError):
                feather.make_plan(run, ["missing"], [0])


if __name__ == "__main__":
    unittest.main()
