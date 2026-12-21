"""Expanded paste area tests using synthetic pixels, no inference."""

import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "compare_inpaint_margin.py"
spec = importlib.util.spec_from_file_location("margin", SCRIPT)
margin = importlib.util.module_from_spec(spec)
spec.loader.exec_module(margin)
try:
    import numpy as np
    from PIL import Image
except ImportError:
    np = None


class EntryTests(unittest.TestCase):
    def test_help_in_isolated_mode(self):
        result = subprocess.run(
            [sys.executable, "-I", str(SCRIPT), "--help"],
            check=False,
            cwd="/private/tmp",
            capture_output=True,
            text=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("--margins", result.stdout)


@unittest.skipIf(np is None, "Requires existing NumPy and Pillow")
class MarginTests(unittest.TestCase):
    def test_margin_recovers_cap_and_only_changes_allowed_area(self):
        with tempfile.TemporaryDirectory() as tmp:
            run = Path(tmp)
            case = run / "full-expand16"
            (case / "prediction").mkdir(parents=True)
            source = np.full((96, 96, 3), 120, dtype=np.uint8)
            raw = source.copy()
            raw[18:70, 38:58] = [200, 0, 0]
            mask = np.zeros((96, 96), dtype=np.uint8)
            mask[24:72, 32:64] = 255
            Image.fromarray(source).save(run / "source.png")
            Image.fromarray(mask).save(run / "mask.png")
            Image.fromarray(raw).save(case / "mapped-raw.png")
            allowed = margin.expanded_mask(Image.fromarray(mask), 16)
            allowed.save(case / "generation-mask-original.png")
            (case / "prediction/report.json").write_text("{}")
            (run / "experiment.json").write_text(
                json.dumps(
                    {
                        "experiment": "crop-context",
                        "prompt": "<test>",
                        "jobs": [{"id": case.name, "expand": 16}],
                    }
                )
            )
            (run / "transforms.json").write_text("{}")
            (run / "report.json").write_text("{}")
            before = {p: margin.feather.sha256(p) for p in run.rglob("*") if p.is_file()}
            plan = margin.make_plan(run, [0, 8, 16])
            output = run / "comparison"
            margin.process(plan, output)
            for width in (0, 8, 16):
                with Image.open(output / f"allowed-{width}px.png") as im:
                    editable = np.array(im) >= 128
                for method in ("hard", "feather2", "local-feather2"):
                    with Image.open(output / case.name / f"margin{width}-{method}.png") as im:
                        pixels = np.array(im)
                    np.testing.assert_array_equal(pixels[~editable], source[~editable])
                    if method == "hard":
                        expected = np.where(editable[:, :, None], raw, source)
                        np.testing.assert_array_equal(pixels, expected)
                        np.testing.assert_array_equal(
                            pixels[20, 48], raw[20, 48] if width else source[20, 48]
                        )
            rows = json.loads((output / "report.json").read_text())["results"]
            self.assertEqual(len(rows), 9)
            self.assertTrue(any(r["changed_pixels_in_added_ring"] > 0 for r in rows))
            self.assertTrue(all(r["outside_allowed_changed_pixels"] == 0 for r in rows))
            self.assertIn("&lt;test&gt;", (output / "index.html").read_text())
            (output / "review.csv").write_text("manual scores")
            margin.process(plan, output)
            self.assertEqual((output / "review.csv").read_text(), "manual scores")
            for path, digest in before.items():
                self.assertEqual(margin.feather.sha256(path), digest)
            for invalid in ([17], [-1], [8, 8]):
                with self.assertRaises(ValueError):
                    margin.make_plan(run, invalid)
            Image.fromarray(mask).save(case / "generation-mask-original.png")
            with self.assertRaisesRegex(ValueError, "exceeds"):
                margin.process(plan, run / "bad")


if __name__ == "__main__":
    unittest.main()
