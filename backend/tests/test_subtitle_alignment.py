"""Alignment boundaries, managed runtime lifecycle, and the bounded native bridge."""

import base64
import hashlib
import importlib.util
import json
from pathlib import Path
import sys
from types import SimpleNamespace

from fastapi import FastAPI
import httpx
import pytest

from app.services.media import alignment, alignment_host, subtitles, alignment_catalog as catalog


def word(text, start, end):
    return {"text": text, "start": start, "end": end}


def test_aligned_cues_preserve_punctuation_pause_and_global_offsets():
    cues = subtitles.aligned_cues(
        [word("Hello", 0.1, 0.5), word("world", 0.5, 1), word("Goodbye", 3, 3.5)],
        "Hello, world! Goodbye.",
        30,
        34,
    )
    assert [(c["start"], c["end"], c["text"]) for c in cues] == [
        (30.1, 31, "Hello, world!"),
        (33, 33.5, "Goodbye."),
    ]
    assert "00:00:30,100 --> 00:00:31,000" in subtitles.export(cues, 34, "srt")


def test_cjk_character_spans_do_not_insert_spaces():
    cues = subtitles.aligned_cues(
        [word("你", 0, 0.2), word("好", 0.2, 0.4), word("世", 0.4, 0.6), word("界", 0.6, 0.8)],
        "你好，世界！",
        0,
        1,
    )
    assert cues[0]["text"] == "你好，世界！"


@pytest.mark.parametrize(
    "words",
    [
        [word("different", 0, 1)],
        [word("Hello", 0, 0)],
        [word("Hello", -1, 1)],
        [word("Hello", 0, float("nan"))],
        [word("Hello", 0, 5)],
        [word("Hello", 0, 1), word("world", 0.5, 1.5)],
        [],
        None,
    ],
)
def test_invalid_alignment_cannot_be_presented_as_word_timing(words):
    with pytest.raises(ValueError):
        subtitles.aligned_cues(words, "Hello world", 0, 2)


def test_aligned_cues_split_on_pauses_and_keep_readable_lines():
    text = " ".join(["example"] * 30)
    words = [word("example", i * 0.2, i * 0.2 + 0.15) for i in range(30)]
    cues = subtitles.aligned_cues(words, text, 0, 7)
    assert len(cues) >= 3
    assert all(len(c["text"].splitlines()) <= 2 for c in cues)
    assert " ".join(c["text"].replace("\n", " ") for c in cues) == text
    assert cues[-1]["end"] == 5.95


def test_alignment_request_bounds_and_language_support():
    segment = {"audio": base64.b64encode(bytes(32000)).decode(), "text": "Hello"}
    assert alignment.AlignmentRequest(language="English", segments=[segment])
    for language, segments in [
        ("Arabic", [segment]),
        ("English", []),
        ("English", [{**segment, "audio": "!!!="}]),
        ("English", [{**segment, "audio": "AA=="}]),
        ("English", [{**segment, "text": " "}]),
        ("English", [segment] * 31),
    ]:
        with pytest.raises(ValueError):
            alignment.AlignmentRequest(language=language, segments=segments)


def test_installed_requires_matching_runtime_revision_and_all_weight_files(tmp_path, monkeypatch):
    monkeypatch.setattr(alignment, "selected_backend", lambda: "mlx")
    monkeypatch.setattr(alignment, "root", lambda: tmp_path)
    (tmp_path / "runtime/bin").mkdir(parents=True)
    (tmp_path / "runtime/bin/python").touch()
    (tmp_path / "models").mkdir()
    files = {}
    for name in catalog.FILES:
        (tmp_path / "models" / name).write_bytes(b"test")
        files[name] = 4
    (tmp_path / ".runtime-ready").write_text(alignment.REQUIREMENTS.read_text())
    marker = tmp_path / "installed.json"
    marker.write_text(
        json.dumps({"model": alignment.MODEL, "revision": catalog.REVISION, "files": files})
    )
    assert alignment.installed()
    (tmp_path / "models/model.safetensors").write_bytes(b"truncated")
    assert not alignment.installed()
    (tmp_path / "models/model.safetensors").write_bytes(b"test")
    (tmp_path / ".runtime-ready").write_text("old dependencies")
    assert not alignment.installed()


