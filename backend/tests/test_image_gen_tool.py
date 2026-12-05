"""Agent tool tests for generated images, progress, seeds, and provider settings."""

import asyncio
import base64
import io
from unittest.mock import AsyncMock

import pytest
from PIL import Image
from app.agent.tools import image_gen, config_store


@pytest.fixture
def generate(monkeypatch):
    buffer = io.BytesIO()
    Image.new("RGB", (2, 2)).save(buffer, "PNG")
    mock = AsyncMock(
        return_value={
            "image": buffer.getvalue(),
            "provider": "Diffusers",
            "seed": 7,
            "width": 2,
            "height": 2,
        }
    )
    monkeypatch.setattr(image_gen.image_gen_service, "generate", mock)
    monkeypatch.setattr(
        config_store, "resolve_tool_model", AsyncMock(return_value="diffusers:test")
    )
    return mock


@pytest.mark.asyncio
async def test_image_metadata_and_png_survive_tool_result(generate):
    result = await image_gen.ImageGenTool().execute(prompt="heart diagram", seed=7)
    assert result.success and result.tool_call.status == "completed"
    output = result.tool_call.gen_results[0]
    assert output["filename"].endswith(".png") and output["seed"] == 7
    Image.open(io.BytesIO(base64.b64decode(output["data"]))).verify()
    assert result.tool_call.image_description == "heart diagram"


@pytest.mark.asyncio
async def test_real_progress_is_sent_to_parent_tool_call(generate):
    async def run(*args, **kwargs):
        kwargs["on_progress"](
            {
                "event": "progress",
                "stage": "Generating image",
                "completed": 1,
                "total": 4,
            }
        )
        return generate.return_value

    generate.side_effect = run
    queue = asyncio.Queue()
    await image_gen.ImageGenTool().execute(
        prompt="heart", _event_queue=queue, _parent_tool_call_id="parent"
    )
    event = await queue.get()
    assert event["id"] == "parent" and event["progress"]["completed"] == 1
    assert event["progress"]["total"] == 4


@pytest.mark.asyncio
async def test_cancel_propagates_instead_of_returning_an_image(generate):
    generate.side_effect = asyncio.CancelledError
    with pytest.raises(asyncio.CancelledError):
        await image_gen.ImageGenTool().execute(prompt="heart")


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "prompt,seed", [("", None), ("x" * 4001, None), ("heart", -1), ("heart", True)]
)
async def test_invalid_input_never_starts_generation(generate, prompt, seed):
    result = await image_gen.ImageGenTool().execute(prompt=prompt, seed=seed)
    assert not result.success
    generate.assert_not_awaited()


@pytest.mark.asyncio
async def test_worker_failure_is_not_reported_as_generated(generate):
    generate.side_effect = RuntimeError("Not enough GPU memory")
    result = await image_gen.ImageGenTool().execute(prompt="heart")
    assert not result.success and result.tool_call.status == "error"
    assert not result.tool_call.gen_results and "GPU memory" in result.output


@pytest.mark.parametrize("value", [0, -1, 7201, True, "90", float("nan")])
def test_invalid_timeout_is_rejected(value):
    with pytest.raises(ValueError):
        image_gen._validate_image_gen_custom({"providers": {"diffusers": {"timeout_s": value}}})


def test_config_is_profile_selected_and_comfyui_is_not_enabled():
    assert image_gen.IMAGE_GEN_CONFIG.profile_models is not None
    assert image_gen.IMAGE_GEN_CONFIG.custom_defaults == {
        "providers": {"diffusers": {"enabled": True, "timeout_s": 600, "release_chat_model": True}}
    }
    with pytest.raises(ValueError):
        image_gen._validate_image_gen_custom({"providers": {"comfyui": {"enabled": True}}})


@pytest.mark.asyncio
async def test_original_is_retained_for_enhancement_but_not_sent_to_model(generate):
    generate.return_value.update(
        original_data="original-image-base64",
        original_width=768,
        original_height=768,
        upscaler="span",
    )
    result = await image_gen.ImageGenTool().execute(prompt="a red mug")
    assert result.success
    assert result.tool_call.gen_results[0]["original_data"] == "original-image-base64"
    assert "original-image-base64" not in result.output
    assert '"upscaler": "span"' in result.output


