"""A Run's frozen inputs: the project's files as they were when the Run started.

``RunInputSnapshotStore.freeze`` takes every file under the scopes a pack
names (``Inputs``, ``Knowledge``, say) once into the content store and
links a read-only view of each under the Run (``frozen-project/<ref>``);
``input-snapshot.json`` lists them with size and SHA-256.  A step reads the
frozen file, never the project's, so a file changed after the start does
not reach the Run, and ``load`` refuses a snapshot whose views no longer
match their bytes.  ``snapshot_content`` takes one file the same way.
"""

from __future__ import annotations

import hashlib
import json
import os
import uuid
from collections.abc import Sequence
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_serializer

from .artifacts.content_store import ContentAddressedStore
from .files import atomic_write_json, exclusive_lock


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class FrozenProjectFile(_Strict):
    logical_ref: Path
    snapshot_ref: Path
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    size: int = Field(ge=0)
    blob_ref: Path
    trusted_handle_ref: Path

    @field_serializer("logical_ref", "snapshot_ref", "blob_ref", "trusted_handle_ref", when_used="json")
    def serialize_project_ref(self, value: Path) -> str:
        return value.as_posix().replace("\\", "/")


class RunInputSnapshot(_Strict):
    schema_version: Literal["1"] = "1"
    run_id: str
    inventory_digest: str = Field(pattern=r"^[0-9a-f]{64}$")
    files: list[FrozenProjectFile] = Field(default_factory=list)

    def scope_root(self, workspace: Path, scope: str) -> Path:
        return Path(workspace) / "Work" / "runs" / self.run_id / "frozen-project" / scope

    def resolve(self, logical_ref: Path) -> Path:
        logical_ref = Path(logical_ref)
        matches = [item.snapshot_ref for item in self.files if item.logical_ref == logical_ref]
        if len(matches) != 1:
            raise FileNotFoundError(f"request input is not present in the frozen inventory: {logical_ref}")
        return matches[0]


