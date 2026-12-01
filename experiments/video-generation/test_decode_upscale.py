"""Recover saved refinement without repeating model generation."""

import json
import struct
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from benchmark_ltx import MODEL_REV, SOURCE_REV
from decode_upscale import recover, validate_source
from experiment_config import COMPATIBILITY_PROFILE
from quality_cases import CASES
from upscale_ltx import FIRST_PASS, PROFILE, UPSCALER, digest


class DecodeRecoveryTests(unittest.TestCase):
    def fixture(self, directory):
        root = Path(directory)
        (root / "runtime/bin").mkdir(parents=True)
        (root / "runtime/bin/python").touch()
        (root / "models").mkdir()
        (root / "models" / UPSCALER).write_bytes(b"weights")
        images = root / "inputs/quality-validation-v1"
        images.mkdir(parents=True)
        image = images / "pendulum.png"
        image.write_bytes(b"image")
        source = root / "failed"
        (source / "base").mkdir(parents=True)
        (source / "refined").mkdir()
        (source / "base/clip.mp4").write_bytes(b"base")
        (source / "base/latents.safetensors").write_bytes(b"base latents")
        (source / "lanczos-720p.mp4").write_bytes(b"baseline")
        base = {
            "timesteps": FIRST_PASS,
            "normalized_latents_sha256": digest(source / "base/latents.safetensors"),
        }
        (source / "base/result.json").write_text(json.dumps(base))
        identity = {
            "profile": PROFILE,
            "compatibility_profile": COMPATIBILITY_PROFILE,
            "model_revision": MODEL_REV,
            "source_revision": SOURCE_REV,
            "case": "pendulum",
            "frames": 9,
            "image_sha256": digest(image),
            "prompt": CASES["pendulum"]["prompt"],
            "upscaler_sha256": digest(root / "models" / UPSCALER),
        }
        (source / "experiment.json").write_text(
            json.dumps({"status": "failed", "identity": identity, "base_result": base})
        )
        (source / "refined/phases.json").write_text(
            json.dumps({"refinement": {"seconds": 50}})
        )
        shape = [1, 2, 30, 48, 128]
        header = json.dumps(
            {"latents": {"shape": shape, "dtype": "BF16", "data_offsets": [0, 737280]}}
        ).encode()
        (source / "refined/latents.safetensors").write_bytes(
            struct.pack("<Q", len(header)) + header
        )
        return SimpleNamespace(root=root, source=source, output=root / "recovery")

    def test_recovery_invokes_only_decoder_and_preserves_original(self):
        with tempfile.TemporaryDirectory() as directory:
            args = self.fixture(directory)
            original = (args.source / "experiment.json").read_bytes()

            def guarded(root, output, command):
                self.assertIn("--decode-latents", command)
                self.assertEqual(
                    command[command.index("--decode-latents") + 1],
                    str(args.source / "refined/latents.safetensors"),
                )
                (output / "result.json").write_text(json.dumps({"status": "complete"}))

            with (
                patch("decode_upscale.run_guarded", side_effect=guarded) as worker,
                patch("decode_upscale.subprocess.run") as render,
            ):
                recover(args)
            worker.assert_called_once()
            render.assert_called_once()
            report = json.loads((args.output / "experiment.json").read_text())
            self.assertEqual(report["status"], "complete")
            self.assertEqual(report["mode"], "decode-only-recovery")
            self.assertEqual(
                report["source_generation_phases"]["refinement"]["seconds"], 50
            )
            self.assertEqual((args.source / "experiment.json").read_bytes(), original)

    def test_changed_input_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            args = self.fixture(directory)
            (args.root / "inputs/quality-validation-v1/pendulum.png").write_bytes(
                b"changed"
            )
            with self.assertRaisesRegex(RuntimeError, "provenance"):
                validate_source(args.root, args.source)

    def test_incomplete_refinement_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            args = self.fixture(directory)
            (args.source / "refined/phases.json").write_text("{}")
            with self.assertRaisesRegex(RuntimeError, "completed refinement"):
                validate_source(args.root, args.source)


if __name__ == "__main__":
    unittest.main()
