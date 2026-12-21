"""Offline, isolated FLUX.2 Klein reference generation and local weight import."""

import gc
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import sys
import tempfile

MANIFEST_SHA = "50a0c0ab15ac55078483105dc0aa5d0e3ba6a5103309f511adb85f3e3ab186e3"


def emit(event, **data):
    print(json.dumps({"event": event, **data}), flush=True)


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def prepare(request):
    source = Path(request["ollama_root"])
    manifest = source / "manifests/registry.ollama.ai/x/flux2-klein/4b"
    if not manifest.is_file():
        raise ValueError(
            "Install x/flux2-klein:4b in Ollama first, then prepare its local MLX copy. No download was started."
        )
    if digest(manifest) != MANIFEST_SHA:
        raise ValueError("The installed Klein checkpoint is not the supported pinned version.")
    layers = json.loads(manifest.read_text())["layers"]
    target = Path(request["model_root"])
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".klein-", dir=target.parent) as temporary:
        staging = Path(temporary) / "model"
        staging.mkdir()
        (staging / "tensors").mkdir()
        tensor_index = {}
        for index, layer in enumerate(layers):
            name = layer.get("name", "")
            if layer["mediaType"] == "application/vnd.ollama.image.tensor":
                blob = verified_blob(source, layer)
                relative = "tensors/" + blob.name
                destination = staging / relative
                if not destination.exists():
                    try:
                        os.link(blob, destination)
                    except OSError as exc:
                        raise RuntimeError(
                            "Klein needs its local weights on the same disk as app data to share storage. No original files were changed."
                        ) from exc
                tensor_index[name] = relative
                if index % 100 == 0:
                    emit("status", message=f"Verifying local Klein weights ({index}/{len(layers)})")
            elif layer["mediaType"] == "application/vnd.ollama.image.license":
                shutil.copyfile(verified_blob(source, layer), staging / "LICENSE")
            elif name.endswith(".json"):
                relative = Path(name)
                if relative.is_absolute() or ".." in relative.parts:
                    raise ValueError("Invalid Klein asset path.")
                destination = staging / relative
                destination.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(verified_blob(source, layer), destination)
        (staging / "tensor-index.json").write_text(json.dumps(tensor_index))
        validate_bundle(staging)
        files = {
            str(p.relative_to(staging)): p.stat().st_size for p in staging.rglob("*") if p.is_file()
        }
        (staging / "installed.json").write_text(
            json.dumps({"version": 1, "source_sha256": MANIFEST_SHA, "files": files})
        )
        previous = Path(temporary) / "previous"
        if target.exists():
            target.replace(previous)
        try:
            staging.replace(target)
        except BaseException:
            if previous.exists():
                previous.replace(target)
            raise
    emit("done")


def verified_blob(root, layer):
    expected = layer.get("digest", "")
    if not re.fullmatch(r"sha256:[0-9a-f]{64}", expected):
        raise ValueError("Invalid Klein checksum.")
    path = root / "blobs" / expected.replace(":", "-")
    if not path.is_file() or path.stat().st_size != layer["size"] or digest(path) != expected[7:]:
        raise ValueError(
            "The installed Klein weights are incomplete or damaged. Repair Klein in Ollama first."
        )
    return path


def reserve_tensor_file_handles(tensor_count):
    """MLX lazily keeps tensor files open until evaluation; reserve worker-only headroom."""
    import resource

    required = tensor_count + 128
    soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
    if soft == resource.RLIM_INFINITY or soft >= required:
        return
    if hard != resource.RLIM_INFINITY and hard < required:
        raise RuntimeError("Klein cannot load: the worker open-file limit is too low.")
    try:
        resource.setrlimit(resource.RLIMIT_NOFILE, (required, hard))
    except (OSError, ValueError) as exc:
        raise RuntimeError("Klein cannot increase its worker open-file limit.") from exc