@pytest.mark.asyncio
async def test_worker_cancel_kills_process_before_returning(tmp_path, monkeypatch):
    monkeypatch.setattr(type(alignment.settings), "get_data_dir", lambda self: tmp_path)
    pid_file = tmp_path / "pid"
    code = (
        "import os,time,json; from pathlib import Path; Path("
        + repr(str(pid_file))
        + ").write_text(str(os.getpid())); print(json.dumps({'event':'status'}),flush=True); time.sleep(60)"
    )
    stream = alignment.process([sys.executable, "-c", code])
    await anext(stream)
    pid = int(pid_file.read_text())
    await stream.aclose()
    import os

    with pytest.raises(ProcessLookupError):
        os.kill(pid, 0)


@pytest.mark.asyncio
async def test_worker_timeout_is_bounded_and_sanitized(tmp_path, monkeypatch):
    monkeypatch.setattr(type(alignment.settings), "get_data_dir", lambda self: tmp_path)
    with pytest.raises(RuntimeError, match="timed out"):
        async for _ in alignment.process(
            [sys.executable, "-c", "import time; time.sleep(60)"], timeout=0.05
        ):
            pass


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "events",
    [
        [{"event": "done"}],
        [{"event": "aligned", "index": 7, "words": []}, {"event": "done"}],
        [
            {"event": "segment_error", "index": 0},
            {"event": "segment_error", "index": 0},
            {"event": "done"},
        ],
        [{"event": "error", "message": "private traceback"}],
    ],
)
async def test_missing_duplicate_or_invalid_worker_results_are_rejected(monkeypatch, events):
    async def stream(*args, **kwargs):
        for event in events:
            yield event

    monkeypatch.setattr(alignment, "events", stream)
    with pytest.raises((ValueError, RuntimeError)):
        await alignment.align([{"audio": "AAA=", "text": "Hello"}], "English")


@pytest.mark.asyncio
async def test_native_bridge_bounds_body_and_hides_internal_errors(monkeypatch):
    app = FastAPI()
    app.include_router(alignment_host.router)
    calls = []

    async def events(operation, **payload):
        calls.append((operation, payload))
        if operation == "install":
            raise RuntimeError("private/path/secret traceback")
        yield {"event": "aligned", "index": 0, "words": [word("Hello", 0, 1)]}
        yield {"event": "done"}

    monkeypatch.setattr(alignment, "local_events", events)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://host"
    ) as client:
        value = {"language": "English", "segments": [{"audio": "AAA=", "text": "Hello"}]}
        result = await client.post("/v1/subtitle-alignment/align", json=value)
        assert result.status_code == 200 and '"done"' in result.text
        assert calls[0] == ("align", value)
        result = await client.post(
            "/v1/subtitle-alignment/align", json={**value, "language": "Arabic"}
        )
        assert result.status_code == 422
        assert (
            await client.post(
                "/v1/subtitle-alignment/align", content=b"x" * (alignment.MAX_BODY + 1)
            )
        ).status_code == 413
        error = await client.post("/v1/subtitle-alignment/install")
        assert '"error"' in error.text and "private/path" not in error.text


