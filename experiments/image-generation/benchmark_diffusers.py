#!/usr/bin/env python3
"""Offline, staged Z-Image GGUF + Quanto INT8 benchmark on Apple Silicon.

Run after download_models.py. Uses the bundle's two isolated environments.
Creates a separate generation environment on first run.
No model weights or application settings are modified.
"""

import argparse
import json
import os
import resource
import subprocess
import sys
import threading
import time
from pathlib import Path

GENERATION_PACKAGES = (
    "torch==2.15.0",
    "diffusers==0.43.0",
    "transformers==5.24.1",
    "accelerate==1.16.0",
    "gguf==0.19.0",
    "safetensors==0.8.0",
    "pillow==13.0.0",
    "huggingface-hub==2.5.0",
)


def prepare_runtime(bundle):
    encoder_python = bundle / ".quanto-runtime/bin/python"
    if not encoder_python.is_file():
        raise RuntimeError(
            "Run experiments/image-generation/download_models.py to prepare the INT8 encoder first."
        )
    runtime = bundle / ".generation-runtime"
    python = runtime / "bin/python"
    if not python.is_file():
        subprocess.run([sys.executable, "-m", "venv", str(runtime)], check=True)
    check = (
        "from importlib.metadata import version; import json; print(json.dumps({p:version(p) for p in "
        + repr([p.split("==")[0] for p in GENERATION_PACKAGES])
        + "}))"
    )
    result = subprocess.run(
        [str(python), "-I", "-c", check], check=False, capture_output=True, text=True
    )
    wanted = dict(p.split("==") for p in GENERATION_PACKAGES)
    if result.returncode or json.loads(result.stdout) != wanted:
        print("Preparing isolated GGUF generation dependencies…", flush=True)
        subprocess.run(
            [str(python), "-I", "-m", "pip", "install", *GENERATION_PACKAGES], check=True
        )


DEFAULT_PROMPT = "A red ceramic teapot on a wooden table, warm afternoon light, photographic detail"


def write_json(path, data):
    temporary = path.with_name(path.name + ".part")
    temporary.write_text(json.dumps(data, indent=2) + "\n")
    temporary.replace(path)


def load_jobs(args):
    if args.jobs:
        raw = json.loads(args.jobs.read_text())
        if not isinstance(raw, list) or not raw:
            raise ValueError("--jobs must contain a nonempty list of prompts.")
        jobs = []
        ids = set()
        for job in raw:
            case_id = job["id"]
            if (
                not isinstance(case_id, str)
                or not case_id
                or any(c not in "abcdefghijklmnopqrstuvwxyz0123456789-_" for c in case_id)
                or case_id in ids
            ):
                raise ValueError(
                    "Job IDs must be unique lowercase letters, numbers, hyphens, or underscores."
                )
            ids.add(case_id)
            if not isinstance(job["prompt"], str) or not job["prompt"].strip():
                raise ValueError("Each job needs a nonempty prompt.")
            seed = job.get("seed", args.seed)
            if type(seed) is not int or not 0 <= seed < 2**63:
                raise ValueError("Job seeds must be integers between 0 and 2**63 - 1.")
            size = job.get("size", args.size)
            if type(size) is not int or size not in (256, 512, 768, 1024):
                raise ValueError("Job sizes must be 256, 512, 768, or 1024.")
            folder = args.output / case_id
            folder.mkdir(exist_ok=True)
            jobs.append(
                {
                    "id": case_id,
                    "prompt": job["prompt"],
                    "output": str(folder),
                    "seed": seed,
                    "size": size,
                    "steps": args.steps,
                }
            )
        return jobs
    return [
        {
            "id": "image",
            "prompt": args.prompt,
            "output": str(args.output),
            "seed": args.seed,
            "size": args.size,
            "steps": args.steps,
        }
    ]


def write_job_phase(folder, phase, seconds, shared_load, peaks):
    field = "encode_seconds" if phase == "encode" else "generation_seconds"
    write_json(
        folder / f"{phase}.json",
        {
            "phase": phase,
            "timings": {field: seconds},
            "shared_model_load_seconds": shared_load,
            "memory": dict(peaks),
            "memory_scope": "Cumulative phase peak through this image; shared model remains loaded.",
        },
    )


def finish_job(job):
    folder = Path(job["output"])
    phases = [
        json.loads((folder / f"{phase}.json").read_text()) for phase in ("encode", "generate")
    ]
    processing = phases[0]["timings"]["encode_seconds"] + phases[1]["timings"]["generation_seconds"]
    write_json(
        folder / "benchmark.json",
        {
            "prompt": job["prompt"],
            "seed": job["seed"],
            "size": job["size"],
            "scheduler_steps": job["steps"],
            "processing_seconds": processing,
            "phases": phases,
            "timing_note": "Per-image processing excludes shared model loading and process startup.",
        },
    )


