"""Geometry and preservation tests without model inference."""

import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

spec = importlib.util.spec_from_file_location(
    "context", Path(__file__).resolve().parents[1] / "compare_inpaint_context.py"
)
context = importlib.util.module_from_spec(spec)
spec.loader.exec_module(context)
try:
    import numpy as np
    from PIL import Image
except ImportError:
    np = None


class CropGeometryTests(unittest.TestCase):
    def test_selected_cases_and_invalid_ids(self):
        self.assertEqual(
            context.select_jobs(24, ["full-expand24"]),
            [{"id": "full-expand24", "crop": False, "expand": 24}],
        )
        self.assertEqual(len(context.select_jobs(24)), 4)
        for cases in ([], ["full-expand16"], ["full-expand24", "full-expand24"], ["../bad"]):
            with self.assertRaises(ValueError):
                context.select_jobs(24, cases)

    def test_square_crop_contains_selection_at_edges(self):
        for bbox in ((0, 0, 12, 30), (110, 105, 128, 128), (40, 30, 75, 90)):
            box = context.square_crop(bbox, (128, 128), 16)
            self.assertEqual(box[2] - box[0], box[3] - box[1])
            self.assertTrue(0 <= box[0] <= bbox[0] <= bbox[2] <= box[2] <= 128)
            self.assertTrue(0 <= box[1] <= bbox[1] <= bbox[3] <= box[3] <= 128)
        with self.assertRaises(ValueError):
            context.square_crop((0, 0, 4, 4), (128, 64), 16)


@unittest.skipIf(np is None, "Requires existing NumPy and Pillow")
class ContextPipelineTests(unittest.TestCase):
    def test_expanded_generation_never_expands_final_paste(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = np.full((128, 128, 3), [120, 130, 140], dtype=np.uint8)
            mask = np.zeros((128, 128), dtype=np.uint8)
            mask[48:80, 48:80] = 255
            Image.fromarray(source).save(root / "input.png")
            Image.fromarray(mask).save(root / "selection.png")
            output = root / "output"
            output.mkdir()
            settings = {
                "size": 256,
                "expand": 8,
                "context": 16,
                "jobs": context.jobs(8),
                "prompt": "<bottle>",
            }
            transforms = context.prepare(
                root / "input.png", root / "selection.png", output, settings
            )
            self.assertEqual(transforms["crop-expand0"]["box"], transforms["crop-expand8"]["box"])
            self.assertLess(
                transforms["crop-expand0"]["box"][2] - transforms["crop-expand0"]["box"][0], 128
            )
            for job in settings["jobs"]:
                folder = output / job["id"]
                with Image.open(folder / "generation-mask-original.png") as im:
                    generation_mask = np.array(im)
                if job["expand"]:
                    self.assertGreater((generation_mask > 0).sum(), (mask > 0).sum())
                else:
                    np.testing.assert_array_equal(generation_mask, mask)
                (folder / "prediction").mkdir()
                Image.new("RGB", (256, 256), (80, 90, 100)).save(folder / "prediction/raw.png")
                (folder / "prediction/report.json").write_text("{}")
            context.render(output, settings)
            for job in settings["jobs"]:
                for variant in ("hard", "feather2", "local-feather2"):
                    with Image.open(output / job["id"] / f"{variant}.png") as im:
                        pixels = np.array(im)
                    self.assertEqual(pixels.shape, source.shape)
                    np.testing.assert_array_equal(pixels[mask == 0], source[mask == 0])
                    if variant == "hard":
                        np.testing.assert_array_equal(
                            pixels[mask > 0], np.tile([80, 90, 100], ((mask > 0).sum(), 1))
                        )
            self.assertEqual(json.loads((output / "report.json").read_text())["completed"], 4)
            self.assertIn("&lt;bottle&gt;", (output / "index.html").read_text())
            (output / "review.csv").write_text("manual scores")
            context.render(output, settings)
            self.assertEqual((output / "review.csv").read_text(), "manual scores")
            np.testing.assert_array_equal(np.array(Image.open(root / "input.png")), source)
            np.testing.assert_array_equal(np.array(Image.open(root / "selection.png")), mask)

    def test_empty_or_full_mask_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            Image.new("RGB", (32, 32)).save(root / "source.png")
            for value in (0, 255):
                Image.new("L", (32, 32), value).save(root / "mask.png")
                with self.assertRaises(ValueError):
                    context.prepare(root / "source.png", root / "mask.png", root, {"expand": 8})


if __name__ == "__main__":
    unittest.main()