@pytest.mark.parametrize("backend", ["mlx", "torch-cpu"])
def test_model_setup_reuses_verified_experiment_weights(tmp_path, monkeypatch, backend):
    path = Path(alignment.__file__).with_name("alignment_worker.py")
    spec = importlib.util.spec_from_file_location("subtitle_worker_test", path)
    worker = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(worker)
    model_spec = catalog.specification(backend)
    monkeypatch.setattr(worker, "check_torch", lambda backend: None)
    reuse = tmp_path / "experiment"
    reuse.mkdir()
    data = b"existing model checkpoint"
    siblings = []
    for name in model_spec["files"]:
        (reuse / name).write_bytes(data)
        siblings.append(
            SimpleNamespace(
                rfilename=name,
                size=len(data),
                lfs=SimpleNamespace(sha256=hashlib.sha256(data).hexdigest())
                if name.endswith(".safetensors")
                else None,
                blob_id=hashlib.sha1(f"blob {len(data)}\0".encode() + data).hexdigest(),
            )
        )

    def cached_download(repo, name, **kwargs):
        target = kwargs["local_dir"] / name
        assert target.read_bytes() == data
        return str(target)

    monkeypatch.setitem(
        sys.modules,
        "huggingface_hub",
        SimpleNamespace(
            HfApi=lambda **kwargs: SimpleNamespace(
                model_info=lambda *a, **kw: SimpleNamespace(
                    sha=model_spec["revision"], siblings=siblings
                )
            ),
            hf_hub_download=cached_download,
        ),
    )
    worker.prepare(tmp_path / "production", reuse, backend)
    manifest = json.loads((tmp_path / "production/installed.json").read_text())
    assert set(manifest["files"]) == model_spec["files"]
    assert (tmp_path / "production/models/model.safetensors").stat().st_ino == (
        reuse / "model.safetensors"
    ).stat().st_ino


@pytest.mark.parametrize(
    "available,rss,swap,elapsed",
    [
        (1024**3 - 1, 0, 0, 0),
        (2 * 1024**3, 8 * 1024**3 + 1, 0, 0),
        (2 * 1024**3, 0, 1024**3 + 1, 0),
        (2 * 1024**3, 0, 0, 291),
    ],
)
def test_memory_guard_enforces_available_memory_rss_swap_and_timeout(
    monkeypatch, available, rss, swap, elapsed
):
    spec = importlib.util.spec_from_file_location(
        "guard_worker_test", Path(alignment.__file__).with_name("alignment_worker.py")
    )
    worker = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(worker)
    swaps = iter([0, swap])
    clock = iter([0, elapsed])
    monkeypatch.setitem(
        sys.modules,
        "psutil",
        SimpleNamespace(
            Process=lambda: SimpleNamespace(memory_info=lambda: SimpleNamespace(rss=rss)),
            virtual_memory=lambda: SimpleNamespace(available=available),
            swap_memory=lambda: SimpleNamespace(sout=next(swaps)),
        ),
    )
    events = []
    monkeypatch.setattr(worker, "emit", lambda **event: events.append(event))

    def stop(code):
        raise SystemExit(code)

    monkeypatch.setattr(worker, "os", SimpleNamespace(_exit=stop))
    monkeypatch.setattr(worker, "time", SimpleNamespace(monotonic=lambda: next(clock)))
    with pytest.raises(SystemExit) as result:
        worker.memory_guard()
    assert result.value.code == 3 and events[0]["event"] == "error"


@pytest.mark.parametrize("operation,offline", [("install", "0"), ("align", "1")])
def test_worker_only_enables_downloads_during_setup(tmp_path, monkeypatch, operation, offline):
    import io

    spec = importlib.util.spec_from_file_location(
        "offline_worker_test", Path(alignment.__file__).with_name("alignment_worker.py")
    )
    worker = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(worker)
    environment = {"HF_HUB_OFFLINE": "1"}
    monkeypatch.setattr(worker, "os", SimpleNamespace(environ=environment))
    payload = {"operation": operation, "root": str(tmp_path), "reuse": str(tmp_path / "experiment")}
    monkeypatch.setattr(
        worker,
        "sys",
        SimpleNamespace(stdin=SimpleNamespace(buffer=io.BytesIO(json.dumps(payload).encode()))),
    )
    calls = []
    monkeypatch.setattr(worker, "prepare", lambda *args: calls.append("install"))
    monkeypatch.setattr(worker, "align", lambda *args: calls.append("align"))
    worker.main()
    assert calls == [operation]
    assert environment["HF_HUB_OFFLINE"] == environment["TRANSFORMERS_OFFLINE"] == offline
    assert environment["HF_HOME"] == str(tmp_path / "hf-cache")


