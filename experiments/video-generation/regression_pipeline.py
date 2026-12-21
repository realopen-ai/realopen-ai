"""Restore the earlier port numerics and vary RoPE/schedule independently."""

import numpy as np
from compatibility import reference_rope
from experiment_config import checkpoint_timesteps
from low_memory import LowMemoryPipeline, StreamedT5
from ltx_mlx.models.text_encoder import T5Tokenizer
from ltx_mlx.pipeline import LTXPipeline
from ltx_mlx.scheduler import get_sigmas
from regression_config import ARMS, REGRESSION_PROFILE


class RegressionPipeline(LowMemoryPipeline):
    def __init__(self, *args, arm, **kwargs):
        if arm not in ARMS:
            raise ValueError("Unknown regression arm")
        self.arm = arm
        super().__init__(*args, **kwargs)

    def _load_all(self):
        super()._load_all()
        if self.arm != "v3-control":
            self.tokenizer = T5Tokenizer(
                str(self.model_dir / "tokenizer/spiece.model"), max_length=128
            )
            self.t5 = StreamedT5(
                self.model_dir / "text_encoder", self.quant_bits, compatible=False
            )
            self.vae_encoder.compatible = False
            self.vae.compatible = False

    def _get_rope(self, seq_len, num_frames, height, width, frame_rate=24):
        if ARMS[self.arm]["rope"] == "legacy":
            return LTXPipeline._get_rope(
                self, seq_len, num_frames, height, width, frame_rate
            )
        # Preserve the failing treatment explicitly even when the main pipeline changes.
        key = ("diagnostic-reference", seq_len, num_frames, height, width, frame_rate)
        if key not in self._rope_cache:
            self._rope_cache[key] = reference_rope(
                num_frames, height, width, fps=frame_rate
            )
        return self._rope_cache[key]

    def generate(self, prompt, *, video=None, **kwargs):
        if video is not None:
            raise ValueError(
                "Regression isolation tests the initial clip, not continuation"
            )
        settings = ARMS[self.arm]
        if kwargs.get("num_steps", settings["steps"]) != settings["steps"]:
            raise ValueError("Step count must match the selected regression arm")
        kwargs["num_steps"] = settings["steps"]
        if settings["sampler"] == "checkpoint":
            sigmas = np.array(
                checkpoint_timesteps(settings["steps"]) + [0.0], dtype=np.float32
            )
            kwargs["timesteps"] = checkpoint_timesteps(settings["steps"])
        else:
            tokens = (
                ((kwargs.get("num_frames", 49) - 1) // 8 + 1)
                * (kwargs.get("height", 480) // 32)
                * (kwargs.get("width", 768) // 32)
            )
            sigmas = get_sigmas(settings["steps"], tokens)
        self.diagnostic_metadata = {
            "compatibility_profile": REGRESSION_PROFILE,
            "diagnostic_arm": self.arm,
            "timesteps": [float(value) for value in sigmas[:-1]],
            "terminal_sigma": float(sigmas[-1]),
            "rope_mode": settings["rope"],
            "sampler_mode": settings["sampler"],
            "text_encoder_mode": "v3" if self.arm == "v3-control" else "legacy-v2",
            "vae_mode": "v3" if self.arm == "v3-control" else "legacy-v2",
            "decode_noise_scale": 0.025 if self.arm == "v3-control" else 0.0,
            "image_fit": "center-crop"
            if self.arm == "v3-control"
            else "upstream-fit-with-padding",
        }
        if self.arm == "v3-control":
            return LowMemoryPipeline.generate(self, prompt, **kwargs)
        return LTXPipeline.generate(self, prompt, **kwargs)
