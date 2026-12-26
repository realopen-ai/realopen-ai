"""After an update, `make` does not go on with the host runtime from before it."""

import os
from pathlib import Path
import subprocess
import sys
import threading
import time

import pytest

ROOT = Path(__file__).resolve().parents[2]


def run(root, command):
    """Run one function of startup.sh for an installation in *root*."""
    script = (ROOT / "scripts/startup.sh").read_text().rpartition('main "$@"')[0]
    (root / "scripts/startup.sh").write_text(script)
    call = f'set --; source "{root}/scripts/startup.sh"; {command} "{root}/data/host-runtime.pid"'
    return subprocess.run(["bash", "-c", call], capture_output=True, timeout=60).returncode == 0


@pytest.fixture
def installation(tmp_path):
    for folder in ("scripts/native", "backend/app/api", "data"):
        (tmp_path / folder).mkdir(parents=True)
    past = time.time() - 100
    for name in ("scripts/a.py", "scripts/native/b.py", "backend/app/api/c.py", "profiles.yml"):
        (tmp_path / name).touch()
        os.utime(tmp_path / name, (past, past))
    (tmp_path / "data/host-runtime.pid").write_text("999999")
    return tmp_path


def test_an_update_is_noticed(installation):
    assert not run(installation, "host_runtime_is_outdated")
    (installation / "data/new.py").touch()  # not code of the app
    os.utime(installation / "backend/app/api/c.py", (time.time() + 5,) * 2)
    assert run(installation, "host_runtime_is_outdated")
    (installation / "data/host-runtime.pid").unlink()
    assert not run(installation, "host_runtime_is_outdated")


def test_only_the_host_runtime_is_stopped(installation):
    pid = installation / "data/host-runtime.pid"
    wait = "import time; time.sleep(60)"
    other = subprocess.Popen([sys.executable, "-c", wait])
    own = subprocess.Popen([sys.executable, "-c", wait, "x" * 200, "host-runtime-server.py"])
    try:
        for text in ("999999", "", "-1", str(other.pid)):
            pid.write_text(text)
            assert not run(installation, "stop_host_runtime")
        assert other.poll() is None
        pid.write_text(str(own.pid))
        threading.Thread(target=own.wait, daemon=True).start()  # or it stays as a zombie
        assert run(installation, "stop_host_runtime")
    finally:
        other.kill()
        own.kill()


def test_make_down_stops_it(installation):
    script = installation / "scripts/startup.sh"
    script.write_text((ROOT / "scripts/startup.sh").read_text())
    stop = ["bash", str(script), "stop"]
    pid = installation / "data/host-runtime.pid"
    wait = "import time; time.sleep(60)"
    own = subprocess.Popen([sys.executable, "-c", wait, "host-runtime-server.py"])
    try:
        pid.write_text(str(own.pid))
        threading.Thread(target=own.wait, daemon=True).start()
        assert b"stopped" in subprocess.run(stop, capture_output=True, check=True).stdout
        assert not subprocess.run(stop, capture_output=True, check=True).stdout  # not running
        pid.unlink()
        assert not subprocess.run(stop, capture_output=True, check=True).stdout
    finally:
        own.kill()
