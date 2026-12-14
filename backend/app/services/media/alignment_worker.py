"""Private MLX process. Input and output are bounded JSON; diagnostics stay in logs."""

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
from alignment_catalog import FILES, LANGUAGES, MAX_BODY, MAX_PCM, MODEL, REVISION  # noqa: E402


def emit(**event):
    print(json.dumps(event, allow_nan=False), flush=True)


def prepare(root, reuse):
    from huggingface_hub import HfApi, hf_hub_download

    info = HfApi(token=False).model_info(MODEL, revision=REVISION, files_metadata=True)
    if info.sha != REVISION:
        raise ValueError("Unexpected alignment model revision")
    files = {}
    for item in info.siblings:
        name = item.rfilename
        if name not in FILES:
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
            hf_hub_download(MODEL, name, revision=REVISION, local_dir=root / "models", token=False)
        )
        files[name] = target.stat().st_size
    if set(files) != FILES:
        raise ValueError("Incomplete alignment checkpoint")
    marker = root / "installed.part.json"
    marker.write_text(json.dumps({"model": MODEL, "revision": REVISION, "files": files}))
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


def align(root, payload):
    if payload["language"] not in LANGUAGES:
        raise ValueError("Unsupported alignment language")
    os.environ.update(HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", TOKENIZERS_PARALLELISM="false")
    threading.Thread(target=memory_guard, daemon=True).start()
    with redirect_stdout(sys.stderr):
        import mlx.core as mx
        import numpy as np
        from mlx_audio.stt import load

        mx.set_cache_limit(256 * 1024**2)
        model = load(str(root / "models"))
        mx.eval(model.parameters())
        mx.synchronize()
    total = 0
    for index, segment in enumerate(payload["segments"]):
        pcm = base64.b64decode(segment["audio"], validate=True)
        total += len(pcm)
        if not pcm or len(pcm) % 2 or total > MAX_PCM:
            raise ValueError("Invalid alignment audio")
        try:
            with redirect_stdout(sys.stderr):
                samples = np.frombuffer(pcm, dtype="<i2").astype(np.float32) / 32768
                result = model.generate(
                    audio=samples, text=segment["text"], language=payload["language"]
                )
                mx.synchronize()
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
        prepare(root, Path(payload["reuse"]))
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
