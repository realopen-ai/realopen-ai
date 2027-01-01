#!/usr/bin/env python3
"""Loopback-only host services for voice acceleration and coding sandboxes."""

from __future__ import annotations

import asyncio
import base64
import contextlib
import json
import logging
import re
import sys
import threading
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))

from app.services.dependencies.pip_persistence import activate_persistent_site_packages  # noqa: E402

activate_persistent_site_packages()

# noqa: E402 — FastAPI imports must come after pip_persistence activation #
from fastapi import (  # noqa: E402
    FastAPI,
    HTTPException,
    Request,
    WebSocket,
    WebSocketDisconnect,
)
from fastapi.responses import JSONResponse, StreamingResponse  # noqa: E402
import httpx  # noqa: E402
from pydantic import BaseModel, Field  # noqa: E402

from app.config import settings  # noqa: E402
from app.core.same_site import SameSiteMiddleware  # noqa: E402
from app.voice.asr import create_asr_engine  # noqa: E402
from app.voice.tts import create_tts_engine  # noqa: E402
from app.voice.hf_cache import online_hub  # noqa: E402
from app.voice import idle as speech_idle  # noqa: E402
from app.services.voice import catalog as voice_catalog  # noqa: E402
from sandbox_runtime import (  # noqa: E402
    PREVIEW_PORTS,
    DockerGone,
    FileConflictError,
    SandboxRuntime,
    SandboxSpec,
)
from network_access import NetworkAccess  # noqa: E402
from search_runtime import SearchRuntime  # noqa: E402
from native.services import NativeSearchRuntime  # noqa: E402
from app.services.model_manager.jobs import ModelJobs  # noqa: E402
from app.services.model_manager.host_api import model_host_router  # noqa: E402
from app.services.images.diffusion_host import router as diffusion_router  # noqa: E402
from app.services.video.host import router as video_router  # noqa: E402
from app.services.media.alignment_host import router as alignment_router  # noqa: E402

logger = logging.getLogger(__name__)

cfg = settings.get_voice_config()
# This process is the native endpoint; never select the remote adapters even
# if VOICE_RUNTIME_URL is exported in the caller's shell or root .env.
settings.VOICE_RUNTIME_URL = ""
asr = create_asr_engine(cfg.asr)
tts = create_tts_engine(cfg.tts)
tts_engines = {str(cfg.tts.voice or "mary"): tts}
asr_lock = asyncio.Lock()
voice_lock = asyncio.Lock()
CUSTOM_DIR = settings.get_data_dir() / "voice-voices"
CUSTOM_DIR.mkdir(parents=True, exist_ok=True)


@contextlib.asynccontextmanager
async def lifespan(_app: FastAPI):
    await model_jobs.start()
    unloading = asyncio.create_task(speech_idle.monitor())
    try:
        yield
    finally:
        unloading.cancel()
        await model_jobs.close()
        close = getattr(search_runtime, "close", None)
        if close is not None:
            await asyncio.to_thread(close)


model_jobs = ModelJobs()
app = FastAPI(title="RealOpen Host Runtime", lifespan=lifespan)
# Only the backend calls this server, but every website open in the browser can
# reach it as well, and could open a sandbox terminal.
app.add_middleware(SameSiteMiddleware)
app.include_router(model_host_router(model_jobs))
app.include_router(diffusion_router)
app.include_router(video_router)
app.include_router(alignment_router)


@app.exception_handler(DockerGone)
async def docker_gone(_request: Request, _exc: DockerGone) -> JSONResponse:
    """Docker ended after the first use: say the same as when it never ran."""
    return JSONResponse({"detail": "Docker does not answer"}, 503)


sandbox_runtime = None
search_runtime = (
    NativeSearchRuntime() if settings.REALOPEN_RUNTIME == "native" else SearchRuntime()
)
network_access = NetworkAccess()
direct_preview_specs: dict[int, SandboxSpec] = {}


def _sandboxes() -> SandboxRuntime:
    global sandbox_runtime
    if sandbox_runtime is None:
        try:
            sandbox_runtime = SandboxRuntime()
        except Exception as exc:
            raise HTTPException(503, str(exc)) from exc
    return sandbox_runtime


class SpeechRequest(BaseModel):
    text: str
    voice: str | None = None


class SearchServicesPayload(BaseModel):
    model_config = {"extra": "forbid", "strict": True}
    searxng: bool
    degoog: bool


@app.post("/v1/search-services/reconcile")
async def reconcile_search_services(payload: SearchServicesPayload) -> dict:
    return await asyncio.to_thread(search_runtime.reconcile, payload.model_dump())


