#!/usr/bin/env python3
"""Open the Docker version to the internet through ngrok, behind a password.

RealOpen-AI has no sign-in, so nginx asks for one on the port that the tunnel
uses. You choose it at every start; only a slow, salted hash of it is kept.

    python3 scripts/tunnel.py [on|off]
"""

from __future__ import annotations

import getpass
import os
from pathlib import Path
import re
import secrets
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parent.parent
USER = "realopen"
SHORTEST = 12
WAIT_SECONDS = 20


def token_is_set(root: Path) -> bool:
    if os.environ.get("NGROK_AUTHTOKEN"):
        return True
    try:
        text = (root / ".env").read_text(encoding="utf-8")
    except OSError:
        return False
    return bool(re.search(r"^NGROK_AUTHTOKEN=[\"']?[^\s\"'#]", text, re.MULTILINE))


def ask_password() -> str | None:
    if not sys.stdin.isatty():
        print("Run this in a terminal: it asks for a password.", file=sys.stderr)
        return None
    print("Choose a password for the tunnel. Whoever has it can use the whole app.")
    for _ in range(3):
        chosen = getpass.getpass(f"Password (at least {SHORTEST} characters): ")
        if len(chosen) < SHORTEST or not chosen.isprintable():
            print(f"It needs at least {SHORTEST} characters.")
        elif chosen != getpass.getpass("Again: "):
            print("These were not the same.")
        else:
            return chosen
    return None


def write_sign_in(folder: Path, hashed: str) -> None:
    """Files for nginx: the hashed password, and a cookie for browsers that gave it."""
    if not hashed.startswith("$6$"):
        raise ValueError("The password could not be prepared.")
    folder.mkdir(parents=True, exist_ok=True)
    # nginx reads this one without being root.
    (folder / "users").write_text(f"{USER}:{hashed}\n")
    (folder / "users").chmod(0o644)
    cookie = secrets.token_hex(16)
    for name, line in (("cookie.map", f"{cookie} yes;\n"), ("cookie.token", f"default {cookie};\n")):
        path = folder / name
        path.touch(mode=0o600)
        path.chmod(0o600)
        path.write_text(line)


def compose(root: Path, *args: str, **options):
    command = ["docker", "compose", "-f", "docker-compose.yml", "--profile", "tunnel", *args]
    return subprocess.run(command, cwd=root, check=True, text=True, **options)


def address(root: Path) -> str | None:
    for _ in range(WAIT_SECONDS):
        found = re.findall(
            r"url=(https://\S+)",
            compose(root, "logs", "--no-log-prefix", "ngrok", capture_output=True).stdout,
        )
        if found:
            return found[-1]
        time.sleep(1)
    return None


def on(root: Path = ROOT) -> int:
    if not token_is_set(root):
        print("Put your ngrok token into NGROK_AUTHTOKEN in .env, then try again.", file=sys.stderr)
        print("You find it at https://dashboard.ngrok.com/get-started/your-authtoken", file=sys.stderr)
        return 1
    if "nginx" not in compose(
        root, "ps", "--services", "--status", "running", capture_output=True
    ).stdout.split():
        print("Start the production version first: make up", file=sys.stderr)
        return 1
    chosen = ask_password()
    if chosen is None:
        return 1
    # An earlier tunnel ends first: its address must not outlive its password.
    off(root)
    # Built again, since an older image does not know the port with the password.
    compose(root, "up", "-d", "--no-deps", "--build", "nginx")
    hashing = ("exec", "-T", "nginx", "mkpasswd", "-m", "sha512")
    hashed = compose(root, *hashing, input=chosen, capture_output=True).stdout.strip()
    write_sign_in(root / "data/tunnel", hashed)
    compose(root, "exec", "-T", "nginx", "nginx", "-s", "reload", capture_output=True)
    compose(root, "up", "-d", "--no-deps", "ngrok")
    url = address(root)
    if url is None:
        print("ngrok gave no address. See: docker logs realopen-ngrok", file=sys.stderr)
        return 1
    print(f"\n  Address:   {url}\n  User:      {USER}\n  Password:  the one you chose\n")
    print("Close it with: make tunnel-off")
    return 0


def off(root: Path = ROOT) -> int:
    compose(root, "rm", "--stop", "--force", "ngrok", capture_output=True)
    return 0


if __name__ == "__main__":
    action = sys.argv[1] if len(sys.argv) > 1 else "on"
    if action not in ("on", "off"):
        sys.exit(__doc__)
    try:
        code = {"on": on, "off": off}[action]()
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        sys.exit(f"{(getattr(exc, 'stderr', '') or '').strip() or exc}")
    if action == "off":
        print("The tunnel is closed.")
    sys.exit(code)
