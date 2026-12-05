"""Pinned model contracts shared by API and isolated video workers."""

MODEL = "ltx:Lightricks/LTX-Video-2B-0.9.8"
DISTILLED = "ltx:Lightricks/LTX-Video-13B-0.9.8-distilled"
DEV = "ltx:Lightricks/LTX-Video-13B-0.9.8-dev"
REPO = "Lightricks/LTX-Video"
REVISION = "8984fa25007f376c1a299016d0957a37a2f797bb"
CONFIG_REPO = "Lightricks/LTX-Video-0.9.8-13B-distilled"
CONFIG_REVISION = "7c64400e1861cc0d7b98d570a1926d5408ec60cd"
MODELS = {
    MODEL: dict(
        key="2b",
        label="LTX-Video 2B · Fast",
        checkpoint="ltxv-2b-0.9.8-distilled.safetensors",
        layers=28,
        dim=2048,
        head_dim=64,
        steps=8,
        guidance=1.0,
        min_ram=16,
    ),
    DISTILLED: dict(
        key="13b-distilled",
        label="LTX-Video 13B · Balanced",
        checkpoint="ltxv-13b-0.9.8-distilled.safetensors",
        layers=48,
        dim=4096,
        head_dim=128,
        steps=8,
        guidance=1.0,
        min_ram=32,
    ),
    DEV: dict(
        key="13b-dev",
        label="LTX-Video 13B dev · Quality",
        checkpoint="ltxv-13b-0.9.8-dev.safetensors",
        layers=48,
        dim=4096,
        head_dim=128,
        steps=30,
        guidance=3.0,
        min_ram=48,
    ),
}
PROFILES = {
    "apple_medium": (MODEL,),
    "apple_large": (MODEL, DISTILLED),
    "apple_xlarge": (DISTILLED, MODEL),
    "nvidia_medium": (MODEL, DISTILLED),
    "nvidia_large": (DISTILLED, MODEL),
    "nvidia_xlarge": (DISTILLED, DEV, MODEL),
}


def selection(model=None, profile=None):
    candidates = PROFILES.get(profile, ())
    selected = model or (candidates[0] if candidates else MODEL)
    if selected not in MODELS or (profile is not None and selected not in candidates):
        raise ValueError("Choose a video model supported by this hardware profile.")
    return selected, MODELS[selected]


def backend(profile):
    return "cuda" if profile.startswith("nvidia_") else "mlx"


def offload_policy(profile, vram_gib):
    # Leave VRAM for activations and tiled decoding, including on 16 GB cards.
    return "sequential" if vram_gib < 23 else "model"
