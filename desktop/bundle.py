#!/usr/bin/env python3
"""Collect everything the installed app needs in desktop/bundle.

    python3 desktop/bundle.py VERSION

Needs micromamba, Node.js and Poetry with its export plugin. Python, PostgreSQL
and the media programs come ready-made from conda-forge, and the Python
libraries from backend/poetry.lock. Nothing on this computer is changed.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
BUNDLE = ROOT / "desktop/bundle"
ENV = BUNDLE / "env"
WINDOWS = os.name == "nt"
MAC = sys.platform == "darwin"
# The part of the environment that holds programs and their data.
LIBRARY = ENV / "Library" if WINDOWS else ENV
PYTHON = ENV / ("python.exe" if WINDOWS else "bin/python3")

PACKAGES = [
    "python=3.12",
    "pip",
    "postgresql=17",
    "ffmpeg=9.1.*=gpl*",
    "pango",
    "fontconfig",
]
if not WINDOWS:
    PACKAGES.append("pgvector=0.8.*")
if not MAC:
    PACKAGES.append("tesseract=5.*")  # macOS reads text itself
PGVECTOR = "v0.8.1"
LANGUAGES = {"eng", "fra", "ara", "osd"}

FROM_PROJECT = (
    "backend/app",
    "backend/alembic",
    "backend/alembic.ini",
    "scripts",
    "monitoring/searxng-settings.yml",
    "monitoring/searxng-limiter.toml",
    "sandbox",
    "modules.yml",
    "profiles.yml",
    "LICENSE",
)
NOT_NEEDED = (
    "include",
    "conda-meta",
    "share/doc",
    "share/man",
    "share/info",
    "share/gtk-doc",
    "share/gir-1.0",
    "share/locale",
    "share/bash-completion",
    "lib/cmake",
    "lib/pkgconfig",
    "lib/girepository-1.0",
    "lib/tcl8.6",
    "lib/tk8.6",
    "lib/python3.12/test",
    "lib/python3.12/idlelib",
    "lib/python3.12/ensurepip",
    "lib/python3.12/turtledemo",
    "Lib/test",
    "Lib/idlelib",
    "Lib/ensurepip",
    "Lib/turtledemo",
    "tcl",
)
FONTS = """<?xml version="1.0"?>
<!DOCTYPE fontconfig SYSTEM "urn:fontconfig:fonts.dtd">
<fontconfig>
  <dir>/System/Library/Fonts</dir>
  <dir>/Library/Fonts</dir>
  <dir>/usr/share/fonts</dir>
  <dir>/usr/local/share/fonts</dir>
  <dir>WINDOWSFONTDIR</dir>
  <dir prefix="xdg">fonts</dir>
  <dir>~/Library/Fonts</dir>
  <dir>~/.fonts</dir>
  <include ignore_missing="yes">conf.d</include>
  <cachedir prefix="xdg">fontconfig</cachedir>
