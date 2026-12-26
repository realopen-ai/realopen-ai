"""The starter inside the installed app: read-only, with its data elsewhere."""

import json
import os
import socket
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

from native import cli, config  # noqa: E402
from native.config import Config, app_home, choose_ports  # noqa: E402


@pytest.fixture
def bundle(tmp_path):
    root = tmp_path / "app"
    root.mkdir()
    (root / "bundle.json").write_text("{}")
    root.chmod(0o555)
    yield root
    root.chmod(0o755)


def make(bundle, tmp_path, **env):
    return Config(bundle, {"REALOPEN_HOME": str(tmp_path / "home"), "PATH": "/usr/bin", **env})


def test_nothing_is_written_into_the_app(bundle, tmp_path):
    cfg = make(bundle, tmp_path)
    choose_ports(cfg)
    assert cfg.data == (tmp_path / "home/data").resolve()
    assert (cfg.runtime / "credentials.json").exists()
    assert [path.name for path in bundle.iterdir()] == ["bundle.json"]
    assert cfg.env["PYTHONDONTWRITEBYTECODE"] == "1"
    assert cfg.python == Path(sys.executable)


def test_the_project_version_stays_as_it_was(tmp_path):
    cfg = Config(tmp_path, {"PATH": "/usr/bin", "REALOPEN_HOME": "/elsewhere"})
    assert cfg.data == tmp_path.resolve() / "data"
    assert ":55432/" in cfg.env["DATABASE_URL"]
    assert cfg.env["VOICE_RUNTIME_URL"] == "http://127.0.0.1:8766"
    assert "PYTHONDONTWRITEBYTECODE" not in cfg.env


def test_its_settings_file_is_with_the_data(bundle, tmp_path):
    (tmp_path / "home").mkdir()
    (tmp_path / "home/.env").write_text("HARDWARE_PROFILE=cpu_small\n")
    assert make(bundle, tmp_path).env["HARDWARE_PROFILE"] == "cpu_small"


def test_a_port_in_use_is_replaced_and_remembered(bundle, tmp_path, monkeypatch):
    with socket.socket() as other:
        other.bind(("127.0.0.1", 0))
        other.listen()
        taken = other.getsockname()[1]
        monkeypatch.setattr(config, "PORTS", {**config.PORTS, "api": taken, "postgres": taken})
        choose_ports(make(bundle, tmp_path))
    ports = make(bundle, tmp_path).ports
    assert taken not in ports.values()
    assert len(set(ports.values())) == len(ports)
    cfg = make(bundle, tmp_path)
    assert cfg.env["NATIVE_API_PORT"] == str(ports["api"])
    # A program started with this environment still sees its own services.
    again = Config(bundle, cfg.env)
    assert again.managed["DATABASE_URL"] and again.managed["SEARXNG_BASE_URL"]


@pytest.mark.parametrize(
    ("system", "env", "expected"),
    [
        ("Darwin", {}, "Library/Application Support/RealOpen-AI"),
        ("Linux", {}, ".local/share/realopen-ai"),
        ("Linux", {"XDG_DATA_HOME": "/data"}, "/data/realopen-ai"),
    ],
)
def test_each_system_has_its_own_place(monkeypatch, system, env, expected):
    monkeypatch.setattr(config.platform, "system", lambda: system)
    assert app_home(env) == Path.home() / expected


def test_the_app_opens_without_ollama(monkeypatch, tmp_path):
    monkeypatch.setattr(cli.shutil, "which", lambda *_, **__: None)
    cfg = SimpleNamespace(bundled=True, env={"PATH": ""})
    processes = SimpleNamespace(start=lambda *_: pytest.fail("nothing to start"))
    cli.start_ollama(cfg, processes)


def test_choices_are_saved_outside_the_app(monkeypatch, tmp_path):
    from app.config import settings

    monkeypatch.setitem(os.environ, "REALOPEN_HOME", str(tmp_path))
    settings._update_env_file("HARDWARE_PROFILE", "cpu_small")
    settings._update_env_file("HARDWARE_PROFILE", "cpu_medium")
    assert (tmp_path / ".env").read_text().strip() == "HARDWARE_PROFILE=cpu_medium"


