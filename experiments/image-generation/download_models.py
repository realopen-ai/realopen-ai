#!/usr/bin/env python3
"""Download the pinned Z-Image NSFW v2 Q8 test bundle and prepare a Quanto INT8 encoder.

Run from anywhere: python3 experiments/image-generation/download_models.py
Interrupted downloads resume on the next run. No account token is sent.
Converts the encoder first, verifies it, removes its full-precision weights,
then downloads the image model. Uses an isolated conversion environment.
This stages test assets only; it does not change the app's selected model.
"""

import argparse
import hashlib
import http.client
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

SOURCES = (
    {
        "repo": "lesliemore/z-image-turbo-nsfw-v2-GGUF",
        "revision": "7567e753c45bdd16ea9c1c052af97c27a8a4a071",
        "folder": "transformer-gguf",
        "files": ("z_image_nsfw_v2-Q8_0.gguf", "README.md"),
    },
    {
        "repo": "Tongyi-MAI/Z-Image-Turbo",
        "revision": "f332072aa78be7aecdf3ee76d5c247082da564a6",
        "folder": "base",
        "files": (
            "README.md",
            "model_index.json",
            "scheduler/scheduler_config.json",
            "transformer/config.json",
            "text_encoder/config.json",
            "text_encoder/generation_config.json",
            "text_encoder/model-00001-of-00003.safetensors",
            "text_encoder/model-00002-of-00003.safetensors",
            "text_encoder/model-00003-of-00003.safetensors",
            "text_encoder/model.safetensors.index.json",
            "tokenizer/merges.txt",
            "tokenizer/tokenizer.json",
            "tokenizer/tokenizer_config.json",
            "tokenizer/vocab.json",
            "vae/config.json",
            "vae/diffusion_pytorch_model.safetensors",
        ),
    },
)
CHUNK = 4 * 1024 * 1024
# Separate from the application's runtime: Quanto 0.2.7 uses Transformers 4 APIs.
QUANTO_PACKAGES = (
    "torch==2.15.0",
    "transformers==4.57.6",
    "optimum-quanto==0.2.7",
    "accelerate==1.12.0",
    "safetensors==0.7.0",
    "huggingface-hub==0.36.0",
)
QUANTO_FOLDER = "text-encoder-quanto-int8"
QUANTO_RECIPE = {
    "format": "optimum-quanto",
    "weights": "int8",
    "activations": None,
    "exclude": "lm_head",
    "source_repo": SOURCES[1]["repo"],
    "source_revision": SOURCES[1]["revision"],
    "packages": QUANTO_PACKAGES,
}


def file_sha256(path):
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while block := handle.read(CHUNK):
            digest.update(block)
    return digest.hexdigest()


def encoder_ready(root):
    folder = root / QUANTO_FOLDER
    try:
        manifest = json.loads((folder / "conversion.json").read_text())
        # Normalize tuples to their JSON list representation.
        if manifest["recipe"] != json.loads(json.dumps(QUANTO_RECIPE)):
            return False
        required = {"config.json", "quanto_qmap.json", "model.safetensors"}
        if not required.issubset(manifest["files"]):
            return False
        for name, item in manifest["files"].items():
            path = folder / name
            if not path.resolve().is_relative_to(folder.resolve()):
                return False
            if path.stat().st_size != item["size"] or file_sha256(path) != item["sha256"]:
                return False
        return True
    except (OSError, ValueError, KeyError, TypeError):
        return False


def conversion_python(root):
    runtime = root / ".quanto-runtime"
    python = runtime / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    if not python.exists():
        print("Creating isolated Quanto conversion environment…", flush=True)
        subprocess.run([sys.executable, "-m", "venv", str(runtime)], check=True)
    marker = runtime / "realopen-requirements.json"
    expected = json.dumps(QUANTO_PACKAGES)
    if not marker.exists() or marker.read_text() != expected:
        print("Installing pinned conversion dependencies (first run only)…", flush=True)
        subprocess.run(
            [
                str(python),
                "-I",
                "-m",
                "pip",
                "install",
                "--disable-pip-version-check",
                *QUANTO_PACKAGES,
            ],
            check=True,
        )
        marker.write_text(expected)
    return python


