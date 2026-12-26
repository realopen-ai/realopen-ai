"""Resolve native settings without rewriting the user's Docker .env."""

import hashlib
import json
import os
from pathlib import Path
import platform
import secrets
import shutil
import subprocess
import sys
import tempfile
from urllib.parse import urlsplit, unquote

from .processes import RuntimeLock, port_open

ROOT = Path(__file__).resolve().parents[2]
DEFAULTS = {
    "DATABASE_URL": "postgresql+asyncpg://realopen:realopen@postgres:5432/realopen",
    "REDIS_URL": "redis://redis:6379/0",
    "OLLAMA_BASE_URL": "http://host.docker.internal:11434",
    "VOICE_RUNTIME_URL": "http://host.docker.internal:8766",
    "SEARXNG_BASE_URL": "http://searxng:8080",
    "DEGOOG_BASE_URL": "http://degoog:4444",
}


# The installed app has its own ports, so that it does not meet the project
# version, and other programs rarely use them.
PORTS = {"api": 47800, "runtime": 47866, "postgres": 47832, "valkey": 47879}
PORTS |= {"searxng": 47880, "degoog": 47844}


def is_bundle(root):
    """Whether *root* is inside the installed app, which nobody may write to."""
    return (Path(root) / "bundle.json").is_file()


def app_home(environ):
    """Where the installed app keeps chats, documents and settings."""
    if environ.get("REALOPEN_HOME"):
        return Path(environ["REALOPEN_HOME"])
    if platform.system() == "Darwin":
        return Path.home() / "Library/Application Support/RealOpen-AI"
    if os.name == "nt":
        return Path(environ.get("LOCALAPPDATA") or Path.home() / "AppData/Local") / "RealOpen-AI"
    return Path(environ.get("XDG_DATA_HOME") or Path.home() / ".local/share") / "realopen-ai"


def choose_ports(cfg):
    """Keep the ports of the last start, except those now used by others."""
    path = cfg.runtime / "ports.json"
    chosen, taken = {}, set()
    for name, port in cfg.ports.items():
        while port in taken or port_open("127.0.0.1", port):
            port += 1
        chosen[name] = port
        taken.add(port)
    if chosen != cfg.ports or not path.exists():
        atomic_json(path, chosen)


def dotenv(path):
    result = {}
    if path.exists():
        for line in path.read_text(encoding="utf-8-sig").splitlines():
            line = line.strip().removeprefix("export ")
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            value = value.strip()
            if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
                value = value[1:-1]
            else:
                value = value.split(" #", 1)[0].rstrip()
            result[key.strip()] = value
    return result