def worker(args):
    os.environ.update(HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", HF_HUB_DISABLE_TELEMETRY="1")
    import psutil
    import torch

    if not torch.backends.mps.is_available():
        raise RuntimeError("Metal acceleration is unavailable; run natively on Apple Silicon.")
    torch.set_num_threads(4)
    process = psutil.Process()
    peaks = {"rss_bytes": 0, "metal_allocated_bytes": 0, "metal_driver_bytes": 0}
    stopped = threading.Event()

    def sample():
        while not stopped.is_set():
            peaks["rss_bytes"] = max(peaks["rss_bytes"], process.memory_info().rss)
            peaks["metal_allocated_bytes"] = max(
                peaks["metal_allocated_bytes"], torch.mps.current_allocated_memory()
            )
            peaks["metal_driver_bytes"] = max(
                peaks["metal_driver_bytes"], torch.mps.driver_allocated_memory()
            )
            stopped.wait(0.2)

    monitor = threading.Thread(target=sample, daemon=True)
    monitor.start()
    started = time.monotonic()
    timings = {}
    jobs = load_jobs(args)
    base = args.bundle / "base"
    if args.phase == "encode":
        from optimum.quanto import QuantizedModelForCausalLM
        from safetensors.torch import save_file
        from transformers import AutoTokenizer

        print("Loading Quanto INT8 text encoder…", flush=True)
        wrapped = QuantizedModelForCausalLM.from_pretrained(
            str(args.bundle / "text-encoder-quanto-int8"),
            local_files_only=True,
        )
        model = wrapped._wrapped.eval().to("mps")
        tokenizer = AutoTokenizer.from_pretrained(str(base / "tokenizer"), local_files_only=True)
        timings["load_seconds"] = time.monotonic() - started
        for job in jobs:
            folder = Path(job["output"])
            print(f"Encoding: {job['id']}", flush=True)
            formatted = tokenizer.apply_chat_template(
                [{"role": "user", "content": job["prompt"]}],
                tokenize=False,
                add_generation_prompt=True,
                enable_thinking=True,
            )
            inputs = tokenizer(
                formatted,
                padding="max_length",
                max_length=128,
                truncation=True,
                return_tensors="pt",
            )
            if len(tokenizer(formatted).input_ids) > 128:
                raise ValueError("Benchmark prompt exceeds 128 tokens; shorten it.")
            inputs = {key: value.to("mps") for key, value in inputs.items()}
            encode_start = time.monotonic()
            print("Encoding prompt…", flush=True)
            with torch.inference_mode():
                result = model(**inputs, output_hidden_states=True, use_cache=False)
                embedding = result.hidden_states[-2][0][inputs["attention_mask"][0].bool()]
                if not torch.isfinite(embedding).all():
                    raise RuntimeError("The encoder produced non-finite prompt embeddings.")
                save_file(
                    {"prompt_embeds": embedding.contiguous().cpu()},
                    str(folder / "prompt.safetensors"),
                )
            torch.mps.synchronize()
            elapsed = time.monotonic() - encode_start
            write_job_phase(folder, "encode", elapsed, timings["load_seconds"], peaks)
            timings["encode_seconds"] = timings.get("encode_seconds", 0) + elapsed
    else:
        from diffusers import (
            AutoencoderKL,
            FlowMatchEulerDiscreteScheduler,
            GGUFQuantizationConfig,
            ZImagePipeline,
            ZImageTransformer2DModel,
        )
        from safetensors.torch import load_file

        print("Loading Q8 GGUF image transformer…", flush=True)
        from diffusers.models.model_loading_utils import load_gguf_checkpoint

        checkpoint = load_gguf_checkpoint(
            str(args.bundle / "transformer-gguf/z_image_nsfw_v2-Q8_0.gguf")
        )
        # This community conversion stores singleton pad-token axes squeezed out.
        # Restore their original shape without changing any values or weights.
        for name in ("cap_pad_token", "x_pad_token"):
            if name in checkpoint and checkpoint[name].ndim == 1:
                checkpoint[name] = checkpoint[name].unsqueeze(0)
        transformer = ZImageTransformer2DModel.from_single_file(
            checkpoint,
            config=str(base),
            subfolder="transformer",
            local_files_only=True,
            quantization_config=GGUFQuantizationConfig(compute_dtype=torch.bfloat16),
            dtype=torch.bfloat16,
            device_map={"": "mps"},
        )
        transformer.to("mps")
        del checkpoint
        import gc

        gc.collect()
        vae = AutoencoderKL.from_pretrained(
            str(base / "vae"), dtype=torch.float32, local_files_only=True
        )
        scheduler = FlowMatchEulerDiscreteScheduler.from_pretrained(
            str(base / "scheduler"), local_files_only=True
        )
        pipe = ZImagePipeline(
            scheduler=scheduler, vae=vae, transformer=transformer, text_encoder=None, tokenizer=None
        )
        # The encoder has exited; only generation components are resident now.
        vae.to("mps")
        vae.enable_slicing()
        vae.enable_tiling()
        timings["load_seconds"] = time.monotonic() - started
        for job in jobs:
            folder = Path(job["output"])
            embeddings = load_file(str(folder / "prompt.safetensors"))["prompt_embeds"].to(
                "mps", dtype=torch.bfloat16
            )
            generate_start = time.monotonic()

            def progress(pipeline, step, timestep, callback_kwargs, _started=generate_start):
                torch.mps.synchronize()
                print(
                    f"Step {step + 1}/{len(pipeline.scheduler.timesteps)}: {time.monotonic() - _started:.1f}s",
                    flush=True,
                )
                return callback_kwargs

            print(
                f"Generating {job['id']}: {job['size']}×{job['size']}, {job['steps']} steps, seed {job['seed']}…",
                flush=True,
            )
            with torch.inference_mode():
                image = pipe(
                    prompt_embeds=[embeddings],
                    height=job["size"],
                    width=job["size"],
                    num_inference_steps=job["steps"],
                    guidance_scale=0.0,
                    generator=torch.Generator(device="cpu").manual_seed(job["seed"]),
                    callback_on_step_end=progress,
                ).images[0]
            torch.mps.synchronize()
            elapsed = time.monotonic() - generate_start
            image.save(folder / "image.png")
            write_job_phase(folder, "generate", elapsed, timings["load_seconds"], peaks)
            finish_job(job)
            timings["generation_seconds"] = timings.get("generation_seconds", 0) + elapsed
            del image, embeddings
            torch.mps.empty_cache()
    stopped.set()
    monitor.join(timeout=2)
    timings["worker_seconds"] = time.monotonic() - started
    peaks["peak_rss_bytes"] = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    report = {"phase": args.phase, "timings": timings, "memory": peaks}
    (args.output / f"{args.phase}-worker.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--bundle",
        type=Path,
        default=Path(__file__).resolve().parents[2] / "data/model-tests/z-image-turbo-nsfw-v2-q8",
    )
    parser.add_argument("--output", type=Path)
    parser.add_argument("--prompt", default=DEFAULT_PROMPT)
    parser.add_argument("--size", type=int, choices=(256, 512, 768, 1024), default=512)
    parser.add_argument("--steps", type=int, default=9)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument(
        "--jobs",
        type=Path,
        help="JSON list of {id, prompt}; encode all, then generate all with shared model loads",
    )
    parser.add_argument("--phase", choices=("encode", "generate"), help=argparse.SUPPRESS)
    args = parser.parse_args()
    args.bundle = args.bundle.expanduser().resolve()
    args.output = (
        (args.output or args.bundle / "results" / time.strftime("%Y%m%d-%H%M%S"))
        .expanduser()
        .resolve()
    )
    args.output.mkdir(parents=True, exist_ok=True)
    if not 1 <= args.steps <= 50:
        parser.error("--steps must be between 1 and 50")
    if args.phase:
        worker(args)
        return
    jobs = load_jobs(args)
    prepare_runtime(args.bundle)
    started = time.monotonic()
    for phase, runtime in (("encode", ".quanto-runtime"), ("generate", ".generation-runtime")):
        python = args.bundle / runtime / "bin/python"
        command = [
            str(python),
            "-I",
            str(Path(__file__).resolve()),
            "--phase",
            phase,
            "--bundle",
            str(args.bundle),
            "--output",
            str(args.output),
            "--prompt",
            args.prompt,
            "--size",
            str(args.size),
            "--steps",
            str(args.steps),
            "--seed",
            str(args.seed),
        ]
        if args.jobs:
            command += ["--jobs", str(args.jobs.resolve())]
        phase_started = time.monotonic()
        child = subprocess.Popen(command)
        try:
            child.wait(timeout=600 * len(jobs))
        except BaseException:
            child.terminate()
            try:
                child.wait(timeout=10)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait()
            raise
        if child.returncode:
            raise RuntimeError(
                f"{phase} exited with status {child.returncode}; see the output above."
            )
        print(f"{phase} process total: {time.monotonic() - phase_started:.1f}s", flush=True)
    result = {
        "end_to_end_seconds": time.monotonic() - started,
        "jobs": jobs,
        "phases": [
            json.loads((args.output / f"{phase}-worker.json").read_text())
            for phase in ("encode", "generate")
        ],
        "memory_note": "Phase peaks include shared loading. Metal/RSS values overlap; do not sum.",
    }
    if args.jobs:
        write_json(args.output / "batch-benchmark.json", result)
        print(
            f"\nGenerated {len(jobs)} images. Batch report: {args.output / 'batch-benchmark.json'}"
        )
    else:
        report_path = args.output / "benchmark.json"
        single = json.loads(report_path.read_text())
        single["end_to_end_seconds"] = result["end_to_end_seconds"]
        single["worker_phases"] = result["phases"]
        write_json(report_path, single)
        print(f"\nImage: {args.output / 'image.png'}\nBenchmark: {report_path}")


if __name__ == "__main__":
    main()