def quantize_worker(source, destination):
    # CPU conversion avoids competing with the app for Metal memory. No downloads.
    os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ["TRANSFORMERS_OFFLINE"] = "1"
    os.environ["HF_HUB_DISABLE_TELEMETRY"] = "1"
    import torch
    from optimum.quanto import QuantizedModelForCausalLM, qint8
    from transformers import AutoModelForCausalLM

    torch.set_num_threads(min(4, os.cpu_count() or 1))
    print("Loading the original encoder on CPU for conversion…", flush=True)
    model = AutoModelForCausalLM.from_pretrained(
        source,
        dtype=torch.float16,
        device_map="cpu",
        low_cpu_mem_usage=True,
        local_files_only=True,
    ).eval()
    print("Quantizing encoder linear weights to INT8…", flush=True)
    # The tied embedding/output weights stay floating-point; activations do too.
    quantized = QuantizedModelForCausalLM.quantize(model, weights=qint8, exclude="lm_head")
    print("Saving INT8 encoder and Quanto reload map…", flush=True)
    quantized.save_pretrained(destination)
    del quantized, model
    import gc

    gc.collect()
    print("Checking offline reload and hidden-state output…", flush=True)
    reloaded = QuantizedModelForCausalLM.from_pretrained(destination, local_files_only=True)
    with torch.inference_mode():
        result = reloaded(
            input_ids=torch.tensor([[1, 2, 3]]),
            output_hidden_states=True,
            use_cache=False,
        )
    if not torch.isfinite(result.hidden_states[-2]).all():
        raise RuntimeError("The quantized encoder produced invalid hidden states.")
    files = {
        path.name: {"size": path.stat().st_size, "sha256": file_sha256(path)}
        for path in Path(destination).iterdir()
        if path.is_file()
    }
    (Path(destination) / "conversion.json").write_text(
        json.dumps(
            {
                "recipe": QUANTO_RECIPE,
                "files": files,
                "load_with": "optimum.quanto.QuantizedModelForCausalLM.from_pretrained",
                "pipeline_component": "Use the returned object's _wrapped Qwen3 model as text_encoder.",
            },
            indent=2,
        )
        + "\n"
    )
    print(
        f"INT8 encoder saved and reload verified ({sum(f['size'] for f in files.values()) / 1e9:.2f} GB).",
        flush=True,
    )


def prepare_encoder(root):
    if encoder_ready(root):
        print("Quanto INT8 encoder already prepared; checksums verified.", flush=True)
        return
    python = conversion_python(root)
    staging = Path(tempfile.mkdtemp(prefix=".quanto-conversion-", dir=root))
    try:
        subprocess.run(
            [
                str(python),
                "-I",
                str(Path(__file__).resolve()),
                "--quantize-worker",
                str(root / "base/text_encoder"),
                str(staging),
            ],
            check=True,
        )
        target = root / QUANTO_FOLDER
        if target.exists():
            target.rename(target.with_name(target.name + f".invalid-{time.time_ns()}"))
        os.replace(staging, target)
    finally:
        if staging.exists():
            shutil.rmtree(staging)


def request(url, headers=None):
    return urllib.request.urlopen(
        urllib.request.Request(
            url,
            headers={
                "User-Agent": "RealOpen-AI-model-test-downloader/1",
                "Accept-Encoding": "identity",
                **(headers or {}),
            },
        ),
        timeout=60,
    )


def retry(operation):
    for attempt in range(5):
        try:
            return operation()
        except (OSError, urllib.error.URLError, http.client.IncompleteRead, ValueError) as exc:
            if isinstance(exc, urllib.error.HTTPError) and exc.code in (401, 403, 404):
                raise RuntimeError(
                    f"Hugging Face returned HTTP {exc.code}. Check repository access "
                    "or service availability. No cached login token was used."
                ) from None
            if attempt == 4:
                raise RuntimeError(
                    "Download could not finish after 5 attempts. Run this script again "
                    "to resume. Check your connection and free disk space."
                ) from None
            print(f"\nConnection/read failed ({type(exc).__name__}); retrying…", flush=True)
            time.sleep(2**attempt)


