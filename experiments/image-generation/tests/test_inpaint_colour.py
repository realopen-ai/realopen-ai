"""CPU checks for colour estimation and protected-pixel preservation."""

import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

spec = importlib.util.spec_from_file_location(
    "colour", Path(__file__).resolve().parents[1] / "compare_inpaint_colour.py"
)
colour = importlib.util.module_from_spec(spec)
spec.loader.exec_module(colour)
try:
    import numpy as np
    from PIL import Image
except ImportError:
    np = None


@unittest.skipIf(np is None, "Requires existing NumPy and Pillow")
class ColourTests(unittest.TestCase):
    def test_uniform_cast_and_masked_object_do_not_bias_estimate(self):
        source = np.full((96, 96, 3), [120, 130, 140], dtype=np.uint8)
        raw = np.full_like(source, [100, 140, 135])
        mask = np.zeros((96, 96), dtype=bool)
        mask[8:88, 8:88] = True
        source[mask] = 0
        raw[mask] = [220, 30, 40]
        offset, field, ring = colour.correction_field(source, raw, mask)
        np.testing.assert_allclose(offset, [20, -10, 5])
        np.testing.assert_allclose(field, np.broadcast_to(offset, field.shape), atol=1e-6)
        self.assertFalse(ring[mask].any())
        distance = colour.feather.inward_distance(mask)
        corrected = colour.corrected_prediction(raw, field, mask, distance)
        np.testing.assert_array_equal(corrected[~mask], raw[~mask])
        np.testing.assert_array_equal(corrected[distance >= 33], raw[distance >= 33])
        np.testing.assert_array_equal(corrected[8, 48], [240, 20, 45])

    def test_no_available_background_is_rejected(self):
        image = np.zeros((8, 8, 3), dtype=np.uint8)
        with self.assertRaises(ValueError):
            colour.correction_field(image, image, np.ones((8, 8), dtype=bool))

    def test_end_to_end_and_baseline_equality(self):
        with tempfile.TemporaryDirectory() as tmp:
            run = Path(tmp)
            case = run / "control-42-0.65"
            case.mkdir()
            source = np.full((64, 64, 3), 120, dtype=np.uint8)
            raw = np.full_like(source, 100)
            mask = np.zeros((64, 64), dtype=np.uint8)
            mask[16:48, 16:48] = 255
            Image.fromarray(source).save(run / "source.png")
            Image.fromarray(raw).save(case / "raw.png")
            Image.fromarray(mask).save(run / "mask.png")
            (case / "report.json").write_text("{}")
            (run / "experiment.json").write_text(
                json.dumps({"jobs": [{"id": case.name, "method": "controlnet"}]})
            )
            plan = colour.feather.make_plan(run, None, [0, 2, 4])
            plan.update(ring=16, sigma=24, band=32)
            output = run / "output"
            colour.process(plan, output)
            distance = colour.feather.inward_distance(mask > 0)
            for method in ("baseline", "offset", "local"):
                for width in plan["widths"]:
                    with Image.open(output / case.name / f"{method}-{width}px.png") as im:
                        pixels = np.array(im)
                    np.testing.assert_array_equal(pixels[mask == 0], source[mask == 0])
                    if method == "baseline":
                        expected = Image.composite(
                            Image.fromarray(raw),
                            Image.fromarray(source),
                            Image.fromarray(colour.feather.inward_alpha(mask > 0, distance, width)),
                        )
                        np.testing.assert_array_equal(pixels, np.array(expected))
            self.assertEqual(len(json.loads((output / "report.json").read_text())["results"]), 9)
            (output / "review.csv").write_text("manual scores")
            colour.process(plan, output)
            self.assertEqual((output / "review.csv").read_text(), "manual scores")


if __name__ == "__main__":
    unittest.main()