def validate_bundle(path, editing=True):
    import mlx.core as mx
    from mlx import nn
    from mlx.utils import tree_flatten, tree_unflatten
    from mflux.models.common.config import ModelConfig
    from mflux.models.common.compute_precision import ComputePrecision
    from mflux.models.common.weights.loading.loaded_weights import LoadedWeights, MetaData
    from mflux.models.common.weights.mapping.weight_mapper import WeightMapper
    from mflux.models.flux2.flux2_initializer import Flux2Initializer
    from mflux.models.flux2.variants import Flux2Klein, Flux2KleinEdit
    from mflux.models.flux2.weights.flux2_weight_mapping import Flux2WeightMapping

    index = json.loads((path / "tensor-index.json").read_text())
    reserve_tensor_file_handles(len(index))
    components = {}
    flat = {}
    for component in ("vae", "transformer", "text_encoder"):
        mapping = WeightMapper._build_flat_mapping(
            getattr(Flux2WeightMapping, "get_" + component + "_mapping")(), 20, 36
        )
        weights = {}
        for name, relative in index.items():
            if not name.startswith(component + "/"):
                continue
            blob = path / relative
            if not blob.resolve().is_relative_to(path.resolve()):
                raise ValueError("Invalid local Klein tensor path.")
            key = name.split("/", 1)[1]
            suffix = None
            for old, new in ((".weight_scale", ".scales"), (".weight_qbias", ".biases")):
                if key.endswith(old):
                    key, suffix = key[: -len(old)] + ".weight", new
                    break
            destinations = mapping.get(key)
            if key == "bn.num_batches_tracked":
                continue
            if not destinations:
                raise ValueError("Unsupported Klein tensor: " + name)
            value = mx.load(str(blob), format="safetensors")["data"]
            for destination, transform in destinations:
                if suffix:
                    destination = destination[: -len(".weight")] + suffix
                elif transform:
                    value = transform(value)
                weights[destination] = value
        flat[component] = weights
        components[component] = tree_unflatten(list(weights.items()))
    loaded = LoadedWeights(
        components=components, meta_data=MetaData(quantization_level=4, mflux_version="0.24.0")
    )

    class LocalKlein(Flux2KleinEdit if editing else Flux2Klein):
        def __init__(self, loaded):
            nn.Module.__init__(self)
            self.small_text_encoder = False
            self.small_decoder = False
            Flux2Initializer._init_config(self, ModelConfig.flux2_klein_4b())
            Flux2Initializer._init_tokenizers(self, str(path))
            # Exact single-user, thinking-disabled branch of the upstream Qwen3
            # tokenizer/chat_template.jinja; Ollama does not store that file.
            self.tokenizers[
                "qwen3"
            ].template = (
                "<|im_start|>user\n{}<|im_end|>\n<|im_start|>assistant\n<think>\n\n</think>\n\n"
            )
            Flux2Initializer._init_models(self)
            Flux2Initializer._apply_weights(self, loaded, None)
            self.lora_paths, self.lora_scales = [], []
            self.compute_precision = ComputePrecision(None)

        def _encode_prompt_pair(self, **kwargs):
            encoded = super()._encode_prompt_pair(**kwargs)
            mx.eval(*[value for value in encoded if value is not None])
            self.text_encoder = None
            gc.collect()
            mx.clear_cache()
            return encoded

    model = LocalKlein(loaded)
    for component, saved in flat.items():
        expected = dict(tree_flatten(getattr(model, component).parameters()))
        if component == "text_encoder":
            expected.pop(
                "rotary_emb.inv_freq", None
            )  # Deterministic RoPE buffer from the pinned architecture.
        if set(saved) != set(expected):
            raise ValueError(
                "Klein parameter mismatch: "
                + component
                + " "
                + str(sorted(set(saved) ^ set(expected))[:12])
            )
        if any(saved[key].shape != value.shape for key, value in expected.items()):
            raise ValueError("Klein tensor dimensions do not match the supported model.")
    return model


def generate(request):
    import mlx.core as mx

    emit("status", message="Loading Klein reference model")
    model = validate_bundle(Path(request["model_root"]), editing=bool(request["references"]))

    # References are already normalized, capped independently, and remain ordered.
    class Progress:
        def call_in_loop(self, t, seed, prompt, latents, config, time_steps):
            if not bool(mx.all(mx.isfinite(latents)).item()):
                raise RuntimeError("Klein produced invalid values. Try a different seed.")
            emit(
                "progress",
                stage="Combining reference images",
                completed=t + 1,
                total=config.num_inference_steps,
            )

    from mflux.callbacks.instances.memory_saver import MemorySaver

    model.callbacks.register(
        MemorySaver(model, keep_transformer=False, cache_limit_bytes=256 * 1024**2)
    )
    model.callbacks.register(Progress())
    result = model.generate_image(
        seed=request["seed"],
        prompt=request["prompt"],
        **(
            {"image_paths": request["references"], "use_kv_cache": False}
            if request["references"]
            else {}
        ),
        width=request["width"],
        height=request["height"],
        num_inference_steps=request["steps"],
    )
    result.image.save(request["output"])
    emit("done")


if __name__ == "__main__":
    os.environ["HF_HUB_OFFLINE"] = "1"
    os.environ["TRANSFORMERS_OFFLINE"] = "1"
    try:
        request = json.loads(sys.stdin.read())
        if request["operation"] == "prepare":
            prepare(request)
        elif request["operation"] == "generate":
            generate(request)
        else:
            raise ValueError("Unknown Klein operation.")
    except Exception as exc:
        emit("error", message=str(exc))
        raise SystemExit(1)
