"""Pinned, benchmarked subtitle alignment model and its language limits."""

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
