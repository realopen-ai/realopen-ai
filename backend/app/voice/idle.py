"""Give the memory of the speech models back when nobody speaks or listens.

They take one to several gigabytes, which the chat model or another program can
use. The next recording or reading loads them again from the disk.
"""

from __future__ import annotations

import asyncio
import gc
import logging
import sys
import time
import weakref
from typing import Any

from app.config import settings

logger = logging.getLogger(__name__)

_CHECK_SECONDS = 60
_engines: "weakref.WeakSet[Any]" = weakref.WeakSet()
_last_use = 0.0


def register(engine: Any) -> None:
    """An engine offers `in_use()` and `unload()`, which is True if it held a model."""
    _engines.add(engine)


def used() -> None:
    global _last_use
    _last_use = time.monotonic()


def release_idle() -> bool:
    """Unload the models that were not used for a while. True when some were."""
    # Runs without an await, so no engine can start in between.
    engines = list(_engines)
    if any(engine.in_use() for engine in engines):
        used()
        return False
    if time.monotonic() - _last_use < settings.VOICE_UNLOAD_IDLE_SEC:
        return False
    if not any([engine.unload() for engine in engines]):
        return False
    gc.collect()
    _empty_caches()
    logger.info("The speech models were not used for a while and left the memory")
    return True


def _empty_caches() -> None:
    """MLX and PyTorch keep freed memory for themselves otherwise."""
    try:
        if mlx := sys.modules.get("mlx.core"):
            mlx.clear_cache()
        if (torch := sys.modules.get("torch")) and torch.cuda.is_available():
            torch.cuda.empty_cache()
    except Exception:
        logger.debug("Could not empty the cache of the speech models", exc_info=True)


async def monitor() -> None:
    if settings.VOICE_UNLOAD_IDLE_SEC <= 0:
        return
    while True:
        await asyncio.sleep(_CHECK_SECONDS)
        try:
            release_idle()
        except Exception:
            logger.exception("Could not unload the speech models")
