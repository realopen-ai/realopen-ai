"""Filesystem-backed local skills with safe import and compact routing metadata."""

from __future__ import annotations

import hashlib
import io
import re
import shutil
import unicodedata
import zipfile
from pathlib import Path, PurePosixPath

import yaml

from app.config import settings
from app.services.safe_paths import bounded_text, confined_path
from app.services.skills import builtin_sync as builtin_skill_sync

SKILL_FILE = "SKILL.md"
VALID_ROLES = {"general", "coder", "voice"}
MAX_IMPORT_BYTES = 10 * 1024 * 1024
MAX_FILES = 200
MAX_INSTRUCTIONS = 200_000
MAX_DESCRIPTION = 1024
MAX_ROUTING_DESCRIPTION = 500
SKILLS_DIR = settings.get_data_dir() / "skills"


class SkillReferenceError(ValueError):
    """The caller supplied an invalid skill/resource identifier."""


class SkillReferenceNotFound(FileNotFoundError):
    """A requested skill/resource does not exist; not a filesystem I/O failure."""


def skills_root() -> Path:
    root = confined_path(SKILLS_DIR.parent, SKILLS_DIR.name)
    root.mkdir(parents=True, exist_ok=True)
    return root


def slugify(value: str) -> str:
    letters = unicodedata.normalize("NFKD", value.casefold())
    if not any(char.isalnum() for char in letters):
        raise ValueError("Skill name must contain letters or numbers")
    plain = "".join(char for char in letters if not unicodedata.combining(char))
    slug = re.sub(r"[^a-z0-9]+", "-", plain).strip("-")
    if any(char.isalpha() and not char.isascii() for char in plain):
        # Other alphabets have no spelling here: a short code keeps names apart.
        code = hashlib.sha256(plain.strip().encode("utf-8")).hexdigest()[:8]
        slug = f"{slug[:50].strip('-') or 'skill'}-{code}"
    return slug[:64].strip("-")


def _frontmatter(text: str) -> tuple[dict, str]:
    text = text.removeprefix("\ufeff").replace("\r\n", "\n")
    if not re.match(r"---[ \t]*\n", text):
        raise ValueError("SKILL.md must start with YAML frontmatter")
    start = text.index("\n")
    closing = re.compile(r"\n---[ \t]*(?:\n|\Z)").search(text, start)
    if closing is None:
        raise ValueError("SKILL.md frontmatter is not closed")
    try:
        meta = yaml.safe_load(text[start : closing.start()]) or {}
    except yaml.YAMLError as exc:
        mark = getattr(exc, "problem_mark", None)
        where = f" on line {mark.line + 1}" if mark else ""
        raise ValueError(f"SKILL.md frontmatter is not valid YAML{where}") from exc
    if not isinstance(meta, dict):
        raise ValueError("Skill frontmatter must be a mapping")
    return meta, text[closing.end() :]


def _normalize(meta: dict, fallback: str) -> dict:
    name = str(meta.get("name") or fallback).strip()
    description = str(meta.get("description") or "").strip()
    if not name or not description:
        raise ValueError("Skill name and description are required")
    roles = meta.get("roles") or []
    if isinstance(roles, str):
        roles = [roles]
    roles = sorted({str(role).lower() for role in roles})
    invalid = set(roles) - VALID_ROLES
    if invalid:
        raise ValueError(f"Unknown skill roles: {', '.join(sorted(invalid))}")
    return {
        "name": name[:100],
        "description": description[:MAX_DESCRIPTION],
        "roles": roles,
        "enabled": bool(meta.get("enabled", True)),
    }


def _render(meta: dict, body: str) -> str:
    header = yaml.safe_dump(meta, sort_keys=False, allow_unicode=True).strip()
    return f"---\n{header}\n---\n\n{body.strip()}\n"


def _directory(slug: str) -> Path:
    if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", slug) or len(slug) > 64:
        raise SkillReferenceError("Invalid skill identifier")
    return confined_path(skills_root(), slug)


def _record(directory: Path, include_content: bool = False) -> dict:
    directory = _directory(directory.name)
    text = bounded_text(confined_path(directory, SKILL_FILE), MAX_INSTRUCTIONS)
    meta, body = _frontmatter(text)
    normalized = _normalize(meta, directory.name)
    files = [
        str(path.relative_to(directory))
        for path in sorted(directory.rglob("*"))
        if not path.is_symlink()
        and path.is_file()
        and not any(
            parent.is_symlink() for parent in path.parents if parent != directory
        )
    ]
    result = {"id": directory.name, **normalized, "files": files}
    if include_content:
        result.update({"content": body.strip(), "markdown": text})
    return result


def list_skills(role: str | None = None, enabled_only: bool = False) -> list[dict]:
    records = []
    for directory in sorted(skills_root().iterdir()):
        if directory.is_symlink() or not directory.is_dir():
            continue
        try:
            item = _record(directory)
        except (OSError, ValueError, yaml.YAMLError):
            continue
        if enabled_only and not item["enabled"]:
            continue
        if role and item["roles"] and role not in item["roles"]:
            continue
        records.append(item)
    return records


def get_skill(slug: str) -> dict:
    directory = _directory(slug)
    if not confined_path(directory, SKILL_FILE).is_file():
        raise SkillReferenceNotFound(slug)
    return _record(directory, include_content=True)


