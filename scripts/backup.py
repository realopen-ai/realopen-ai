#!/usr/bin/env python3
"""Save everything you made in RealOpen-AI in one file, or bring it back.

    python3 scripts/backup.py create [FOLDER]
    python3 scripts/backup.py restore FILE [--yes]
    python3 scripts/backup.py bring FOLDER_OR_FILE   (used by the installed app)

A backup holds the database (chats, projects, memories, study material, settings),
documents, files the app created, voices, skills and coding projects. It leaves
out saved API keys, .env, downloaded models, caches and logs. Backups work in
both versions: one from Docker can be restored in the native version.
"""

from __future__ import annotations

import argparse
from contextlib import contextmanager
from datetime import datetime, timezone
import gzip
import io
import json
import os
from pathlib import Path
import re
import shutil
import signal
import stat
import subprocess
import sys
import tarfile
import tempfile
import time
from urllib.parse import urlsplit
import zlib

sys.dont_write_bytecode = True  # also runs in a container, with this folder read-only

from native.bootstrap import ensure_python  # noqa: E402
from native.config import ROOT, Config, app_home, dotenv, is_bundle  # noqa: E402
from native.migration import containers, docker, extract_volume_archive  # noqa: E402
from native.output import log  # noqa: E402
from native.processes import Processes, RuntimeLock, port_open  # noqa: E402
from native.services import Services  # noqa: E402

# The installed app has its data in a folder of its own.
HOME = app_home(os.environ).resolve() if is_bundle(ROOT) else ROOT
FORMAT = 1
# Named one by one, so that nothing new, such as a key, gets into a backup unnoticed.
FOLDERS = (
    "uploads",
    "documents",
    "reports",
    "artifacts",
    "image-generations",
    "studio-audio",
    "studio-conversions",
    "studio-transcripts",
    "studio-video",
    "studio-video-jobs",
    "templates",
    "skills",
    "voice-voices",
    "sandboxes",
)
FILES = (
    "voice-settings.json",
    "state/enabled_modules.json",
    "state/model_prefs.json",
)
MANIFEST, DUMP, STAGING = "manifest.json", "database.dump", ".restoring"


# ── Files ──────────────────────────────────────────────────────────
# With Docker these two run in a container: on Linux the app's files there
# belong to root, and the person who starts the backup could not read them all.


def _selected(data: Path):
    """Every file, folder and link that belongs in a backup, with its size."""
    for name in FILES:
        if (data / name).is_file() and not (data / name).is_symlink():
            yield data / name
    for name in FOLDERS:
        if not (data / name).is_dir() or (data / name).is_symlink():
            continue
        for folder, folders, files in os.walk(data / name, onerror=_unreadable):
            yield Path(folder)
            # os.walk names links to folders as folders, but does not enter them.
            links = [entry for entry in folders if (Path(folder) / entry).is_symlink()]
            for entry in sorted(files) + links:
                path = Path(folder) / entry
                mode = path.lstat().st_mode if os.path.lexists(path) else 0
                # Links are part of coding projects; elsewhere nothing makes them.
                if stat.S_ISREG(mode) or (stat.S_ISLNK(mode) and name == "sandboxes"):
                    if entry != ".DS_Store":
                        yield path


def _unreadable(error: OSError) -> None:
    if not isinstance(error, FileNotFoundError):  # deleted in the app meanwhile
        raise error


def pack(data: Path, archive: Path, dump: Path, manifest: dict) -> None:
    size = dump.stat().st_size
    for path in _selected(data):
        if path.is_file() and not path.is_symlink():
            size += path.stat().st_size
    if shutil.disk_usage(archive.parent).free < size:
        raise RuntimeError(f"Not enough free space for a backup: {size / 1e9:.1f} GB needed.")
    with archive.open("wb") as raw:
        os.chmod(archive, 0o600)  # private chats and documents
        with gzip.GzipFile("", "wb", compresslevel=1, fileobj=raw) as packed:
            with tarfile.open(fileobj=packed, mode="w") as output:
                text = json.dumps({**manifest, "bytes": size}, indent=2).encode()
                member = tarfile.TarInfo(MANIFEST)
                member.size = len(text)
                output.addfile(member, io.BytesIO(text))
                output.add(dump, DUMP)
                for path in _selected(data):
                    if "sandboxes" not in path.relative_to(data).parts[:1]:
                        output.inodes.clear()  # save the file itself, not a hard link
                    try:
                        output.add(
                            path, f"data/{path.relative_to(data).as_posix()}", recursive=False
                        )
                    except FileNotFoundError:
                        continue  # deleted in the app meanwhile