@pytest.mark.asyncio
async def test_img2img_uses_only_explicit_current_turn_reference(generate, monkeypatch):
    monkeypatch.setattr(image_gen.diffusion, "specification", lambda model: {"steps": 9})
    encoded = base64.b64encode(generate.return_value["image"]).decode()
    result = await image_gen.ImageGenTool().execute(
        prompt="a watercolor house", reference_image=1, strength=0.5, _images=[encoded]
    )
    assert result.success
    assert generate.await_args.kwargs["strength"] == 0.5
    assert generate.await_args.kwargs["image"] == encoded
    assert result.tool_call.gen_results[0]["mode"] == "img2img"
    generate.reset_mock()
    for arguments in (
        {"reference_image": 2},
        {"reference_image": True},
        {"lens_image_id": "unseen"},
        {"reference_image": 1, "lens_image_id": "unseen"},
        {"reference_image": 1, "strength": True},
    ):
        assert not (
            await image_gen.ImageGenTool().execute(prompt="a house", _images=[encoded], **arguments)
        ).success
    generate.assert_not_awaited()


@pytest.mark.asyncio
async def test_img2img_accepts_authorized_lens_source(generate, monkeypatch):
    from uuid import uuid4
    from app.db import session
    from app.services.lens import index

    monkeypatch.setattr(image_gen.diffusion, "specification", lambda model: {"steps": 9})
    image_id = str(uuid4())
    row = object()

    class DB:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            pass

        async def get(self, model, ident):
            assert str(ident) == image_id
            return row

    monkeypatch.setattr(session, "async_session_factory", DB)
    monkeypatch.setattr(
        index, "source_bytes", AsyncMock(return_value=generate.return_value["image"])
    )
    result = await image_gen.ImageGenTool().execute(
        prompt="a watercolor house",
        lens_image_id=image_id,
        _lens_matches={image_id: {"image_id": image_id}},
    )
    assert result.success
    assert (
        generate.await_args.kwargs["image"]
        == base64.b64encode(generate.return_value["image"]).decode()
    )


@pytest.mark.asyncio
async def test_inpainting_requires_explicit_attached_mask(generate, monkeypatch):
    monkeypatch.setattr(image_gen.diffusion, "specification", lambda model: {"steps": 9})
    source = base64.b64encode(generate.return_value["image"]).decode()
    buffer = io.BytesIO()
    Image.new("L", (2, 2), 255).save(buffer, "PNG")
    mask = base64.b64encode(buffer.getvalue()).decode()
    result = await image_gen.ImageGenTool().execute(
        prompt="a blue house", reference_image=1, mask_reference_image=2, _images=[source, mask]
    )
    assert result.success
    assert generate.await_args.kwargs["mask"] == mask
    assert generate.await_args.kwargs["strength"] == 1.0
    assert result.tool_call.gen_results[0]["mode"] == "inpaint"
    generate.reset_mock()
    for args in (
        {"mask_reference_image": 2},
        {"reference_image": 1, "mask_reference_image": 3},
        {"reference_image": 1, "mask_reference_image": True},
    ):
        assert not (
            await image_gen.ImageGenTool().execute(prompt="a house", _images=[source, mask], **args)
        ).success
    generate.assert_not_awaited()


@pytest.mark.asyncio
async def test_three_attached_references_are_ordered_and_capability_checked(generate, monkeypatch):
    from app.services.images.klein_image import MODEL

    monkeypatch.setattr(config_store, "resolve_tool_model", AsyncMock(return_value=MODEL))
    attached = []
    for color in ("red", "blue", "green"):
        buffer = io.BytesIO()
        Image.new("RGB", (32, 32), color).save(buffer, "PNG")
        attached.append(base64.b64encode(buffer.getvalue()).decode())
    result = await image_gen.ImageGenTool().execute(
        prompt="combine image 1 and image 2 and image 3",
        reference_images=[3, 1, 2],
        _images=attached,
    )
    assert result.success
    assert generate.await_args.kwargs["references"] == [attached[i] for i in (2, 0, 1)]
    assert result.tool_call.gen_results[0]["reference_count"] == 3
    generate.reset_mock()
    for references in ([], [0], [True], [4], [1, 2, 3, 1]):
        result = await image_gen.ImageGenTool().execute(
            prompt="combine", reference_images=references, _images=attached
        )
        assert not result.success
    generate.assert_not_awaited()
    result = await image_gen.ImageGenTool().execute(
        prompt="combine", reference_images=[1], strength=0.8, _images=attached
    )
    assert not result.success
