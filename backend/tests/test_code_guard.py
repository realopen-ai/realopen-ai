"""Generated code must not reach the app's files, the user's keys or local services."""

import http.server
import threading
from pathlib import Path

import pytest

from app.agent.tools import code_exec


@pytest.fixture
def run(tmp_path, monkeypatch):
    """Runs a script in an app whose private folder holds one secret."""
    private, scratch = tmp_path / "Private", tmp_path / "scratch"
    (private / "packages").mkdir(parents=True)
    scratch.mkdir()
    (private / "secret.txt").write_text("the secret")
    (private / "packages" / "tool.py").write_text("answer = 42")
    monkeypatch.setattr(code_exec, "_private_paths", lambda: [str(private)])

    async def script(code, **names):
        for name, value in {"SECRET": private / "secret.txt", "PRIVATE": private, **names}.items():
            code = code.replace(name, repr(str(value)))
        path = scratch / "script.py"
        path.write_text(code)
        return await code_exec._run_script(str(path), 20)

    return script


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "code",
    [
        "print(open(SECRET).read())",
        "print(open(SECRET.encode()).read())",
        "from pathlib import Path; print(Path(SECRET).read_text())",
        "import os; print(os.read(os.open(SECRET, 0), 99))",
        "import os; print(open(os.path.relpath(SECRET)).read())",
        "import os; os.chdir(PRIVATE); print(open('secret.txt').read())",
        "import os; print(os.listdir(PRIVATE))",
        "import os; print(os.open(SECRET.lstrip('/'), 0, dir_fd=os.open('/', 0)))",
        "import os; os.link(SECRET, '/tmp/realopen-guard-link')",
        "import os; os.symlink(PRIVATE, '/tmp/realopen-guard-link')",
        "import os; os.remove(SECRET)",
        "import shutil; shutil.copy(SECRET, '/tmp/realopen-guard-copy')",
        "import sqlite3; sqlite3.connect('file:' + SECRET + '?mode=ro', uri=True)",
        "import os; print(os.popen('echo started').read())",
        "import os; print(open('/proc/self/environ').read())",
        "import socket; socket.create_connection(('127.0.0.1', 9))",
        "import socket; socket.create_connection(('localhost', 9))",
        "import socket; socket.create_connection(('0.0.0.0', 9))",
        "import socket; socket.create_connection(('192.168.1.1', 9), timeout=2)",
        "import socket; socket.socket(socket.AF_INET6).connect(('::ffff:127.0.0.1', 9))",
        "import socket; socket.socket(socket.AF_UNIX).connect('/var/run/docker.sock')",
    ],
)
async def test_private_things_are_refused(run, tmp_path, code):
    stdout, stderr, exit_code = await run(code)
    assert (stdout, exit_code) == ("", 1)
    assert "PermissionError" in stderr
    assert "code_guard" not in stderr.splitlines()[1]  # starts at the script
    assert (tmp_path / "Private" / "secret.txt").read_text() == "the secret"


@pytest.mark.asyncio
async def test_a_local_web_service_is_not_reachable(run):
    asked = []

    class Chats(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            asked.append(self.path)

    server = http.server.HTTPServer(("127.0.0.1", 0), Chats)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        url = f"http://localhost:{server.server_port}/api/chats"
        _, stderr, exit_code = await run("import urllib.request as u; u.urlopen(URL)", URL=url)
    finally:
        server.shutdown()
    assert exit_code == 1 and "are private" in stderr
    assert asked == []


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "code,output",
    [
        ("print(2 + 2)", "4"),
        ("import sys; print(__name__, len(sys.argv))", "__main__ 1"),
        (
            "open('/tmp/realopen-guard-ok', 'w').write('a'); import os; "
            "os.remove('/tmp/realopen-guard-ok'); print('ok')",
            "ok",
        ),
        (
            "import tempfile, os\nwith tempfile.TemporaryDirectory() as d:\n"
            "    os.makedirs(d + '/a/b')\nprint(os.path.exists(d))",
            "False",
        ),
        (
            "import sqlite3; print(sqlite3.connect(':memory:').execute('select 1').fetchone())",
            "(1,)",
        ),
        (
            "import pickle\nclass A: pass\nprint(type(pickle.loads(pickle.dumps(A()))).__name__)",
            "A",
        ),
        ("import asyncio\nasync def f(): return 7\nprint(asyncio.run(f()))", "7"),
        ("print('مرحبا')", "مرحبا"),
    ],
)
async def test_ordinary_scripts_run_as_before(run, code, output):
    assert await run(code) == (output + "\n", "", 0)


@pytest.mark.asyncio
async def test_errors_and_exit_codes_are_those_of_the_script(run):
    _, stderr, exit_code = await run("def half(x):\n    return x / 0\nhalf(1)")
    assert exit_code == 1 and "code_guard" not in stderr
    assert "line 2, in half" in stderr and "ZeroDivisionError" in stderr
    assert await run("import sys; print('x'); sys.exit(3)") == ("x\n", "", 3)


def test_the_app_and_the_keys_of_the_user_are_private():
    paths = code_exec._private_paths()
    backend = Path(code_exec.__file__).resolve().parents[3]
    assert str(backend) in paths and str(backend.parent) in paths
    assert str(Path.home() / ".ssh") in paths
    assert "/" not in paths and str(Path.home()) not in paths
