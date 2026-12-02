"""Check the matched experiment shares its start and removes equal context."""

import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from compare_continuation import compare


class ComparisonTests(unittest.TestCase):
    def test_shared_start_and_matched_continuations(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "runtime/bin").mkdir(parents=True)
            (root / "runtime/bin/python").touch()
            image = root / "start.png"
            image.write_bytes(b"fixture")
            args = SimpleNamespace(
                root=root, image=image, output=root / "result", prompt="motion"
            )
            seen = []

            def generate(job):
                seen.append(job)
                job.output.mkdir()
                (job.output / "result.json").write_text(
                    json.dumps({"status": "complete"})
                )

            with (
                patch("compare_continuation.run", side_effect=generate),
                patch("compare_continuation.ffmpeg_path", return_value="ffmpeg"),
                patch("compare_continuation.subprocess.run") as joined,
            ):
                compare(args)
            self.assertEqual([job.frames for job in seen], [49, 49, 65])
            self.assertEqual([job.seed for job in seen], [42, 43, 43])
            self.assertEqual(seen[1].image, args.output / "shared-start/last.png")
            self.assertEqual(
                seen[2].conditioning_video, args.output / "shared-start/clip.mp4"
            )
            self.assertTrue(all(job.steps == 8 and job.bits == 8 for job in seen))
            self.assertEqual(joined.call_count, 2)
            report = json.loads((args.output / "comparison.json").read_text())
            self.assertEqual(report["joined_frames"], 97)
            self.assertEqual(report["status"], "complete")
            with self.assertRaises(FileExistsError):
                compare(args)


if __name__ == "__main__":
    unittest.main()
