"""After an update, `make` does not go on with the host runtime from before it."""

import contextlib
import os
from pathlib import Path
import signal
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


@pytest.fixture
def start(installation, tmp_path):
    """Starts a stand-in that answers once *ready* exists; ends all of them afterwards."""
    tools, started = tmp_path / "bin", tmp_path / "started"
    tools.mkdir()
    program = "import time; time.sleep(60)"
    fakes = {
        "poetry": f'echo $$ >> "{started}"\n[ ! -e "{tmp_path}/broken" ] || exit 1\n'
        f"exec \"{sys.executable}\" -c '{program}' host-runtime-server.py",
        "curl": f'[ -e "{tmp_path}/ready" ] && echo \'{{"docker": true}}\'',
    }
    for name, text in fakes.items():
        (tools / name).write_text(f"#!/bin/bash\n{text}\n")
        (tools / name).chmod(0o755)
    # The waiting itself is not what is tested.
    script = (ROOT / "scripts/startup.sh").read_text().rpartition('main "$@"')[0]
    script = script.replace("wait_for_host_runtime 120", "wait_for_host_runtime 4")
    script = script.replace("wait_for_host_runtime 20", "wait_for_host_runtime 4")
    (installation / "scripts/startup.sh").write_text(script)

    def run_start():
        call = f'set --; source "{installation}/scripts/startup.sh"; start_host_runtime'
        env = {**os.environ, "PATH": f"{tools}:{os.environ['PATH']}"}
        done = subprocess.run(
            ["bash", "-c", call], stdout=subprocess.PIPE, text=True, timeout=60, env=env
        )
        assert done.returncode == 0
        return done.stdout, [int(pid) for pid in started.read_text().split()]

    yield run_start
    for pid in started.read_text().split() if started.exists() else []:
        with contextlib.suppress(ProcessLookupError):
            os.kill(int(pid), signal.SIGKILL)


def is_running(pid):
    state = subprocess.run(["ps", "-p", str(pid), "-o", "stat="], capture_output=True, text=True)
    return state.stdout.strip()[:1] not in ("", "Z")


def test_a_slow_start_is_waited_for_and_not_started_twice(installation, start, tmp_path):
    output, pids = start()
    assert "still starting" in output and is_running(pids[0])
    (tmp_path / "ready").touch()
    output, again = start()
    assert "is running" in output and again == pids


def test_one_that_never_answers_is_replaced(installation, start):
    _, (first,) = start()
    output, pids = start()
    assert "does not answer" in output and len(pids) == 2
    assert not is_running(first) and is_running(pids[1])
    assert (installation / "data/host-runtime.pid").read_text().strip() == str(pids[1])


def test_one_that_ends_at_once_is_reported(start, tmp_path):
    (tmp_path / "broken").touch()
    output, _ = start()
    assert "did not start" in output
