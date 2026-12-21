"""Guarded orchestration and provenance checks without loading generation models."""

import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from upscale_ltx import FIRST_PASS, digest, experiment


class UpscaleExperimentTests(unittest.TestCase):
    def fixture(self, directory):
        root = Path(directory)
        (root / "runtime/bin").mkdir(parents=True)
        (root / "runtime/bin/python").touch()
        inputs = root / "inputs/quality-validation-v1"
        inputs.mkdir(parents=True)
        (inputs / "pendulum.png").write_bytes(b"image fixture")
        upscaler = root / "upscaler.safetensors"
        upscaler.write_bytes(b"weights fixture")
        return SimpleNamespace(
            root=root, output=root / "results", resume=False, case="pendulum", frames=9
        ), upscaler

    def base_generator(self, jobs):
        def generate(job):
            jobs.append(job)
            job.output.mkdir()
            (job.output / "clip.mp4").write_bytes(b"base video")
            (job.output / "latents.safetensors").write_bytes(b"latent fixture")
            with (job.output / "frames.rgb").open("wb") as raw:
                raw.truncate(job.frames * 768 * 480 * 3)
            (job.output / "result.json").write_text(
                json.dumps(
                    {
                        "normalized_latents_sha256": digest(
                            job.output / "latents.safetensors"
                        )
                    }
                )
            )

        return generate

    def subprocess(self, command, **kwargs):
        if "rawvideo" in command:
            Path(command[-1]).write_bytes(b"scaled video")
        return SimpleNamespace(returncode=0)

    def refinement(self, root, output, command):
        (output / "clip.mp4").write_bytes(b"refined video")
        (output / "result.json").write_text(json.dumps({"status": "complete"}))

    def test_base_latents_and_lossless_comparator_are_shared(self):
        with tempfile.TemporaryDirectory() as directory:
            args, upscaler = self.fixture(directory)
            jobs = []
            with (
                patch("upscale_ltx.prepare", return_value=upscaler),
                patch("upscale_ltx.run", side_effect=self.base_generator(jobs)),
                patch("upscale_ltx.ffmpeg_path", return_value="ffmpeg"),
                patch(
                    "upscale_ltx.subprocess.run", side_effect=self.subprocess
                ) as external,
                patch(
                    "upscale_ltx.run_guarded", side_effect=self.refinement
                ) as guarded,
            ):
                experiment(args)
            self.assertEqual(len(jobs), 1)
            self.assertEqual(jobs[0].timesteps, FIRST_PASS)
            self.assertTrue(jobs[0].save_frames and jobs[0].save_latents)
            self.assertEqual(
                (jobs[0].width, jobs[0].height, jobs[0].bits), (768, 480, 8)
            )
            guarded.assert_called_once()
            command = guarded.call_args.args[2]
            self.assertEqual(
                command[command.index("--base") + 1], str(args.output / "base")
            )
            scale = external.call_args_list[0].args[0]
            self.assertIn("rawvideo", scale)
            self.assertIn(str(args.output / "base/frames.rgb"), scale)
            report = json.loads((args.output / "experiment.json").read_text())
            self.assertEqual(report["status"], "complete")
            self.assertEqual(report["visual_review"], "pending")

    def test_guard_failure_resumes_without_regenerating_base(self):
        with tempfile.TemporaryDirectory() as directory:
            args, upscaler = self.fixture(directory)
            jobs = []
            with (
                patch("upscale_ltx.prepare", return_value=upscaler),
                patch("upscale_ltx.run", side_effect=self.base_generator(jobs)),
                patch("upscale_ltx.ffmpeg_path", return_value="ffmpeg"),
                patch("upscale_ltx.subprocess.run", side_effect=self.subprocess),
                patch(
                    "upscale_ltx.run_guarded", side_effect=RuntimeError("guard stopped")
                ),
                self.assertRaisesRegex(RuntimeError, "guard stopped"),
            ):
                experiment(args)
            self.assertEqual(
                json.loads((args.output / "experiment.json").read_text())["status"],
                "failed",
            )
            args.resume = True
            with (
                patch("upscale_ltx.prepare", return_value=upscaler),
                patch("upscale_ltx.run") as base,
                patch("upscale_ltx.subprocess.run", side_effect=self.subprocess),
                patch("upscale_ltx.run_guarded", side_effect=self.refinement),
            ):
                experiment(args)
            base.assert_not_called()
            self.assertTrue((args.output / "refined-attempt-1").is_dir())

    def test_modified_base_latents_are_rejected_on_resume(self):
        with tempfile.TemporaryDirectory() as directory:
            args, upscaler = self.fixture(directory)
            with (
                patch("upscale_ltx.prepare", return_value=upscaler),
                patch("upscale_ltx.run", side_effect=self.base_generator([])),
                patch("upscale_ltx.ffmpeg_path", return_value="ffmpeg"),
                patch("upscale_ltx.subprocess.run", side_effect=self.subprocess),
                patch(
                    "upscale_ltx.run_guarded", side_effect=RuntimeError("guard stopped")
                ),
                self.assertRaisesRegex(RuntimeError, "guard stopped"),
            ):
                experiment(args)
            (args.output / "base/latents.safetensors").write_bytes(b"modified")
            args.resume = True
            with (
                patch("upscale_ltx.prepare", return_value=upscaler),
                patch("upscale_ltx.run_guarded") as guarded,
                self.assertRaisesRegex(RuntimeError, "Base latent checkpoint changed"),
            ):
                experiment(args)
            guarded.assert_not_called()


if __name__ == "__main__":
    unittest.main()
