"""No models, downloads or third-party packages: exercise the relocated CLI toolkit."""

import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]


def module(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / (name + ".py"))
    loaded = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(loaded)
    return loaded


class ToolkitTests(unittest.TestCase):
    def test_entry_points_work_in_isolated_mode_outside_repository(self):
        for entry in (
            "download_models",
            "benchmark_diffusers",
            "benchmark_mlx",
            "run_suite",
            "compare_engines",
            "compare_resolutions",
            "upscale",
        ):
            with self.subTest(entry=entry), tempfile.TemporaryDirectory() as cwd:
                result = subprocess.run(
                    [sys.executable, "-I", str(ROOT / (entry + ".py")), "--help"],
                    check=False,
                    cwd=cwd,
                    capture_output=True,
                    text=True,
                    timeout=15,
                )
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(list(Path(cwd).iterdir()), [])

    def test_multi_seed_selection_lists_without_loading_models(self):
        with tempfile.TemporaryDirectory() as cwd:
            result = subprocess.run(
                [
                    sys.executable,
                    "-I",
                    str(ROOT / "run_suite.py"),
                    "--suite",
                    "styles",
                    "--only",
                    "anime",
                    "--seeds",
                    "42",
                    "123",
                    "--list",
                ],
                check=False,
                cwd=cwd,
                capture_output=True,
                text=True,
                timeout=15,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("anime-seed-42", result.stdout)
            self.assertIn("anime-seed-123", result.stdout)
            self.assertNotIn("watercolor-seed", result.stdout)
            self.assertEqual(list(Path(cwd).iterdir()), [])

    def test_suites_reject_unsafe_or_duplicate_case_ids(self):
        runner = module("run_suite")
        for ids in (("../escape",), ("duplicate", "duplicate")):
            with self.subTest(ids=ids), tempfile.TemporaryDirectory() as temp:
                path = Path(temp) / "suite.json"
                path.write_text(
                    json.dumps(
                        {
                            "cases": [
                                {
                                    "id": ident,
                                    "title": "Case",
                                    "prompt": "A tree",
                                    "criteria": "Detail",
                                }
                                for ident in ids
                            ]
                        }
                    )
                )
                with self.assertRaises(ValueError):
                    runner.read_suite(str(path))

    def test_upscaler_understands_both_existing_suite_layouts(self):
        upscale = module("upscale")
        for mlx in (False, True):
            with self.subTest(mlx=mlx), tempfile.TemporaryDirectory() as temp:
                root = Path(temp)
                folder = (root / "images" if mlx else root) / "case"
                folder.mkdir(parents=True)
                (folder / "image.png").write_bytes(b"list-only fixture")
                payload = {
                    "results": [
                        {"id": "case", "title": "Test", "prompt": "A tree", "status": "complete"}
                    ]
                }
                if mlx:
                    payload.update(completed=1, total=1, settings={"cases": []})
                (root / ("suite-report.json" if mlx else "suite.json")).write_text(
                    json.dumps(payload)
                )
                self.assertEqual(
                    upscale.suite_entries(root)[0]["source"], str(folder / "image.png")
                )

    def test_mlx_seed_forwarding_encoding_order_and_resume(self):
        helper = module("_mlx_suite")
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            bundle = root / "bundle"
            output = root / "results"
            for required in (
                bundle / ".quanto-runtime/bin/python",
                root / "mflux-z-image/runtime/bin/python",
                root / "mflux-z-image/transformer-mlx-q8/conversion.json",
            ):
                required.parent.mkdir(parents=True, exist_ok=True)
                required.write_text("fixture")
            (bundle / "text-encoder-quanto-int8").mkdir()
            cases = root / "cases.json"
            cases.write_text(
                json.dumps(
                    [
                        {
                            "id": f"case-seed-{seed}",
                            "title": "Test",
                            "prompt": "A tree",
                            "criteria": "Detail",
                            "seed": seed,
                        }
                        for seed in (42, 123)
                    ]
                )
            )
            calls = []

            def stage(command, log, timeout):
                calls.append(command)
                jobs = json.loads(
                    Path(
                        command[command.index("--jobs") + 1]
                        if "--jobs" in command
                        else command[command.index("--batch-jobs") + 1]
                    ).read_text()
                )
                if "--phase" in command:
                    self.assertEqual([job["seed"] for job in jobs], [42, 123])
                    for job in jobs:
                        (output / "conditioning" / job["id"] / "prompt.safetensors").write_bytes(
                            b"fixture"
                        )
                else:
                    self.assertEqual(
                        [
                            json.loads((Path(job["reference"]) / "benchmark.json").read_text())[
                                "seed"
                            ]
                            for job in jobs
                        ],
                        [42, 123],
                    )
                    for job in jobs:
                        folder = Path(job["output"])
                        folder.mkdir(parents=True)
                        (folder / "image.png").write_bytes(b"fixture")
                        (folder / "benchmark.json").write_text(
                            json.dumps({"generation_seconds": 1.0})
                        )

            argv = [
                "_mlx_suite.py",
                "--cases-file",
                str(cases),
                "--bundle",
                str(bundle),
                "--output",
                str(output),
            ]
            with patch.object(sys, "argv", argv), patch.object(helper, "run_stage", stage):
                helper.main()
                self.assertEqual(len(calls), 2)
                helper.main()
                self.assertEqual(len(calls), 2, "Completed prompts and images should not run again")


if __name__ == "__main__":
    unittest.main()
