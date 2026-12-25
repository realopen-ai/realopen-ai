"""Starts a generated script and keeps it away from private files.

Run as ``python3 code_guard.py SCRIPT PRIVATE_PATH...``. It holds for the whole
process, since Python cannot remove an audit hook. This is a guard against code
that a web page or a document talked the model into, not a complete sandbox: the
Docker installation adds that.

Only the standard library may be used here: the script runs on the system Python.
"""

import os
import re
import sys
import types

# Reading the environment of the server would give its passwords and API keys.
_PROCESS = re.compile(r"/proc/[^/]+/(?:environ|cmdline|mem|maps|cwd|root|fd)(?:/|$)")
_STARTS_PROGRAMS = (
    "os.system",
    "os.exec",
    "os.posix_spawn",
    "os.spawn",
    "os.startfile",
    "subprocess.Popen",
    "pty.spawn",
)


def _is_local(address):
    """This computer or its network: the app, its database, Docker, the router."""
    import ipaddress
    import socket

    if not isinstance(address, tuple):  # a socket file, such as the one of Docker
        return True
    host = address[0].decode() if isinstance(address[0], bytes) else str(address[0])
    try:
        found = {host.split("%")[0]} if ipaddress.ip_address(host.split("%")[0]) else set()
    except ValueError:
        try:
            found = {item[4][0].split("%")[0] for item in socket.getaddrinfo(host, None)}
        except OSError:
            return False  # connecting fails with the usual message
    ips = [ipaddress.ip_address(ip) for ip in found]
    return not all((getattr(ip, "ipv4_mapped", None) or ip).is_global for ip in ips)


def install(private, allowed, scratch):
    stat, parent, absolute = os.stat, os.path.dirname, os.path.abspath
    real, decode, fspath = os.path.realpath, os.fsdecode, os.fspath
    local = _is_local
    path_like, is_folder = os.PathLike, os.path.isdir

    def identity(path):
        # Not the text of the path: letter case, links and mounts give one file
        # many names.
        try:
            info = stat(path)
        except (OSError, ValueError):
            return None
        return info.st_dev, info.st_ino

    scratch = tuple(real(path) for path in scratch)
    closed = {identity(path) for path in private} - {None}
    # Python and its packages may live inside a closed folder.
    opened = {identity(path) for path in allowed} - {None}
    known = {}

    def is_private(path):
        if path in known:
            return known[path]
        own = identity(path)
        above = parent(path)
        if own in opened:
            result = False
        elif own in closed:
            result = True
        else:
            result = above != path and is_private(above)
        # Files come and go; folders are asked about again and again.
        if len(known) < 10_000 and own is not None and is_folder(path):
            known[path] = result
        return result

    def check(event, args):
        if event in _STARTS_PROGRAMS:
            raise PermissionError("Starting other programs is not allowed here.")
        if event in ("socket.connect", "socket.sendto", "socket.sendmsg"):
            if args[1] is not None and local(args[1]):
                raise PermissionError("Services on this computer or network are private.")
            return
        if event != "open" and not event.startswith(("os.", "shutil.", "sqlite3.connect")):
            return
        for value in args:
            if isinstance(value, path_like):
                value = fspath(value)
            if isinstance(value, bytes):
                value = decode(value)
            if not isinstance(value, str) or not value:
                continue
            if event == "sqlite3.connect":
                value = re.sub(r"^file:(?://(?=/))?|\?.*$", "", value)
            path = real(absolute(value))
            if _PROCESS.match(path) or _PROCESS.match(absolute(value)) or is_private(path):
                raise PermissionError(f"This file is private: {value}")
            # A name relative to an open folder does not show where it leads.
            if event == "open" and is_folder(path) and not path.startswith(scratch):
                raise PermissionError(f"This is a folder: {value}")

    sys.addaudithook(check)


def main():
    script, private = sys.argv[1], sys.argv[2:]
    sys.argv = [script]
    sys.path[0] = os.path.dirname(script)
    with open(script, encoding="utf-8") as file:
        source = file.read()
    install(
        private,
        [script, sys.prefix, sys.base_prefix, sys.exec_prefix, *sys.path[1:]],
        [os.path.dirname(script), os.environ.get("TMPDIR") or "/tmp", "/tmp"],
    )
    # The script is the main module; this one stays referenced for the hook.
    guard, module = sys.modules["__main__"], types.ModuleType("__main__")
    module.__file__ = script
    sys.modules["__main__"] = module
    try:
        exec(compile(source, script, "exec"), module.__dict__)
    except Exception as error:
        import traceback

        # Without the line of this file, which means nothing to the reader.
        traceback.print_exception(type(error), error, error.__traceback__.tb_next)
        sys.exit(1)
    finally:
        sys.modules["guard"] = guard


if __name__ == "__main__":
    main()
