"""Versioned numerical contract for the isolated distilled 2B experiment."""

COMPATIBILITY_PROFILE = "ltx-2b-098-legacy-rope-v4"
REFERENCE_REV = "50f0aef1297574a4b29acbdb874e3a363a6d5f2e"
CHECKPOINT_TIMESTEPS = (1.0, 0.9937, 0.9875, 0.9812, 0.975, 0.9094, 0.725, 0.4219)
DECODE_TIMESTEP = 0.05
DECODE_NOISE_SCALE = 0.025


def checkpoint_timesteps(steps=8):
    if steps not in (4, 8):
        raise ValueError(
            "Use 8 checkpoint steps (recommended), or 4 for an exploratory subset"
        )
    # Eight is the full supported schedule; four is a subset, not a quality baseline.
    return list(CHECKPOINT_TIMESTEPS if steps == 8 else (1.0, 0.975, 0.725, 0.4219))
