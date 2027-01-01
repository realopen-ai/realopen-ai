"""Host-side Docker control plane for persistent RealOpen sandboxes.

This module is imported only by the loopback host runtime. The application
container never receives the Docker socket.
"""

from __future__ import annotations

import io
import json
import os
from pathlib import Path
import posixpath
import re
import shlex
import tarfile
import uuid
import shutil
from dataclasses import dataclass, field

try:
    import docker
    from docker.errors import NotFound
    from requests.exceptions import ConnectionError as DockerGone
except ImportError:  # reported through /health rather than breaking voice
    docker = None
    NotFound = Exception

    class DockerGone(Exception):
        """Never raised without the Docker library."""



LABEL = "ai.realopen.sandbox"
WORKSPACE = "/workspace"
FRONTEND_PORT = 6767
BACKEND_PORT = 6969
PREVIEW_PORTS = (FRONTEND_PORT, BACKEND_PORT)
DATA = os.environ.get("REALOPEN_DATA_DIR") or Path(__file__).resolve().parents[1] / "data"
WORKSPACES = Path(DATA) / "sandboxes"
MAX_FILE_READ_BYTES = 5 * 1024 * 1024
# Set on images that have the tool for FIREWALL.
FIREWALL_LABEL = "ai.realopen.sandbox.firewall"
# Projects reach the internet, but not this computer or its local network: the
# app has no sign-in, so code in a sandbox could otherwise read every chat.
# Answers to a preview are part of an established connection. Names are looked
# up on port 53, often at a local address.
FIREWALL = """
add table inet realopen
delete table inet realopen
table inet realopen {
  chain output {
    type filter hook output priority 0; policy accept;
    ct state established,related accept
    oifname "lo" accept
    meta l4proto { tcp, udp } th dport 53 accept
    meta l4proto ipv6-icmp accept
    ip daddr { 10.0.0.0/8, 100.64.0.0/10, 169.254.0.0/16, 172.16.0.0/12, 192.168.0.0/16 } reject
    ip6 daddr { fc00::/7, fe80::/10 } reject
  }
}
"""


class FileConflictError(ValueError):
    """A checked workspace write was based on stale or missing content."""


CHECKED_REPLACE = """
import fcntl, hashlib, json, os, sys
target, staged, expected = sys.argv[1:]
with open('/tmp/realopen-workspace-write.lock', 'a') as lock:
    fcntl.flock(lock, fcntl.LOCK_EX)
    exists = os.path.isfile(target)
    current = None
    if exists:
        with open(target, 'rb') as source:
            current = hashlib.file_digest(source, 'sha256').hexdigest()
    if (expected == 'missing' and exists) or (expected != 'missing' and current != expected):
        print('File changed; read the current file before editing again.', file=sys.stderr)
        sys.exit(3)
    with open(staged, 'rb') as source:
        data = source.read()
    if target.endswith('.py'):
        compile(data.decode('utf-8'), target, 'exec')
    os.replace(staged, target)
    print(json.dumps({'sha256': hashlib.sha256(data).hexdigest(), 'written': len(data)}))
"""