def test_ports_are_plain_json(bundle, tmp_path):
    cfg = make(bundle, tmp_path)
    choose_ports(cfg)
    assert set(json.loads((cfg.runtime / "ports.json").read_text())) == set(config.PORTS)


def test_web_search_is_downloaded_after_the_setup(bundle, tmp_path, monkeypatch):
    from native import searxng
    from native.services import NativeSearchRuntime

    monkeypatch.setenv("REALOPEN_HOME", str(tmp_path / "home"))
    runtime = NativeSearchRuntime(bundle)
    wanted = {"searxng": True, "degoog": True}
    states = runtime.reconcile(wanted)
    assert states["searxng"] == {"status": "pending"}
    assert states["degoog"]["error"] == "Degoog is not part of the installed app yet."

    def broken(cfg):
        raise OSError("no internet")

    monkeypatch.setattr(searxng, "install", broken)
    (runtime.cfg.data / ".setup-complete").touch()
    assert runtime.reconcile(wanted)["searxng"] == {"status": "installing"}
    runtime.download.thread.join()
    assert runtime.reconcile(wanted)["searxng"]["status"] == "failed"  # not again at once

    monkeypatch.setattr(searxng, "install", lambda cfg: searxng.folder(cfg).mkdir(parents=True))
    runtime.download.retry = 0
    assert runtime.reconcile(wanted)["searxng"] == {"status": "installing"}
    runtime.download.thread.join()
    started = []
    monkeypatch.setattr(runtime.processes, "start", lambda *args: started.append(args))
    monkeypatch.setattr("native.services.wait_http", lambda *args, **kwargs: None)
    monkeypatch.setattr(runtime.cfg, "root", ROOT)
    assert runtime.reconcile(wanted)["searxng"] == {"status": "ready"}
    name, command, source, env, _ = started[0]
    assert command[0] == runtime.cfg.python and source.parent == searxng.folder(runtime.cfg)
    assert env["PYTHONPATH"].split(os.pathsep)[0].endswith("libraries")
    settings = (runtime.cfg.data / "searxng/settings.yml").read_text()
    assert "url: false" in settings and "127.0.0.1" in settings


def test_only_the_program_is_taken_from_the_download(tmp_path):
    import io
    import tarfile

    from native import searxng

    archive = tmp_path / "source.tar.gz"
    with tarfile.open(archive, "w:gz") as output:
        for name in ("s-1/requirements.txt", "s-1/searx/webapp.py", "s-1/docs/index.rst"):
            member = tarfile.TarInfo(name)
            member.size = 1
            output.addfile(member, io.BytesIO(b"x"))
    searxng.extract(archive, tmp_path / "out")
    found = {p.relative_to(tmp_path / "out").as_posix() for p in (tmp_path / "out").rglob("*.*")}
    assert found == {"requirements.txt", "searx/webapp.py"}


def test_a_backup_is_saved_once_before_an_update(bundle, tmp_path, monkeypatch):
    import backup

    saved = []

    def save(app, folder, name):
        saved.append(name)
        (folder / f"{name}.tar.gz").touch()

    monkeypatch.setattr(backup, "_save", save)
    monkeypatch.setattr(backup, "NativeApp", lambda root: None)
    cfg = make(bundle, tmp_path)
    backups = tmp_path / "home/backups"

    def start(version):
        monkeypatch.setattr(cli, "app_version", lambda cfg: version)
        cli.save_before_update(cfg)

    start("1.0.0")  # the first start ever
    config.atomic_json(cfg.runtime / "version.json", {"version": "1.0.0"})
    start("1.0.0")
    assert saved == []
    start("1.1.0")
    start("1.1.0")  # the first try did not reach the end
    assert saved == ["before-update-1.0.0"]
    (backups / "realopen-2026.tar.gz").touch()  # the person's own
    config.atomic_json(cfg.runtime / "version.json", {"version": "1.1.0"})
    start("1.2.0")
    assert {path.name for path in backups.iterdir()} == {
        "before-update-1.1.0.tar.gz",
        "realopen-2026.tar.gz",
    }