def inventory(source):
    url = (
        f"https://huggingface.co/api/models/{source['repo']}/revision/"
        f"{source['revision']}?blobs=true"
    )

    def read():
        with request(url) as response:
            return json.load(response)

    data = retry(read)
    if data["sha"] != source["revision"]:
        raise RuntimeError("Repository revision did not match the pinned revision.")
    siblings = {item["rfilename"]: item for item in data["siblings"]}
    entries = []
    for name in source["files"]:
        item = siblings[name]
        lfs = item.get("lfs") or {}
        entries.append(
            {
                "path": f"{source['folder']}/{name}",
                "size": item["size"],
                "sha256": lfs.get("sha256"),
                "git_sha1": item.get("blobId"),
                "url": (
                    f"https://huggingface.co/{source['repo']}/resolve/{source['revision']}/{name}"
                ),
            }
        )
    return entries


def verified(path, entry):
    if not path.is_file() or path.stat().st_size != entry["size"]:
        return False
    if entry["sha256"]:
        digest = hashlib.sha256()
        expected = entry["sha256"]
    elif entry["git_sha1"]:
        digest = hashlib.sha1()
        digest.update(f"blob {entry['size']}\0".encode())
        expected = entry["git_sha1"]
    else:
        raise RuntimeError(f"No checksum provided for {entry['path']}")
    with path.open("rb") as handle:
        while block := handle.read(CHUNK):
            digest.update(block)
    return digest.hexdigest() == expected


def download(root, entry):
    target = root / entry["path"]
    target.parent.mkdir(parents=True, exist_ok=True)
    print(f"\n{entry['path']} ({entry['size'] / 1e9:.3f} GB)", flush=True)
    if verified(target, entry):
        print("Already downloaded; checksum verified.", flush=True)
        return
    if target.exists():
        backup = target.with_name(target.name + f".invalid-{time.time_ns()}")
        target.rename(backup)
        print(f"Preserved invalid file as {backup.name}")
    partial = target.with_name(target.name + ".part")

    def transfer():
        offset = partial.stat().st_size if partial.exists() else 0
        if offset > entry["size"]:
            raise RuntimeError(f"Oversized partial file: {partial}; move it aside and retry.")
        if offset == entry["size"]:
            return
        headers = {"Range": f"bytes={offset}-"} if offset else {}
        with request(entry["url"], headers) as response:
            if response.status == 206:
                if not response.headers.get("Content-Range", "").startswith(f"bytes {offset}-"):
                    raise ValueError("Server returned an unexpected download range")
            elif response.status == 200:
                offset = 0  # Server ignored Range; restart this partial safely.
            else:
                raise ValueError("Unexpected download response")
            last_report = 0.0
            with partial.open("ab" if offset else "wb") as handle:
                while block := response.read(CHUNK):
                    handle.write(block)
                    offset += len(block)
                    if offset > entry["size"]:
                        raise RuntimeError("Download exceeded the expected file size.")
                    if time.monotonic() - last_report >= 1:
                        print(
                            f"\r  {offset / 1e9:.2f} / {entry['size'] / 1e9:.2f} GB "
                            f"({offset / entry['size']:.0%})",
                            end="",
                            flush=True,
                        )
                        last_report = time.monotonic()
            if offset != entry["size"]:
                raise OSError("Connection ended before the file was complete")

    retry(transfer)
    print("\nVerifying checksum…", flush=True)
    if not verified(partial, entry):
        backup = partial.with_name(partial.name + f".invalid-{time.time_ns()}")
        partial.rename(backup)
        raise RuntimeError(f"Checksum mismatch. Preserved {backup}. Run again to redownload.")
    os.replace(partial, target)
    print("Verified.", flush=True)


def check_space(root, entries, extra=0):
    remaining = 0
    for entry in entries:
        target = root / entry["path"]
        partial = target.with_name(target.name + ".part")
        if not verified(target, entry):
            remaining += max(0, entry["size"] - (partial.stat().st_size if partial.exists() else 0))
    needed = remaining + extra + 1024**3
    free = shutil.disk_usage(root).free
    if free < needed:
        raise RuntimeError(
            f"This stage needs approximately {needed / 1e9:.2f} GB free; "
            f"only {free / 1e9:.2f} GB available. Run again after freeing space."
        )


def encoder_source_weight(entry):
    name = entry["path"]
    return name.startswith("base/text_encoder/") and (
        name.endswith((".safetensors", ".safetensors.index.json"))
    )


