"""Isolated working directories and content manifests for CLI steps.

Every CLI attempt starts in a fresh directory that contains only the inputs the
flow handed it.  When the attempt ends the runtime records a manifest (relative
path -> SHA-256) of what the CLI left behind.  Manifests serve two purposes: they
make a hand-off between agents an explicit, checkable value, and their digests
decide whether a journaled step can be reused when the run is resumed.
"""
from __future__ import annotations

import hashlib
import json
import shutil
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

IGNORED_PARTS = frozenset({"__pycache__", ".git", ".pytest_cache", ".ms-tools"})


def _ignored(rel: Path, ignore: Iterable[str]) -> bool:
    parts = set(rel.parts)
    return bool(parts & IGNORED_PARTS) or bool(parts & set(ignore))


def file_digest(path: Path) -> str:
    sha = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            sha.update(block)
    return sha.hexdigest()


def manifest(root: Path, *, ignore: Iterable[str] = ()) -> dict[str, str]:
    """Relative POSIX path -> SHA-256 for every regular file under ``root``."""
    out: dict[str, str] = {}
    if root.is_file():
        return {root.name: file_digest(root)}
    if not root.exists():
        return out
    ignore = tuple(ignore)
    for path in sorted(root.rglob("*")):
        rel = path.relative_to(root)
        if path.is_file() and not path.is_symlink() and not _ignored(rel, ignore):
            out[rel.as_posix()] = file_digest(path)
    return out


def digest(value: Any) -> str:
    """Stable SHA-256 of a JSON-serialisable value."""
    data = json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), default=str)
    return hashlib.sha256(data.encode("utf-8")).hexdigest()


def inputs_manifest(inputs: Mapping[str, Path]) -> dict[str, dict[str, str]]:
    """Manifest of each named input (a file or a directory)."""
    return {name: manifest(Path(src)) for name, src in sorted(inputs.items())}


def _safe_name(name: str) -> str:
    rel = Path(name)
    if rel.is_absolute() or ".." in rel.parts or not rel.parts:
        raise ValueError(f"input name must be a relative path inside the workspace: {name!r}")
    return rel.as_posix()


def seed(workdir: Path, inputs: Mapping[str, Path]) -> None:
    """Copy each input into ``workdir`` under its name; directories are copied whole."""
    workdir.mkdir(parents=True, exist_ok=True)
    for name, src in inputs.items():
        src = Path(src)
        dest = workdir / _safe_name(name)
        dest.parent.mkdir(parents=True, exist_ok=True)
        if src.is_dir():
            shutil.copytree(src, dest, dirs_exist_ok=True, ignore=shutil.ignore_patterns(*IGNORED_PARTS))
        elif src.is_file():
            shutil.copy2(src, dest)
        else:
            raise FileNotFoundError(f"input {name!r} does not exist: {src}")


def next_attempt(step_dir: Path) -> int:
    step_dir.mkdir(parents=True, exist_ok=True)
    used = [int(p.name.split("-", 1)[1]) for p in step_dir.glob("attempt-*") if p.name.split("-", 1)[1].isdigit()]
    return max(used, default=0) + 1


def changed(before: Mapping[str, str], after: Mapping[str, str]) -> dict[str, list[str]]:
    """Which files a CLI added, modified or removed relative to its seeded inputs."""
    return {
        "added": sorted(set(after) - set(before)),
        "modified": sorted(k for k in set(after) & set(before) if after[k] != before[k]),
        "removed": sorted(set(before) - set(after)),
    }
