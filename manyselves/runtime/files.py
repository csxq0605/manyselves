"""Write a file whole, and hold a lock file across processes.

A capability pack writes its run files with these: the new content goes to
a temporary file beside the target, is flushed to disk and then takes the
target's name, so a reader, or a stop mid-write, finds the old content or
the new and never part of either.
"""

from __future__ import annotations

import json
import os
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from .file_lock import lock_file, unlock_file


def atomic_write_bytes(path: Path, data: bytes) -> Path:
    """Replace ``path`` with ``data`` whole."""

    return _replace(Path(path), data, "wb", None)


def atomic_write_text(path: Path, text: str) -> Path:
    """Replace ``path`` with ``text`` in UTF-8 whole, lines ending as the platform ends them."""

    return _replace(Path(path), text, "w", "utf-8")


def atomic_write_json(path: Path, value: Any, *, sort_keys: bool = False) -> Path:
    """Replace ``path`` with ``value`` as indented JSON text and a final newline."""

    return atomic_write_text(path, json.dumps(value, ensure_ascii=False, indent=2, sort_keys=sort_keys) + "\n")


def _replace(path: Path, content: bytes | str, mode: str, encoding: str | None) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    handle = tempfile.NamedTemporaryFile(
        mode=mode, encoding=encoding, prefix=f".{path.name}.", suffix=".tmp", dir=path.parent, delete=False
    )
    temporary = Path(handle.name)
    try:
        with handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)
    return path


@contextmanager
def exclusive_lock(path: Path) -> Iterator[None]:
    """Hold ``path`` locked against every other process for one read, change and write."""

    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a+", encoding="utf-8") as handle:
        lock_file(handle)
        try:
            yield
        finally:
            unlock_file(handle)


__all__ = ["atomic_write_bytes", "atomic_write_json", "atomic_write_text", "exclusive_lock"]
