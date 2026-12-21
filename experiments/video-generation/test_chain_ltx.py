"""Verify chain provenance and failure isolation without running inference."""

import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from chain_ltx import chain, digest, join_command
from experiment_config import COMPATIBILITY_PROFILE


class ChainTests(unittest.TestCase):
    def fixture(self, folder):
        root = Path(folder)
        (root / "runtime/bin").mkdir(parents=True)
        (root / "runtime/bin/python").touch()
        image = root / "start.png"
        image.write_bytes(b"start frame fixture")
        return SimpleNamespace(
            root=root,
            image=image,
            output=root / "chain",
            prompt=["move slowly"],
            segments=3,
            frames=73,
            width=768,
            height=480,
            bits=8,
            steps=4,
            seed=42,
        )

    def fake_run(self, seen):
        def generate(args):
            seen.append((args.image, args.seed, args.bits, args.prompt))
            args.output.mkdir()
            (args.output / "clip.mp4").write_bytes(b"video fixture")
            (args.output / "last.png").write_bytes(f"frame {args.seed}".encode())
            (args.output / "result.json").write_text(
                json.dumps(
                    {
                        "status": "complete",
                        "compatibility_profile": COMPATIBILITY_PROFILE,
                        "conditioning_image_sha256": digest(args.image),
                        "mlx_peak_bytes": 123,
                        "seed": args.seed,
                        "prompt": args.prompt,
                        "frames": args.frames,
                        "width": args.width,
                        "height": args.height,
                        "steps": args.steps,
                        "text_encoder_bits": args.bits,
                        "transformer_bits": args.bits,
                    }
                )
            )

        return generate

    def test_resume_refuses_pre_compatibility_profile(self):
        with tempfile.TemporaryDirectory() as folder:
            args = self.fixture(folder)
            args.output.mkdir()
            (args.output / "chain.json").write_text(json.dumps({"status": "failed"}))
            args.resume = True
            with (
                patch("chain_ltx.ffmpeg_path", return_value="ffmpeg"),
                patch("chain_ltx.run") as generate,
                self.assertRaisesRegex(RuntimeError, "Resume configuration mismatch"),
            ):
                chain(args)
            generate.assert_not_called()

    def test_resume_refuses_corrupted_v3_chain(self):
        with tempfile.TemporaryDirectory() as folder:
            args = self.fixture(folder)
            jobs = []
            with (
                patch("chain_ltx.ffmpeg_path", return_value="ffmpeg"),
                patch("chain_ltx.run", side_effect=self.fake_run(jobs)),
                patch("chain_ltx.subprocess.run"),
            ):
                chain(args)
                manifest = args.output / "chain.json"
                saved = json.loads(manifest.read_text())
                saved["status"] = "failed"
                saved["compatibility_profile"] = "ltx-2b-098-reference-v3"
                manifest.write_text(json.dumps(saved))
                args.resume = True
                with self.assertRaisesRegex(RuntimeError, "compatibility_profile"):
                    chain(args)
                self.assertEqual(len(jobs), 3)

    def test_each_segment_uses_previous_final_frame(self):
        with tempfile.TemporaryDirectory() as folder:
            args = self.fixture(folder)
            seen = []
            with (
                patch("chain_ltx.ffmpeg_path", return_value="ffmpeg"),
                patch("chain_ltx.run", side_effect=self.fake_run(seen)),
                patch("chain_ltx.subprocess.run") as join,
            ):
                chain(args)
            self.assertEqual([s[1] for s in seen], [42, 43, 44])
            self.assertEqual(seen[0][0], args.image)
            self.assertEqual(seen[1][0], args.output / "segment-01/last.png")
            self.assertEqual(seen[2][0], args.output / "segment-02/last.png")
            self.assertTrue(all(s[2] == 8 for s in seen))
            report = json.loads((args.output / "chain.json").read_text())
            self.assertEqual(report["joined_frames"], 217)
            self.assertEqual(report["status"], "complete")
            self.assertEqual(len(report["segments"]), 3)
            join.assert_called_once()

    def test_failed_segment_stops_chain_and_preserves_completed_results(self):
        with tempfile.TemporaryDirectory() as folder:
            args = self.fixture(folder)
            seen = []
            generate = self.fake_run(seen)

            def fail_second(job):
                if job.seed == 43:
                    raise RuntimeError("guard stopped worker")
                generate(job)

            with (
                patch("chain_ltx.ffmpeg_path", return_value="ffmpeg"),
                patch("chain_ltx.run", side_effect=fail_second),
                patch("chain_ltx.subprocess.run") as join,
                self.assertRaisesRegex(RuntimeError, "guard stopped"),
            ):
                chain(args)
            report = json.loads((args.output / "chain.json").read_text())
            self.assertEqual(report["status"], "failed")
            self.assertEqual(len(report["segments"]), 1)
            self.assertTrue((args.output / "segment-01/last.png").exists())
            self.assertFalse((args.output / "segment-03").exists())
            join.assert_not_called()

    def test_video_prefix_chain_uses_full_previous_clip_and_larger_windows(self):
        with tempfile.TemporaryDirectory() as folder:
            args = self.fixture(folder)
            args.overlap_frames = 17
            seen = []

            def generate(job):
                seen.append(job)
                job.output.mkdir()
                (job.output / "clip.mp4").write_bytes(f"clip {job.seed}".encode())
                (job.output / "last.png").write_bytes(b"last")
                result = {
                    "status": "complete",
                    "compatibility_profile": COMPATIBILITY_PROFILE,
                    "mlx_peak_bytes": 123,
                    "conditioning_image_sha256": digest(job.image)
                    if job.image
                    else None,
                    "conditioning_video_sha256": digest(job.conditioning_video)
                    if job.conditioning_video
                    else None,
                    "conditioning_frames": job.conditioning_frames,
                }
                (job.output / "result.json").write_text(json.dumps(result))

            with (
                patch("chain_ltx.ffmpeg_path", return_value="ffmpeg"),
                patch("chain_ltx.run", side_effect=generate),
                patch("chain_ltx.subprocess.run") as join,
            ):
                chain(args)
            self.assertEqual([job.frames for job in seen], [73, 89, 89])
            self.assertIsNone(seen[0].conditioning_video)
            self.assertEqual(
                seen[1].conditioning_video, args.output / "segment-01/clip.mp4"
            )
            self.assertEqual(
                seen[2].conditioning_video, args.output / "segment-02/clip.mp4"
            )
            self.assertIsNone(seen[1].image)
            filters = join.call_args.args[0][
                join.call_args.args[0].index("-filter_complex") + 1
            ]
            self.assertEqual(filters.count("trim=start_frame=17"), 2)
            result = json.loads((args.output / "chain.json").read_text())
            self.assertEqual(result["joined_frames"], 217)
            self.assertEqual(result["overlap_frames"], 17)

    def test_resume_reuses_complete_segment_and_archives_failed_attempt(self):
        with tempfile.TemporaryDirectory() as folder:
            args = self.fixture(folder)
            seen = []
            generate = self.fake_run(seen)

            def fail_second(job):
                if job.seed == 43:
                    job.output.mkdir()
                    (job.output / "run.log").write_text("failed decoder")
                    raise RuntimeError("memory guard")
                generate(job)

            with (
                patch("chain_ltx.ffmpeg_path", return_value="ffmpeg"),
                patch("chain_ltx.run", side_effect=fail_second),
                self.assertRaisesRegex(RuntimeError, "memory guard"),
            ):
                chain(args)
            args.resume = True
            seen.clear()
            with (
                patch("chain_ltx.ffmpeg_path", return_value="ffmpeg"),
                patch("chain_ltx.run", side_effect=generate),
                patch("chain_ltx.subprocess.run"),
            ):
                chain(args)
            self.assertEqual([entry[1] for entry in seen], [43, 44])
            self.assertTrue((args.output / "segment-02-attempt-1/run.log").exists())
            self.assertEqual(
                json.loads((args.output / "chain.json").read_text())["status"],
                "complete",
            )

    def test_join_drops_only_repeated_boundary_frames(self):
        command = join_command(
            "ffmpeg", [Path("a.mp4"), Path("b.mp4")], Path("joined.mp4")
        )
        filters = command[command.index("-filter_complex") + 1]
        self.assertIn("[0:v]trim=start_frame=0", filters)
        self.assertIn("[1:v]trim=start_frame=1", filters)
        self.assertIn("concat=n=2:v=1:a=0", filters)
        self.assertIn("-n", command)

    @unittest.skipUnless(shutil.which("ffmpeg"), "FFmpeg is not installed")
    def test_join_keeps_every_frame_on_longer_segments(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            clips = []
            for index, color in enumerate(["red", "green", "blue"]):
                clip = root / f"{index}.mp4"
                clips.append(clip)
                subprocess.run(
                    [
                        "ffmpeg",
                        "-nostdin",
                        "-loglevel",
                        "error",
                        "-f",
                        "lavfi",
                        "-i",
                        f"color=c={color}:s=64x64:r=24",
                        "-frames:v",
                        "73",
                        "-c:v",
                        "libx264",
                        "-threads",
                        "1",
                        str(clip),
                    ],
                    check=True,
                )
            output = root / "joined.mp4"
            subprocess.run(join_command("ffmpeg", clips, output), check=True)
            decoded = subprocess.check_output(
                [
                    "ffmpeg",
                    "-nostdin",
                    "-loglevel",
                    "error",
                    "-i",
                    str(output),
                    "-map",
                    "0:v",
                    "-f",
                    "framemd5",
                    "-",
                ],
                text=True,
            )
            frames = [
                line
                for line in decoded.splitlines()
                if line and not line.startswith("#")
            ]
            self.assertEqual(len(frames), 217)


if __name__ == "__main__":
    unittest.main()