@pytest.mark.asyncio
async def test_remote_bridge_rejects_wrong_response_shapes(monkeypatch):
    original = httpx.AsyncClient

    def handler(request):
        if request.method == "GET":
            return httpx.Response(200, json=[])
        return httpx.Response(200, content=b"[]\n")

    monkeypatch.setattr(alignment.diffusion, "host_url", lambda: "http://native")
    monkeypatch.setattr(
        alignment.httpx,
        "AsyncClient",
        lambda **kwargs: original(transport=httpx.MockTransport(handler), **kwargs),
    )
    status = await alignment.status()
    assert not status["eligible"] and not status["installed"]
    with pytest.raises(ValueError, match="Invalid alignment response"):
        await alignment.align([{"audio": "AAA=", "text": "Hello"}], "English")


@pytest.mark.asyncio
async def test_local_alignment_holds_hardware_lock_until_worker_is_dead(tmp_path, monkeypatch):
    import os

    pid_file = tmp_path / "child.pid"
    code = (
        "import os,time,json; from pathlib import Path; Path("
        + repr(str(pid_file))
        + ").write_text(str(os.getpid())); print(json.dumps({'event':'status'}),flush=True); time.sleep(60)"
    )
    real_process = alignment.process
    released = []

    class Lock:
        def release(self):
            with pytest.raises(ProcessLookupError):
                os.kill(int(pid_file.read_text()), 0)
            released.append(True)

    async def lock():
        return Lock()

    # Use the production process cleanup, including explicit closure on cancellation.
    from contextlib import aclosing

    async def guarded_worker(*args, **kwargs):
        async with aclosing(real_process([sys.executable, "-c", code])) as stream:
            async for event in stream:
                yield event

    monkeypatch.setattr(alignment, "root", lambda: tmp_path)
    monkeypatch.setattr(type(alignment.settings), "get_data_dir", lambda self: tmp_path)
    monkeypatch.setattr(alignment, "local_status", lambda: {"eligible": True})
    monkeypatch.setattr(alignment, "installed", lambda: True)
    monkeypatch.setattr(alignment.diffusion, "_lock", lock)
    monkeypatch.setattr(alignment, "process", guarded_worker)
    stream = alignment.local_events(
        "align", language="English", segments=[{"audio": "AAA=", "text": "Hello"}]
    )
    await anext(stream)
    await anext(stream)
    await stream.aclose()
    assert released == [True]


@pytest.mark.parametrize(
    "system,machine,profile,expected",
    [
        ("Darwin", "arm64", "apple_medium", "mlx"),
        ("Darwin", "x86_64", "cpu_medium", None),
        ("Linux", "x86_64", "nvidia_medium", "torch-cuda"),
        ("Linux", "aarch64", "cpu_medium", "torch-cpu"),
        ("Windows", "AMD64", "nvidia_small", "torch-cuda"),
        ("Windows", "AMD64", "cpu_medium", "torch-cpu"),
        ("Windows", "ARM64", "cpu_medium", None),
    ],
)
def test_runtime_selection_matches_host_and_profile(
    monkeypatch, system, machine, profile, expected
):
    monkeypatch.setattr(alignment.platform, "system", lambda: system)
    monkeypatch.setattr(alignment.platform, "machine", lambda: machine)
    monkeypatch.setattr(alignment.settings, "HARDWARE_PROFILE", profile)
    monkeypatch.setattr(alignment, "memory_bytes", lambda: 16 * 1024**3)
    monkeypatch.setattr(alignment, "installed", lambda: False)
    assert alignment.selected_backend() == expected
    status = alignment.local_status()
    assert status["eligible"] == (expected is not None)
    assert status["backend"] == expected
    if expected:
        assert status["model"] == catalog.specification(expected)["model"]
    monkeypatch.setattr(alignment, "memory_bytes", lambda: 8 * 1024**3)
    assert not alignment.local_status()["eligible"]


