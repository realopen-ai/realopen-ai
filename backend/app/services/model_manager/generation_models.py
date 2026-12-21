"""Read-only inventory for the existing managed Studio model installers."""

import asyncio
import logging

from app.config import settings
from app.services.images import diffusion, generation as image_gen
from app.services.video import runtime as video_runtime
from app.services.video.inference.catalog import MODELS, PROFILES, backend

logger = logging.getLogger(__name__)


async def inventory():
    profile = settings.HARDWARE_PROFILE
    image_status, video_status = await asyncio.gather(
        image_gen.catalogue(profile), video_runtime.status(), return_exceptions=True
    )
    groups = []
    for kind, status in (("image", image_status), ("video", video_status)):
        module = kind + "_generation"
        enabled = settings.is_module_enabled(module)
        error = None
        if isinstance(status, BaseException):
            logger.warning("Cannot read %s generation inventory: %s", kind, type(status).__name__)
            error = "The generation runtime could not be reached. Refresh after restarting it."
            status = [] if kind == "image" else {}
        rows = []
        if kind == "image":
            curated = diffusion.specifications(profile)
            defaults = diffusion.setup_entries(profile)
            default = defaults[0]["id"] if defaults else None
            entries = {entry["id"]: entry for entry in status if entry.get("backend") != "ollama"}
            labels = {entry["id"]: entry.get("description", entry["id"]) for entry in defaults}
            for ident in curated:
                entries.setdefault(
                    ident,
                    {
                        "id": ident,
                        "title": labels.get(ident, ident.split(":", 1)[1]),
                        "backend": "mlx" if ident.startswith("mflux:") else "diffusers",
                        "installed": False,
                        "available": False,
                    },
                )
            for ident, entry in entries.items():
                installed = entry.get("installed") is True
                available = entry.get("available") is True
                rows.append(
                    {
                        "id": ident,
                        "title": entry["title"],
                        "backend": entry["backend"],
                        "installed": installed,
                        "available": enabled and available,
                        "default": ident == default,
                        "eligible": not bool(error),
                        "can_install": ident in curated and not installed and not error,
                        "precision": "Q8" if ident.startswith("mflux:") else "FP16",
                        "steps": curated.get(ident, {}).get("steps"),
                        "reason": error or entry.get("unavailable_reason") or "",
                    }
                )
        else:
            entries = {entry["id"]: entry for entry in status.get("models", [])}
            candidates = PROFILES.get(profile, ())
            if candidates and not entries and not error:
                error = "The video runtime could not be reached. Refresh after restarting it."
            for index, ident in enumerate(candidates):
                spec = MODELS[ident]
                entry = entries.get(ident, {})
                eligible = entry.get("eligible") is True
                installed = entry.get("installed") is True
                rows.append(
                    {
                        "id": ident,
                        "title": spec["label"],
                        "backend": backend(profile),
                        "installed": installed,
                        "available": enabled and eligible and installed,
                        "default": index == 0,
                        "eligible": eligible,
                        "can_install": eligible and not installed,
                        "precision": entry.get(
                            "precision", "INT8" if backend(profile) == "cuda" else "Q8"
                        ),
                        "steps": spec["steps"],
                        "reason": entry.get("reason") or error or "",
                        "evidence": entry.get("evidence", "public"),
                    }
                )
        groups.append(
            {"kind": kind, "module": module, "enabled": enabled, "error": error, "models": rows}
        )
    return {"groups": groups}