</fontconfig>
"""


def run(*command, **options):
    if WINDOWS:  # the libraries of the included programs are next to them
        folders = os.pathsep.join([str(ENV), str(LIBRARY / "bin"), os.environ["PATH"]])
        options.setdefault("env", {**os.environ, "PATH": folders})
    print("+", *command, flush=True)
    return subprocess.run([str(part) for part in command], check=True, **options)


def program(name):
    """Also finds npm.cmd and the like, which Windows does not by itself."""
    found = shutil.which(name)
    if not found:
        raise SystemExit(f"Install {name} first.")
    return found


def environment():
    channel = ["--override-channels", "-c", "conda-forge"]
    run(program("micromamba"), "create", "-y", "-q", "-p", ENV, *channel, *PACKAGES)
    collect_licences()
    if WINDOWS:
        pgvector_on_windows()
    wanted = BUNDLE / "requirements.txt"
    export = ["export", "--only", "main", "--format", "requirements.txt", "-o", wanted]
    run(program("poetry"), *export, cwd=ROOT / "backend")
    pip = [
        PYTHON,
        "-m",
        "pip",
        "install",
        "--no-input",
        "--no-cache-dir",
        "--no-compile",
    ]
    run(*pip, "--only-binary", ":all:", "--no-deps", "--require-hashes", "-r", wanted)
    wanted.unlink()


def pgvector_on_windows():
    """conda-forge only has it for an older PostgreSQL there."""
    vswhere = Path(os.environ["ProgramFiles(x86)"], "Microsoft Visual Studio/Installer/vswhere.exe")
    found = subprocess.check_output(
        [vswhere, "-latest", "-property", "installationPath"], text=True
    )
    tools = Path(found.strip()) / "VC/Auxiliary/Build/vcvars64.bat"
    source = BUNDLE / "pgvector"
    address = "https://github.com/pgvector/pgvector.git"
    run(program("git"), "clone", "-q", "--depth", "1", "--branch", PGVECTOR, address, source)
    build = "nmake /NOLOGO /F Makefile.win"
    script = f'call "{tools}"\r\nset "PGROOT={LIBRARY}"\r\n{build} && {build} install\r\n'
    (source / "build.bat").write_text(script)
    run("cmd", "/c", "build.bat", cwd=source)
    target = BUNDLE / "licences/pgvector"
    target.mkdir(parents=True)
    shutil.copy2(source / "LICENSE", target)
    # Git makes its files read-only, and Windows does not delete those.
    shutil.rmtree(source, onexc=lambda _, path, __: (os.chmod(path, 0o700), os.unlink(path)))


def collect_licences():
    """The texts that the licences of the included programs ask to pass on."""
    target = BUNDLE / "licences"
    for record in sorted((ENV / "conda-meta").glob("*.json")):
        package = json.loads(record.read_text(encoding="utf-8"))
        folder = target / f"{package['name']}-{package['version']}"
        folder.mkdir(parents=True, exist_ok=True)
        about = {key: package.get(key) for key in ("name", "version", "license", "url")}
        (folder / "package.json").write_text(json.dumps(about, indent=2), encoding="utf-8")
        texts = Path(package.get("extracted_package_dir") or "-") / "info/licenses"
        if texts.is_dir():
            shutil.copytree(texts, folder, dirs_exist_ok=True)


def trim():
    for name in NOT_NEEDED:
        for base in {ENV, LIBRARY}:
            path = base / name
            if path.is_dir():
                shutil.rmtree(path)
    for path in [*ENV.rglob("*.a"), *ENV.rglob("*.la"), *ENV.rglob("*.pdb")]:
        path.unlink()
    for path in (LIBRARY / "share/tessdata").glob("*.traineddata"):
        if path.stem not in LANGUAGES:
            path.unlink()


def make_movable():
    """Programs find their files next to them, wherever the app is installed."""
    if (LIBRARY / "etc/fonts").is_dir():
        (LIBRARY / "etc/fonts/fonts.conf").write_text(FONTS, encoding="utf-8")
    for path in list(ENV.rglob("*")):
        if not path.is_symlink():
            continue
        target = Path(os.readlink(path))
        if target.is_absolute() and target.is_relative_to(ENV):
            path.unlink()
            path.symlink_to(os.path.relpath(ENV / target.relative_to(ENV), path.parent))
        if not path.exists():
            path.unlink()
    if not WINDOWS:
        use_system_time_zones()


def use_system_time_zones():
    """PostgreSQL has the full path of its time zones built in."""
    own = str(ENV / "share/zoneinfo").encode() + b"\0"
    system = b"/usr/share/zoneinfo\0"
    for path in (ENV / "bin/postgres", ENV / "bin/initdb"):
        content = path.read_bytes()
        if own not in content:
            continue
        path.write_bytes(content.replace(own, system.ljust(len(own), b"\0")))
        if MAC:
            run("codesign", "--force", "--sign", "-", path)
    if own in (ENV / "bin/postgres").read_bytes():
        raise SystemExit("PostgreSQL still looks for time zones in the build folder.")


def project():
    files = run(
        program("git"), "ls-files", "-z", *FROM_PROJECT, cwd=ROOT, capture_output=True
    ).stdout.decode()
    for name in filter(None, files.split("\0")):
        target = BUNDLE / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / name, target)
    npm = program("npm")
    run(npm, "ci", "--no-audit", "--no-fund", cwd=ROOT / "frontend")
    run(npm, "run", "build", cwd=ROOT / "frontend")
    shutil.copytree(ROOT / "frontend/dist", BUNDLE / "frontend/dist")


def compile_all():
    """Now, because the installed app is read-only and must stay unchanged."""
    options = ["-q", "-j", "0", "--invalidation-mode", "unchecked-hash"]
    run(
        PYTHON,
        "-m",
        "compileall",
        *options,
        "-x",
        r"starters|templates|bad_|lib2to3",
        BUNDLE,
    )


def size(folder):
    return sum(p.stat().st_size for p in folder.rglob("*") if p.is_file() and not p.is_symlink())


def main():
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    if BUNDLE.exists():
        shutil.rmtree(BUNDLE)
    BUNDLE.mkdir()
    environment()
    trim()
    make_movable()
    project()
    compile_all()
    about = {
        "version": sys.argv[1],
        "system": platform.system(),
        "machine": platform.machine(),
    }
    (BUNDLE / "bundle.json").write_text(json.dumps(about, indent=2), encoding="utf-8")
    for path in sorted(ENV.glob("lib/python3.12/site-packages/*"), key=lambda p: -size(p))[:12]:
        print(f"{size(path) / 1e6:7.1f} MB  {path.name}")
    large = sorted(
        (p for p in ENV.rglob("*") if p.is_file() and not p.is_symlink()),
        key=lambda p: -p.stat().st_size,
    )
    for path in large[:40]:
        print(f"{path.stat().st_size / 1e6:7.1f} MB  {path.relative_to(ENV)}")
    print(f"{size(BUNDLE) / 1e6:.0f} MB in {BUNDLE}")


if __name__ == "__main__":
    main()