def atomic_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=path.parent, delete=False
        ) as output:
            temporary = Path(output.name)
            json.dump(value, output, indent=2)
        temporary.replace(path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def contains_cloud_placeholders(directory):
    # BSD find reads the file flags without opening or downloading the content.
    result = subprocess.run(
        ["/usr/bin/find", str(directory), "-flags", "+dataless", "-print", "-quit"],
        capture_output=True,
        text=True,
    )
    return bool(result.stdout)


class Config:
    def __init__(self, root=ROOT, environ=None):
        self.root = Path(root).resolve()
        self.bundled = is_bundle(self.root)
        given = os.environ if environ is None else environ
        self.home = app_home(given).resolve() if self.bundled else self.root
        self.data = self.home / "data"
        self.runtime = self.data / "native"
        self.env = {
            **dotenv(self.home / ".env"),
            **dotenv(self.home / ".env.native"),
            **given,
        }
        tag = f"{platform.system().lower()}-{platform.machine().lower()}-py312"
        self.envs = self.runtime / "envs" / tag
        self.custom_python = bool(self.env.get("NATIVE_PYTHON"))
        self.python = Path(
            self.env.get("NATIVE_PYTHON")
            or self.envs
            / "backend"
            / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
        )
        self.local_python_cache = None
        self.recovering_python = False
        if self.bundled:
            self.python = Path(sys.executable)
        elif not self.custom_python and platform.system() == "Darwin":
            self._select_local_python(tag)
        secret_path = self.runtime / "credentials.json"
        self.runtime.mkdir(parents=True, exist_ok=True)
        with RuntimeLock(self.runtime / "credentials.lock"):
            if not secret_path.exists():
                atomic_json(secret_path, {"postgres_password": secrets.token_hex(24)})
            password = json.loads(secret_path.read_text())["postgres_password"]
        self.ports = {"api": 8000, "runtime": 8766, "postgres": 55432, "valkey": 56379}
        self.ports |= {"searxng": 8080, "degoog": 4444}
        if self.bundled:
            saved = self.runtime / "ports.json"
            self.ports = PORTS | (json.loads(saved.read_text()) if saved.exists() else {})
            self.env.setdefault("NATIVE_API_PORT", str(self.ports["api"]))
        local = {
            "DATABASE_URL": f"postgresql+asyncpg://realopen:{password}@127.0.0.1:{self.ports['postgres']}/realopen",
            "REDIS_URL": f"redis://127.0.0.1:{self.ports['valkey']}/0",
            "OLLAMA_BASE_URL": "http://127.0.0.1:11434",
            "VOICE_RUNTIME_URL": f"http://127.0.0.1:{self.ports['runtime']}",
            "SEARXNG_BASE_URL": f"http://127.0.0.1:{self.ports['searxng']}",
            "DEGOOG_BASE_URL": f"http://127.0.0.1:{self.ports['degoog']}",
        }
        self.managed = {}
        for key, default in local.items():
            supplied = self.env.get(key)
            automatic = not supplied or supplied.rstrip("/") in {DEFAULTS[key], default}
            mode = self.env.get(
                "NATIVE_"
                + key.removesuffix("_BASE_URL").removesuffix("_URL")
                + "_MODE",
                "auto",
            )
            if mode not in {"auto", "managed", "external"}:
                raise ValueError(f"Invalid native service mode for {key}: {mode}")
            self.managed[key] = mode == "managed" or (mode == "auto" and automatic)
            self.env[key] = default if automatic else supplied
            if self.managed[key] and urlsplit(self.env[key]).hostname not in {
                "127.0.0.1",
                "localhost",
                "::1",
            }:
                raise ValueError(f"Managed {key} must use a loopback endpoint")
        self.env.update(
            REALOPEN_RUNTIME="native",
            REALOPEN_DATA_DIR=str(self.data),
            REALOPEN_STATE_DIR=str(self.data / "state"),
            HF_HOME=self.env.get("HF_HOME", str(self.data / "huggingface")),
            PIP_CACHE_DIR=str((self.local_python_cache or self.data) / "pip-cache"),
            VITE_PROXY_TARGET=f"http://127.0.0.1:{self.env.get('NATIVE_API_PORT', '8000')}",
        )
        for key, value in list(self.env.items()):
            if value == "/app/data" or value.startswith("/app/data/"):
                self.env[key] = str(self.data) + value[len("/app/data") :]
        if self.bundled:
            self._use_bundle()
        self.env["PATH"] = os.pathsep.join(
            [
                str(self.python.parent),
                *(self._windows_folders() if os.name == "nt" else []),
                str(self.runtime / "tools/node/bin"),
                str(self.runtime / "tools/node"),
                str(self.runtime / "tools/bun/node_modules/.bin"),
                str(Path.home() / ".bun/bin"),
                "/opt/homebrew/bin",
                "/usr/local/bin",
                # Without its command line tool, when it was never opened.
                "/Applications/Ollama.app/Contents/Resources",
                str(Path.home() / "Applications/Ollama.app/Contents/Resources"),
                self.env.get("PATH", os.defpath),
            ]
        )
        self.env["NATIVE_PYTHON"] = str(self.python)
        for name in ("searxng", "degoog"):
            self.env[f"NATIVE_MANAGED_{name.upper()}"] = (
                "1" if self.managed[name.upper() + "_BASE_URL"] else "0"
            )
        self.env["PYTHONUNBUFFERED"] = "1"
        self.env.setdefault("AGENT_TRACE_DIR", str(self.data / "agent_traces"))
        self.env["PYTHONPATH"] = str(self.root / "backend")
        if platform.system() == "Darwin":
            self.env["DYLD_FALLBACK_LIBRARY_PATH"] = os.pathsep.join(
                [
                    *([str(self.python.parent.parent / "lib")] if self.bundled else []),
                    "/opt/homebrew/lib",
                    "/usr/local/lib",
                    self.env.get("DYLD_FALLBACK_LIBRARY_PATH", "/usr/lib"),
                ]
            )

    def _use_bundle(self):
        """Everything comes from the app, and nothing is written into it."""
        prefix = self.python.parent if os.name == "nt" else self.python.parent.parent
        self.env["REALOPEN_HOME"] = str(self.home)
        # A changed file would break the app's signature. Compiled at build time.
        self.env["PYTHONDONTWRITEBYTECODE"] = "1"
        # Windows otherwise reads and writes text in an old local alphabet.
        self.env["PYTHONUTF8"] = "1"
        if self.bundled:  # its own database has a password: no Kerberos
            self.env["PGGSSENCMODE"] = "disable"
        # These programs otherwise look where they were built.
        fonts = prefix / ("Library/etc/fonts" if os.name == "nt" else "etc/fonts")
        if fonts.is_dir():
            self.env["FONTCONFIG_PATH"] = str(fonts)
            self.env["FONTCONFIG_FILE"] = str(fonts / "fonts.conf")
            self.env.setdefault("XDG_CACHE_HOME", str(self.data / "cache"))
        certificates = prefix / ("Library/ssl/cacert.pem" if os.name == "nt" else "ssl/cacert.pem")
        if certificates.is_file():
            self.env.setdefault("SSL_CERT_FILE", str(certificates))
        words = prefix / "share/tessdata"
        if words.is_dir():
            self.env["TESSDATA_PREFIX"] = str(words)

    def _windows_folders(self):
        programs = self.env.get("LOCALAPPDATA", str(Path.home() / "AppData/Local"))
        return [
            # The libraries of the included programs are next to these.
            str(self.python.parent / "Library/bin"),
            str(self.python.parent / "Scripts"),
            str(Path(programs) / "Programs/Ollama"),
        ]

    def tool(self, name):
        binary = shutil.which(name, path=self.env["PATH"])
        if not binary:
            raise RuntimeError(
                f"Missing executable: {name}. Run start-native setup, or install it and add it to PATH."
            )
        return binary

    def _select_local_python(self, tag):
        checkout = hashlib.sha256(os.fsencode(self.root)).hexdigest()[:16]
        cache = Path.home() / "Library/Caches/realopen-ai/native" / checkout / tag
        cached_python = cache / "backend/bin/python"
        if not cached_python.exists():
            environment = self.python.parent.parent
            if not environment.is_dir() or not contains_cloud_placeholders(environment):
                return
            self.recovering_python = True
        self.python = cached_python
        self.local_python_cache = cache

    def postgres_bin(self, name):
        configured = self.env.get("NATIVE_PG_BIN")
        if configured:
            binary = Path(configured) / (name + ".exe" if os.name == "nt" else name)
            if not binary.is_file():
                raise RuntimeError(f"Configured NATIVE_PG_BIN is missing {name}")
            return str(binary)
        candidates = [Path(configured)] if configured else []
        if self.bundled:
            folder = self.python.parent
            candidates.append(folder / "Library/bin" if os.name == "nt" else folder)
        for base in [
            "/opt/homebrew/opt/postgresql@17/bin",
            "/usr/local/opt/postgresql@17/bin",
            "/usr/lib/postgresql/17/bin",
            "C:/Program Files/PostgreSQL/17/bin",
        ]:
            candidates.append(Path(base))
        pg_config = shutil.which("pg_config", path=self.env["PATH"])
        if pg_config:
            candidates.append(
                Path(
                    subprocess.check_output([pg_config, "--bindir"], text=True).strip()
                )
            )
        if is_bundle(ROOT):  # the installed app reads a project folder
            folder = Path(sys.executable).parent
            candidates.append(folder / "Library/bin" if os.name == "nt" else folder)
        for directory in candidates:
            path = directory / (name + ".exe" if os.name == "nt" else name)
            if path.exists():
                return str(path)
        return self.tool(name)

    def pg_env(self):
        parsed = urlsplit(
            self.env["DATABASE_URL"].replace("postgresql+asyncpg:", "postgresql:")
        )
        return {
            **self.env,
            "PGHOST": parsed.hostname or "127.0.0.1",
            "PGPORT": str(parsed.port or 5432),
            "PGUSER": unquote(parsed.username or "realopen"),
            "PGPASSWORD": unquote(parsed.password or ""),
            "PGDATABASE": parsed.path.lstrip("/") or "realopen",
        }
