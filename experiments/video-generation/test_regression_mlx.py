"""Verify treatment isolation and report the actual schedules without model inference."""

import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import mlx.core as mx
import numpy as np
from experiment_config import checkpoint_timesteps
from low_memory import LowMemoryPipeline
from ltx_mlx.pipeline import LTXPipeline
from ltx_mlx.scheduler import get_sigmas
from regression_config import ARMS
from regression_pipeline import RegressionPipeline
from regression_preview import combine_previews, save_preview


class RegressionTests(unittest.TestCase):
    def test_only_selected_rope_implementation_runs(self):
        for arm, settings in ARMS.items():
            pipe = RegressionPipeline.__new__(RegressionPipeline)
            pipe.arm = arm
            pipe._rope_cache = {}
            with (
                patch.object(LTXPipeline, "_get_rope", return_value="old") as old,
                patch(
                    "regression_pipeline.reference_rope", return_value="reference"
                ) as reference,
            ):
                result = pipe._get_rope(1, 1, 1, 1)
                self.assertEqual(
                    result, "old" if settings["rope"] == "legacy" else "reference"
                )
                self.assertEqual(old.call_count, int(settings["rope"] == "legacy"))
                self.assertEqual(
                    reference.call_count, int(settings["rope"] != "legacy")
                )

    def test_schedule_and_baseline_dispatch(self):
        for arm, settings in ARMS.items():
            pipe = RegressionPipeline.__new__(RegressionPipeline)
            pipe.arm = arm
            with (
                patch.object(LTXPipeline, "generate", return_value="old") as old,
                patch.object(
                    LowMemoryPipeline, "generate", return_value="new"
                ) as modern,
            ):
                result = pipe.generate(
                    "prompt",
                    image=np.zeros((32, 32, 3), dtype=np.uint8),
                    num_frames=49,
                    height=480,
                    width=768,
                    num_steps=settings["steps"],
                )
                expected = (
                    checkpoint_timesteps(8)
                    if settings["sampler"] == "checkpoint"
                    else get_sigmas(4, 7 * 15 * 24)[:-1]
                )
                np.testing.assert_allclose(
                    pipe.diagnostic_metadata["timesteps"], expected
                )
                self.assertEqual(result, "new" if arm == "v3-control" else "old")
                called = modern if arm == "v3-control" else old
                self.assertEqual(
                    "timesteps" in called.call_args.kwargs,
                    settings["sampler"] == "checkpoint",
                )

    def test_legacy_loading_disables_corrected_text_and_vae(self):
        for arm in ARMS:
            pipe = RegressionPipeline.__new__(RegressionPipeline)
            pipe.arm, pipe.quant_bits = arm, 8
            pipe.model_dir = Path("/tmp/unused-fixture")
            pipe.vae = SimpleNamespace(compatible=True)
            pipe.vae_encoder = SimpleNamespace(compatible=True)
            with (
                patch.object(LowMemoryPipeline, "_load_all"),
                patch("regression_pipeline.T5Tokenizer") as tokenizer,
                patch("regression_pipeline.StreamedT5") as text,
            ):
                pipe._load_all()
                if arm != "v3-control":
                    tokenizer.assert_called_once_with(
                        str(pipe.model_dir / "tokenizer/spiece.model"), max_length=128
                    )
                    text.assert_called_once_with(
                        pipe.model_dir / "text_encoder", 8, compatible=False
                    )
                    self.assertFalse(pipe.vae.compatible)
                    self.assertFalse(pipe.vae_encoder.compatible)
                else:
                    text.assert_not_called()
                    self.assertTrue(pipe.vae.compatible)

    def test_preview_contains_every_arm(self):
        from PIL import Image

        with tempfile.TemporaryDirectory() as folder:
            output = Path(folder)
            for arm in ARMS:
                path = output / arm
                path.mkdir()
                save_preview(np.zeros((49, 32, 32, 3), dtype=np.uint8), path, arm)
            combine_previews(output, ARMS)
            with Image.open(output / "comparison.jpg") as image:
                self.assertEqual(image.size, (1600, 1125))

    def test_legacy_vae_does_not_apply_reference_corrections(self):
        from low_memory import StagedVAE
        from mlx import nn

        for compatible in (False, True):
            module = nn.Identity()
            stage = StagedVAE(
                SimpleNamespace(entries={}),
                True,
                SimpleNamespace(clear=lambda: None),
                compatible=compatible,
            )
            with (
                patch("low_memory.LTXVideoEncoder", return_value=module),
                patch("low_memory.load", return_value=module),
                patch("low_memory.correct_vae", return_value=module) as corrected,
            ):
                stage(mx.zeros((1, 1, 1, 1, 1)))
                self.assertEqual(corrected.call_count, int(compatible))


if __name__ == "__main__":
    unittest.main()