class NetworkAccessPayload(BaseModel):
    model_config = {"extra": "forbid", "strict": True}
    open: bool


@app.get("/v1/network-access")
async def network_access_status() -> dict:
    return await asyncio.to_thread(network_access.status)


@app.post("/v1/network-access", status_code=202)
async def change_network_access(payload: NetworkAccessPayload) -> dict:
    network_access.change_soon(payload.open)
    return {"changing": True}


class VoiceRequest(BaseModel):
    voice: str = Field(min_length=1, max_length=160)


class SandboxPayload(BaseModel):
    sandbox_id: str
    volume_name: str
    container_name: str
    image: str = "realopenai-sandbox:latest"
    cpu_limit: float = 2.0
    memory_limit_mb: int = 2048
    preview_commands: dict[str, str] = Field(default_factory=dict)

    def spec(self) -> SandboxSpec:
        return SandboxSpec(
            sandbox_id=self.sandbox_id,
            volume_name=self.volume_name,
            container_name=self.container_name,
            image=self.image,
            cpu_limit=self.cpu_limit,
            memory_limit_mb=self.memory_limit_mb,
            preview_commands={
                int(port): command
                for port, command in self.preview_commands.items()
                if str(port).isdigit()
                and int(port) in PREVIEW_PORTS
                and isinstance(command, str)
                and 0 < len(command) <= 32_000
            },
        )


class SandboxExecPayload(SandboxPayload):
    command: str
    timeout: int = 120
    command_id: str = "command"


class SandboxFilePayload(SandboxPayload):
    path: str
    content: str | None = None
    content_base64: str | None = None
    expected_sha256: str | None = None


def _custom_voices() -> list[dict]:
    return voice_catalog.custom_voices()


def _voice_source(voice: str) -> str:
    if voice.startswith("custom:"):
        ident = voice.removeprefix("custom:")
        try:
            path = voice_catalog.custom_path(ident, ".safetensors")
        except (ValueError, FileNotFoundError) as exc:
            raise HTTPException(404, "Custom voice not found") from exc
        if not path.is_file():
            raise HTTPException(404, "Custom voice not found")
        return str(path)
    if voice not in voice_catalog.BUILTINS:
        raise HTTPException(422, "Choose an available voice.")
    return voice


def _tts_for_voice(voice: str):
    source = _voice_source(voice)
    engine = tts_engines.get(source)
    if engine is None:
        values = (
            cfg.tts.model_dump() if hasattr(cfg.tts, "model_dump") else vars(cfg.tts)
        )
        spec = SimpleNamespace(**{**values, "voice": source})
        engine = create_tts_engine(spec)
        tts_engines[source] = engine
    return engine


def _ping_docker() -> bool:
    try:
        return _sandboxes().ping()
    except Exception:
        # Docker is optional: a stopped/unreachable daemon disables sandboxing
        # but must not make the shared voice runtime fail its health check.
        return False


docker_ping: asyncio.Task | None = None


async def _docker_ready() -> bool:
    """Ask Docker, but not for long: while it quits it accepts calls and never answers."""
    global docker_ping
    if docker_ping is None or docker_ping.done():
        docker_ping = asyncio.create_task(asyncio.to_thread(_ping_docker))
    done, _ = await asyncio.wait({docker_ping}, timeout=2)
    return bool(done) and docker_ping.result()


@app.get("/health")
async def health() -> dict:
    docker_ready = await _docker_ready()
    return {
        "ready": True,
        "asr": asr.status(),
        "tts": tts.status(),
        "docker": docker_ready,
        "runtime": settings.REALOPEN_RUNTIME,
    }


@app.get("/v1/sandboxes/running")
async def sandboxes_running() -> dict:
    if not await _docker_ready():
        raise HTTPException(503, "Docker does not answer")
    return {"running": await asyncio.to_thread(_sandboxes().running)}


@app.post("/v1/sandboxes/create")
async def sandbox_create(payload: SandboxPayload) -> dict:
    return await asyncio.to_thread(_sandboxes().create, payload.spec())


@app.post("/v1/sandboxes/start")
async def sandbox_start(payload: SandboxPayload) -> dict:
    return await asyncio.to_thread(_sandboxes().start, payload.spec())


@app.post("/v1/sandboxes/stop")
async def sandbox_stop(payload: SandboxPayload) -> dict:
    return await asyncio.to_thread(_sandboxes().stop, payload.spec())


@app.post("/v1/sandboxes/restart")
async def sandbox_restart(payload: SandboxPayload) -> dict:
    return await asyncio.to_thread(_sandboxes().restart, payload.spec())