class RunInputSnapshotStore:
    def __init__(self, workspace: Path) -> None:
        self.workspace = Path(workspace).resolve()
        self.content_store = ContentAddressedStore(self.workspace)
        self.lock_path = self.workspace / "Work/leases/run-input-snapshot.lock"

    def _manifest_path(self, run_id: str) -> Path:
        if not run_id or Path(run_id).name != run_id:
            raise ValueError("run_id must be one safe path component")
        return self.workspace / f"Work/runs/{run_id}/input-snapshot.json"

    @staticmethod
    def _inventory_digest(files: list[FrozenProjectFile]) -> str:
        payload = [{"logical_ref": item.logical_ref.as_posix(), "sha256": item.sha256, "size": item.size} for item in files]
        return hashlib.sha256(
            json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
        ).hexdigest()

    def freeze(self, run_id: str, scopes: Sequence[str], *, extra_refs: Sequence[Path] = ()) -> RunInputSnapshot:
        """Freeze every file under ``scopes`` and the project files ``extra_refs`` for ``run_id``, once."""

        manifest_path = self._manifest_path(run_id)
        with exclusive_lock(self.lock_path):
            if manifest_path.is_file():
                return self.load(run_id)
            by_logical_ref: dict[Path, Path] = {
                path.relative_to(self.workspace): path
                for scope in scopes
                for path in (self.workspace / scope).rglob("*")
                if path.is_file()
            }
            for raw_ref in extra_refs:
                logical_ref = Path(raw_ref)
                if logical_ref.is_absolute() or ".." in logical_ref.parts:
                    raise ValueError(f"request input ref is not project-relative: {logical_ref}")
                source = (self.workspace / logical_ref).resolve()
                if not source.is_relative_to(self.workspace) or not source.is_file():
                    raise FileNotFoundError(f"request input does not exist: {logical_ref.as_posix()}")
                by_logical_ref[logical_ref] = source
            frozen: list[FrozenProjectFile] = []
            source_stats: dict[Path, tuple[int, int, int, int]] = {}
            for logical_ref in sorted(by_logical_ref, key=lambda item: item.as_posix()):
                source = by_logical_ref[logical_ref]
                if not source.resolve().is_relative_to(self.workspace):
                    raise ValueError("run input source escapes project workspace")
                before = _stat(source)
                blob = self.content_store.ingest_file(source)
                after = _stat(source)
                if before != after:
                    raise RuntimeError(f"run input changed while freezing: {logical_ref.as_posix()}")
                source_stats[source] = after
                handle = self.content_store.issue_trusted_handle(
                    blob, lineage_id=f"run-input:{run_id}:{logical_ref.as_posix()}"
                )
                snapshot_ref = Path("Work/runs") / run_id / "frozen-project" / logical_ref
                target = self.workspace / snapshot_ref
                if target.exists() or target.is_symlink():
                    if target.resolve() != blob.path:
                        raise RuntimeError(f"partial run input snapshot has conflicting bytes: {snapshot_ref.as_posix()}")
                else:
                    self.content_store.link_trusted_view(handle, target)
                frozen.append(
                    FrozenProjectFile(
                        logical_ref=logical_ref,
                        snapshot_ref=snapshot_ref,
                        sha256=blob.sha256,
                        size=blob.size,
                        blob_ref=blob.relative_path,
                        trusted_handle_ref=handle.manifest_ref,
                    )
                )
            if any(_stat(source) != expected for source, expected in source_stats.items()):
                raise RuntimeError("run input inventory changed before snapshot commit")
            snapshot = RunInputSnapshot(run_id=run_id, inventory_digest=self._inventory_digest(frozen), files=frozen)
            atomic_write_json(manifest_path, snapshot.model_dump(mode="json"))
            return snapshot

    def load(self, run_id: str) -> RunInputSnapshot:
        path = self._manifest_path(run_id)
        if not path.is_file():
            raise FileNotFoundError(f"run input snapshot is missing: {run_id}")
        snapshot = RunInputSnapshot.model_validate_json(path.read_text(encoding="utf-8"))
        if snapshot.inventory_digest != self._inventory_digest(snapshot.files):
            raise ValueError("run input snapshot inventory digest mismatch")
        for item in snapshot.files:
            handle = self.content_store.load_trusted_handle(item.trusted_handle_ref)
            blob = self.content_store.resolve_trusted_handle(handle, expected_sha256=item.sha256, expected_size=item.size)
            if (self.workspace / item.snapshot_ref).resolve() != blob:
                raise ValueError(f"run input snapshot view mismatch: {item.snapshot_ref}")
        return snapshot


def _stat(path: Path) -> tuple[int, int, int, int]:
    stat = path.stat()
    return stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns


def snapshot_content(
    workspace: Path,
    content_store: ContentAddressedStore,
    source: Path,
    target: Path,
    *,
    replace_existing_with_view: bool = False,
) -> tuple[Path, str, Path]:
    """Take ``source``'s bytes into the content store once and give ``target`` as a read-only view of them."""

    workspace = Path(workspace).resolve()
    source = Path(source)
    target = Path(target)
    blob = content_store.ingest_file(source)
    lineage = target.relative_to(workspace).as_posix() if target.resolve().is_relative_to(workspace) else target.as_posix()
    trusted = content_store.issue_trusted_handle(blob, lineage_id="snapshot:" + lineage)
    if target.exists() or target.is_symlink():
        if not target.is_file():
            raise ValueError(f"content snapshot target is not a file: {target}")
        if hashlib.sha256(target.read_bytes()).hexdigest() != blob.sha256:
            raise ValueError(f"immutable content snapshot already exists with different bytes: {target}")
        if replace_existing_with_view and target.resolve() != blob.path:
            staged = target.with_name(f".{target.name}.{uuid.uuid4().hex}.cas-view")
            try:
                content_store.link_trusted_view(trusted, staged, final_path=target)
                os.replace(staged, target)
            finally:
                staged.unlink(missing_ok=True)
    else:
        content_store.link_trusted_view(trusted, target)
    return target, blob.sha256, blob.relative_path


__all__ = ["FrozenProjectFile", "RunInputSnapshot", "RunInputSnapshotStore", "snapshot_content"]