def test_windows_virtualenv_uses_scripts_executable(tmp_path, monkeypatch):
    monkeypatch.setattr(alignment, "windows", lambda: True)
    monkeypatch.setattr(alignment, "root", lambda: tmp_path)
    assert alignment.python_path() == tmp_path / "runtime/Scripts/python.exe"


def test_windows_physical_memory_detection(monkeypatch):
    import ctypes

    def detect(pointer):
        assert pointer._obj.length == 64
        pointer._obj.physical = 16 * 1024**3
        return 1

    monkeypatch.setattr(alignment.platform, "system", lambda: "Windows")
    monkeypatch.setattr(
        ctypes,
        "windll",
        SimpleNamespace(kernel32=SimpleNamespace(GlobalMemoryStatusEx=detect)),
        raising=False,
    )
    assert alignment.memory_bytes() == 16 * 1024**3


@pytest.mark.parametrize("backend", ["torch-cpu", "torch-cuda"])
def test_torch_installation_uses_explicit_wheel_index_and_skips_demo_dependencies(backend):
    commands = alignment.install_commands("python", backend)
    assert commands[1][-3:] == [
        catalog.specification(backend)["torch"],
        "--index-url",
        catalog.specification(backend)["index"],
    ]
    assert commands[2][-1] == alignment.TORCH_REQUIREMENTS
    assert commands[-1][-2:] == [catalog.QWEN_PACKAGE, "--no-deps"]
    assert alignment.runtime_signature(backend) != alignment.runtime_signature("mlx")
    assert alignment.runtime_signature("torch-cpu") != alignment.runtime_signature("torch-cuda")


@pytest.mark.parametrize(
    "backend,bf16,dtype,device",
    [
        ("torch-cpu", False, "fp32", "cpu"),
        ("torch-cuda", False, "fp16", "cuda:0"),
        ("torch-cuda", True, "bf16", "cuda:0"),
    ],
)
def test_official_torch_aligner_uses_correct_device_dtype_and_16khz_audio(
    tmp_path, monkeypatch, backend, bf16, dtype, device
):
    spec = importlib.util.spec_from_file_location(
        "torch_aligner_worker_test", Path(alignment.__file__).with_name("alignment_worker.py")
    )
    worker = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(worker)
    calls = []
    sync = []

    def align(**kwargs):
        calls.append(kwargs)
        return [[SimpleNamespace(text="Hello", start_time=0.1, end_time=0.3)]]

    model = SimpleNamespace(model=SimpleNamespace(eval=lambda: None), align=align)
    loads = []

    def load(path, **kwargs):
        loads.append((path, kwargs))
        return model

    torch = SimpleNamespace(
        float32="fp32",
        float16="fp16",
        bfloat16="bf16",
        cuda=SimpleNamespace(
            is_available=lambda: True,
            init=lambda: None,
            is_bf16_supported=lambda: bf16,
            synchronize=lambda: sync.append(True),
        ),
    )
    monkeypatch.setitem(sys.modules, "torch", torch)
    monkeypatch.setitem(
        sys.modules,
        "qwen_asr",
        SimpleNamespace(Qwen3ForcedAligner=SimpleNamespace(from_pretrained=load)),
    )
    infer = worker.load_engine(tmp_path, backend)
    samples = [0.0, 0.2]
    words = infer(samples, "Hello", "English")
    assert words[0].text == "Hello"
    assert loads[0][1]["dtype"] == dtype and loads[0][1]["device_map"] == device
    assert loads[0][1]["local_files_only"] and loads[0][1]["attn_implementation"] == "sdpa"
    assert calls[0] == {"audio": (samples, 16000), "text": "Hello", "language": "English"}
    assert bool(sync) == (backend == "torch-cuda")


