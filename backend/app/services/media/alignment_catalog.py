"""Pinned subtitle alignment models and their language limits."""

MODEL = "mlx-community/Qwen3-ForcedAligner-0.6B-8bit"
REVISION = "0e1a68e91d815300c7c9754b2a7639378b23db15"
LANGUAGES = (
    "Chinese",
    "Cantonese",
    "English",
    "French",
    "German",
    "Italian",
    "Japanese",
    "Korean",
    "Portuguese",
    "Russian",
    "Spanish",
)
FILES = {
    "config.json",
    "generation_config.json",
    "preprocessor_config.json",
    "tokenizer_config.json",
    "chat_template.json",
    "merges.txt",
    "vocab.json",
    "model.safetensors",
    "model.safetensors.index.json",
}
MAX_PCM = 30 * 32000
MAX_TEXT = 10000
MAX_BODY = 2_000_000

TORCH_MODEL = "Qwen/Qwen3-ForcedAligner-0.6B"
TORCH_REVISION = "c7cbfc2048c462b0d63a45797104fc9db3ad62b7"
TORCH_FILES = FILES - {"model.safetensors.index.json"}
QWEN_PACKAGE = "qwen-asr==0.0.6"
BACKENDS = {
    "mlx": {"model": MODEL, "revision": REVISION, "files": FILES, "label": "MLX · 8-bit"},
    "torch-cpu": {
        "model": TORCH_MODEL,
        "revision": TORCH_REVISION,
        "files": TORCH_FILES,
        "label": "PyTorch · CPU · FP32",
        "torch": "torch==2.15.0+cpu",
        "index": "https://download.pytorch.org/whl/cpu",
    },
    "torch-cuda": {
        "model": TORCH_MODEL,
        "revision": TORCH_REVISION,
        "files": TORCH_FILES,
        "label": "PyTorch · NVIDIA · BF16/FP16",
        "torch": "torch==2.15.0+cu132",
        "index": "https://download.pytorch.org/whl/cu132",
    },
}


def specification(backend):
    if backend not in BACKENDS:
        raise ValueError("Unsupported subtitle alignment backend")
    return BACKENDS[backend]
