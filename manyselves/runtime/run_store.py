"""The Run's store: business data the runtime keeps for a pack's steps.

A pack's program step can return a large value (a ``packkit.Stored``) or
publish its result under a name (``@step(publishes="site")``); later steps
and Tools read the name (``reads=("site",)``).  The values live here, by
content, and the flow state holds only their reference:

    Work/runs/<run_id>/store/
      objects/<sha[:2]>/<sha>.json   canonical JSON, one value per file
      blobs/<sha[:2]>/<sha>          the content of files a step delivered
      entries.json                   the names published by this version

Objects are addressed by content, so a value is written once and every
version of the Run shares them; ``entries.json`` belongs to one version:
running the Run again archives it with the version and starts empty, and
the steps that execute or replay publish again.

While a pack's step executes, the runtime records what it published and
which files it delivered (``recording``), so that its replay (see
``step_memo``) does the same.
"""

from __future__ import annotations

import hashlib
import json
import os
import threading
from collections.abc import Iterable, Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

STORE_DIR = "store"
ENTRIES_FILE = "entries.json"
_REF = "$ref"
_TYPE = "$type"
_SIZE = "$size"
_PREFIX = "sha256:"
_locks: dict[str, threading.Lock] = {}
_locks_guard = threading.Lock()


class StoreMissingError(RuntimeError):
    """A reference or a name the store does not hold: a program error, never a business outcome."""


@dataclass(frozen=True)
class StoredRef:
    sha: str  # "sha256:<hex>"
    type: str  # "module:Class" of the value, checked when it is read back
    size: int

    def as_json(self) -> dict[str, Any]:
        return {_REF: self.sha, _TYPE: self.type, _SIZE: self.size}

    @classmethod
    def of(cls, value: StoredRef | Mapping[str, Any]) -> StoredRef:
        if isinstance(value, StoredRef):
            return value
        if not is_ref(value):
            raise StoreMissingError(f"not a stored reference: {value!r}")
        return cls(str(value[_REF]), str(value.get(_TYPE) or ""), int(value.get(_SIZE) or 0))


def is_ref(value: Any) -> bool:
    return isinstance(value, Mapping) and isinstance(value.get(_REF), str) and str(value[_REF]).startswith(_PREFIX)


def canonical(value: Any) -> bytes:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")


def _lock(path: Path) -> threading.Lock:
    with _locks_guard:
        return _locks.setdefault(str(path), threading.Lock())


def _atomic_write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    temporary.write_bytes(data)
    os.replace(temporary, path)


class RunStore:
    """One Run's store (``Work/runs/<run_id>/store``)."""

    def __init__(self, run_dir: Path) -> None:
        self.root = Path(run_dir) / STORE_DIR

    # Values ---------------------------------------------------------------------------------

    def _object(self, sha: str) -> Path:
        hexdigest = sha.removeprefix(_PREFIX)
        return self.root / "objects" / hexdigest[:2] / f"{hexdigest}.json"

    def put(self, value: Any, *, type_name: str) -> StoredRef:
        """Keep a JSON value; its reference.  The same content is kept once."""

        data = canonical(value)
        sha = _PREFIX + hashlib.sha256(data).hexdigest()
        path = self._object(sha)
        if not path.is_file():
            _atomic_write(path, data)
        return StoredRef(sha, type_name, len(data))

    def get(self, ref: StoredRef | Mapping[str, Any]) -> Any:
        found = StoredRef.of(ref)
        try:
            return json.loads(self._object(found.sha).read_text(encoding="utf-8"))
        except FileNotFoundError as exc:
            raise StoreMissingError(f"the Run's store has no {found.sha} ({found.type})") from exc

    def has(self, ref: StoredRef | Mapping[str, Any]) -> bool:
        return self._object(StoredRef.of(ref).sha).is_file()

    def _blob(self, sha: str) -> Path:
        hexdigest = sha.removeprefix(_PREFIX)
        return self.root / "blobs" / hexdigest[:2] / hexdigest

    def put_blob(self, data: bytes) -> str:
        sha = _PREFIX + hashlib.sha256(data).hexdigest()
        path = self._blob(sha)
        if not path.is_file():
            _atomic_write(path, data)
        return sha

    def get_blob(self, sha: str) -> bytes:
        try:
            return self._blob(sha).read_bytes()
        except FileNotFoundError as exc:
            raise StoreMissingError(f"the Run's store has no file {sha}") from exc

    def has_blob(self, sha: str) -> bool:
        return self._blob(sha).is_file()

    # Names ----------------------------------------------------------------------------------

    @property
    def entries_file(self) -> Path:
        return self.root / ENTRIES_FILE

    def entries(self) -> dict[str, dict[str, Any]]:
        try:
            data = json.loads(self.entries_file.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return {}
        return data if isinstance(data, dict) else {}

    def publish(self, name: str, ref: StoredRef, *, by: str, scope: str, version: int | None) -> None:
        """Name a value for this version.  Another step publishing the same name is a program error."""

        with _lock(self.entries_file):
            entries = self.entries()
            earlier = entries.get(name)
            if earlier is not None and earlier.get("by") != by:
                raise StoreMissingError(f"{name} is published by {earlier.get('by')}; {by} publishes it too")
            entries[name] = {"ref": ref.sha, "type": ref.type, "size": ref.size, "by": by, "scope": scope,
                             "version": version}
            _atomic_write(self.entries_file, json.dumps(entries, ensure_ascii=False, indent=1, sort_keys=True).encode())
        recorded = _RECORDING.get()
        if recorded is not None:
            recorded.publishes[name] = ref.as_json()

    def entry(self, name: str) -> StoredRef:
        found = self.entries().get(name)
        if found is None:
            raise StoreMissingError(f"nothing is published as {name} in this version of the Run")
        return StoredRef(str(found["ref"]), str(found.get("type") or ""), int(found.get("size") or 0))

    def entries_digest(self, names: Iterable[str] | None = None) -> str:
        """The content of the named entries (all, without ``names``), whatever their order."""

        entries = self.entries()
        wanted = sorted(entries) if names is None else sorted(set(names))
        rows = [[name, (entries.get(name) or {}).get("ref")] for name in wanted]
        return hashlib.sha256(canonical(rows)).hexdigest()


# What a step does to the store while it executes ---------------------------------------------


@dataclass
class StepRecording:
    """The names a step published and the files it delivered (workspace-relative path → blob)."""

    publishes: dict[str, dict[str, Any]] = field(default_factory=dict)
    artifacts: dict[str, str] = field(default_factory=dict)


_RECORDING: ContextVar[StepRecording | None] = ContextVar("run_store_recording", default=None)


@contextmanager
def recording() -> Iterator[StepRecording]:
    found = StepRecording()
    token = _RECORDING.set(found)
    try:
        yield found
    finally:
        _RECORDING.reset(token)


def delivered(store: RunStore, relative: str, data: bytes) -> None:
    """A step wrote a deliverable file: keep its content, so a replay writes it back."""

    recorded = _RECORDING.get()
    if recorded is not None:
        recorded.artifacts[relative] = store.put_blob(data)


__all__ = [
    "ENTRIES_FILE",
    "STORE_DIR",
    "RunStore",
    "StepRecording",
    "StoreMissingError",
    "StoredRef",
    "canonical",
    "delivered",
    "is_ref",
    "recording",
]
