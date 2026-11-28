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


@pytest.mark.parametrize("mode", ["text", "image", "inpaint"])
def test_diffusers_selects_correct_pipeline_and_forwards_strength(monkeypatch, capsys, mode):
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
            return SimpleNamespace(images=[Image.new("RGB", (256, 256), "blue")])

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
            AutoPipelineForText2Image=factory("text"),
            AutoPipelineForImage2Image=factory("image"),
            AutoPipelineForInpainting=factory("inpaint"),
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
    if mode != "text":
        request.update(image=encode(Image.new("RGB", (256, 256), "red")), strength=0.6)
    if mode == "inpaint":
        from PIL import ImageDraw

        mask = Image.new("L", (256, 256), 0)
        ImageDraw.Draw(mask).rectangle((0, 0, 127, 255), fill=255)
        request["mask"] = encode(mask)
    diffusion_worker.main(request)
    assert calls[0] == mode
    assert ("image" in calls[1]) == (mode != "text")
    if mode != "text":
        assert calls[1]["strength"] == 0.6
        assert calls[1]["image"].size == (256, 256)
    output = capsys.readouterr().out
    assert '"event": "done"' in output
    if mode == "inpaint":
        import json

        result = json.loads(output.splitlines()[-1])
        image = Image.open(io.BytesIO(base64.b64decode(result["image"])))
        assert image.getpixel((200, 128)) == (255, 0, 0)
        assert image.getpixel((40, 128)) == (0, 0, 255)


def test_mask_requires_source_dimensions_and_nonempty_edit_area():
    source = base64.b64decode(encode(Image.new("RGB", (40, 20))))
    with pytest.raises(ValueError, match="dimensions"):
        image_input.prepare_mask(encode(Image.new("L", (20, 20), 255)), source)
    with pytest.raises(ValueError, match="Paint"):
        image_input.prepare_mask(encode(Image.new("L", (40, 20))), source)
    result = image_input.prepare_mask(encode(Image.new("L", (40, 20), 180)), source, (32, 32))
    with Image.open(io.BytesIO(result)) as mask:
        assert mask.mode == "L" and mask.size == (32, 32)
        assert mask.getextrema() == (255, 255)


def test_transparent_mask_pixels_preserve_source():
    source = base64.b64decode(encode(Image.new("RGB", (20, 20))))
    with pytest.raises(ValueError, match="Paint"):
        image_input.prepare_mask(encode(Image.new("RGBA", (20, 20), (255, 255, 255, 0))), source)


def test_inpainting_cannot_publish_a_result_that_changes_protected_pixels():
    from PIL import ImageDraw

    source = Image.new("RGB", (32, 32), "red")
    mask = Image.new("L", (32, 32))
    ImageDraw.Draw(mask).rectangle((0, 0, 15, 31), fill=255)
    invalid = base64.b64decode(encode(Image.new("RGB", (32, 32), "blue")))
    with pytest.raises(RuntimeError, match="unpainted"):
        image_input.verify_preserved(encode(source), encode(mask), invalid, (32, 32))
    valid = Image.composite(Image.new("RGB", (32, 32), "blue"), source, mask)
    image_input.verify_preserved(
        encode(source), encode(mask), base64.b64decode(encode(valid)), (32, 32)
    )
