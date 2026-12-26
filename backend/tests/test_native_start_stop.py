"""Stopping the native version during its start, and not building it in vain."""

import os
from pathlib import Path
import signal
import sys
import time
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

from native import dependencies  # noqa: E402
from native.processes import Processes, Stopped  # noqa: E402

SLEEP = [sys.executable, "-c", "import time; time.sleep(60)"]


@pytest.fixture
def processes(tmp_path):
    processes = Processes(tmp_path)
    before = signal.signal(signal.SIGUSR1, lambda *_: processes.request_stop())
    yield processes
    signal.signal(signal.SIGUSR1, before)
    processes.close()


def test_a_wait_ends_at_once(processes):
    with pytest.raises(Stopped):
        os.kill(os.getpid(), signal.SIGUSR1)
        time.sleep(5)
    assert processes.stopping.is_set()


def test_a_process_that_just_starts_is_not_forgotten(processes, monkeypatch):
    start = processes._start

    def interrupted(*args, **kwargs):
        process = start(*args, **kwargs)
        processes.owned.clear()  # as if the signal came before it was noted
        os.kill(os.getpid(), signal.SIGUSR1)
        time.sleep(0.01)
        processes.owned["one"] = process
        return process

    monkeypatch.setattr(processes, "_start", interrupted)
    with pytest.raises(Stopped):
        processes.start("one", SLEEP, processes.logs, dict(os.environ))
    child = processes.owned["one"]
    processes.close()
    assert child.poll() is not None


@pytest.fixture
def frontend(tmp_path):
    folder = tmp_path / "frontend"
    for name in ("src/lib", "public", "node_modules", "dist"):
        (folder / name).mkdir(parents=True)
    past = time.time() - 100
    for name in ("src/a.ts", "src/lib/b.ts", "public/c.svg", "package.json"):
        (folder / name).touch()
    for path in [folder / "node_modules/.package-lock.json", tmp_path / ".env"]:
        path.touch()
    for path in [*folder.rglob("*"), tmp_path / ".env"]:
        os.utime(path, (past, past))
    (folder / "dist/index.html").touch()
    installer = dependencies.Installer.__new__(dependencies.Installer)
    installer.cfg = SimpleNamespace(root=tmp_path)
    return SimpleNamespace(folder=folder, changed=installer.frontend_changed)


def test_the_interface_is_built_only_after_a_change(frontend):
    assert not frontend.changed()
    later = time.time() + 100
    for name in ("src/lib/b.ts", "package.json", "node_modules/.package-lock.json"):
        old = (frontend.folder / name).stat().st_mtime
        os.utime(frontend.folder / name, (later, later))
        assert frontend.changed(), name
        os.utime(frontend.folder / name, (old, old))
    assert not frontend.changed()
    (frontend.folder / "dist/index.html").unlink()
    assert frontend.changed()


def test_a_removed_file_is_a_change(frontend):
    os.utime(frontend.folder / "dist/index.html", (time.time() - 50,) * 2)
    assert not frontend.changed()
    (frontend.folder / "src/lib/b.ts").unlink()
    assert frontend.changed()
