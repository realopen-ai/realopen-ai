"""Relocatable LibreOffice discovery with executable, health and cache checks."""

import os
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.services.documents import libreoffice as lo


def launcher(path, script="echo 'LibreOffice test-version'"):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("#!/bin/sh\n" + script + "\n")
    path.chmod(0o755)
    return path


@pytest.fixture
def discovery(tmp_path, monkeypatch):
    monkeypatch.setattr(lo.sys, "platform", "darwin")
    monkeypatch.setattr(
        type(lo.settings), "get_data_dir", lambda self: tmp_path / "moved project/data"
    )
    monkeypatch.setattr(lo, "_SOFFICE_PATH", str(tmp_path / "system/soffice"))
    monkeypatch.setattr(lo.shutil, "which", lambda name: None)
    monkeypatch.setattr(Path, "home", lambda: tmp_path / "home")
    original = lo._usable_soffice
    # Keep real /Applications installations out of these filesystem fixtures.
    monkeypatch.setattr(
        lo,
        "_usable_soffice",
        lambda path: original(path) if path.is_relative_to(tmp_path) else False,
    )
    lo._probe_soffice_version.cache_clear()
    monkeypatch.setattr(lo, "_answered", set())
    yield tmp_path
    lo._probe_soffice_version.cache_clear()


def managed(root):
    return root / "moved project/data/native/apps/LibreOffice.app/Contents/MacOS/soffice"


def test_current_managed_bundle_wins_over_stale_path_launcher(discovery, monkeypatch):
    current = launcher(managed(discovery))
    stale = launcher(
        discovery / "bin/soffice",
        "exec '/missing/old Desktop/LibreOffice.app/Contents/MacOS/soffice' \"$@\"",
    )
    monkeypatch.setattr(lo.shutil, "which", lambda name: str(stale))
    assert lo._find_soffice() == str(current)
    assert lo.is_available()


def test_broken_managed_launcher_falls_back_to_healthy_path(discovery, monkeypatch):
    launcher(managed(discovery), "exit 127")
    good = launcher(discovery / "bin/soffice")
    monkeypatch.setattr(lo.shutil, "which", lambda name: str(good))
    assert lo._find_soffice() == str(good)


def test_broken_path_is_not_reported_available(discovery, monkeypatch):
    broken = launcher(discovery / "bin/soffice", "exit 127")
    monkeypatch.setattr(lo.shutil, "which", lambda name: str(broken))
    assert lo._find_soffice() is None
    assert not lo.is_available()


def test_nonexecutable_bundle_is_skipped(discovery, monkeypatch):
    path = launcher(managed(discovery))
    path.chmod(0o644)
    assert not lo._usable_soffice(path)


def test_probe_cache_reuses_health_check_and_invalidates_after_repair(discovery, monkeypatch):
    # Keep the expiry bucket fixed while testing file-identity invalidation.
    monkeypatch.setattr(lo.time, "monotonic", lambda: 1.0)
    path = launcher(managed(discovery), "exit 127")
    calls = []
    original = subprocess.run

    def run(*args, **kwargs):
        calls.append(args[0])
        return original(*args, **kwargs)

    monkeypatch.setattr(lo.subprocess, "run", run)
    assert not lo._usable_soffice(path)
    assert not lo._usable_soffice(path)
    assert len(calls) == 1
    # Same public symlink, replaced wrapper: stat identity must invalidate cache.
    repaired = launcher(path.with_name("replacement"))
    os.replace(repaired, path)
    assert lo._usable_soffice(path)
    assert len(calls) == 2


def test_negative_health_result_expires(discovery, monkeypatch):
    path = launcher(managed(discovery))
    now = [1]
    calls = []
    monkeypatch.setattr(lo.time, "monotonic", lambda: now[0])

    def run(*args, **kwargs):
        calls.append(True)
        return SimpleNamespace(returncode=0 if len(calls) > 1 else 127, stdout="LibreOffice test")

    monkeypatch.setattr(lo.subprocess, "run", run)
    assert not lo._usable_soffice(path)
    now[0] = 31
    assert lo._usable_soffice(path)
    assert len(calls) == 2


@pytest.mark.parametrize(
    "failure", [OSError("cannot execute"), subprocess.TimeoutExpired("soffice", 5)]
)
def test_failed_or_hung_probe_is_bounded_and_skipped(discovery, monkeypatch, failure):
    path = launcher(managed(discovery))

    def run(command, **kwargs):
        assert command == [str(path), "--headless", "--version"]
        assert kwargs["timeout"] == 5
        raise failure

    monkeypatch.setattr(lo.subprocess, "run", run)
    assert lo._find_soffice() is None


def test_linux_uses_system_wrapper_without_adopting_macos_bundle(discovery, monkeypatch):
    launcher(managed(discovery))
    linux = launcher(discovery / "system/soffice")
    monkeypatch.setattr(lo.sys, "platform", "linux")
    assert lo._find_soffice() == str(linux)
    linux.unlink()
    assert lo._find_soffice() is None


def test_a_busy_computer_does_not_make_it_seem_missing(discovery, monkeypatch):
    path = launcher(managed(discovery))
    now = [1]
    monkeypatch.setattr(lo.time, "monotonic", lambda: now[0])
    assert lo._usable_soffice(path)

    def slow(*args, **kwargs):
        raise subprocess.TimeoutExpired("soffice", 5)

    monkeypatch.setattr(lo.subprocess, "run", slow)
    now[0] = 100
    assert lo._usable_soffice(path)
    # A changed file is checked again.
    os.replace(launcher(path.with_name("other")), path)
    assert not lo._usable_soffice(path)