def _checked(archive: Path) -> None:
    """Refuse a file with anything that a backup never has."""
    allowed = {MANIFEST, DUMP, *(f"data/{name}" for name in FILES)}
    with tarfile.open(archive) as source:
        for member in source:
            top = member.name.split("/")[1] if member.name.startswith("data/") else ""
            linked = member.issym() or member.islnk()
            known = member.name in allowed or top in FOLDERS and ".." not in member.name.split("/")
            if not known or (linked and top != "sandboxes"):
                raise RuntimeError(f"Not a backup of RealOpen-AI: unexpected {member.name}")
        while source.fileobj.read(1 << 20):
            pass  # only at the end the checksum of the whole file is compared


def unpack(data: Path, archive: Path) -> None:
    staging = data / STAGING
    shutil.rmtree(staging, ignore_errors=True)
    staging.mkdir()
    try:
        _checked(archive)
        extract_volume_archive(archive, staging, workspace=True)
        for name in FOLDERS:
            (staging / "data" / name).mkdir(parents=True, exist_ok=True)
        if hasattr(os, "geteuid") and os.geteuid() == 0:
            # Files belong to whoever owns the data folder, as before.
            owner = data.stat()
            for folder, folders, files in os.walk(staging):
                for path in [folder, *(os.path.join(folder, entry) for entry in folders + files)]:
                    os.chown(path, owner.st_uid, owner.st_gid, follow_symlinks=False)
    except BaseException as exc:
        shutil.rmtree(staging, ignore_errors=True)
        if isinstance(exc, (EOFError, zlib.error, gzip.BadGzipFile, tarfile.TarError)):
            raise RuntimeError("The backup file is damaged.") from exc
        raise


def swap(data: Path) -> None:
    """Put the unpacked files in place; on a failure the old ones come back."""
    staging = data / STAGING
    try:
        with (staging / "placed").open("a", encoding="utf-8") as placed:
            for name in (*FOLDERS, *FILES):
                new, current, old = staging / "data" / name, data / name, staging / "old" / name
                if name in FILES and not new.exists():
                    continue  # keep this computer's choice
                placed.write(name + "\n")
                placed.flush()
                old.parent.mkdir(parents=True, exist_ok=True)
                current.parent.mkdir(parents=True, exist_ok=True)
                if os.path.lexists(current):
                    current.rename(old)
                new.rename(current)
    except BaseException:
        undo(data)
        raise


def undo(data: Path) -> None:
    staging = data / STAGING
    for name in reversed((staging / "placed").read_text(encoding="utf-8").split()):
        new, current, old = staging / "data" / name, data / name, staging / "old" / name
        if not os.path.lexists(new) and os.path.lexists(current):
            current.rename(new)
        if os.path.lexists(old):
            old.rename(current)


def finish(data: Path) -> None:
    shutil.rmtree(data / STAGING, ignore_errors=True)


def discard(data: Path) -> None:
    """After a failure: clean up, unless files could not be put back."""
    old = data / STAGING / "old"
    if any(os.path.lexists(old / name) for name in (*FOLDERS, *FILES)):
        log(f"Some of your files are still in data/{STAGING}/old. Move them back.", "error")
        return
    finish(data)


# ── Where the app runs ─────────────────────────────────────────────


class DockerApp:
    name = "Docker"

    def __init__(self, root: Path):
        self.root = root
        found = {}
        for container in containers(root):
            found[container["Config"]["Labels"]["com.docker.compose.service"]] = container
        if "postgres" not in found or "backend" not in found:
            raise RuntimeError("Start RealOpen-AI once with Docker first, for example: make up")
        self.postgres, self.backend = found["postgres"], found["backend"]
        self.running = self.backend["State"]["Running"]
        settings = dict(
            entry.split("=", 1) for entry in self.postgres["Config"]["Env"] if "=" in entry
        )
        self.user = settings.get("POSTGRES_USER", "postgres")
        self.database = settings.get("POSTGRES_DB", self.user)
        for entry in self.backend["Config"]["Env"]:
            if entry.startswith("DATABASE_URL="):
                _own_database(urlsplit(entry.split("=", 1)[1]).hostname == "postgres")

    @contextmanager
    def open(self):
        """The database answers inside; afterwards everything runs as before."""
        started = not self.postgres["State"]["Running"]
        if started:
            docker("start", self.postgres["Id"], capture_output=True)
        try:
            ready = ["exec", self.postgres["Id"], "pg_isready", "-q", "-U", self.user]
            _wait(lambda: subprocess.run(["docker", *ready]).returncode == 0)
            yield
        finally:
            if started:
                docker("stop", "--time", "60", self.postgres["Id"], capture_output=True)

    def tool(self, name: str, *args: str, **options):
        user = ["-U", self.user]
        return docker("exec", "-i", self.postgres["Id"], name, *user, *args, **options)

    def files(self, action: str, archive: Path | None = None, manifest: str = "") -> None:
        folder = archive.parent if archive else self.root / "data"
        try:
            docker(
                "run",
                "--rm",
                "-i",
                "--network",
                "none",
                "--user",
                "0",
                "--entrypoint",
                "python",
                "--mount",
                f"type=bind,src={self.root / 'data'},dst=/data",
                "--mount",
                f"type=bind,src={folder},dst=/backups",
                "--mount",
                f"type=bind,src={self.root / 'scripts'},dst=/scripts,readonly",
                self.backend["Image"],
                "/scripts/backup.py",
                "files",
                action,
                "/data",
                f"/backups/{archive.name}" if archive else "-",
                input=manifest.encode(),
            )
        except subprocess.CalledProcessError as exc:
            raise RuntimeError("The files could not be handled; see the message above.") from exc

    def stop(self) -> None:
        if self.running:
            docker("stop", "--time", "30", self.backend["Id"], capture_output=True)

    def start(self) -> None:
        if self.running:
            docker("start", self.backend["Id"], capture_output=True)