def remove_encoder_source(root, entries):
    # Only discard the original downloaded encoder after a verified saved conversion.
    if not encoder_ready(root):
        raise RuntimeError("INT8 encoder verification failed; original weights were preserved.")
    reclaimed = 0
    for entry in entries:
        if encoder_source_weight(entry):
            path = root / entry["path"]
            if not path.resolve().is_relative_to(root.resolve()):
                raise RuntimeError(f"Refusing to remove a file outside the test bundle: {path}")
            if path.exists():
                reclaimed += path.stat().st_size
                path.unlink()
    print(
        f"Removed original full-precision encoder weights ({reclaimed / 1e9:.2f} GB).", flush=True
    )


def prepare_bundle(root, entries):
    encoder_files = [entry for entry in entries if entry["path"].startswith("base/text_encoder/")]
    other_files = [entry for entry in entries if entry not in encoder_files]
    if not encoder_ready(root):
        print("\nStage 1/3: Download encoder files and prepare Quanto INT8.", flush=True)
        # Space for saved INT8 weights, isolated dependencies, and temporary output.
        check_space(root, encoder_files, extra=8 * 1024**3)
        for entry in encoder_files:
            download(root, entry)
        prepare_encoder(root)
    else:
        print(
            "\nStage 1/3: Existing Quanto INT8 encoder verified; no source-weight download.",
            flush=True,
        )
    print("\nStage 2/3: Verify INT8 files and remove full-precision encoder weights.", flush=True)
    remove_encoder_source(root, encoder_files)
    print("\nStage 3/3: Download image transformer and remaining companion files.", flush=True)
    # Recheck after reclaiming the original encoder space, rather than reserving
    # space for both full downloads at once.
    check_space(root, other_files)
    for entry in other_files:
        download(root, entry)
    return [entry for entry in entries if not encoder_source_weight(entry)]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output",
        type=Path,
        default=(Path(__file__).resolve().parents[2] / "data/model-tests/z-image-turbo-nsfw-v2-q8"),
        help="Bundle directory (default: project data/model-tests/…)",
    )
    parser.add_argument(
        "--quantize-worker", nargs=2, metavar=("SOURCE", "DESTINATION"), help=argparse.SUPPRESS
    )
    parser.add_argument("--dry-run", action="store_true", help="Fetch metadata and show sizes only")
    args = parser.parse_args()
    if args.quantize_worker:
        quantize_worker(*args.quantize_worker)
        return
    root = args.output.expanduser().resolve()
    entries = [entry for source in SOURCES for entry in inventory(source)]
    total = sum(entry["size"] for entry in entries)
    print(f"Pinned test bundle: {total / 1e9:.2f} GB across {len(entries)} files")
    print(f"Destination: {root}")
    print(
        "Order: encoder download → INT8 conversion/verification → remove original weights → image model."
    )
    print("Original encoder weights are temporary; only the verified INT8 encoder is retained.")
    if args.dry_run:
        for entry in entries:
            print(f"  {entry['size'] / 1e9:6.3f} GB  {entry['path']}")
        return
    root.mkdir(parents=True, exist_ok=True)
    retained_entries = prepare_bundle(root, entries)
    manifest = {
        "text_encoder": {
            "path": QUANTO_FOLDER,
            "quantization": "quanto-int8",
            "manifest": f"{QUANTO_FOLDER}/conversion.json",
        },
        "purpose": "Z-Image Turbo NSFW v2 Q8 offline test assets",
        "sources": SOURCES,
        "files": retained_entries,
        "removed_after_conversion": [
            entry["path"] for entry in entries if encoder_source_weight(entry)
        ],
        "note": "Load the GGUF transformer with companion components from base/. "
        "base/ intentionally has no full-precision transformer or text-encoder weights. "
        "Load the text encoder from text-encoder-quanto-int8/ using Quanto.",
    }
    temporary = root / "manifest.json.part"
    temporary.write_text(json.dumps(manifest, indent=2) + "\n")
    os.replace(temporary, root / "manifest.json")
    print(f"\nDownload complete; all files verified.\nManifest: {root / 'manifest.json'}")
    print(f"INT8 encoder: {root / QUANTO_FOLDER}")
    print("No app settings changed. The GGUF inference test is the next step.")


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\nStopped. Run the same command again to resume.", file=sys.stderr)
        sys.exit(130)
    except (
        RuntimeError,
        ValueError,
        OSError,
        subprocess.SubprocessError,
        http.client.HTTPException,
    ) as exc:
        print(f"\nError: {exc}", file=sys.stderr)
        sys.exit(1)
