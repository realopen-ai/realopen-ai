"""Check matched quality-suite settings, provenance and interrupted-run recovery."""

import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from experiment_config import COMPATIBILITY_PROFILE
from quality_cases import CASES
from validate_quality import validate


class QualitySuiteTests(unittest.TestCase):
    def fixture(self, directory):
        root = Path(directory)
        (root / "runtime/bin").mkdir(parents=True)
        (root / "runtime/bin/python").touch()
        inputs = root / "inputs"
        inputs.mkdir()
        for case in CASES.values():
            (inputs / case["image"]).write_bytes(case["image"].encode())
        return SimpleNamespace(
            root=root, inputs=inputs, output=root / "results", resume=False
        )

    def generate(self, jobs):
        def run(job):
            jobs.append(job)
            job.output.mkdir()
            (job.output / "clip.mp4").touch()
            (job.output / "preview.jpg").touch()
            (job.output / "result.json").write_text(
                json.dumps(
                    {
                        "status": "complete",
                        "compatibility_profile": COMPATIBILITY_PROFILE,
                        "conditioning_image_sha256": hashlib.sha256(
                            job.image.read_bytes()
                        ).hexdigest(),
                    }
                )
            )

        return run

    def test_three_independent_cases_use_matching_settings(self):
        with tempfile.TemporaryDirectory() as directory:
            args = self.fixture(directory)
            jobs = []
            with (
                patch("validate_quality.run", side_effect=self.generate(jobs)),
                patch("validate_quality.subprocess.run") as render,
            ):
                validate(args)
            self.assertEqual([job.output.name for job in jobs], list(CASES))
            for job, case in zip(jobs, CASES.values(), strict=True):
                self.assertEqual(
                    (job.width, job.height, job.frames, job.steps, job.bits, job.seed),
                    (768, 480, 49, 8, 8, 42),
                )
                self.assertEqual(job.image, args.inputs / case["image"])
                self.assertEqual(job.prompt, case["prompt"])
                self.assertIsNone(job.conditioning_video)
            render.assert_called_once()
            report = json.loads((args.output / "quality.json").read_text())
            self.assertEqual(report["status"], "complete")
            self.assertEqual(report["visual_review"], "pending")
            self.assertTrue(
                all(case["review"] for case in report["identity"]["cases"].values())
            )

    def test_missing_image_fails_before_creating_outputs(self):
        with tempfile.TemporaryDirectory() as directory:
            args = self.fixture(directory)
            (args.inputs / "cat.png").unlink()
            with (
                patch("validate_quality.run") as worker,
                self.assertRaisesRegex(RuntimeError, "cat.png"),
            ):
                validate(args)
            worker.assert_not_called()
            self.assertFalse(args.output.exists())

    def test_failed_run_resumes_completed_cases_and_archives_partial_attempt(self):
        with tempfile.TemporaryDirectory() as directory:
            args = self.fixture(directory)
            jobs = []
            generate = self.generate(jobs)

            def fail_cat(job):
                if job.output.name == "cat":
                    job.output.mkdir()
                    (job.output / "run.log").write_text("guard stopped")
                    raise RuntimeError("guard stopped")
                generate(job)

            with (
                patch("validate_quality.run", side_effect=fail_cat),
                patch("validate_quality.subprocess.run") as render,
                self.assertRaisesRegex(RuntimeError, "guard stopped"),
            ):
                validate(args)
            render.assert_not_called()
            args.resume = True
            with (
                patch("validate_quality.run", side_effect=generate),
                patch("validate_quality.subprocess.run"),
            ):
                validate(args)
            self.assertEqual(
                [job.output.name for job in jobs], ["toy-car", "cat", "pendulum"]
            )
            self.assertTrue((args.output / "cat-attempt-1/run.log").is_file())

    def test_changed_image_refuses_resume(self):
        with tempfile.TemporaryDirectory() as directory:
            args = self.fixture(directory)
            with (
                patch("validate_quality.run", side_effect=RuntimeError("stopped")),
                self.assertRaisesRegex(RuntimeError, "stopped"),
            ):
                validate(args)
            (args.inputs / "cat.png").write_bytes(b"changed")
            args.resume = True
            with (
                patch("validate_quality.run") as worker,
                self.assertRaisesRegex(RuntimeError, "Resume images"),
            ):
                validate(args)
            worker.assert_not_called()


if __name__ == "__main__":
    unittest.main()
