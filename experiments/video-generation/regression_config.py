"""Explicit controls for an image-to-video regression experiment, not production modes."""

REGRESSION_PROFILE = "ltx-regression-isolation-v1"
ARMS = {
    "legacy-baseline": {"rope": "legacy", "sampler": "legacy-shifted", "steps": 4},
    "rope-only": {"rope": "reference", "sampler": "legacy-shifted", "steps": 4},
    "schedule-only": {"rope": "legacy", "sampler": "checkpoint", "steps": 8},
    "rope-and-schedule": {"rope": "reference", "sampler": "checkpoint", "steps": 8},
    "v3-control": {"rope": "reference", "sampler": "checkpoint", "steps": 8},
}
