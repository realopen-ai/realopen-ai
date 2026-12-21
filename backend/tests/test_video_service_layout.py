"""Video relocation preserves isolated worker startup and installed-data paths."""

import json
from pathlib import Path
import subprocess
import sys


def test_relocated_worker_reaches_validation_in_isolated_python(tmp_path):
    worker = Path(__file__).parents[1] / "app/services/video/inference/worker.py"
    result = subprocess.run(
        [sys.executable, "-I", str(worker)],
        input=json.dumps({"operation": "generate", "root": str(tmp_path), "seconds": 31}) + "\n",
        capture_output=True,
        text=True,
        timeout=20,
    )
    assert result.returncode == 1
    event = json.loads(result.stdout)
    assert event["event"] == "error" and event["code"] == "failed"
    assert "limited to one or two seconds" in result.stderr
    assert "ModuleNotFoundError" not in result.stderr
    assert not list(tmp_path.iterdir())


def test_video_layout_keeps_shared_services_and_dependency_files(monkeypatch, tmp_path):
    from app.config import settings
    from app.services.media import studio_transcription
    from app.services.images import diffusion
    from app.services.video import runtime, jobs, studio, generation, sequence, host
    from app.services.dependencies.pip_persistence import runtime_tag

    monkeypatch.setattr(type(settings), "get_data_dir", lambda self: tmp_path)
    assert runtime.root() == tmp_path / "video-generation" / runtime_tag()
    assert jobs.root() == tmp_path / "studio-video-jobs"
    assert studio.root() == tmp_path / "studio-video"
    for profile in ("apple_medium", "nvidia_medium"):
        assert runtime.requirements(profile).is_file()
    assert studio_transcription.studio_video is studio
    assert generation.video_jobs is jobs and sequence.video_runtime is runtime
    assert host.video_runtime is runtime and runtime.diffusion is diffusion
