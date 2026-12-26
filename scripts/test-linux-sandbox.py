#!/usr/bin/env python3
"""Run by .github/workflows/setup.yml: a coding sandbox from start to deletion.

On macOS, Docker hides who owns a file; on Linux the app must handle it itself.
"""

import json
from pathlib import Path
import urllib.request

RUNTIME = "http://127.0.0.1:8766/v1/sandboxes/"
SANDBOX = {
    "sandbox_id": "setup-check",
    "volume_name": "setup-check",
    "container_name": "realopen-setup-check",
}
FOLDER = Path(__file__).resolve().parents[1] / "data/sandboxes/setup-check"


def ask(action, **values):
    request = urllib.request.Request(
        RUNTIME + action,
        json.dumps({**SANDBOX, **values}).encode(),
        {"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(request, timeout=120) as response:
        return json.load(response)


def run(command):
    result = ask("exec", command=command)
    print(f"$ {command}\n{result['exit_code']}: {result['stdout']}{result['stderr']}")
    return result


assert ask("create")["running"]
ask("files/write", path="app/hello.py", content="print('hello from the sandbox')\n")
assert "hello from the sandbox" in run("python3 app/hello.py")["stdout"]
assert run("mkdir -p private && echo secret > private/note && chmod 700 private")["exit_code"] == 0
assert "note" in json.dumps(ask("files", path="/workspace"))

assert run("curl -sS -o /dev/null -m 20 https://github.com")["exit_code"] == 0
# 7: refused by the sandbox's own firewall, before the relay on this address
# could turn it away.
assert run("curl -sS -m 5 http://172.17.0.1:11434")["exit_code"] == 7

ask("restart")
assert "hello from the sandbox" in run("python3 app/hello.py")["stdout"]
ask("delete")
assert not FOLDER.exists()
print("Sandbox works")