@app.post("/v1/sandboxes/delete")
async def sandbox_delete(payload: SandboxPayload) -> dict:
    await asyncio.to_thread(_sandboxes().delete, payload.spec())
    return {"deleted": True}


@app.post("/v1/sandboxes/status")
async def sandbox_status(payload: SandboxPayload) -> dict:
    return await asyncio.to_thread(_sandboxes().status, payload.spec())


@app.post("/v1/sandboxes/exec")
async def sandbox_exec(payload: SandboxExecPayload) -> dict:
    return await asyncio.to_thread(
        _sandboxes().exec,
        payload.spec(),
        payload.command,
        payload.timeout,
        payload.command_id,
    )


@app.post("/v1/sandboxes/exec/detached")
async def sandbox_exec_detached(payload: SandboxExecPayload) -> dict:
    result = await asyncio.to_thread(
        _sandboxes().exec_detached,
        payload.spec(),
        payload.command,
        payload.command_id,
    )
    match = re.fullmatch(r"preview-(6767|6969)", payload.command_id)
    if match:
        direct_preview_specs[int(match.group(1))] = payload.spec()
    return result


@app.api_route(
    "/v1/sandboxes/preview/{sandbox_id}/{port}/{path:path}",
    methods=["GET", "HEAD"],
)
async def sandbox_preview(sandbox_id: str, port: int, path: str, request: Request):
    spec = SandboxPayload(
        sandbox_id=sandbox_id,
        volume_name=request.query_params["volume_name"],
        container_name=request.query_params["container_name"],
        image=request.query_params.get("image", "realopenai-sandbox:latest"),
    ).spec()
    if port in (6767, 6969):
        direct_preview_specs[port] = spec
    target = await asyncio.to_thread(_sandboxes().preview_target, spec, port)
    url = f"{target}/{path}"
    async with httpx.AsyncClient(follow_redirects=True, timeout=30) as client:
        response = await client.request(
            request.method,
            url,
            params={
                key: value
                for key, value in request.query_params.multi_items()
                if key not in {"volume_name", "container_name", "image"}
            },
        )
    headers = {
        key: value
        for key, value in response.headers.items()
        if key.lower() in {"content-type", "cache-control", "etag", "last-modified"}
    }
    return StreamingResponse(iter([response.content]), response.status_code, headers)


