import base64
import io

import pytest
from PIL import Image

from app.services.images import diffusion, klein_image
from app.services.images.klein_image_worker import verified_blob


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


@pytest.mark.parametrize(
    "soft,hard,expected", [(256, 4096, (1658, 4096)), (4096, 4096, None), (None, None, None)]
)
def test_tensor_loader_reserves_worker_file_handles(monkeypatch, soft, hard, expected):
    import resource
    from app.services.images.klein_image_worker import reserve_tensor_file_handles

    if soft is None:
        soft = hard = resource.RLIM_INFINITY
    changed = []
    monkeypatch.setattr(resource, "getrlimit", lambda kind: (soft, hard))
    monkeypatch.setattr(resource, "setrlimit", lambda kind, limits: changed.append(limits))
    reserve_tensor_file_handles(1530)
    assert changed == ([] if expected is None else [expected])


def test_tensor_loader_reports_insufficient_hard_limit(monkeypatch):
    import resource
    from app.services.images.klein_image_worker import reserve_tensor_file_handles

    monkeypatch.setattr(resource, "getrlimit", lambda kind: (256, 512))
    with pytest.raises(RuntimeError, match="open-file limit"):
        reserve_tensor_file_handles(1530)


def test_tensor_loader_reports_limit_change_failure(monkeypatch):
    import resource
    from app.services.images.klein_image_worker import reserve_tensor_file_handles

    monkeypatch.setattr(resource, "getrlimit", lambda kind: (256, 4096))

    def denied(*args):
        raise OSError("denied")

    monkeypatch.setattr(resource, "setrlimit", denied)
    with pytest.raises(RuntimeError, match="open-file limit"):
        reserve_tensor_file_handles(1530)
