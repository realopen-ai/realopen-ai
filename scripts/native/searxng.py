"""Web search for the installed app, downloaded once it is wanted.

The project version clones SearXNG with git and gives it an environment of its
own. The installed app has neither git nor a place that never moves, so it takes
one tested version and keeps the libraries in a plain folder.
"""

import os
import shutil
import tarfile
import threading
import time

from .dependencies import ATTEMPTS, download, run
from .output import log

COMMIT = "1ebea4a073ec6011bae25c042d97308278184c83"
VERSION = f"2026.11.20+{COMMIT[:9]}"
SOURCE = f"https://codeload.github.com/searxng/searxng/tar.gz/{COMMIT}"
SERVER = "granian==2.8.8"
RETRY_SECONDS = 300

FROZEN = f'''VERSION_STRING = "{VERSION}"
VERSION_TAG = "{VERSION}"
DOCKER_TAG = "{VERSION.replace("+", "-")}"
GIT_URL = "https://github.com/searxng/searxng"
GIT_BRANCH = "master"
'''


def folder(cfg):
    return cfg.runtime / "searxng" / COMMIT[:12]


def environment(cfg):
    paths = [str(folder(cfg) / "libraries"), str(folder(cfg) / "source")]
    return {**cfg.env, "PYTHONPATH": os.pathsep.join(paths)}


def extract(archive, target):
    """Only the program itself, without the outer folder and the documentation."""
    with tarfile.open(archive) as source:
        members = []
        for member in source:
            member.name = member.name.partition("/")[2]
            if member.name == "requirements.txt" or member.name.startswith("searx/"):
                members.append(member)
        source.extractall(target, members=members, filter="data")


def install(cfg):
    target = folder(cfg)
    partial = target.with_name(target.name + ".partial")
    shutil.rmtree(partial, ignore_errors=True)
    source, libraries = partial / "source", partial / "libraries"
    source.mkdir(parents=True)
    log("Downloading web search (SearXNG)", "run")
    archive = partial / "source.tar.gz"
    download(SOURCE, archive)
    extract(archive, source)
    archive.unlink()
    (source / "searx/version_frozen.py").write_text(FROZEN, encoding="utf-8")
    pip = [cfg.python, "-m", "pip", "install", "--no-input", "--disable-pip-version-check"]
    pip += ["--only-binary", ":all:", "--no-cache-dir", "--target", libraries]
    run([*pip, "-r", source / "requirements.txt", SERVER], cfg, attempts=ATTEMPTS)
    if os.name == "nt":
        # It loads this module everywhere, but only uses it to report that Valkey
        # cannot be reached, and the installed app has no Valkey.
        (libraries / "pwd.py").touch()
    env = {**cfg.env, "PYTHONPATH": str(libraries)}
    babel = [cfg.python, "-m", "babel.messages.frontend"]
    run([*babel, "compile", "-d", "searx/translations"], cfg, source, env)
    run([cfg.python, "-m", "compileall", "-q", "searx"], cfg, source, env)
    shutil.rmtree(target, ignore_errors=True)
    partial.rename(target)
    for old in target.parent.iterdir():
        if old != target:
            shutil.rmtree(old, ignore_errors=True)


class Download:
    """Installs in the background, because the app asks for the state meanwhile."""

    def __init__(self, cfg):
        self.cfg = cfg
        self.thread = None
        self.error = None
        self.retry = 0.0

    def state(self):
        """None once it can be started."""
        if folder(self.cfg).is_dir():
            return None
        if not (self.cfg.data / ".setup-complete").exists():
            return {"status": "pending"}  # the person has not chosen yet
        if self.thread is None or not self.thread.is_alive():
            if self.error and time.monotonic() < self.retry:
                return {"status": "failed", "error": self.error}
            self.thread = threading.Thread(target=self._run, daemon=True)
            self.thread.start()
        return {"status": "installing"}

    def _run(self):
        self.error = None
        try:
            install(self.cfg)
        except Exception as exc:  # shown in the app, and tried again later
            log(f"Web search could not be downloaded: {exc}", "error")
            self.error = "Web search could not be downloaded. Check the internet connection."
            self.retry = time.monotonic() + RETRY_SECONDS