class NativeApp:
    name = "native"

    def __init__(self, root: Path):
        self.cfg = Config(root)
        _own_database(self.cfg.managed["DATABASE_URL"])
        self.running = port_open("127.0.0.1", int(self.cfg.pg_env()["PGPORT"]))
        self.database = self.cfg.pg_env()["PGDATABASE"]
        self.lock = RuntimeLock(self.cfg.runtime / "runner.lock")

    @contextmanager
    def open(self):
        if self.running:
            yield
            return
        with self.lock:
            processes = Processes(self.cfg.data)
            try:
                Services(self.cfg, processes).database()
                yield
            finally:
                processes.close()

    def tool(self, name: str, *args: str, **options):
        return subprocess.run(
            [self.cfg.postgres_bin(name), *args], env=self.cfg.pg_env(), check=True, **options
        )

    def files(self, action: str, archive: Path | None = None, manifest: str = "") -> None:
        _files(action, self.cfg.data, archive, manifest)

    def stop(self) -> None:
        if self.running:
            raise RuntimeError(
                "Close RealOpen-AI first (Ctrl+C in its terminal, or: make native-stop)."
            )

    def start(self) -> None:
        pass


def _own_database(own: bool) -> None:
    if not own:
        raise RuntimeError(
            "DATABASE_URL names a database of your own. Back it up with its own tools."
        )


def _wait(ready, seconds: int = 60) -> None:
    deadline = time.monotonic() + seconds
    while not ready():
        if time.monotonic() > deadline:
            raise RuntimeError("The database did not start.")
        time.sleep(0.5)


def find_app(root: Path, wanted: str | None):
    """The version that runs; without one, the only one that was used here."""
    native = (root / "data/postgres/native/PG_VERSION").exists()
    in_docker = (root / "data/postgres/docker").is_dir()
    if wanted is None and native and in_docker:
        running = [app for app in (_try(DockerApp, root), _try(NativeApp, root)) if app]
        running = [app for app in running if app.running]
        if len(running) == 1:
            return running[0]
        raise RuntimeError(
            "Both the Docker and the native version have data here. Start the one you mean, "
            "or add --docker or --native."
        )
    if wanted == "docker" or (wanted is None and in_docker):
        return DockerApp(root)
    if wanted == "native" or native:
        return NativeApp(root)
    raise RuntimeError("Nothing to work with yet: start RealOpen-AI once first.")


def _try(kind, root):
    try:
        return kind(root)
    except (OSError, RuntimeError, subprocess.SubprocessError):
        return None


# ── The two commands ───────────────────────────────────────────────


def _sql(app, sql: str, database: str | None = None) -> str:
    return app.tool(
        "psql",
        "-X",
        "-v",
        "ON_ERROR_STOP=1",
        "-At",
        "-d",
        database or app.database,
        "-c",
        sql,
        capture_output=True,
        text=True,
    ).stdout.strip()


