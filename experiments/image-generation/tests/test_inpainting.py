"""Experiment orchestration tests: no downloads, ML packages, GPU work or user inputs."""

import contextlib
import importlib.util
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch, Mock

HERE = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location(
    "inpainting_experiment", HERE / "benchmark_inpainting.py"
)
experiment = importlib.util.module_from_spec(spec)
spec.loader.exec_module(experiment)


class InpaintingTests(unittest.TestCase):
    def fixtures(self, path):
        assets = path / "apple/models"
        for folder in (
            assets / "base/vae",
            assets / "text-encoder-quanto-int8",
            assets / "transformer-mlx-q8",
            assets.parent / "encoder/bin",
            assets.parent / "mlx/bin",
        ):
            folder.mkdir(parents=True, exist_ok=True)
        for p in (assets.parent / "encoder/bin/python", assets.parent / "mlx/bin/python"):
            p.write_bytes(b"")
        for p in (
            assets / "text-encoder-quanto-int8/conversion.json",
            assets / "transformer-mlx-q8/conversion.json",
        ):
            p.write_text("{}")
        inputs = path / "inputs"
        inputs.mkdir()
        source = inputs / "source.png"
        mask = inputs / "mask.png"
        source.write_bytes(b"source")
        mask.write_bytes(b"mask")
        return [
            "benchmark_inpainting",
            "--assets",
            str(assets),
            "--source",
            str(source),
            "--mask",
            str(mask),
        ]

    def test_help_outside_project_requires_no_dependencies(self):
        with tempfile.TemporaryDirectory() as temporary:
            result = subprocess.run(
                [sys.executable, "-I", str(HERE / "benchmark_inpainting.py"), "--help"],
                cwd=temporary,
                capture_output=True,
                text=True,
                timeout=15,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(list(Path(temporary).iterdir()), [])

    def test_dry_run_does_not_spawn_or_write(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            argv = self.fixtures(root)
            before = sorted(str(p) for p in root.rglob("*"))
            output = io.StringIO()
            with (
                patch.object(sys, "argv", argv + ["--dry-run"]),
                patch.object(experiment, "run_stage") as worker,
                contextlib.redirect_stdout(output),
            ):
                experiment.main()
            worker.assert_not_called()
            plan = json.loads(output.getvalue())
            self.assertEqual(len(plan["jobs"]), 3)
            self.assertEqual(plan["size"], 512)
            self.assertEqual(plan["adapter"]["revision"], experiment.ADAPTER["revision"])
            self.assertEqual(sorted(str(p) for p in root.rglob("*")), before)

    def test_invalid_scales_and_duplicate_seeds_fail_before_worker(self):
        for extra in (["--scales", "nan"], ["--scales", "0"], ["--seeds", "42", "42"]):
            with (
                self.subTest(extra=extra),
                patch.object(sys, "argv", ["benchmark_inpainting", *extra]),
                patch.object(experiment, "run_stage") as worker,
                contextlib.redirect_stderr(io.StringIO()),
            ):
                with self.assertRaises(SystemExit):
                    experiment.main()
                worker.assert_not_called()

    def test_output_cannot_overwrite_installed_assets_or_inputs(self):
        for folder in ("apple/models", "inputs"):
            with tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                argv = self.fixtures(root)
                with (
                    patch.object(sys, "argv", argv + ["--output", str(root / folder)]),
                    patch.object(experiment, "run_stage") as worker,
                    contextlib.redirect_stderr(io.StringIO()),
                ):
                    with self.assertRaises(SystemExit):
                        experiment.main()
                    worker.assert_not_called()

    def test_lite_block_indices_are_explicit_and_wrong_checkpoints_fail(self):
        keys = [f"control_layers.{i}.weight" for i in range(3)] + [
            f"control_noise_refiner.{i}.weight" for i in range(2)
        ]
        self.assertEqual(
            experiment.control_layout(keys),
            {
                "control_layers_places": [0, 10, 20],
                "control_refiner_layers_places": [0, 1],
                "control_in_dim": 33,
            },
        )
        for wrong in (keys + ["control_layers.3.weight"], ["control_layers.2.weight"]):
            with self.assertRaises(ValueError):
                experiment.control_layout(wrong)

    def test_gallery_escapes_prompt_and_keeps_manual_scores(self):
        with tempfile.TemporaryDirectory() as temporary:
            output = Path(temporary)
            settings = {
                "prompt": "<script>alert(1)</script>",
                "jobs": experiment.job_plan([42], [0.9]),
            }
            experiment.gallery(output, settings)
            gallery = (output / "index.html").read_text()
            self.assertNotIn("<script>", gallery)
            self.assertIn("&lt;script&gt;", gallery)
            (output / "review.csv").write_text("my manual scores")
            experiment.gallery(output, settings)
            self.assertEqual((output / "review.csv").read_text(), "my manual scores")

    def test_stage_timeout_terminates_only_its_worker_group(self):
        process = Mock()
        process.pid = 12345
        process.communicate.side_effect = subprocess.TimeoutExpired("worker", 1)
        process.poll.return_value = None
        with (
            tempfile.TemporaryDirectory() as temporary,
            patch.object(experiment.subprocess, "Popen", return_value=process),
            patch.object(experiment.os, "killpg") as kill,
        ):
            with self.assertRaises(subprocess.TimeoutExpired):
                experiment.run_stage(
                    Path("python"), {"phase": "generate"}, Path(temporary) / "log", 1
                )
            kill.assert_called_once_with(12345, experiment.signal.SIGTERM)
            process.wait.assert_called_once_with(timeout=10)


if __name__ == "__main__":
    unittest.main()
