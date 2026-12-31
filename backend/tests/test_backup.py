"""A backup brings everything back, holds no API keys, and a failed restore changes nothing."""

from contextlib import nullcontext
import io
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tarfile

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))
import backup  # noqa: E402

REVISION = "1d56ab1ee831"
KEY = "gsk-a-secret-key"


class App:
    """The app with its database replaced by one text for each database."""

    name, database, running = "test", "realopen", True

    def __init__(self, root, content):
        self.root, self.data, self.databases = root, root / "data", {"realopen": content}
        self.broken, self.events = "", []

    def open(self):
        return nullcontext()

    def tool(self, name, *args, stdin=None, stdout=None, **_):
        database = args[args.index("-d") + 1]
        output = ""
        if name == "pg_dump":
            stdout.write(self.databases[database].encode())
        elif name == "pg_restore":
            if self.broken == "restore":
                raise subprocess.CalledProcessError(1, name)
            self.databases[database] = stdin.read().decode()
        elif "RENAME" in args[-1]:
            if self.broken == "rename":
                raise subprocess.CalledProcessError(1, name)
            for old, new in re.findall(r'"(\w+)" RENAME TO "(\w+)"', args[-1]):
                self.databases[new] = self.databases.pop(old)
        elif args[-1].startswith("DROP"):
            self.databases.pop(args[-1].split('"')[1], None)
        elif args[-1].startswith("CREATE"):
            self.databases[args[-1].split('"')[1]] = ""
        else:
            output = REVISION if self.databases[database] else ""
        return subprocess.CompletedProcess(name, 0, stdout=output)

    def files(self, action, archive=None, manifest=""):
        self.events.append(action)
        backup._files(action, self.data, archive, manifest)

    def stop(self):
        self.events.append("stop")

    def start(self):
        self.events.append("start")


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


def files(data):
    return {
        path.relative_to(data).as_posix(): path.read_text()
        for path in data.rglob("*")
        if path.is_file() and not path.is_symlink()
    }


@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.setattr(backup, "_stop_projects", lambda root: None)
    write(tmp_path / f"backend/alembic/versions/{REVISION}.py", f'revision: str = "{REVISION}"\n')
    app = App(tmp_path, "first chats")
    write(app.data / "documents/a/invoice.pdf", "invoice")
    write(app.data / "sandboxes/one/src/main.py", "print()")
    os.symlink("/usr/bin/python3", app.data / "sandboxes/one/python")
    os.link(app.data / "sandboxes/one/src/main.py", app.data / "sandboxes/one/copy.py")
    os.link(app.data / "documents/a/invoice.pdf", app.data / "documents/a/same.pdf")
    os.symlink("/etc/hosts", app.data / "documents/a/link.pdf")
    write(app.data / "voice-settings.json", "{}")
    write(app.data / "state/model_prefs.json", "{}")
    write(app.data / "state/groq_api_key", KEY)
    write(app.data / "state/tool_secrets/use_websearch/google_api_key", KEY)
    write(app.data / "models/large.gguf", "weights")
    return app


def test_everything_comes_back_and_keys_stay_out(app, tmp_path):
    before = files(app.data)
    archive = backup.create(app, tmp_path / "backups")
    assert archive.stat().st_mode & 0o077 == 0
    with tarfile.open(archive) as saved:
        names = saved.getnames()
        assert names[:2] == ["manifest.json", "database.dump"]
        assert not [name for name in names if "key" in name or "models" in name or "link" in name]
    assert [path.name for path in archive.parent.iterdir()] == [archive.name]

    app.databases["realopen"] = "later chats"
    (app.data / "documents/a/invoice.pdf").unlink()
    write(app.data / "documents/b/new.pdf", "new")
    write(app.data / "voice-settings.json", '{"new": 1}')
    write(app.data / "state/groq_api_key", "another key")
    app.events.clear()
    backup.restore(app, archive, tmp_path, tmp_path / "backups")

    assert app.databases == {"realopen": "first chats"}
    assert files(app.data) == {**before, "state/groq_api_key": "another key"}
    workspace = app.data / "sandboxes/one"
    assert os.readlink(workspace / "python") == "/usr/bin/python3"
    assert (workspace / "copy.py").samefile(workspace / "src/main.py")
    assert app.events == ["unpack", "stop", "pack", "swap", "start", "finish"]

    # What was there before the restore was saved as well.
    [earlier] = (tmp_path / "backups").glob("before-restore-*.tar.gz")
    backup.restore(app, earlier, tmp_path, tmp_path / "others")
    assert app.databases == {"realopen": "later chats"}
    assert (app.data / "documents/b/new.pdf").read_text() == "new"


@pytest.mark.parametrize("broken", ["restore", "rename", "files"])
def test_a_failed_restore_changes_nothing(app, tmp_path, monkeypatch, broken):
    archive = backup.create(app, tmp_path / "backups")
    app.databases["realopen"], app.broken = "later chats", broken
    write(app.data / "documents/b/new.pdf", "new")
    before, app.events = files(app.data), []
    if broken == "files":
        rename = Path.rename

        def failing(self, target):
            if self.name == "skills" and self.parent.parent.name == backup.STAGING:
                raise PermissionError("in use")
            return rename(self, target)

        monkeypatch.setattr(Path, "rename", failing)
    with pytest.raises((subprocess.CalledProcessError, PermissionError)):
        backup.restore(app, archive, tmp_path, tmp_path / "backups")
    assert app.databases == {"realopen": "later chats"}
    assert files(app.data) == before
    assert not (app.data / backup.STAGING).exists()
    assert app.events[-2:] == ["start", "discard"]


