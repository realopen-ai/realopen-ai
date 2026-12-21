"""Moved image services keep isolated worker loading and shared runtime contracts."""

import json
from pathlib import Path
import subprocess
import sys


def test_isolated_workers_load_siblings_without_importing_model_frameworks():
    folder = Path(__file__).parents[1] / "app/services/images"
    code = """
import importlib.util, json, pathlib, sys
folder = pathlib.Path(sys.argv[1])
spec = importlib.util.spec_from_file_location('apple_worker', folder / 'apple_image_worker.py')
worker = importlib.util.module_from_spec(spec)
spec.loader.exec_module(worker)
loaded = {}
for name in ('apple_inpaint_worker', 'image_segmentation_worker', 'image_blending_worker'):
    module = worker.service_module(name)
    loaded[name] = pathlib.Path(module.__file__).name
print(json.dumps({'loaded': loaded, 'heavy': [name for name in ('torch', 'mlx', 'transformers', 'diffusers') if name in sys.modules]}))
"""
    result = subprocess.run(
        [sys.executable, "-I", "-c", code, str(folder)],
        capture_output=True,
        text=True,
        check=True,
        timeout=20,
    )
    report = json.loads(result.stdout)
    assert report["loaded"] == {
        "apple_inpaint_worker": "apple_inpaint_worker.py",
        "image_segmentation_worker": "segmentation_worker.py",
        "image_blending_worker": "blending_worker.py",
    }
    assert report["heavy"] == []


def test_moved_requirements_and_shared_hardware_namespace(monkeypatch, tmp_path):
    from app.config import settings
    from app.services.images import apple_image, diffusion
    from app.services.video import runtime as video_runtime
    from app.services.media import studio_transcription

    monkeypatch.setattr(type(settings), "get_data_dir", lambda self: tmp_path)
    assert diffusion.REQUIREMENTS.is_file()
    for stage in apple_image.STAGES:
        assert apple_image.requirements(stage).is_file()
    assert diffusion.environment().parent == tmp_path / "image-generation"
    assert apple_image.root() == diffusion.environment() / "apple"
    assert video_runtime.diffusion is diffusion
    assert studio_transcription.diffusion is diffusion
