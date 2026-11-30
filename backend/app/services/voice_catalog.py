"""Shared voice names, cached readiness and safe custom-voice metadata operations."""

import json
import os
import re
import tempfile
from pathlib import Path

from app.config import settings
from app.voice.hf_cache import repo_cache_dir

BUILTINS = (
    "alba",
    "anna",
    "azelma",
    "bill_boerst",
    "caro_davy",
    "charles",
    "cosette",
    "eponine",
    "eve",
    "fantine",
    "george",
    "jane",
    "jean",
    "javert",
    "marius",
    "mary",
    "michael",
    "paul",
    "peter_yearsley",
    "stuart_bell",
    "vera",
)


def custom_root():
    return settings.get_data_dir() / "voice-voices"


def validate_custom_id(ident):
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,119}", ident):
        raise ValueError("Invalid custom voice")


def custom_path(ident, suffix):
    validate_custom_id(ident)
    if suffix not in (".json", ".wav", ".safetensors"):
        raise ValueError("Invalid custom voice")
    root = custom_root().resolve()
    # Select a directory entry; never construct a filesystem path from request data.
    if root.is_dir():
        for path in root.iterdir():
            if path.name != ident + suffix:
                continue
            if path.is_symlink() or not path.is_file():
                raise ValueError("Invalid custom voice")
            return path
    raise FileNotFoundError("Custom voice not found")


def custom_voices():
    if not custom_root().exists():
        return []
    voices = []
    for path in sorted(custom_root().glob("*.json")):
        try:
            voice = json.loads(custom_path(path.stem, ".json").read_text(encoding="utf-8"))
            if voice["id"] != path.stem or voice["voice"] != "custom:" + path.stem:
                continue
            if not isinstance(voice["name"], str):
                continue
            if custom_path(path.stem, ".safetensors").is_file():
                voices.append({"id": voice["id"], "name": voice["name"], "voice": voice["voice"]})
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return voices


def catalog(language=None):
    language = str(language or "english")
    if not re.fullmatch(r"[a-zA-Z0-9_-]+", language):
        raise ValueError("Invalid speech language")
    snapshots = repo_cache_dir("kyutai/pocket-tts-without-voice-cloning") / "snapshots"
    voices = []
    for name in BUILTINS:
        cached = any(
            path.is_file() and path.stat().st_size > 0
            for path in snapshots.glob(f"*/languages/{language}/embeddings/{name}.safetensors")
        )
        voices.append(
            {
                "id": name,
                "voice": name,
                "name": name.replace("_", " ").title(),
                "custom": False,
                "status": "ready" if cached else "needs_preparation",
            }
        )
    voices.extend({**voice, "custom": True, "status": "ready"} for voice in custom_voices())
    return voices


def rename(ident, name):
    name = " ".join(name.split())
    if not name or len(name) > 80:
        raise ValueError("Enter a voice name of 1–80 characters.")
    path = custom_path(ident, ".json")
    if not custom_path(ident, ".safetensors").is_file():
        raise FileNotFoundError("Custom voice not found")
    current = json.loads(path.read_text(encoding="utf-8"))
    if current.get("id") != ident or current.get("voice") != "custom:" + ident:
        raise ValueError("Invalid custom voice")
    current["name"] = name
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=custom_root(), prefix=".voice-", delete=False
        ) as out:
            temporary = Path(out.name)
            json.dump(current, out)
        os.replace(temporary, path)
    finally:
        if temporary:
            temporary.unlink(missing_ok=True)
    return current


def delete(ident):
    paths = [custom_path(ident, ".json")]
    for suffix in (".wav", ".safetensors"):
        try:
            paths.append(custom_path(ident, suffix))
        except FileNotFoundError:
            continue
    for path in paths:
        path.unlink(missing_ok=True)
