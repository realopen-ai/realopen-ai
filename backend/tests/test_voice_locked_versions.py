"""The app's own packages win over the speech packages, so they must fit them."""

import re
import tomllib
from pathlib import Path

from packaging.requirements import Requirement

BACKEND = Path(__file__).resolve().parents[1]
# What transformers 4.57.6 checks when speech recognition loads it.
TRANSFORMERS = "4.57.6"
CHECKED = ("tokenizers>=0.22.0,<=0.23.0", "huggingface-hub>=0.34.0,<1.0")


def test_locked_packages_work_with_speech_recognition():
    constraints = (BACKEND / "app/services/dependencies/voice-runtime-constraints.txt").read_text()
    assert re.search(rf"^transformers=={re.escape(TRANSFORMERS)}$", constraints, re.M), (
        "Transformers changed: update the versions it checks here and in pyproject.toml"
    )
    lock = tomllib.loads((BACKEND / "poetry.lock").read_text())
    locked = {package["name"]: package["version"] for package in lock["package"]}
    for requirement in map(Requirement, CHECKED):
        assert requirement.specifier.contains(locked[requirement.name]), requirement
