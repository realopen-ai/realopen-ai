import base64
import io
import os
from contextlib import nullcontext
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from PIL import Image

from app.services.images import input as image_input, diffusion_worker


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
    environment_keys = ("HF_HOME", "HF_HUB_OFFLINE", "HF_HUB_DISABLE_TELEMETRY")
    before = {name: os.environ.get(name) for name in environment_keys}
    # main normally runs in its own process. Direct unit calls must restore its
    # environment changes before the next test (including the voice tests).
    with patch.dict(os.environ):
        diffusion_worker.main(request)
        assert os.environ["HF_HUB_OFFLINE"] == "1"
    assert {name: os.environ.get(name) for name in environment_keys} == before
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


def test_mask_exif_rotation_matches_source_even_for_square_images():
    source = Image.new("RGB", (8, 8), "red")
    mask = Image.new("L", (8, 8))
    from PIL import ImageDraw

    ImageDraw.Draw(mask).rectangle((0, 0, 3, 7), fill=255)
    mask.getexif()[274] = 6
    stream = io.BytesIO()
    mask.save(stream, "PNG", exif=mask.getexif())
    working = image_input.normalize(
        encode(source), base64.b64encode(stream.getvalue()).decode(), (8, 8)
    )
    with Image.open(io.BytesIO(working.mask)) as result:
        assert result.getpixel((4, 1)) == 255
        assert result.getpixel((4, 6)) == 0


def test_working_mask_and_source_share_center_crop_and_white_transparency():
    source = Image.new("RGBA", (64, 32), (255, 0, 0, 0))
    mask = Image.new("L", (32, 32))
    mask.putpixel((16, 16), 255)
    working = image_input.normalize(encode(source), encode(mask), (32, 32))
    with Image.open(io.BytesIO(working.source)) as result:
        assert result.size == (32, 32) and result.getpixel((16, 16)) == (255, 255, 255)
    with Image.open(io.BytesIO(working.mask)) as result:
        assert result.size == (32, 32) and result.getpixel((16, 16)) == 255


@pytest.mark.parametrize("full", [False, True])
def test_unchanged_inpainting_is_not_published(full):
    source = Image.new("RGB", (16, 16), "red")
    mask = Image.new("L", source.size, 255 if full else 0)
    if not full:
        mask.putpixel((4, 4), 255)
    with pytest.raises(RuntimeError, match="unchanged"):
        image_input.verify_preserved(
            encode(source), encode(mask), base64.b64decode(encode(source)), source.size
        )


@pytest.mark.parametrize(
    "bad",
    [
        {"width": 17},
        {"seed": True},
        {"seed": -1},
        {"seed": 2},
        {"original_width": 20},
        {"image": "bad!"},
    ],
)
def test_worker_output_metadata_cannot_disagree_with_pixels_or_requested_seed(bad):
    encoded = encode(Image.new("RGB", (16, 16), "red"))
    result = {"image": encoded, "width": 16, "height": 16, "seed": 42, **bad}
    with pytest.raises(RuntimeError):
        image_input.validate_output(result, (16, 16), 42, 1)


def test_rgb_png_colour_key_transparency_is_composited_on_white():
    image = Image.new("RGB", (8, 8), "black")
    stream = io.BytesIO()
    image.save(stream, "PNG", transparency=(0, 0, 0))
    encoded = base64.b64encode(stream.getvalue()).decode()
    working = image_input.normalize(encoded, None, (8, 8))
    with Image.open(io.BytesIO(working.source)) as result:
        assert "transparency" not in result.info
        assert result.getpixel((4, 4)) == (255, 255, 255)
