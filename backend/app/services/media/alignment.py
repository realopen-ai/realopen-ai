"""Managed subtitle aligner: private runtime, bounded workers, native-host bridge."""

import asyncio
import base64
from contextlib import aclosing, suppress
import json
import logging
import os
from pathlib import Path
import platform
import signal
import sys

import httpx
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from app.config import settings
from app.services.dependencies.pip_persistence import runtime_tag
from app.services.images import diffusion
from app.services.media.alignment_catalog import (
    FILES,
    LANGUAGES,
    MAX_BODY,
    MAX_PCM,
    MAX_TEXT,
    MODEL,
    REVISION,
)

logger = logging.getLogger(__name__)
HERE = Path(__file__).parent
REQUIREMENTS = HERE / "alignment-requirements.txt"


class Segment(BaseModel):
    model_config = ConfigDict(extra="forbid")
    audio: str = Field(min_length=4, max_length=MAX_PCM * 4 // 3)
    text: str = Field(min_length=1, max_length=MAX_TEXT)


class AlignmentRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    language: str
    segments: list[Segment] = Field(min_length=1, max_length=100)

    @field_validator("language")
    @classmethod
    def supported(cls, value):
        if value not in LANGUAGES:
            raise ValueError("Choose a supported alignment language")
        return value

    @model_validator(mode="after")
    def bounded_audio(self):
        size = 0
        for segment in self.segments:
            try:
                data = base64.b64decode(segment.audio, validate=True)
            except ValueError:
                raise ValueError("Invalid alignment audio") from None
            if not data or len(data) % 2 or not segment.text.strip():
                raise ValueError("Invalid alignment input")
            size += len(data)
        if size > MAX_PCM or sum(len(s.text) for s in self.segments) > 100_000:
            raise ValueError("Alignment batches must fit within thirty seconds")
        return self


def root():
    return settings.get_data_dir() / "subtitle-alignment" / runtime_tag()


def installed():
    try:
        manifest = json.loads((root() / "installed.json").read_text())
        files = manifest["files"]
        return (
            (root() / "runtime/bin/python").is_file()
            and (root() / ".runtime-ready").read_text() == REQUIREMENTS.read_text()
            and manifest["revision"] == REVISION
            and manifest["model"] == MODEL
            and set(files) == FILES
            and all(
                not (root() / "models" / name).is_symlink()
                and (root() / "models" / name).stat().st_size == size
                for name, size in files.items()
            )
        )
    except (OSError, ValueError, KeyError, TypeError):
        return False


def local_status():
    eligible = platform.system() == "Darwin" and platform.machine() == "arm64"
    if eligible:
        eligible = os.sysconf("SC_PHYS_PAGES") * os.sysconf("SC_PAGE_SIZE") >= 15 * 1024**3
    return {
        "eligible": eligible,
        "installed": installed(),
        "model": MODEL,
        "languages": list(LANGUAGES),
        "reason": ""
        if eligible
        else "Word alignment requires Apple Silicon with at least 16 GB memory.",
    }


async def status():
    if not diffusion.host_url():
        return await asyncio.to_thread(local_status)
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            response = await client.get(diffusion.host_url() + "/v1/subtitle-alignment/status")
            response.raise_for_status()
            value = response.json()
            if not isinstance(value, dict):
                raise ValueError("Invalid alignment status")
            return {
                "eligible": value.get("eligible") is True,
                "installed": value.get("installed") is True,
                "model": MODEL,
                "languages": list(LANGUAGES),
                "reason": ""
                if value.get("eligible") is True
                else "Word alignment requires a compatible Apple Silicon host runtime.",
            }
    except (httpx.HTTPError, ValueError, TypeError):
        return {
            "eligible": False,
            "installed": False,
            "model": MODEL,
            "languages": list(LANGUAGES),
            "reason": "Subtitle alignment host is unavailable. Restart or update the native host.",
        }


async def process(command, payload=None, *, timeout=300):
    """Kill the entire private worker before releasing its hardware lock."""
    child = None
    directory = settings.get_data_dir() / "logs"
    directory.mkdir(parents=True, exist_ok=True)
    env = {**os.environ, "PYTHONNOUSERSITE": "1", "PYTHONUNBUFFERED": "1"}
    env.pop("PYTHONPATH", None)
    env.pop("VIRTUAL_ENV", None)
    with (directory / "subtitle-alignment.log").open("ab") as log:
        try:
            child = await asyncio.create_subprocess_exec(
                *map(str, command),
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=log,
                env=env,
                start_new_session=True,
                limit=MAX_BODY,
            )
            async with asyncio.timeout(timeout):
                if payload is not None:
                    child.stdin.write((json.dumps(payload) + "\n").encode())
                    await child.stdin.drain()
                child.stdin.close()
                while line := await child.stdout.readline():
                    try:
                        value = json.loads(line)
                    except (ValueError, UnicodeError):
                        log.write(line)
                        continue
                    if isinstance(value, dict):
                        yield value
                if await child.wait():
                    raise RuntimeError(
                        "Subtitle alignment worker failed. Check the native runtime log."
                    )
        except TimeoutError:
            raise RuntimeError("Subtitle alignment worker timed out.") from None
        finally:
            if child is not None:
                with suppress(ProcessLookupError):
                    os.killpg(child.pid, signal.SIGKILL)
                if child.returncode is None:
                    await child.wait()


async def local_events(operation, **payload):
    if not local_status()["eligible"]:
        raise ValueError("Word alignment requires a compatible Apple Silicon host.")
    if operation not in {"install", "align"}:
        raise ValueError("Invalid alignment operation")
    if operation == "align":
        payload = AlignmentRequest.model_validate(payload).model_dump()
        if not installed():
            raise ValueError("Install the subtitle alignment model first.")
    yield {"event": "status", "message": "Waiting for subtitle alignment runtime"}
    lock = await diffusion._lock()
    try:
        python = root() / "runtime/bin/python"
        if operation == "install":
            root().mkdir(parents=True, exist_ok=True)
            (root() / ".runtime-ready").unlink(missing_ok=True)
            yield {"event": "status", "message": "Installing subtitle alignment runtime"}
            commands = []
            if not python.is_file():
                commands.append([sys.executable, "-m", "venv", root() / "runtime"])
            commands.extend(
                [
                    [python, "-m", "pip", "install", "--upgrade", "pip"],
                    [python, "-m", "pip", "install", "-r", REQUIREMENTS],
                ]
            )
            for command in commands:
                async with aclosing(process(command, timeout=1800)) as stream:
                    async for event in stream:
                        yield event
        request = {**payload, "operation": operation, "root": str(root())}
        if operation == "install":
            request["reuse"] = str(
                settings.get_data_dir()
                / "experiments/qwen3-forced-aligner/models/qwen3-aligner-8bit"
            )
        done = False
        async with aclosing(
            process(
                [python, "-I", HERE / "alignment_worker.py"],
                request,
                timeout=1800 if operation == "install" else 300,
            )
        ) as stream:
            async for event in stream:
                if event.get("event") == "error":
                    raise RuntimeError("Subtitle alignment failed. Check the native runtime log.")
                if event.get("event") == "done":
                    done = True
                else:
                    yield event
        if not done:
            raise RuntimeError("Subtitle alignment returned no result.")
        if operation == "install":
            (root() / ".runtime-ready").write_text(REQUIREMENTS.read_text())
        yield {"event": "done"}
    finally:
        lock.release()


async def events(operation, **payload):
    if not diffusion.host_url():
        async with aclosing(local_events(operation, **payload)) as stream:
            async for event in stream:
                yield event
        return
    async with httpx.AsyncClient(timeout=httpx.Timeout(1800, connect=10)) as client:
        async with client.stream(
            "POST", diffusion.host_url() + "/v1/subtitle-alignment/" + operation, json=payload
        ) as response:
            response.raise_for_status()
            buffer = bytearray()
            async for chunk in response.aiter_bytes():
                buffer.extend(chunk)
                if len(buffer) > MAX_BODY:
                    raise RuntimeError("Alignment response is too large")
                while b"\n" in buffer:
                    line, _, rest = buffer.partition(b"\n")
                    buffer = bytearray(rest)
                    if line:
                        event = json.loads(line)
                        if not isinstance(event, dict):
                            raise ValueError("Invalid alignment response")
                        yield event
            if buffer.strip():
                raise RuntimeError("Truncated alignment response")


async def align(segments, language):
    payload = AlignmentRequest(language=language, segments=segments).model_dump()
    results = [None] * len(segments)
    done = False
    seen = set()
    async with aclosing(events("align", **payload)) as stream:
        async for event in stream:
            kind = event.get("event")
            if kind == "error":
                raise RuntimeError("Subtitle alignment failed")
            if kind in {"aligned", "segment_error"}:
                index = event.get("index")
                if type(index) is not int or not 0 <= index < len(results) or index in seen:
                    raise ValueError("Invalid alignment response")
                seen.add(index)
                if kind == "aligned":
                    results[index] = event.get("words")
            done |= kind == "done"
    if not done or len(seen) != len(results):
        raise RuntimeError("Incomplete alignment response")
    return results