@pytest.mark.asyncio
async def test_native_status_preserves_official_torch_model_metadata(monkeypatch):
    original = httpx.AsyncClient

    def handler(request):
        return httpx.Response(
            200,
            json={
                "eligible": True,
                "installed": True,
                "backend": "torch-cpu",
                "model": catalog.TORCH_MODEL,
            },
        )

    monkeypatch.setattr(alignment.diffusion, "host_url", lambda: "http://native")
    monkeypatch.setattr(
        alignment.httpx,
        "AsyncClient",
        lambda **kwargs: original(transport=httpx.MockTransport(handler), **kwargs),
    )
    status = await alignment.status()
    assert status["model"] == catalog.TORCH_MODEL and status["backend"] == "torch-cpu"
    assert status["installed"] and "FP32" in status["label"]


@pytest.mark.asyncio
async def test_windows_worker_uses_process_group_and_taskkill_tree(tmp_path, monkeypatch):
    import asyncio

    calls = []

    class Child:
        pid = 12345
        returncode = None
        stdin = SimpleNamespace(close=lambda: None)
        stdout = SimpleNamespace()

        def kill(self):
            self.returncode = -9

        async def wait(self):
            return self.returncode

    child = Child()

    async def line():
        return b'{"event":"status"}\n'

    child.stdout.readline = line

    class Killer:
        returncode = 0

        async def wait(self):
            child.returncode = -9
            return 0

    async def spawn(*command, **kwargs):
        calls.append((command, kwargs))
        return Killer() if command[0] == "taskkill" else child

    monkeypatch.setattr(alignment, "windows", lambda: True)
    monkeypatch.setattr(type(alignment.settings), "get_data_dir", lambda self: tmp_path)
    monkeypatch.setattr(asyncio, "create_subprocess_exec", spawn)
    stream = alignment.process(["python.exe", "worker.py"])
    await anext(stream)
    await stream.aclose()
    assert not calls[0][1]["start_new_session"]
    assert calls[0][1]["creationflags"] == 0x200
    assert calls[1][0] == ("taskkill", "/PID", "12345", "/T", "/F")
    assert child.returncode == -9


@pytest.mark.parametrize("backend", ["torch-cpu", "torch-cuda"])
def test_torch_install_manifest_cannot_accept_mlx_or_other_device_runtime(
    tmp_path, monkeypatch, backend
):
    monkeypatch.setattr(alignment, "root", lambda: tmp_path)
    monkeypatch.setattr(alignment, "selected_backend", lambda: backend)
    model_spec = catalog.specification(backend)
    python = alignment.python_path()
    python.parent.mkdir(parents=True)
    python.touch()
    models = tmp_path / "models"
    models.mkdir()
    for name in model_spec["files"]:
        (models / name).write_bytes(b"test")
    manifest = {
        "model": model_spec["model"],
        "revision": model_spec["revision"],
        "backend": backend,
        "files": {name: 4 for name in model_spec["files"]},
    }
    (tmp_path / "installed.json").write_text(json.dumps(manifest))
    (tmp_path / ".runtime-ready").write_text(alignment.runtime_signature(backend))
    assert alignment.installed()
    (tmp_path / ".runtime-ready").write_text(alignment.runtime_signature("mlx"))
    assert not alignment.installed()
    (tmp_path / ".runtime-ready").write_text(alignment.runtime_signature(backend))
    manifest["revision"] = catalog.REVISION
    (tmp_path / "installed.json").write_text(json.dumps(manifest))
    assert not alignment.installed()


def test_cuda_profile_refuses_to_silently_use_cpu_when_driver_unavailable(monkeypatch):
    spec = importlib.util.spec_from_file_location(
        "cuda_missing_worker_test", Path(alignment.__file__).with_name("alignment_worker.py")
    )
    worker = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(worker)
    monkeypatch.setitem(
        sys.modules, "torch", SimpleNamespace(cuda=SimpleNamespace(is_available=lambda: False))
    )
    monkeypatch.setitem(sys.modules, "qwen_asr", SimpleNamespace(Qwen3ForcedAligner=object()))
    with pytest.raises(RuntimeError, match="working CUDA drivers"):
        worker.check_torch("torch-cuda")
