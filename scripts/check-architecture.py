#!/usr/bin/env python3
"""Check local Python architecture without importing the application or dependencies."""

import ast
from importlib.util import resolve_name
from pathlib import Path
import re
import sys

LIGHT_INITIALIZERS = (
    "backend/app/agent/tools/__init__.py",
    "backend/app/agent/coder/__init__.py",
    "backend/app/agent/coder/tools/__init__.py",
)
MODULE_TARGET = re.compile(r"app(?:\.[A-Za-z_]\w*)+")


def _bound_names(tree):
    names = set()

    class Bindings(ast.NodeVisitor):
        def visit_FunctionDef(self, node):
            names.add(node.name)

        visit_AsyncFunctionDef = visit_FunctionDef
        visit_ClassDef = visit_FunctionDef

        def visit_Name(self, node):
            if isinstance(node.ctx, ast.Store):
                names.add(node.id)

        def visit_Import(self, node):
            names.update(
                alias.asname or alias.name.split(".")[0] for alias in node.names
            )

        def visit_ImportFrom(self, node):
            names.update(alias.asname or alias.name for alias in node.names)

    Bindings().visit(tree)
    return names


def check_architecture(root):
    root = Path(root)
    app = root / "backend/app"
    sources = {}
    modules = {}
    errors = []
    for directory in (app, root / "backend/tests", root / "scripts"):
        for path in sorted(directory.rglob("*.py")):
            try:
                sources[path] = ast.parse(path.read_text(encoding="utf-8"))
            except (SyntaxError, UnicodeError) as exc:
                errors.append(f"{path.relative_to(root)}: {exc}")
            if path.is_relative_to(app):
                parts = path.relative_to(app).with_suffix("").parts
                name = ".".join(("app", *parts))
                if path.name == "__init__.py":
                    name = name.removesuffix(".__init__")
                modules[name] = path
    namespaces = {name.split(".")[1] for name in modules if "." in name}
    exports = {
        name: _bound_names(sources[path])
        for name, path in modules.items()
        if path in sources
    }

    def exists(name):
        return name in modules or (app.parent / name.replace(".", "/")).is_dir()

    def unresolved(target):
        if target != "app" and not target.startswith("app."):
            return False
        parts = target.split(".")
        for count in range(len(parts), 0, -1):
            module = ".".join(parts[:count])
            if module in modules:
                if count == len(parts):
                    return False
                # Beyond a regular module, the target can name a function,
                # instance, or class and then attributes of that object.
                return parts[count] not in exports.get(module, set())
            if exists(module):
                return count != len(parts)
        return True

    for path, tree in sources.items():
        relative = path.relative_to(root)
        label = relative.as_posix()
        if label in LIGHT_INITIALIZERS:
            for node in tree.body:
                doc = (
                    isinstance(node, ast.Expr)
                    and isinstance(node.value, ast.Constant)
                    and isinstance(node.value.value, str)
                )
                future = (
                    isinstance(node, ast.ImportFrom) and node.module == "__future__"
                )
                if not (doc or future or isinstance(node, ast.Pass)):
                    errors.append(
                        f"{label}:{node.lineno}: keep tool package initializers lightweight; initialize registries explicitly"
                    )
        execution = path.is_relative_to(app / "services") or path.is_relative_to(
            app / "agent"
        )
        for node in ast.walk(tree):
            targets = []
            if isinstance(node, ast.Import):
                targets = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom):
                module = node.module or ""
                if node.level:
                    if not path.is_relative_to(app):
                        continue
                    package = ".".join(("app", *path.relative_to(app).parts[:-1]))
                    try:
                        module = resolve_name("." * node.level + module, package)
                    except ImportError:
                        errors.append(
                            f"{label}:{node.lineno}: relative import escapes the application"
                        )
                        continue
                targets = [module]
                if module in modules and modules[module].name == "__init__.py":
                    targets.extend(
                        module + "." + alias.name
                        for alias in node.names
                        if alias.name != "*"
                    )
            elif (
                isinstance(node, ast.Constant)
                and isinstance(node.value, str)
                and MODULE_TARGET.fullmatch(node.value)
                and node.value.split(".")[1] in namespaces
            ):
                targets = [node.value]
            for target in targets:
                if execution and (target == "app.api" or target.startswith("app.api.")):
                    errors.append(
                        f"{label}:{node.lineno}: execution code must not import HTTP endpoints ({target})"
                    )
                if unresolved(target):
                    errors.append(
                        f"{label}:{node.lineno}: unresolved local Python target {target}"
                    )
    return sorted(set(errors))


def main():
    errors = check_architecture(Path(__file__).resolve().parents[1])
    if errors:
        print("Architecture checks failed:\n" + "\n".join(errors), file=sys.stderr)
        return 1
    print(
        "Architecture checks passed: API boundaries, tool initializers, and local import targets."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
