import base64
import io

import pytest
from PIL import Image

from app.services import diffusion, klein_image
from app.services.klein_image_worker import verified_blob


def test_capabilities_and_profile_gating():
    capabilities = diffusion.capabilities(klein_image.MODEL, "apple_medium")
    assert capabilities["multi_reference"] is True
    assert capabilities["max_references"] == 3
    assert capabilities["img2img"] is False and capabilities["inpainting"] is False
    assert capabilities["defaults"]["steps"] == 4
    assert klein_image.MODEL not in diffusion.specifications("apple_small")
    assert klein_image.MODEL not in diffusion.specifications("nvidia_large")


def test_reference_normalization_orients_flattens_and_preserves_aspect():
    buffer = io.BytesIO()
    image = Image.new("RGBA", (1200, 600), (0, 0, 0, 0))
    image.save(buffer, "PNG")
    data = klein_image.normalize_references([base64.b64encode(buffer.getvalue()).decode()])[0]
    with Image.open(io.BytesIO(data)) as output:
        assert output.size == (512, 256)
        assert output.mode == "RGB" and output.getpixel((100, 100)) == (255, 255, 255)
    for values in ([], ["bad"] * 4, ["bad"]):
        with pytest.raises(ValueError):
            klein_image.normalize_references(values)


def test_local_weight_import_rejects_bad_checksums_and_paths(tmp_path):
    for layer in (
        {"digest": "../../other", "size": 1},
        {"digest": "sha256:" + "0" * 64, "size": 2},
    ):
        with pytest.raises(ValueError):
            verified_blob(tmp_path, layer)


def test_klein_readiness_does_not_depend_on_original_ollama_path(tmp_path, monkeypatch):
    import json

    monkeypatch.setattr(klein_image, "assets", lambda: tmp_path)
    monkeypatch.setattr(klein_image.apple_image, "runtime_ready", lambda stage: True)
    (tmp_path / "tensor").write_bytes(b"retained")
    (tmp_path / "installed.json").write_text(
        json.dumps({"version": 1, "source_sha256": klein_image.SOURCE_SHA, "files": {"tensor": 8}})
    )
    assert klein_image.installed()
    (tmp_path / "tensor").unlink()
    assert not klein_image.installed()