def _save(app, folder: Path, name: str) -> Path:
    """Write a backup while the database is open."""
    archive = folder / f"{name}.tar.gz"
    partial, dump = folder / f"{name}.partial", folder / f"{name}.dump"
    if archive.exists():
        raise RuntimeError(f"{archive} already exists.")
    try:
        # The database first: files are written before the rows that name them.
        with dump.open("wb") as output:
            os.chmod(dump, 0o600)
            app.tool(
                "pg_dump",
                "-d",
                app.database,
                "--format=custom",
                "--compress=0",
                "--no-owner",
                "--no-acl",
                stdout=output,
            )
        manifest = {
            "format": FORMAT,
            "created": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "revision": _sql(app, "SELECT version_num FROM alembic_version"),
        }
        app.files("pack", partial, json.dumps({**manifest, "dump": dump.name}))
        partial.rename(archive)
    finally:
        dump.unlink(missing_ok=True)
        partial.unlink(missing_ok=True)
    return archive


def create(app, folder: Path) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    log(f"Saving chats, documents and settings of the {app.name} version", "run")
    with app.open():
        archive = _save(app, folder, f"realopen-{datetime.now():%Y-%m-%d-%H%M%S}")
    log(f"Backup saved: {archive} ({archive.stat().st_size / 1e6:.0f} MB)", "success")
    log("It holds your private chats and files, not your API keys. Copy it to another disk.")
    return archive


def read_manifest(archive: Path, root: Path) -> dict:
    try:
        with tarfile.open(archive) as source:
            member = source.next()
            if member is None or member.name != MANIFEST or not member.isfile():
                raise ValueError
            manifest = json.loads(source.extractfile(member).read(100_000))
            version, revision = int(manifest["format"]), str(manifest["revision"])
            manifest["bytes"] = int(manifest["bytes"])
    except (tarfile.TarError, EOFError, OSError, ValueError, KeyError, TypeError) as exc:
        if isinstance(exc, FileNotFoundError):
            raise RuntimeError(f"{archive} does not exist.") from exc
        raise RuntimeError(f"{archive} is not a backup of RealOpen-AI, or it is damaged.") from exc
    known = set()
    for path in (root / "backend/alembic/versions").glob("*.py"):
        known |= set(re.findall(r"""^revision\b[^=]*=\s*["'](\w+)""", path.read_text(), re.M))
    if version > FORMAT or revision not in known:
        raise RuntimeError(
            "This backup comes from a newer RealOpen-AI. Update the app, then try again."
        )
    return manifest


def _stop_projects(root: Path) -> None:
    """Coding projects keep their folder open; the app starts them again."""
    command = ["docker", "ps", "-q", "--filter", "label=ai.realopen.sandbox"]
    try:
        ids = subprocess.run(command, capture_output=True, text=True, timeout=15).stdout.split()
        for container in (
            json.loads(docker("inspect", *ids, capture_output=True).stdout) if ids else []
        ):
            sources = [Path(mount.get("Source", "/")) for mount in container["Mounts"]]
            if any(source.is_relative_to(root / "data/sandboxes") for source in sources):
                docker("stop", "--time", "10", container["Id"], capture_output=True)
    except (OSError, subprocess.SubprocessError):
        log("Docker does not answer, so running coding projects were not stopped.", "warning")


def restore(app, archive: Path, root: Path, folder: Path, code: Path | None = None) -> None:
    """Into the data in *root*; *code* is where the program is, when elsewhere."""
    manifest = read_manifest(archive, code or root)
    if shutil.disk_usage(root / "data").free < manifest["bytes"] * 1.2:
        raise RuntimeError(f"Not enough free space: {manifest['bytes'] * 1.2 / 1e9:.1f} GB needed.")
    if app.name == "native":
        app.stop()  # before anything is written
    folder.mkdir(parents=True, exist_ok=True)
    new, old = f"{app.database}_restoring", f"{app.database}_replaced"
    log("Checking the backup", "run")
    app.files("unpack", archive)
    action = "discard"
    try:
        with app.open():
            app.stop()
            _stop_projects(root)
            try:
                if _sql(app, "SELECT to_regclass('public.alembic_version')"):
                    log("Saving what is here now, in case you want it back", "run")
                    name = f"before-restore-{datetime.now():%Y-%m-%d-%H%M%S}"
                    log(f"Saved: {_save(app, folder, name)}")
                log("Restoring", "run")
                _restore_database(app, root / "data" / STAGING / DUMP, new)
                app.files("swap")
                try:
                    _switch_database(app, new, old)
                except BaseException:
                    app.files("undo")
                    raise
                action = "finish"
                _drop(app, old)
            finally:
                _drop(app, new)
                app.start()
    finally:
        app.files(action)
    log("Restored. API keys saved on this computer are unchanged.", "success")
    if not app.running:
        log("Start RealOpen-AI as usual.")


