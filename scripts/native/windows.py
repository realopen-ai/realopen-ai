"""What works differently on Windows: PostgreSQL, stopping, and the hardware."""

import ctypes
import json
import os
from pathlib import Path
import shutil
import subprocess

from .config import atomic_json

RUNNING = 259  # STILL_ACTIVE
HIDDEN = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def runs(pid):
    kernel = ctypes.windll.kernel32
    kernel.OpenProcess.restype = ctypes.c_void_p
    handle = kernel.OpenProcess(0x1000, False, pid)  # query limited information
    if not handle:
        return False
    try:
        code = ctypes.c_ulong()
        kernel.GetExitCodeProcess(ctypes.c_void_p(handle), ctypes.byref(code))
        return code.value == RUNNING
    finally:
        kernel.CloseHandle(ctypes.c_void_p(handle))


class Postgres:
    """The server, started and stopped by pg_ctl; used like a Popen object.

    PostgreSQL refuses an administrator's account, which most people have on
    their own computer. pg_ctl gives those rights up first. It is also the only
    way to ask the server for a clean end.
    """

    def __init__(self, cfg, directory, port, log):
        self.cfg, self.directory = cfg, directory
        self.control = [cfg.postgres_bin("pg_ctl"), "-D", str(directory), "-s"]
        # Left behind when the app was ended by force.
        self._run("stop", "-m", "fast", "-w", check=False)
        options = f"-h 127.0.0.1 -p {port}"
        self._run("start", "-w", "-t", "60", "-l", str(log), "-o", options)
        self.pid = int((directory / "postmaster.pid").read_text().split()[0])

    def _run(self, *command, check=True):
        # Without pipes: the server would keep them open.
        quiet = subprocess.DEVNULL
        done = subprocess.run(
            [*self.control, *command],
            env={**self.cfg.env, "LC_ALL": "C"},
            stdin=quiet,
            stdout=quiet,
            stderr=quiet,
            creationflags=HIDDEN,
        )
        if check and done.returncode:
            raise RuntimeError(
                "Native PostgreSQL did not become ready; see data/logs/native/postgres.log"
            )

    def poll(self):
        return None if runs(self.pid) else 0

    def send_signal(self, _signal):
        self._run("stop", "-m", "fast", "-W", check=False)

    def wait(self, timeout=None):
        self._run("stop", "-m", "fast", "-w", "-t", str(int(timeout or 60)), check=False)
        if self.poll() is None:
            raise subprocess.TimeoutExpired("postgres", timeout)
        return 0

    def kill(self):
        self._run("stop", "-m", "immediate", "-w", check=False)


def memory_bytes():
    class Status(ctypes.Structure):
        _fields_ = [
            ("length", ctypes.c_ulong),
            ("load", ctypes.c_ulong),
            *((name, ctypes.c_ulonglong) for name in ("total", "free", "a", "b", "c", "d", "e")),
        ]

    status = Status(length=ctypes.sizeof(Status))
    ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status))
    return status.total


def processor():
    import winreg

    path = r"HARDWARE\DESCRIPTION\System\CentralProcessor\0"
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, path) as key:
            return winreg.QueryValueEx(key, "ProcessorNameString")[0].strip()
    except OSError:
        return "Unknown CPU"


def nvidia(env):
    """Name and memory in MB of the first NVIDIA card, or None."""
    program = shutil.which("nvidia-smi", path=env.get("PATH"))
    if not program:
        return None
    query = ["--query-gpu=name,memory.total", "--format=csv,noheader,nounits"]
    try:
        answer = subprocess.run(
            [program, *query], capture_output=True, text=True, timeout=20, creationflags=HIDDEN
        )
        name, memory = answer.stdout.splitlines()[0].rsplit(",", 1)
        return name.strip(), int(memory)
    except (OSError, subprocess.SubprocessError, ValueError, IndexError):
        return None  # a driver that does not answer is no graphics card


def recommended(ram_gb, card):
    """The same limits as in detect-hardware.sh."""
    if card:
        sizes = ((6144, "small"), (12288, "medium"), (24576, "large"))
        size = next((name for limit, name in sizes if card[1] <= limit), "xlarge")
        return f"nvidia_{size}"
    return "cpu_small" if ram_gb <= 8 else "cpu_medium"


def detect_hardware(cfg):
    ram_gb = round(memory_bytes() / 1024**3)
    card = nvidia(cfg.env)
    name, memory = card or ("No GPU detected", 0)
    result = {
        "platform": "windows",
        "platform_display": "Windows",
        "ram_gb": ram_gb,
        "cpu_cores": os.cpu_count() or 1,
        "cpu_name": processor(),
        "gpu_type": "nvidia" if card else "none",
        "gpu_vram_mb": memory,
        "gpu_vram_gb": memory // 1024,
        "gpu_name": name,
        "recommended_profile": recommended(ram_gb, card),
        "ollama_installed": bool(shutil.which("ollama", path=cfg.env["PATH"])),
        "ollama_running": False,  # asked again whenever it is shown
        "docker_available": bool(shutil.which("docker", path=cfg.env["PATH"])),
    }
    atomic_json(Path(cfg.data) / "hardware.json", result)
    print(json.dumps(result, indent=2))
