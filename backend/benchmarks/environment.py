"""Process isolation. Must run before anything imports ``app``."""

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RESULTS = Path(__file__).resolve().parent / "results"


def configured_profile(env_file=ROOT / ".env"):
    """Read only the hardware profile; other local settings must not change results."""
    if profile := os.environ.get("HARDWARE_PROFILE"):
        return profile
    try:
        lines = env_file.read_text(encoding="utf-8").splitlines()
    except FileNotFoundError:
        return None
    for line in lines:
        key, _, value = line.partition("=")
        if key.strip() == "HARDWARE_PROFILE":
            return value.strip().strip("\"'") or None
    return None


def prepare(profile, ollama_url, scratch):
    """Point the application at disposable state and an unusable database."""
    if "app.config" in sys.modules:
        raise RuntimeError("Prepare the benchmark environment before importing the app")
    for name in list(os.environ):
        if name.startswith(("AGENT_", "CONTEXT_")):
            del os.environ[name]
    os.environ.update(
        HARDWARE_PROFILE=profile,
        OLLAMA_BASE_URL=ollama_url,
        DATABASE_URL="postgresql+asyncpg://benchmark:benchmark@127.0.0.1:1/benchmark",
        REALOPEN_DATA_DIR=str(Path(scratch) / "data"),
        REALOPEN_STATE_DIR=str(Path(scratch) / "state"),
        DEBUG="false",
    )
