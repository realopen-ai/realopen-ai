"""Stopping the native version during its start, and not building it in vain."""

import os
from pathlib import Path
import signal
import subprocess
import sys
import time
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

from native import dependencies  # noqa: E402
from native.processes import Processes, Stopped, wait_http  # noqa: E402

SLEEP = [sys.executable, "-c", "import time; time.sleep(60)"]


@pytest.fixture
def processes(tmp_path):
    processes = Processes(tmp_path)
    yield processes
    processes.close()


def test_a_wait_ends_when_asked(processes):
    processes.stopping.set()
    with pytest.raises(Stopped):
        wait_http("http://127.0.0.1:9/", timeout=5, check=processes.check)


def test_a_process_that_just_starts_is_stopped_too(processes, monkeypatch):
    start = processes._start

    def interrupted(*args, **kwargs):
        process = start(*args, **kwargs)
        processes.stopping.set()
        return process

    monkeypatch.setattr(processes, "_start", interrupted)
    with pytest.raises(Stopped):
        processes.start("one", SLEEP, processes.logs, dict(os.environ))
    child = processes.owned["one"]
    processes.close()
    assert child.poll() is not None


def test_nothing_more_starts_after_a_stop(processes):
    processes.stopping.set()
    with pytest.raises(Stopped):
        processes.start("one", SLEEP, processes.logs, dict(os.environ))
    assert not processes.owned


LAUNCH = """
import subprocess, sys, types
sys.path.insert(0, {scripts!r})
from pathlib import Path
from native import cli
root = Path({root!r})
class Services:
    def __init__(self, cfg, processes): pass
    def database(self):
        # Stands in for initdb: it must not be killed half-way.
        code = "import pathlib,time;print('working',flush=True);time.sleep(1);pathlib.Path('whole').touch()"
        subprocess.run([sys.executable, "-c", code], cwd=root, check=True)
    def valkey(self):
        cli_processes.check()
        (root / "went on").touch()
real = cli.Processes
def make(data):
    global cli_processes
    cli_processes = real(data)
    return cli_processes
cli.Processes, cli.Services, cli.check_legacy = make, Services, lambda root: None
cfg = types.SimpleNamespace(root=root, data=root, runtime=root, managed={{"DATABASE_URL": False}}, recovering_python=False, bundled=False)
cli.launch(cfg, install=False)
"""


def test_a_running_command_is_finished_before_stopping(tmp_path):
    code = LAUNCH.format(scripts=str(ROOT / "scripts"), root=str(tmp_path))
    process = subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE, text=True)
    assert process.stdout.readline() == "working\n"
    process.send_signal(signal.SIGTERM)
    output, _ = process.communicate(timeout=20)
    assert process.returncode == 0
    assert "Stopped before the start was complete" in output
    assert (tmp_path / "whole").exists()
    assert not (tmp_path / "went on").exists()


@pytest.fixture
def frontend(tmp_path, monkeypatch):
    folder = tmp_path / "frontend"
    for name in ("src/lib", "public", "node_modules"):
        (folder / name).mkdir(parents=True)
    for name in ("src/a.ts", "src/lib/b.ts", "public/c.svg", "vite.config.ts", ".env.local"):
        (folder / name).touch()
    builds = []

    def build(command, *_):
        builds.append(command)
        (folder / "dist").mkdir(exist_ok=True)
        (folder / "dist/index.html").write_text(str(len(builds)))
        (folder / "tsconfig.tsbuildinfo").write_text(str(len(builds)))

    monkeypatch.setattr(dependencies, "run", build)
    installer = dependencies.Installer.__new__(dependencies.Installer)
    env = {"VITE_DEBUG": "true", "PATH": "x"}
    installer.cfg = SimpleNamespace(
        root=tmp_path, runtime=tmp_path / "native", env=env, tool=lambda name: name
    )
    installer.build_frontend()

    def built():
        before = len(builds)
        installer.build_frontend()
        return len(builds) > before

    assert not built()
    return SimpleNamespace(folder=folder, env=env, built=built)


@pytest.mark.parametrize("name", ["src/lib/b.ts", "public/c.svg", "vite.config.ts", ".env.local"])
def test_a_changed_or_removed_file_is_built_in(frontend, name):
    (frontend.folder / name).write_text("new")
    assert frontend.built()
    assert not frontend.built()
    (frontend.folder / name).unlink()
    assert frontend.built()
    assert not frontend.built()


def test_only_settings_of_the_interface_count(frontend):
    frontend.env["PATH"] = "y"
    assert not frontend.built()
    del frontend.env["VITE_DEBUG"]
    assert frontend.built()


def test_a_missing_or_foreign_build_is_replaced(frontend):
    page = frontend.folder / "dist/index.html"
    os.utime(page, (time.time() + 50,) * 2)
    assert frontend.built()
    page.unlink()
    assert frontend.built()
