"""Private MLX/PyTorch process. Input and output are bounded JSON; diagnostics stay in logs."""

import base64
from contextlib import redirect_stdout
import hashlib
import json
import os
from pathlib import Path
import shutil
import sys
import threading
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
from alignment_catalog import LANGUAGES, MAX_BODY, MAX_PCM, specification  # noqa: E402


def emit(**event):
    print(json.dumps(event, allow_nan=False), flush=True)


def prepare(root, reuse, backend="mlx"):
    from huggingface_hub import HfApi, hf_hub_download

    spec = specification(backend)
    if backend != "mlx":
        check_torch(backend)
    info = HfApi(token=False).model_info(
        spec["model"], revision=spec["revision"], files_metadata=True
    )
    if info.sha != spec["revision"]:
        raise ValueError("Unexpected alignment model revision")
    files = {}
    for item in info.siblings:
        name = item.rfilename
        if name not in spec["files"]:
            continue
        target = root / "models" / name
        source = reuse / name
        emit(event="status", message=f"Preparing subtitle alignment model: {name}")
        if not target.exists() and source.is_file() and source.stat().st_size == item.size:
            with source.open("rb") as handle:
                if item.lfs:
                    verified = hashlib.file_digest(handle, "sha256").hexdigest() == item.lfs.sha256
                else:
                    content = handle.read()
                    verified = (
                        hashlib.sha1(
                            f"blob {len(content)}\0".encode() + content, usedforsecurity=False
                        ).hexdigest()
                        == item.blob_id
                    )
            if verified:
                target.parent.mkdir(parents=True, exist_ok=True)
                try:
                    os.link(source, target)
                except OSError:
                    shutil.copyfile(source, target)
        target = Path(
            hf_hub_download(
                spec["model"],
                name,
                revision=spec["revision"],
                local_dir=root / "models",
                token=False,
            )
        )
        files[name] = target.stat().st_size
    if set(files) != spec["files"]:
        raise ValueError("Incomplete alignment checkpoint")
    marker = root / "installed.part.json"
    marker.write_text(
        json.dumps(
            {
                "model": spec["model"],
                "revision": spec["revision"],
                "backend": backend,
                "files": files,
            }
        )
    )
    marker.replace(root / "installed.json")
    emit(event="done")


def memory_guard():
    import psutil

    process = psutil.Process()
    swap = psutil.swap_memory().sout
    began = time.monotonic()
    while True:
        if (
            psutil.virtual_memory().available < 1024**3
            or process.memory_info().rss > 8 * 1024**3
            or psutil.swap_memory().sout - swap > 1024**3
            or time.monotonic() - began > 290
        ):
            emit(
                event="error",
                code="memory",
                message="Subtitle alignment exceeded its memory or time budget.",
            )
            os._exit(3)
        time.sleep(0.1)


def check_torch(backend):
    import torch
    from qwen_asr import Qwen3ForcedAligner

    if backend == "torch-cuda":
        if not torch.cuda.is_available():
            raise RuntimeError(
                "NVIDIA alignment requires working CUDA drivers and the CUDA runtime."
            )
        torch.cuda.init()
    return torch, Qwen3ForcedAligner


def load_engine(root, backend):
    if backend == "mlx":
        import mlx.core as mx
        from mlx_audio.stt import load

        mx.set_cache_limit(256 * 1024**2)
        model = load(str(root / "models"))
        mx.eval(model.parameters())
        mx.synchronize()

        def infer(samples, text, language):
            result = model.generate(audio=samples, text=text, language=language)
            mx.synchronize()
            return result
    else:
        torch, aligner = check_torch(backend)
        cuda = backend == "torch-cuda"
        dtype = (
            (torch.bfloat16 if torch.cuda.is_bf16_supported() else torch.float16)
            if cuda
            else torch.float32
        )
        model = aligner.from_pretrained(
            str(root / "models"),
            dtype=dtype,
            device_map="cuda:0" if cuda else "cpu",
            attn_implementation="sdpa",
            low_cpu_mem_usage=True,
            local_files_only=True,
        )
        model.model.eval()

        def infer(samples, text, language):
            result = model.align(audio=(samples, 16000), text=text, language=language)
            if cuda:
                torch.cuda.synchronize()
            if len(result) != 1:
                raise ValueError("Unexpected alignment batch size")
            return result[0]

    return infer


def align(root, payload):
    if payload["language"] not in LANGUAGES:
        raise ValueError("Unsupported alignment language")
    backend = payload.get("backend", "mlx")
    specification(backend)
    os.environ.update(HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", TOKENIZERS_PARALLELISM="false")
    threading.Thread(target=memory_guard, daemon=True).start()
    with redirect_stdout(sys.stderr):
        import numpy as np

        infer = load_engine(root, backend)
    total = 0
    for index, segment in enumerate(payload["segments"]):
        pcm = base64.b64decode(segment["audio"], validate=True)
        total += len(pcm)
        if not pcm or len(pcm) % 2 or total > MAX_PCM:
            raise ValueError("Invalid alignment audio")
        try:
            with redirect_stdout(sys.stderr):
                samples = np.frombuffer(pcm, dtype="<i2").astype(np.float32) / 32768
                result = infer(samples, segment["text"], payload["language"])
                words = [
                    {
                        "text": item.text,
                        "start": float(item.start_time),
                        "end": float(item.end_time),
                    }
                    for item in result
                ]
            if not words or len(words) > 10000:
                raise ValueError("Invalid alignment result")
            emit(event="aligned", index=index, words=words)
        except Exception:
            import traceback

            traceback.print_exc(file=sys.stderr)
            emit(event="segment_error", index=index)
    emit(event="done")


def main():
    line = sys.stdin.buffer.readline(MAX_BODY + 1)
    if len(line) > MAX_BODY:
        raise ValueError("Alignment request is too large")
    payload = json.loads(line)
    root = Path(payload["root"])
    os.environ.update(
        HF_HOME=str(root / "hf-cache"),
        HF_HUB_DISABLE_XET="1",
        HF_HUB_DISABLE_TELEMETRY="1",
        HF_HUB_OFFLINE="0" if payload["operation"] == "install" else "1",
        TRANSFORMERS_OFFLINE="0" if payload["operation"] == "install" else "1",
    )
    if payload["operation"] == "install":
        prepare(root, Path(payload["reuse"]), payload.get("backend", "mlx"))
    elif payload["operation"] == "align":
        align(root, payload)
    else:
        raise ValueError("Invalid alignment operation")


if __name__ == "__main__":
    try:
        main()
    except Exception:
        import traceback

        traceback.print_exc(file=sys.stderr)
        emit(
            event="error",
            message="Subtitle alignment runtime failed. Check the native runtime log.",
        )
        sys.exit(1)
