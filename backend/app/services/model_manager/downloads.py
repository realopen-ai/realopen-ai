"""Streaming, resumable, revision-pinned downloads into the shared model cache."""

import asyncio
import hashlib
import re
import shutil
from contextlib import aclosing
from urllib.parse import quote, urlsplit

import httpx

from app.config import settings
from app.services.safe_paths import confined_path
from .types import ModelManagerError


# Waits before a lost connection is tried again. Any progress starts them anew.
RETRY_DELAYS = (2, 5, 15, 30, 60)


def cache_root(model):
    # IDs and revisions have already been validated by the source adapter.
    key = hashlib.sha256(
        f"{model.catalog}:{model.id}:{model.revision}".encode()
    ).hexdigest()
    root = settings.get_data_dir() / "models" / "catalog" / key
    root.mkdir(parents=True, exist_ok=True)
    return root


def checksum(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _download_host(url):
    parsed = urlsplit(url)
    host = parsed.hostname or ""
    if (
        parsed.scheme != "https"
        or parsed.username
        or parsed.password
        or parsed.port not in {None, 443}
        or not any(
            host == suffix or host.endswith("." + suffix)
            for suffix in ("huggingface.co", "hf.co", "xethub.hf.co")
        )
    ):
        raise ModelManagerError("The model download redirected to an unsupported host.")


async def _response(client, url, offset):
    for _ in range(8):
        _download_host(url)
        request = client.build_request(
            "GET", url, headers={"Range": f"bytes={offset}-"} if offset else {}
        )
        response = await client.send(request, stream=True)
        if response.is_redirect:
            destination = response.headers.get("location", "")
            await response.aclose()
            url = str(httpx.URL(url).join(destination))
            continue
        if response.status_code in {401, 403}:
            await response.aclose()
            raise ModelManagerError(
                "Download requires access approval or authentication on Hugging Face."
            )
        try:
            response.raise_for_status()
        except httpx.HTTPError:
            await response.aclose()
            raise
        return response
    raise ModelManagerError("Too many redirects while downloading the model.")


def _saved_bytes(root, files):
    """What earlier attempts already left on the disk."""
    saved = 0
    for item in files:
        for path in (item.path, item.path + ".part"):
            path = confined_path(root, path)
            if path.is_file():
                saved += min(path.stat().st_size, item.size)
                break
    return saved


def remove_files(model, variant):
    """Delete the downloaded copy once a runtime holds its own."""
    root = cache_root(model)
    for item in variant.files:
        confined_path(root, item.path).unlink(missing_ok=True)


async def _fetch(client, url, item, partial):
    """Append the missing part of one file; yields its size so far."""
    offset = partial.stat().st_size if partial.exists() else 0
    if offset == item.size and partial.exists():
        return
    response = await _response(client, url, offset)
    try:
        if response.status_code == 206:
            content_range = response.headers.get("content-range", "")
            match = re.fullmatch(r"bytes (\d+)-(\d+)/(\d+)", content_range)
            if not match or int(match[1]) != offset or int(match[3]) != item.size:
                raise ModelManagerError("Invalid resume response. Retry the model download.")
        elif offset:
            offset = 0  # Server ignored Range: restart, never append a full file.
        with partial.open("ab" if offset else "wb") as stream:
            async for chunk in response.aiter_bytes(1024 * 1024):
                offset += len(chunk)
                if offset > item.size:
                    raise ModelManagerError("The downloaded file exceeds its catalog size.")
                await asyncio.to_thread(stream.write, chunk)
                yield offset
    finally:
        await response.aclose()


def _temporary(exc):
    if isinstance(exc, httpx.HTTPStatusError):
        return exc.response.status_code == 429 or exc.response.status_code >= 500
    return isinstance(exc, httpx.TransportError)


async def download_files(model, variant):
    root = cache_root(model)
    required = variant.size or sum(f.size for f in variant.files)
    missing = max(0, required - await asyncio.to_thread(_saved_bytes, root, variant.files))
    # Keep room for Ollama's blob import as well as the source cache. Ollama may
    # use another disk; its adapter must still report import-side disk failures.
    if shutil.disk_usage(root).free < missing + required + 256 * 1024 * 1024:
        raise ModelManagerError(
            "Not enough free space for the model cache and runtime import. Free disk space and retry."
        )
    completed = 0
    paths = {}
    async with httpx.AsyncClient(
        timeout=httpx.Timeout(60, connect=15), follow_redirects=False
    ) as client:
        for item in variant.files:
            path = confined_path(root, item.path)
            path.parent.mkdir(parents=True, exist_ok=True)
            valid = path.is_file() and path.stat().st_size == item.size
            if valid and item.sha256:
                valid = await asyncio.to_thread(checksum, path) == item.sha256
            if valid:
                paths[item.path] = str(path)
                completed += item.size
                yield {
                    "stage": "downloading",
                    "message": f"Using cached {item.path}",
                    "completed": completed,
                    "total": required,
                }
                continue
            partial = confined_path(root, item.path + ".part")
            if partial.exists() and partial.stat().st_size > item.size:
                partial.unlink()
            url = f"https://huggingface.co/{quote(model.id, safe='/')}/resolve/{model.revision}/{quote(item.path, safe='/')}"
            attempt = 0
            while True:
                try:
                    async with aclosing(_fetch(client, url, item, partial)) as fetched:
                        async for offset in fetched:
                            attempt = 0
                            yield {
                                "stage": "downloading",
                                "message": f"Downloading {item.path}",
                                "completed": completed + offset,
                                "total": required,
                            }
                    break
                except httpx.HTTPError as exc:
                    if not _temporary(exc):
                        raise
                    if attempt == len(RETRY_DELAYS):
                        raise ModelManagerError(
                            "The connection was interrupted. Retry to resume the saved download."
                        ) from exc
                    await asyncio.sleep(RETRY_DELAYS[attempt])
                    attempt += 1
            if partial.stat().st_size != item.size:
                raise ModelManagerError(
                    "The downloaded file is incomplete. Retry to resume it."
                )
            if (
                item.sha256
                and await asyncio.to_thread(checksum, partial) != item.sha256
            ):
                partial.unlink()
                raise ModelManagerError(
                    "Model checksum verification failed. Retry to download a fresh copy."
                )
            partial.replace(path)
            completed += item.size
            paths[item.path] = str(path)
            yield {
                "stage": "downloading",
                "message": f"Downloaded {item.path}",
                "completed": completed,
                "total": required,
            }
    yield {"files": paths}
