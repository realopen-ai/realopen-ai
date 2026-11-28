import base64
import io
from contextlib import nullcontext
from types import SimpleNamespace

import pytest
from PIL import Image

from app.services import image_input, diffusion_worker


def encode(image, format="PNG"):
    stream = io.BytesIO()
    image.save(stream, format)
    return base64.b64encode(stream.getvalue()).decode()


def test_source_is_center_cropped_with_white_transparency_background():
    encoded = encode(Image.new("RGBA", (64, 32), (255, 0, 0, 0)))
    data = image_input.prepare(encoded, (32, 48))
    with Image.open(io.BytesIO(data)) as source:
        assert source.size == (32, 48)
        assert source.mode == "RGB"
        assert source.getpixel((16, 24)) == (255, 255, 255)


def test_exif_orientation_is_applied_before_crop():
    image = Image.new("RGB", (40, 20), "red")
    image.getexif()[274] = 6
    stream = io.BytesIO()
    image.save(stream, "JPEG", exif=image.getexif())
    data = image_input.prepare(base64.b64encode(stream.getvalue()).decode())
    with Image.open(io.BytesIO(data)) as source:
        assert source.size == (20, 40)


@pytest.mark.parametrize(
    "source", ["", "not base64!", base64.b64encode(b"not an image").decode(), "a" * 28_000_001]
)
def test_invalid_source_is_rejected(source):
    with pytest.raises(ValueError):
        image_input.prepare(source)


@pytest.mark.parametrize(
    "strength,steps", [(True, 9), (0, 9), (1.1, 9), (float("nan"), 9), (float("inf"), 9), (0.1, 4)]
)
def test_invalid_or_zero_step_strength_is_rejected(strength, steps):
    with pytest.raises(ValueError):
        image_input.validate_strength(strength, steps)


def test_valid_strength_extremes():
    assert image_input.validate_strength(0.1, 10) == 0.1
    assert image_input.validate_strength(1, 1) == 1


@pytest.mark.parametrize("with_image", [False, True])
def test_diffusers_selects_correct_pipeline_and_forwards_strength(monkeypatch, capsys, with_image):
    import sys

    calls = []

    class Pipe:
        vae = SimpleNamespace(enable_slicing=lambda: None)

        def set_progress_bar_config(self, **kwargs):
            pass

        def to(self, device):
            pass

        def __call__(self, **kwargs):
            calls.append(kwargs)
            return SimpleNamespace(images=[Image.new("RGB", (256, 256))])

    def factory(kind):
        def load(*args, **kwargs):
            calls.append(kind)
            return Pipe()

        return SimpleNamespace(from_pretrained=load)

    torch = SimpleNamespace(
        float16="float16",
        cuda=SimpleNamespace(is_available=lambda: True),
        inference_mode=nullcontext,
        Generator=lambda **kwargs: SimpleNamespace(manual_seed=lambda seed: seed),
    )
    monkeypatch.setitem(sys.modules, "torch", torch)
    monkeypatch.setitem(
        sys.modules,
        "diffusers",
        SimpleNamespace(
            AutoPipelineForText2Image=factory("text"), AutoPipelineForImage2Image=factory("image")
        ),
    )
    request = {
        "hf_home": "/tmp/test-hf",
        "operation": "generate",
        "device": "cuda",
        "prompt": "a red house",
        "seed": 42,
        "spec": {
            "repo": "local-test",
            "revision": "pinned",
            "width": 256,
            "height": 256,
            "steps": 4,
            "guidance_scale": 0,
        },
    }
    if with_image:
        request.update(image=encode(Image.new("RGB", (256, 256))), strength=0.6)
    diffusion_worker.main(request)
    assert calls[0] == ("image" if with_image else "text")
    assert ("image" in calls[1]) == with_image
    if with_image:
        assert calls[1]["strength"] == 0.6
        assert calls[1]["image"].size == (256, 256)
    assert '"event": "done"' in capsys.readouterr().out