def test_files_that_cannot_be_put_back_are_kept(app, capsys):
    write(app.data / backup.STAGING / "old/documents/kept.pdf", "kept")
    backup.discard(app.data)
    assert (app.data / backup.STAGING / "old/documents/kept.pdf").exists()
    assert "Move them back" in capsys.readouterr().err


def test_damaged_foreign_and_newer_files_are_refused(app, tmp_path):
    archive = backup.create(app, tmp_path / "backups")
    before = files(app.data)
    content = archive.read_bytes()
    damaged = tmp_path / "damaged.tar.gz"
    for broken in (content[:-300], content[:-6] + b"xxxxxx"):
        damaged.write_bytes(broken)
        with pytest.raises(RuntimeError, match="damaged"):
            backup.restore(app, damaged, tmp_path, tmp_path / "backups")
    damaged.write_text("not an archive")
    with pytest.raises(RuntimeError, match="not a backup"):
        backup.read_manifest(damaged, tmp_path)
    with pytest.raises(RuntimeError, match="does not exist"):
        backup.read_manifest(tmp_path / "missing", tmp_path)

    def archived(name, manifest, kind=tarfile.REGTYPE):
        with tarfile.open(damaged, "w:gz") as output:
            for path, text, entry in (
                ("manifest.json", json.dumps(manifest).encode(), tarfile.REGTYPE),
                (name, b"", kind),
            ):
                member = tarfile.TarInfo(path)
                member.size, member.type, member.linkname = len(text), entry, "/etc/hosts"
                output.addfile(member, io.BytesIO(text))

    manifest = {"format": 1, "revision": REVISION, "bytes": 1}
    archived("database.dump", {**manifest, "revision": "ffffffffffff"})
    with pytest.raises(RuntimeError, match="newer"):
        backup.read_manifest(damaged, tmp_path)
    for name, kind in (
        ("data/state/groq_api_key", tarfile.REGTYPE),
        ("data/documents/../../.env", tarfile.REGTYPE),
        ("data/documents/link", tarfile.SYMTYPE),
        ("/etc/x", tarfile.REGTYPE),
    ):
        archived(name, manifest, kind)
        with pytest.raises((RuntimeError, tarfile.TarError)):
            backup.restore(app, damaged, tmp_path, tmp_path / "backups")
    assert files(app.data) == before and app.databases == {"realopen": "first chats"}
    assert not (tmp_path / ".env").exists()


def test_all_folders_the_app_writes_are_known():
    """A new data folder must be added to the backup, or named here."""
    left_out = {
        "agent_traces",
        "cache",  # made again when missing
        "image-generation",  # models and their programs
        "logs",
        "model-manager",
        "model-tests",
        "models",
        "state",  # holds API keys; its settings are saved one by one
        "subtitle-alignment",
        "video-generation",
    }
    source = "".join(path.read_text() for path in (ROOT / "backend/app").rglob("*.py"))
    used = set(re.findall(r'get_data_dir\(\)\s*/\s*"([\w-]+)"', source))
    assert used - left_out - set(backup.FOLDERS) == set()


def test_docker_lets_the_backend_close_by_itself():
    """Without exec, the shell keeps the stop signal and Docker kills the app."""
    for name in ("Dockerfile", "Dockerfile.dev"):
        command = (ROOT / "backend" / name).read_text().rpartition("\nCMD ")[2]
        assert re.search(r"&& (\w+=\S+ )?exec uvicorn ", command), name


def test_the_installed_app_takes_over_the_data_of_a_project(app, tmp_path, monkeypatch):
    before = files(app.data)
    write(tmp_path / "scripts/native/config.py", "")
    write(app.data / ".setup-complete", "")
    write(tmp_path / ".env", "HARDWARE_PROFILE=cpu_small\nGRAFANA_ADMIN_PASSWORD=private\n")
    home = tmp_path / "Application Support"
    installed = App(home, "")
    installed.data.mkdir(parents=True)
    monkeypatch.setattr(backup, "find_app", lambda root, wanted: app if root == tmp_path else None)

    backup.bring(installed, app.data, home, tmp_path)  # the data folder is close enough
    assert installed.databases == {"realopen": "first chats"}
    assert (home / "data/documents/a/invoice.pdf").read_text() == "invoice"
    assert not (home / "data/state/groq_api_key").exists()
    assert (home / ".env").read_text() == "HARDWARE_PROFILE=cpu_small\n"
    assert (home / "data/.setup-complete").exists()
    assert not list(home.glob("data/bring-*"))
    assert not list(home.glob("backups/*"))
    # The project keeps everything, and what the app had is saved first.
    assert files(app.data) == {**before, ".setup-complete": ""}
    installed.databases["realopen"] = "chats in the app"
    archive = backup.create(app, tmp_path / "saved")
    backup.bring(installed, archive, home, tmp_path)
    assert installed.databases == {"realopen": "first chats"}
    assert len(list((home / "backups").glob("before-restore-*"))) == 1


def test_only_a_project_folder_is_taken_over(app, tmp_path):
    other = tmp_path / "holiday/pictures"
    other.mkdir(parents=True)
    with pytest.raises(RuntimeError, match="is not the folder of RealOpen-AI"):
        backup.bring(app, other, tmp_path, tmp_path)