def save_skill(
    *,
    name: str,
    description: str,
    roles: list[str],
    enabled: bool,
    content: str,
    skill_id: str | None = None,
) -> dict:
    if len(content.encode("utf-8")) > MAX_INSTRUCTIONS:
        raise ValueError("Skill instructions exceed 200 KB")
    meta = _normalize(
        {"name": name, "description": description, "roles": roles, "enabled": enabled},
        name,
    )
    slug = skill_id or slugify(name)
    with builtin_skill_sync.locked(skills_root()):
        directory = _directory(slug)
        directory.mkdir(parents=True, exist_ok=True)
        builtin_skill_sync.atomic_write(
            confined_path(directory, SKILL_FILE), _render(meta, content).encode("utf-8")
        )
    return get_skill(slug)


def delete_skill(slug: str) -> None:
    with builtin_skill_sync.locked(skills_root()):
        directory = _directory(slug)
        if not directory.exists():
            raise FileNotFoundError(slug)
        shutil.rmtree(directory)


def _system_file(path: PurePosixPath) -> bool:
    """Files that macOS and Windows add to folders and archives on their own."""
    return (
        "__MACOSX" in path.parts
        or path.name in {".DS_Store", "Thumbs.db", "desktop.ini"}
        or path.name.startswith("._")
    )


def import_zip(data: bytes) -> dict:
    if len(data) > MAX_IMPORT_BYTES:
        raise ValueError("Skill archive exceeds 10 MB")
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        infos = [
            item
            for item in archive.infolist()
            if not item.is_dir() and not _system_file(PurePosixPath(item.filename))
        ]
        if len(infos) > MAX_FILES:
            raise ValueError("Skill archive contains too many files")
        if sum(item.file_size for item in infos) > MAX_IMPORT_BYTES:
            raise ValueError("Extracted skill exceeds 10 MB")
        skill_entries = [
            item for item in infos if PurePosixPath(item.filename).name == SKILL_FILE
        ]
        if len(skill_entries) != 1:
            raise ValueError("Skill archive must contain exactly one SKILL.md")
        prefix = PurePosixPath(skill_entries[0].filename).parent
        text = archive.read(skill_entries[0]).decode("utf-8")
        if len(text.encode("utf-8")) > MAX_INSTRUCTIONS:
            raise ValueError("Skill instructions exceed 200 KB")
        meta, _body = _frontmatter(text)
        normalized = _normalize(meta, prefix.name or "skill")
        slug = slugify(normalized["name"])
        destination = _directory(slug)
        if destination.exists():
            raise ValueError(f"Skill '{slug}' already exists")
        destination.mkdir(parents=True)
        try:
            for info in infos:
                if (info.external_attr >> 16) & 0o170000 == 0o120000:
                    raise ValueError("Skill archive cannot contain symbolic links")
                path = PurePosixPath(info.filename)
                if path.is_absolute() or ".." in path.parts or "\\" in info.filename:
                    raise ValueError("Skill archive contains an unsafe path")
                try:
                    relative = path.relative_to(prefix)
                except ValueError:
                    continue
                if not relative.parts:
                    continue
                target = confined_path(destination, Path(*relative.parts))
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(archive.read(info))
            return get_skill(slug)
        except Exception:
            shutil.rmtree(destination, ignore_errors=True)
            raise


def import_files(files: list[tuple[str, bytes]]) -> dict:
    if not files or len(files) > MAX_FILES:
        raise ValueError("Select one skill folder containing SKILL.md")
    if sum(len(data) for _name, data in files) > MAX_IMPORT_BYTES:
        raise ValueError("Skill folder exceeds 10 MB")
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, data in files:
            path = PurePosixPath(name)
            if path.is_absolute() or ".." in path.parts:
                raise ValueError("Skill folder contains an unsafe path")
            archive.writestr(str(path), data)
    return import_zip(buffer.getvalue())


def routing_catalog(role: str) -> str:
    items = list_skills(role=role, enabled_only=True)
    if not items:
        return ""
    lines = ["Available skills (load one only when relevant):"]
    lines.extend(f"- {item['id']}: {item['description'][:MAX_ROUTING_DESCRIPTION]}" for item in items)
    lines.append("Use load_skill with the skill id before following its instructions.")
    return "\n".join(lines)


def install_builtin_skills():
    """Refresh known unchanged defaults, preserving every customized skill tree."""
    coder = Path(__file__).resolve().parent.parent.parent / "agent" / "coder"
    bundled = coder / "skills"
    if not bundled.exists():
        return
    return builtin_skill_sync.sync(skills_root(), bundled)


def read_resource(slug: str, resource: str) -> str:
    relative = PurePosixPath(resource)
    if (
        relative.is_absolute()
        or ".." in relative.parts
        or "\\" in resource
        or resource == SKILL_FILE
    ):
        raise SkillReferenceError("Invalid skill resource path")
    target = confined_path(_directory(slug), Path(*relative.parts))
    if not target.is_file():
        raise SkillReferenceNotFound(resource)
    try:
        return bounded_text(target, MAX_INSTRUCTIONS)
    except UnicodeDecodeError as exc:
        raise ValueError("Skill resource is not a text file") from exc


def load_for_agent(slug: str, role: str, resource: str | None = None) -> str:
    item = get_skill(slug)
    if not item["enabled"] or (item["roles"] and role not in item["roles"]):
        raise ValueError("Skill is disabled or unavailable for this agent role")
    if resource:
        return read_resource(slug, resource)
    if len(item["markdown"]) > MAX_INSTRUCTIONS:
        raise ValueError("Skill instructions are too large")
    resources = [path for path in item["files"] if path != SKILL_FILE]
    inventory = "\n".join(f"- {path}" for path in resources[:100]) or "(none)"
    return (
        f"Skill: {item['name']}\n\n{item['markdown']}\n\n"
        f"Bundled resources (load with load_skill resource=path):\n{inventory}"
    )