def _direct_preview_app(port: int) -> FastAPI:
    """Stable localhost gateway for the most recently started service."""
    direct = FastAPI(title=f"RealOpen Sandbox Preview {port}")

    @direct.api_route(
        "/{path:path}",
        methods=["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    )
    async def proxy(path: str, request: Request):
        spec = direct_preview_specs.get(port)
        if spec is None:
            raise HTTPException(503, f"No sandbox service is running on port {port}")
        target = await asyncio.to_thread(_sandboxes().preview_target, spec, port)
        headers = {
            key: value
            for key, value in request.headers.items()
            if key.lower() not in {"host", "content-length", "connection"}
        }
        async with httpx.AsyncClient(follow_redirects=True, timeout=30) as client:
            response = await client.request(
                request.method,
                f"{target}/{path}",
                params=request.query_params,
                headers=headers,
                content=await request.body(),
            )
        forwarded_headers = {
            key: value
            for key, value in response.headers.items()
            if key.lower()
            in {"content-type", "cache-control", "etag", "last-modified", "location"}
        }
        forwarded = StreamingResponse(
            iter([response.content]), response.status_code, forwarded_headers
        )
        for cookie in response.headers.get_list("set-cookie"):
            forwarded.raw_headers.append((b"set-cookie", cookie.encode("latin-1")))
        return forwarded

    return direct


@app.post("/v1/sandboxes/exec/cancel")
async def sandbox_exec_cancel(payload: SandboxExecPayload) -> dict:
    return {
        "cancelled": await asyncio.to_thread(
            _sandboxes().cancel, payload.spec(), payload.command_id
        )
    }


@app.post("/v1/sandboxes/usage")
async def sandbox_usage(payload: SandboxPayload) -> dict:
    return {"usage_bytes": await asyncio.to_thread(_sandboxes().usage, payload.spec())}


@app.post("/v1/sandboxes/files")
async def sandbox_files(payload: SandboxFilePayload) -> dict:
    tree = await asyncio.to_thread(
        _sandboxes().list_files, payload.spec(), payload.path
    )
    return {"tree": tree}


@app.post("/v1/sandboxes/files/read")
async def sandbox_file_read(payload: SandboxFilePayload) -> dict:
    data = await asyncio.to_thread(_sandboxes().read_file, payload.spec(), payload.path)
    return {
        "content": data.decode("utf-8", "replace"),
        "content_base64": base64.b64encode(data).decode("ascii"),
    }


@app.post("/v1/sandboxes/files/stat")
async def sandbox_file_stat(payload: SandboxFilePayload) -> dict:
    size = await asyncio.to_thread(_sandboxes().file_size, payload.spec(), payload.path)
    return {"exists": size is not None, "size": size or 0}


@app.post("/v1/sandboxes/files/write")
async def sandbox_file_write(payload: SandboxFilePayload) -> dict:
    data = (
        base64.b64decode(payload.content_base64, validate=True)
        if payload.content_base64 is not None
        else (payload.content or "").encode()
    )
    try:
        result = await asyncio.to_thread(
            _sandboxes().write_file,
            payload.spec(),
            payload.path,
            data,
            payload.expected_sha256,
        )
    except FileConflictError as exc:
        raise HTTPException(409, str(exc)) from exc
    return result or {"written": len(data)}


@app.post("/v1/sandboxes/files/write-checked")
async def sandbox_file_write_checked(payload: SandboxFilePayload) -> dict:
    if payload.expected_sha256 is None:
        raise HTTPException(422, "Checked writes require an expected hash or missing")
    return await sandbox_file_write(payload)


@app.websocket("/v1/sandboxes/{sandbox_id}/terminal")
async def sandbox_terminal(websocket: WebSocket, sandbox_id: str):
    await websocket.accept()
    try:
        initial = await websocket.receive_json()
        payload = SandboxPayload(**{**initial, "sandbox_id": sandbox_id})
        sock, exec_id = await asyncio.to_thread(
            _sandboxes().pty_socket,
            payload.spec(),
            int(initial.get("cols", 100)),
            int(initial.get("rows", 30)),
        )
        raw = getattr(sock, "_sock", sock)

        async def docker_to_web():
            while True:
                chunk = await asyncio.to_thread(raw.recv, 8192)
                if not chunk:
                    break
                await websocket.send_bytes(chunk)

        async def web_to_docker():
            while True:
                message = await websocket.receive()
                if message.get("bytes") is not None:
                    await asyncio.to_thread(raw.sendall, message["bytes"])
                elif message.get("text"):
                    event = json.loads(message["text"])
                    if event.get("type") == "resize":
                        await asyncio.to_thread(
                            _sandboxes().client.api.exec_resize,
                            exec_id,
                            height=int(event.get("rows", 30)),
                            width=int(event.get("cols", 100)),
                        )

        tasks = [
            asyncio.create_task(docker_to_web()),
            asyncio.create_task(web_to_docker()),
        ]
        done, pending = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        for task in pending:
            task.cancel()
        raw.close()
    except (WebSocketDisconnect, Exception):
        with contextlib.suppress(Exception):
            await websocket.close()


@app.post("/v1/warmup/asr")
async def warm_asr() -> dict:
    from app.services.images import diffusion

    async with asr_lock:
        hardware_lock = await diffusion._lock()
        try:
            warming = asyncio.create_task(asr.warm_up())
            try:
                await asyncio.shield(warming)
            except asyncio.CancelledError:
                await warming
                raise
        finally:
            hardware_lock.release()
    return {"ready": True}


@app.post("/v1/warmup/tts")
async def warm_tts() -> dict:
    await tts.warm_up()
    return {"ready": True}


@app.get("/v1/voices")
async def voices() -> dict:
    return {
        "custom": _custom_voices(),
        "catalog": voice_catalog.catalog(getattr(cfg.tts, "language", None)),
        "management_version": 1,
    }


@app.post("/v1/voices/prepare")
async def prepare_voice(payload: VoiceRequest) -> dict:
    """Download/cache a catalog voice before it is selected."""
    async with voice_lock:
        if payload.voice.startswith("custom:"):
            _voice_source(payload.voice)
            return {"ready": True, "voice": payload.voice}
        engine = _tts_for_voice(payload.voice)
        try:
            model = await engine.warm_up()
            with online_hub():
                await asyncio.to_thread(model.get_state_for_audio_prompt, payload.voice)
        except Exception as exc:
            logger.exception("Voice preparation failed")
            raise HTTPException(
                502,
                "The selected voice could not be prepared. Check your connection and account access, then retry.",
            ) from exc
        return {"ready": True, "voice": payload.voice}


class RenameVoiceRequest(BaseModel):
    name: str = Field(min_length=1, max_length=80)


@app.patch("/v1/voices/{ident}")
async def rename_voice(ident: str, payload: RenameVoiceRequest):
    try:
        async with voice_lock:
            return await asyncio.to_thread(voice_catalog.rename, ident, payload.name)
    except FileNotFoundError as exc:
        raise HTTPException(404, "Custom voice not found") from exc
    except ValueError as exc:
        raise HTTPException(422, "Enter a valid custom voice and name.") from exc


@app.delete("/v1/voices/{ident}")
async def delete_voice(ident: str):
    try:
        async with voice_lock:
            source = _voice_source("custom:" + ident)
            await asyncio.to_thread(voice_catalog.delete, ident)
            tts_engines.pop(source, None)
            pocket = sys.modules.get("app.voice.tts.pocket")
            cache = getattr(pocket, "_VOICE_STATE_CACHE", {})
            for key in list(cache):
                if key[1] == source:
                    cache.pop(key, None)
        return {"deleted": True}
    except FileNotFoundError as exc:
        raise HTTPException(404, "Custom voice not found") from exc
    except ValueError as exc:
        raise HTTPException(422, "Invalid custom voice") from exc


@app.post("/v1/voices")
async def import_voice(request: Request) -> dict:
    data = await request.body()
    if not data.startswith(b"RIFF") or b"WAVE" not in data[:16]:
        raise HTTPException(400, "Invalid WAV file")
    original = request.headers.get("X-Voice-Name", "custom-voice.wav")
    stem = Path(original).stem
    slug = re.sub(r"[^a-z0-9]+", "-", stem.lower()).strip("-")[:48] or "voice"
    ident = f"{slug}-{uuid4().hex[:12]}"
    wav_path = CUSTOM_DIR / f"{ident}.wav"
    state_path = CUSTOM_DIR / f"{ident}.safetensors"
    wav_path.write_bytes(data)
    try:
        with online_hub():
            enable_cloning = getattr(tts, "enable_voice_cloning", None)
            model = (
                await enable_cloning()
                if callable(enable_cloning)
                else await tts.warm_up()
            )
        state = await asyncio.to_thread(
            model.get_state_for_audio_prompt, str(wav_path), truncate=True
        )
        from pocket_tts import export_model_state

        await asyncio.to_thread(export_model_state, state, str(state_path))
    except Exception as exc:
        wav_path.unlink(missing_ok=True)
        state_path.unlink(missing_ok=True)
        logger.exception("Custom voice import failed")
        raise HTTPException(
            502, "The voice could not be imported. Check your account access and retry."
        ) from exc
    meta = {"id": ident, "name": stem[:80], "voice": f"custom:{ident}"}
    (CUSTOM_DIR / f"{ident}.json").write_text(
        json.dumps(meta, indent=2), encoding="utf-8"
    )
    return meta


@app.post("/v1/asr")
async def transcribe(request: Request, language: str = "English") -> dict:
    pcm = bytearray()
    async for chunk in request.stream():
        if len(pcm) + len(chunk) > 16000 * 2 * 300:
            raise HTTPException(413, "Audio exceeds five minutes")
        pcm.extend(chunk)
    if not pcm or len(pcm) % 2:
        raise HTTPException(400, "Expected signed 16-bit PCM")
    from app.services.images import diffusion

    async with asr_lock:
        hardware_lock = await diffusion._lock()
        try:

            async def recognize():
                asr.set_language(language or None)  # empty: detect it
                await asr.start_stream()
                await asr.feed_audio(bytes(pcm))
                return await asr.finish_stream()

            inference = asyncio.create_task(recognize())
            try:
                text = await asyncio.shield(inference)
            except asyncio.CancelledError:
                await inference
                raise
        finally:
            try:
                await asr.cancel()
            finally:
                hardware_lock.release()
    return {"text": text, "language": language}


@app.post("/v1/tts")
async def synthesize(payload: SpeechRequest) -> StreamingResponse:
    selected = _tts_for_voice(payload.voice or str(cfg.tts.voice or "mary"))

    async def chunks():
        from app.services.images import diffusion

        hardware_lock = await diffusion._lock()
        try:
            async with voice_lock:
                async for pcm in selected.synthesize(payload.text):
                    yield pcm
        finally:
            hardware_lock.release()

    return StreamingResponse(chunks(), media_type="application/octet-stream")


if __name__ == "__main__":
    import uvicorn

    for direct_port in (6767, 6969):
        threading.Thread(
            target=uvicorn.run,
            args=(_direct_preview_app(direct_port),),
            kwargs={
                "host": "127.0.0.1",
                "port": direct_port,
                "log_level": "warning",
            },
            daemon=True,
            name=f"sandbox-preview-{direct_port}",
        ).start()
    uvicorn.run(
        app,
        host="127.0.0.1",
        port=settings.HOST_RUNTIME_PORT,
        log_level="info",
    )
