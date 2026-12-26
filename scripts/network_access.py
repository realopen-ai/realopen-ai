#!/usr/bin/env python3
"""Open the Docker version to the local network, or keep it on this computer.

RealOpen-AI has no sign-in, so its web page is published on 127.0.0.1 unless
APP_BIND in .env says otherwise. Changing it only needs the container that serves
the page to be made again; everything else keeps running.

    python3 scripts/network_access.py [status|on|off]
"""

from __future__ import annotations

import ipaddress
import json
import os
from pathlib import Path
import re
import socket
import subprocess
import sys
import threading
import time

ROOT = Path(__file__).resolve().parent.parent
LOCAL, EVERYWHERE = "127.0.0.1", "0.0.0.0"
# The container that serves the page, in production and in development.
PAGES = {"nginx": "80/tcp", "frontend": "5173/tcp"}
FAILED = "Docker could not change the network access. Nothing was changed."


def _in_wsl() -> bool:
    try:
        return "microsoft" in Path("/proc/version").read_text().lower()
    except OSError:
        return False


def _candidates() -> list[str]:
    if _in_wsl():
        # WSL has its own address; other devices reach the one of Windows.
        command = (
            "(Get-NetIPConfiguration | Where-Object {$_.IPv4DefaultGateway}).IPv4Address.IPAddress"
        )
        try:
            return subprocess.run(
                ["powershell.exe", "-NoProfile", "-Command", command],
                capture_output=True,
                text=True,
                timeout=15,
            ).stdout.split()
        except (OSError, subprocess.SubprocessError):
            return []
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        try:
            probe.connect(("192.0.2.1", 9))  # sends nothing, only picks the way out
            return [probe.getsockname()[0]]
        except OSError:
            return []


def addresses() -> list[str]:
    """Addresses at which other devices of the network find this computer."""
    found = []
    for text in _candidates():
        try:
            address = ipaddress.ip_address(text)
        except ValueError:
            continue
        if address.is_private and not address.is_loopback and text not in found:
            found.append(text)
    return found


class NetworkAccess:
    def __init__(self, root: Path = ROOT):
        self.root = root.resolve()
        self.lock = threading.Lock()
        self.changing = False
        self.error = ""

    def _docker(self, *args: str, timeout: int = 30, env: dict | None = None) -> str:
        return subprocess.run(
            ["docker", *args],
            cwd=self.root,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=True,
            env=env,
        ).stdout

    def _page(self) -> dict | None:
        """The running container of this installation that serves the page."""
        ids = self._docker(
            "ps",
            "--quiet",
            "--filter",
            f"label=com.docker.compose.project.working_dir={self.root}",
        ).split()
        for container in json.loads(self._docker("container", "inspect", *ids)) if ids else []:
            if container["Config"]["Labels"].get("com.docker.compose.service") in PAGES:
                return container
        return None

    def status(self) -> dict:
        state = {"available": False, "open": False, "addresses": []}
        state.update(changing=self.changing, error=self.error)
        try:
            page = self._page()
        except (OSError, ValueError, subprocess.SubprocessError):
            page = None
        if page is None:
            return state
        service = page["Config"]["Labels"]["com.docker.compose.service"]
        published = page["NetworkSettings"]["Ports"].get(PAGES[service]) or []
        if not published:
            return state
        state["available"] = True
        state["open"] = any(
            not entry["HostIp"] or not ipaddress.ip_address(entry["HostIp"]).is_loopback
            for entry in published
        )
        if state["open"]:
            port = published[0]["HostPort"]
            state["addresses"] = [
                f"http://{address}" + ("" if port == "80" else f":{port}")
                for address in addresses()
            ]
        return state

    def _saved(self) -> str | None:
        try:
            text = (self.root / ".env").read_text(encoding="utf-8")
        except FileNotFoundError:
            return None
        found = re.findall(r"^APP_BIND=(.*)$", text, re.MULTILINE)
        return found[-1].strip() if found else None

    def _save(self, bind: str | None) -> None:
        """Set APP_BIND in .env, or take it out. All other lines stay as they are."""
        path = self.root / ".env"
        text = path.read_text(encoding="utf-8") if path.exists() else ""
        lines = [line for line in text.splitlines() if not line.startswith("APP_BIND=")]
        if bind is not None:
            lines.append(f"APP_BIND={bind}")
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    def _publish(self, page: dict, bind: str) -> None:
        labels = page["Config"]["Labels"]
        # The same files as at the start: development has its own.
        files = [
            part
            for name in labels["com.docker.compose.project.config_files"].split(",")
            for part in ("-f", name)
        ]
        self._docker(
            "compose",
            "--project-directory",
            str(self.root),
            "-p",
            labels["com.docker.compose.project"],
            *files,
            "up",
            "-d",
            "--no-deps",
            "--no-build",
            labels["com.docker.compose.service"],
            timeout=120,
            env={**os.environ, "APP_BIND": bind},
        )

    def change(self, opened: bool) -> dict:
        with self.lock:
            self.changing, self.error = True, ""
            before, bind = self._saved(), EVERYWHERE if opened else LOCAL
            page = None
            try:
                page = self._page()
                if page is None:
                    raise RuntimeError("The app is not running in Docker.")
                self._save(bind)
                self._publish(page, bind)
            except (OSError, RuntimeError, subprocess.SubprocessError) as exc:
                # Output of commands may show values of .env: never return it.
                self.error = str(exc) if type(exc) is RuntimeError else FAILED
                self._save(before)
                if page is not None:
                    try:
                        self._publish(page, before or LOCAL)
                    except (OSError, subprocess.SubprocessError):
                        self.error = (
                            "Docker could not change the network access. Start the app again."
                        )
            finally:
                self.changing = False
        return self.status()

    def change_soon(self, opened: bool) -> None:
        """Change it once the answer has gone out through the page's own container."""
        self.changing, self.error = True, ""

        def run():
            time.sleep(1)
            self.change(opened)

        threading.Thread(target=run, daemon=True).start()


def main() -> int:
    action = sys.argv[1] if len(sys.argv) > 1 else "status"
    if action not in {"status", "on", "off"}:
        print(__doc__)
        return 2
    access = NetworkAccess()
    state = access.status() if action == "status" else access.change(action == "on")
    if state["error"]:
        print(state["error"], file=sys.stderr)
        return 1
    if not state["available"]:
        print("The app is not running in Docker. Start it first, for example with: make up")
        return 1
    if not state["open"]:
        print("RealOpen-AI is reachable from this computer only.")
        return 0
    print("RealOpen-AI is open to your network. There is no password: everyone on it can")
    print("read your chats and files and use the app. Close it with: make network-off")
    for address in state["addresses"]:
        print(f"  {address}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
