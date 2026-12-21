"""Check diagnostic orchestration, failure isolation and resume controls."""

import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from isolate_regression import experiment
from regression_config import ARMS


class IsolationTests(unittest.TestCase):
    def fixture(self, folder):
        root = Path(folder)
        (root / "runtime/bin").mkdir(parents=True)
        (root / "runtime/bin/python").touch()
        image = root / "input.png"
        image.write_bytes(b"image fixture")
        return SimpleNamespace(
            root=root,
            image=image,
            output=root / "experiment",
            resume=False,
            prompt="motion",
        )

    def generate(self, jobs):
        def run(job):
            jobs.append(job)
            job.output.mkdir()
            (job.output / "clip.mp4").touch()
            (job.output / "preview.jpg").touch()
            (job.output / "result.json").write_text(
                json.dumps({"diagnostic_arm": job.diagnostic_arm})
            )

        return run

    def test_all_arms_share_inputs_and_resume_skips_completed_workers(self):
        with tempfile.TemporaryDirectory() as folder:
            args = self.fixture(folder)
            jobs = []
            with (
                patch("isolate_regression.run", side_effect=self.generate(jobs)),
                patch("isolate_regression.subprocess.run") as render,
            ):
                experiment(args)
                self.assertEqual([job.diagnostic_arm for job in jobs], list(ARMS))
                self.assertEqual([job.steps for job in jobs], [4, 4, 8, 8, 8])
                self.assertTrue(
                    all(
                        job.frames == 49
                        and job.seed == 42
                        and job.bits == 8
                        and job.image == args.image
                        for job in jobs
                    )
                )
                args.resume = True
                experiment(args)
                self.assertEqual(len(jobs), 5)
                self.assertEqual(render.call_count, 2)
            self.assertEqual(
                json.loads((args.output / "experiment.json").read_text())["status"],
                "complete",
            )

    def test_failure_stops_and_changed_input_cannot_resume(self):
        with tempfile.TemporaryDirectory() as folder:
            args = self.fixture(folder)
            with (
                patch(
                    "isolate_regression.run", side_effect=RuntimeError("guard stopped")
                ) as worker,
                patch("isolate_regression.subprocess.run") as render,
            ):
                with self.assertRaisesRegex(RuntimeError, "guard stopped"):
                    experiment(args)
                self.assertEqual(worker.call_count, 1)
                render.assert_not_called()
                self.assertEqual(
                    json.loads((args.output / "experiment.json").read_text())["status"],
                    "failed",
                )
                args.image.write_bytes(b"different image")
                args.resume = True
                with self.assertRaisesRegex(RuntimeError, "Resume inputs"):
                    experiment(args)
                self.assertEqual(worker.call_count, 1)


if __name__ == "__main__":
    unittest.main()