def repair_python_indentation(data: bytes) -> bytes:
    """Repair model-generated off-grid indentation when Python cannot parse it."""
    try:
        source = data.decode("utf-8")
        compile(source, "<workspace-write>", "exec")
        return data
    except UnicodeDecodeError:
        return data
    except IndentationError:
        lines = source.splitlines(keepends=True)
        repaired = []
        for line in lines:
            match = re.match(r"^( +)(?=\S)", line)
            if match and len(match.group(1)) % 4:
                width = max(4, (len(match.group(1)) // 4) * 4)
                line = " " * width + line[len(match.group(1)) :]
            repaired.append(line)
        candidate = "".join(repaired)
        try:
            compile(candidate, "<workspace-write>", "exec")
        except (IndentationError, SyntaxError):
            return data
        return candidate.encode("utf-8")


def safe_path(path: str) -> str:
    value = path or ""
    # Coder models commonly return repository-relative paths (for example
    # ``tests/test_api.py``), while the file explorer returns absolute
    # ``/workspace/...`` paths. Support both without weakening containment.
    raw = value if value.startswith("/") else posixpath.join(WORKSPACE, value)
    normalized = posixpath.normpath(raw)
    if normalized == WORKSPACE or normalized.startswith(WORKSPACE + "/"):
        return normalized
    raise ValueError("Path must stay inside /workspace")


@dataclass
class SandboxSpec:
    sandbox_id: str
    volume_name: str
    container_name: str
    image: str
    cpu_limit: float
    memory_limit_mb: int
    preview_commands: dict[int, str] = field(default_factory=dict)


class SandboxRuntime:
    def __init__(self):
        if docker is None:
            raise RuntimeError("Docker SDK missing; run `make sandbox-install`")
        self.client = docker.from_env()

    def ping(self) -> bool:
        return bool(self.client.ping())

    def _container(self, name: str):
        try:
            return self.client.containers.get(name)
        except NotFound:
            return None

    def _resolved_workspace_path(
        self, spec: SandboxSpec, path: str
    ) -> tuple[object, str]:
        """Resolve symlinks in-container and enforce the workspace boundary."""
        target = safe_path(path)
        container = self._container(spec.container_name)
        if not container or container.status != "running":
            raise RuntimeError("Sandbox is not running")
        resolved = container.exec_run(["realpath", "-m", "--", target], demux=True)
        stdout, stderr = resolved.output or (b"", b"")
        if resolved.exit_code:
            detail = (
                (stderr or b"Could not resolve path").decode("utf-8", "replace").strip()
            )
            raise ValueError(detail)
        canonical = stdout.decode("utf-8", "replace").strip()
        if canonical != WORKSPACE and not canonical.startswith(WORKSPACE + "/"):
            raise ValueError("Resolved path must stay inside /workspace")
        return container, canonical

    def create(self, spec: SandboxSpec) -> dict:
        if not self._workspace_path(spec).exists():
            try:
                self.client.volumes.get(spec.volume_name)
            except NotFound:
                pass
            else:
                # Never hide a pre-migration workspace behind a new empty bind.
                return self.start(spec)
        self._workspace_path(spec).mkdir(parents=True, exist_ok=True)
        return self.start(spec)

    def _workspace_path(self, spec):
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", spec.volume_name):
            raise ValueError("Invalid workspace storage name")
        path = (WORKSPACES / spec.volume_name).resolve()
        if not path.is_relative_to(WORKSPACES.resolve()):
            raise ValueError("Workspace storage must remain under data/sandboxes")
        return path

    def _workspace_mount(self, spec):
        path = self._workspace_path(spec)
        return str(path) if path.is_dir() else spec.volume_name

    def _ensure_workspace_owner(self, spec: SandboxSpec) -> None:
        """Keep the persistent volume writable without running the main container as root."""
        self.client.containers.run(
            spec.image,
            ["chown", "-R", "1000:1000", WORKSPACE],
            remove=True,
            user="0:0",
            network_mode="none",
            volumes={self._workspace_mount(spec): {"bind": WORKSPACE, "mode": "rw"}},
        )

    def _ensure_firewall_tool(self, image: str) -> None:
        """Add the firewall tool to an image built before it was included."""
        if FIREWALL_LABEL in (self.client.images.get(image).labels or {}):
            return
        dockerfile = f"""FROM {image}
USER root
RUN apt-get update && apt-get install -y --no-install-recommends nftables && rm -rf /var/lib/apt/lists/*
LABEL {FIREWALL_LABEL}=1
"""
        try:
            self.client.images.build(
                fileobj=io.BytesIO(dockerfile.encode()), tag=image, rm=True
            )
        except Exception as exc:
            raise RuntimeError(
                "The sandbox image needs an update. Connect to the internet and try again."
            ) from exc

    def _apply_firewall(self, spec: SandboxSpec, container) -> None:
        """Set the rules from outside: the project itself has no right to change them.

        They end with the container's network, so every start sets them again.
        """
        try:
            self.client.containers.run(
                spec.image,
                ["sh", "-c", 'printf %s "$1" | nft -f -', "sh", FIREWALL],
                remove=True,
                user="0:0",
                network_mode=f"container:{container.id}",
                cap_drop=["ALL"],
                cap_add=["NET_ADMIN"],
            )
        except Exception as exc:
            container.stop(timeout=5)
            raise RuntimeError(
                "The sandbox could not be kept apart from the local network"
            ) from exc

    def start(self, spec: SandboxSpec) -> dict:
        if not self._workspace_path(spec).is_dir():
            try:
                self.client.volumes.get(spec.volume_name)
            except NotFound as exc:
                raise RuntimeError(
                    "Persistent workspace storage is missing; refusing to create a blank replacement"
                ) from exc
        self._ensure_firewall_tool(spec.image)
        # This also repairs volumes created before ownership initialization
        # was introduced. The short-lived helper has no application data or
        # Docker socket; the long-lived container remains UID 1000/cap-drop.
        container = self._container(spec.container_name)
        restore_previews = container is None
        if container is not None:
            container.reload()
            bindings = container.attrs.get("HostConfig", {}).get("PortBindings") or {}
            current_image = self.client.images.get(spec.image)
            mount_changed = self._workspace_path(spec).is_dir() and any(
                mount.get("Destination") == WORKSPACE
                and mount.get("Source") != self._workspace_mount(spec)
                for mount in container.attrs.get("Mounts", [])
            )
            if (
                mount_changed
                or container.attrs.get("Image") != current_image.id
                or not all(f"{port}/tcp" in bindings for port in PREVIEW_PORTS)
            ):
                # Port bindings cannot be changed in-place. Recreate only the
                # disposable compute container; the workspace volume survives.
                if container.status == "running":
                    container.stop(timeout=5)
                container.remove(force=True)
                container = None
                restore_previews = True
        if container is None:
            container = self.client.containers.create(
                spec.image,
                name=spec.container_name,
                command=["sleep", "infinity"],
                detach=True,
                working_dir=WORKSPACE,
                labels={LABEL: spec.sandbox_id},
                volumes={
                    self._workspace_mount(spec): {"bind": WORKSPACE, "mode": "rw"}
                },
                nano_cpus=max(1, int(spec.cpu_limit * 1_000_000_000)),
                mem_limit=f"{spec.memory_limit_mb}m",
                user="1000:1000",
                pids_limit=256,
                security_opt=["no-new-privileges:true"],
                cap_drop=["ALL"],
                ports={f"{port}/tcp": ("127.0.0.1", None) for port in PREVIEW_PORTS},
            )
        else:
            container.reload()
        if container.status != "running":
            restore_previews = True
            container.start()
            container.reload()
        self._apply_firewall(spec, container)
        # The first main-container mount may copy the image directory's root
        # ownership into an empty volume. Repair after that mount, not before.
        self._ensure_workspace_owner(spec)
        if restore_previews:
            for port, command in sorted(spec.preview_commands.items()):
                if port in PREVIEW_PORTS and command:
                    self.exec_detached(spec, command, f"preview-{port}")
        return self.status(spec)

    def stop(self, spec: SandboxSpec) -> dict:
        container = self._container(spec.container_name)
        if container is not None:
            container.reload()
            if container.status == "running":
                container.stop(timeout=5)
            container.remove(force=True)
        return {"status": "stopped", "running": False}

    def restart(self, spec: SandboxSpec) -> dict:
        self.stop(spec)
        return self.start(spec)

    def delete(self, spec: SandboxSpec) -> None:
        self.stop(spec)
        path = self._workspace_path(spec)
        if path.exists():
            # Linux bind mounts are owned by the sandbox UID. Return ownership
            # to the launcher before removing them from the host filesystem.
            if hasattr(os, "getuid"):
                self.client.containers.run(
                    spec.image,
                    ["chown", "-R", f"{os.getuid()}:{os.getgid()}", WORKSPACE],
                    remove=True,
                    user="0:0",
                    network_mode="none",
                    volumes={str(path): {"bind": WORKSPACE, "mode": "rw"}},
                )
            shutil.rmtree(path)
            return
        try:
            self.client.volumes.get(spec.volume_name).remove(force=True)
        except NotFound:
            pass

    def running(self) -> list[str]:
        """The sandboxes that run now, with one question for all of them."""
        containers = self.client.api.containers(filters={"label": LABEL, "status": "running"})
        return [item["Labels"][LABEL] for item in containers]

    def status(self, spec: SandboxSpec) -> dict:
        container = self._container(spec.container_name)
        running = bool(container and container.status == "running")
        return {"status": "running" if running else "stopped", "running": running}

    def exec(
        self,
        spec: SandboxSpec,
        command: str,
        timeout: int = 120,
        command_id: str = "command",
    ) -> dict:
        container = self._container(spec.container_name)
        if not container or container.status != "running":
            raise RuntimeError("Sandbox is not running")
        # Docker SDK waits for completion. The command itself is bounded by
        # coreutils timeout inside the sandbox image.
        safe_id = re.sub(r"[^a-zA-Z0-9_-]", "", command_id)[:80] or "command"
        script = (
            f"echo $$ > /tmp/roai-{safe_id}.pid; "
            f"trap 'rm -f /tmp/roai-{safe_id}.pid' EXIT; "
            f"exec timeout --signal=TERM --kill-after=5s {max(1, min(timeout, 1800))} "
            f"bash -o pipefail -lc {shlex.quote(command)}"
        )
        wrapped = ["bash", "-lc", script]
        result = container.exec_run(wrapped, workdir=WORKSPACE, demux=True)
        stdout, stderr = result.output or (b"", b"")
        return {
            "command_id": safe_id,
            "exit_code": result.exit_code,
            "stdout": (stdout or b"").decode("utf-8", "replace"),
            "stderr": (stderr or b"").decode("utf-8", "replace"),
        }

    def exec_detached(
        self, spec: SandboxSpec, command: str, command_id: str = "preview"
    ) -> dict:
        container = self._container(spec.container_name)
        if not container or container.status != "running":
            raise RuntimeError("Sandbox is not running")
        safe_id = re.sub(r"[^a-zA-Z0-9_-]", "", command_id)[:80] or "preview"
        pid_path = f"/tmp/realopen-preview/{safe_id}.pid"
        log_path = f"/tmp/realopen-preview/{safe_id}.log"
        # A preview is a supervised sandbox service. Restart it if the dev
        # server exits, replace an older service with the same id, and let the
        # container lifecycle clean up the whole process group on stop.
        service = (
            "trap 'exit 0' TERM INT; "
            "while true; do "
            f"bash -o pipefail -lc {shlex.quote(command)}; status=$?; "
            'echo "[realopen] preview exited with status $status; restarting"; '
            "sleep 2; "
            "done"
        )
        wrapped = (
            "mkdir -p /tmp/realopen-preview; "
            f"if test -f {shlex.quote(pid_path)}; then "
            f"old_pid=$(cat {shlex.quote(pid_path)}); "
            'kill -TERM -- "-$old_pid" 2>/dev/null || true; '
            "fi; "
            f"nohup setsid bash -lc {shlex.quote(service)} "
            f">{shlex.quote(log_path)} 2>&1 </dev/null & "
            f"echo $! > {shlex.quote(pid_path)}"
        )
        container.exec_run(["bash", "-lc", wrapped], detach=True, workdir=WORKSPACE)
        return {
            "command_id": safe_id,
            "started": True,
            "supervised": True,
            "log_path": log_path,
        }

    def preview_target(self, spec: SandboxSpec, port: int) -> str:
        if port not in PREVIEW_PORTS:
            raise ValueError(f"Preview port must be one of {PREVIEW_PORTS}")
        container = self._container(spec.container_name)
        if not container or container.status != "running":
            raise RuntimeError("Sandbox is not running")
        container.reload()
        bindings = (
            container.attrs.get("NetworkSettings", {})
            .get("Ports", {})
            .get(f"{port}/tcp")
        )
        if not bindings:
            raise RuntimeError("Preview port is unavailable; restart the sandbox")
        return f"http://127.0.0.1:{bindings[0]['HostPort']}"

    def cancel(self, spec: SandboxSpec, command_id: str) -> bool:
        safe_id = re.sub(r"[^a-zA-Z0-9_-]", "", command_id)[:80]
        if not safe_id:
            raise ValueError("Invalid command id")
        result = self.exec(
            spec,
            f"test -f /tmp/roai-{safe_id}.pid && kill -TERM $(cat /tmp/roai-{safe_id}.pid)",
            timeout=10,
            command_id=f"cancel-{safe_id}",
        )
        return result["exit_code"] == 0

    def usage(self, spec: SandboxSpec) -> int:
        result = self.exec(spec, "du -sb /workspace | cut -f1", timeout=20)
        try:
            return int(result["stdout"].strip())
        except ValueError:
            return 0

    def list_files(
        self, spec: SandboxSpec, path: str = WORKSPACE, depth: int = 4
    ) -> list[dict]:
        target = safe_path(path)
        script = (
            "roai-tree" if target == WORKSPACE else f"roai-tree {json.dumps(target)}"
        )
        result = self.exec(
            spec, f"{script} --depth {max(1, min(depth, 8))}", timeout=30
        )
        if result["exit_code"]:
            raise RuntimeError(result["stderr"] or "Could not list files")
        return json.loads(result["stdout"] or "[]")

    def read_file(
        self,
        spec: SandboxSpec,
        path: str,
        max_bytes: int = MAX_FILE_READ_BYTES,
    ) -> bytes:
        container, target = self._resolved_workspace_path(spec, path)
        # Docker's archive API streams a tarball, so checking its member size
        # after joining the stream can already exhaust host memory. Read one
        # byte beyond the limit inside the container instead; the host can
        # never materialize more than this bounded result.
        result = container.exec_run(
            ["head", "-c", str(max_bytes + 1), "--", target], demux=True
        )
        stdout, stderr = result.output or (b"", b"")
        # Docker uses ``None`` for a demultiplexed stream that emitted no
        # bytes. Empty files are valid and must read as ``b""`` rather than
        # crashing while measuring the result.
        stdout = stdout or b""
        stderr = stderr or b""
        if result.exit_code:
            detail = (
                (stderr or b"Could not read file").decode("utf-8", "replace").strip()
            )
            raise RuntimeError(detail)
        if len(stdout) > max_bytes:
            raise ValueError(
                f"File is larger than the configured {max_bytes}-byte read limit"
            )
        return stdout

    def file_size(self, spec: SandboxSpec, path: str) -> int | None:
        """Return a file's byte size, or ``None`` when it does not exist."""
        container, target = self._resolved_workspace_path(spec, path)
        result = container.exec_run(["stat", "-c", "%s", "--", target], demux=True)
        stdout, _stderr = result.output or (b"", b"")
        if result.exit_code:
            return None
        try:
            return int(stdout.strip())
        except ValueError as exc:
            raise RuntimeError("Could not determine file size") from exc

    def write_file(
        self,
        spec: SandboxSpec,
        path: str,
        data: bytes,
        expected_sha256: str | None = None,
    ) -> dict | None:
        if expected_sha256 is not None:
            if expected_sha256 != "missing" and not re.fullmatch(
                r"[0-9a-f]{64}", expected_sha256
            ):
                raise ValueError("Invalid expected file hash")
            container, target = self._resolved_workspace_path(spec, path)
            if target.endswith(".py"):
                # Checked writes never repair malformed source heuristically.
                compile(data.decode("utf-8"), target, "exec")
            staged = posixpath.join(
                posixpath.dirname(target),
                ".roai-"
                + uuid.uuid4().hex
                + (".py" if target.endswith(".py") else ".tmp"),
            )
            try:
                self.write_file(spec, staged, data)
                result = container.exec_run(
                    ["python3", "-c", CHECKED_REPLACE, target, staged, expected_sha256],
                    demux=True,
                )
                stdout, stderr = result.output or (b"", b"")
                if result.exit_code == 3:
                    raise FileConflictError(
                        (stderr or b"File changed").decode("utf-8", "replace")
                    )
                if result.exit_code:
                    raise RuntimeError(
                        (stderr or b"Checked write failed").decode("utf-8", "replace")
                    )
                return json.loads(stdout)
            finally:
                container.exec_run(["rm", "-f", "--", staged], demux=True)
        container, target = self._resolved_workspace_path(spec, path)
        if target.endswith(".py"):
            data = repair_python_indentation(data)
        parent, name = posixpath.split(target)
        info = tarfile.TarInfo(name=name)
        info.size = len(data)
        info.mode = 0o644
        # Docker extracts archives as root unless ownership is explicit. Files
        # must remain editable by the unprivileged workspace user.
        info.uid = 1000
        info.gid = 1000
        info.uname = "ubuntu"
        info.gname = "ubuntu"
        buf = io.BytesIO()
        with tarfile.open(fileobj=buf, mode="w") as archive:
            archive.addfile(info, io.BytesIO(data))
        buf.seek(0)
        mkdir = container.exec_run(["mkdir", "-p", parent], demux=True)
        if mkdir.exit_code:
            _stdout, stderr = mkdir.output or (b"", b"")
            raise RuntimeError(
                f"Could not create parent directory {parent}: "
                f"{(stderr or b'permission denied').decode('utf-8', 'replace').strip()}"
            )
        if not container.put_archive(parent, buf.read()):
            raise RuntimeError("Could not write file")
        if target.endswith(".py"):
            formatted = container.exec_run(
                ["autopep8", "--in-place", "--aggressive", "--", target],
                demux=True,
            )
            if formatted.exit_code:
                _stdout, stderr = formatted.output or (b"", b"")
                raise RuntimeError(
                    "Could not format Python file: "
                    f"{(stderr or b'autopep8 failed').decode('utf-8', 'replace').strip()}"
                )

    def pty_socket(self, spec: SandboxSpec, cols: int, rows: int):
        container = self._container(spec.container_name)
        if not container or container.status != "running":
            raise RuntimeError("Sandbox is not running")
        api = self.client.api
        exec_id = api.exec_create(
            container.id, ["bash", "-l"], stdin=True, tty=True, workdir=WORKSPACE
        )["Id"]
        sock = api.exec_start(exec_id, detach=False, tty=True, socket=True)
        api.exec_resize(exec_id, height=rows, width=cols)
        return sock, exec_id