def bring(app, source: Path, home: Path, code: Path) -> None:
    """Copy the data of a project folder, or of a backup, into the installed app."""
    if source.is_file():
        restore(app, source, home, home / "backups", code)
        return
    project = next(
        (path for path in (source, source.parent) if (path / "scripts/native").is_dir()), None
    )
    if project is None:
        raise RuntimeError(f"{source} is not the folder of RealOpen-AI.")
    app.stop()  # before a long copy
    (home / "data").mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=home / "data", prefix="bring-") as folder:
        archive = create(find_app(project, None), Path(folder))
        restore(app, archive, home, home / "backups", code)
    # The same computer, so the choices of the first setup still fit.
    if (project / "data/.setup-complete").exists() and not (home / ".env").exists():
        chosen = {**dotenv(project / ".env"), **dotenv(project / ".env.native")}
        keep = [name for name in ("HARDWARE_PROFILE", "ENABLED_MODULES") if chosen.get(name)]
        (home / ".env").write_text("".join(f"{name}={chosen[name]}\n" for name in keep))
        shutil.copy2(project / "data/.setup-complete", home / "data/.setup-complete")


def _restore_database(app, dump: Path, new: str) -> None:
    """Into a new database, so that a failure leaves the current one as it is."""
    _drop(app, new)
    _sql(app, f'CREATE DATABASE "{new}"', "postgres")
    with dump.open("rb") as source:
        app.tool(
            "pg_restore",
            "--single-transaction",
            "--exit-on-error",
            "--no-owner",
            "--no-privileges",
            "-d",
            new,
            stdin=source,
        )


def _switch_database(app, new: str, old: str) -> None:
    _drop(app, old)
    _sql(
        app,
        "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
        f"WHERE datname = '{app.database}'; BEGIN; "
        f'ALTER DATABASE "{app.database}" RENAME TO "{old}"; '
        f'ALTER DATABASE "{new}" RENAME TO "{app.database}"; COMMIT',
        "postgres",
    )


def _drop(app, *databases: str) -> None:
    for name in databases:
        _sql(app, f'DROP DATABASE IF EXISTS "{name}"', "postgres")


def _files(action: str, data: Path, archive: Path | None, manifest: str) -> None:
    if action == "pack":
        content = json.loads(manifest)
        pack(data, archive, archive.parent / content.pop("dump"), content)
        if hasattr(os, "geteuid") and os.geteuid() == 0:
            owner = archive.parent.stat()
            os.chown(archive, owner.st_uid, owner.st_gid)
    elif action == "unpack":
        unpack(data, archive)
    else:
        {"swap": swap, "undo": undo, "finish": finish, "discard": discard}[action](data)


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("create", "restore"):
        command = commands.add_parser(name)
        version = command.add_mutually_exclusive_group()
        for kind in ("docker", "native"):
            version.add_argument(f"--{kind}", dest="kind", action="store_const", const=kind)
        if name == "create":
            command.add_argument("folder", nargs="?", type=Path, default=HOME / "backups")
        else:
            command.add_argument("file", type=Path)
            command.add_argument("--yes", action="store_true", help="do not ask")
    if is_bundle(ROOT):
        commands.add_parser("bring").add_argument("source", type=Path)
    args = parser.parse_args()
    if is_bundle(ROOT):
        app = NativeApp(ROOT)
    else:
        app = find_app(ROOT, args.kind)
    if args.command == "bring":
        bring(app, args.source.expanduser().resolve(), HOME, ROOT)
        return
    if args.command == "create":
        create(app, args.folder.expanduser().resolve())
        return
    archive = args.file.expanduser().resolve()
    created = read_manifest(archive, ROOT)["created"][:10]
    if not args.yes:
        log(f"This replaces all chats, documents and settings with the backup of {created}.")
        if input("Type yes to go on: ").strip().lower() != "yes":
            log("Nothing was changed.")
            return
    restore(app, archive, HOME, HOME / "backups", ROOT)


if __name__ == "__main__":
    try:
        if sys.argv[1:2] == ["files"]:
            action, data, archive = sys.argv[2:5]
            _files(action, Path(data), Path(archive), sys.stdin.read())
        else:
            ensure_python()
            # Stopped from outside: still put everything back and end the database.
            signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))
            main()
    except (
        RuntimeError,
        ValueError,
        OSError,
        EOFError,
        subprocess.SubprocessError,
        tarfile.TarError,
    ) as exc:
        # What the failed program said, for example Docker or PostgreSQL.
        said = getattr(exc, "stderr", None) or ""
        said = said.decode(errors="replace") if isinstance(said, bytes) else said
        log(said.strip() or str(exc), "error")
        sys.exit(1)
    except KeyboardInterrupt:
        sys.exit(130)
