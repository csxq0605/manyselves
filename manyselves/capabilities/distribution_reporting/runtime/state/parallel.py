"""Capability-owned durable contracts for isolated, recoverable reporting lanes.

The reporting workflow is still coordinated in-process, but these primitives
deliberately use project-local files and cross-platform process locks so task identity,
lease ownership, and successful results do not depend on one Python object's
memory.  They are the compatibility boundary for later worker processes.
"""

from __future__ import annotations

import hashlib
import json
import os
import socket
import tempfile
import time
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path
from typing import Any, Literal, TextIO
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field

from manyselves.runtime.file_lock import lock_file, unlock_file


def _canonical_json_bytes(value: Any) -> bytes:
    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")


def _safe_component(value: str, *, field: str) -> str:
    if not value or Path(value).name != value or value in {".", ".."}:
        raise ValueError(f"{field} must be one safe path component")
    return value


def _atomic_write_bytes(path: Path, content: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        mode="wb",
        prefix=f".{path.name}.",
        suffix=".tmp",
        dir=path.parent,
        delete=False,
    ) as handle:
        handle.write(content)
        handle.flush()
        os.fsync(handle.fileno())
        temporary = Path(handle.name)
    os.replace(temporary, path)


def atomic_write_json(path: Path, value: Any) -> None:
    _atomic_write_bytes(
        path,
        json.dumps(value, ensure_ascii=False, indent=2).encode("utf-8") + b"\n",
    )


@contextmanager
def exclusive_file_lock(path: Path):
    """Serialize one project-local read/modify/write section across processes."""

    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    handle = path.open("a+", encoding="utf-8")
    try:
        lock_file(handle)
        yield
    finally:
        unlock_file(handle)
        handle.close()


class _StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class IdentityLease(_StrictModel):
    workflow_id: str = Field(min_length=1)
    identity_key: str = Field(min_length=1)
    owner_id: str = Field(min_length=1)
    lease_epoch: int = Field(ge=1)
    acquired_at_ns: int = Field(ge=1)
    released_at_ns: int | None = Field(default=None, ge=1)
    status: Literal["active", "released"] = "active"


class IdentityLeaseHandle:
    """A live process-owned lease; the file descriptor is the crash fence."""

    def __init__(
        self,
        manager: "IdentityLeaseManager",
        lease: IdentityLease,
        handle: TextIO,
    ) -> None:
        self.manager = manager
        self.lease = lease
        self._handle = handle
        self._released = False

    def validate(self) -> None:
        self.manager.validate(self.lease)

    def release(self) -> None:
        if self._released:
            return
        self.manager._release(self.lease, self._handle)
        self._released = True

    def __enter__(self) -> "IdentityLeaseHandle":
        return self

    def __exit__(self, exc_type, exc, traceback) -> None:
        self.release()


class IdentityLeaseManager:
    """Cross-process exclusive identity leases with monotonic fencing epochs."""

    def __init__(self, workspace: Path, run_id: str) -> None:
        self.workspace = Path(workspace).resolve()
        self.run_id = _safe_component(run_id, field="run_id")
        self.root = self.workspace / "Work" / "runs" / self.run_id / "leases" / "identity"
        self.root.mkdir(parents=True, exist_ok=True)

    @staticmethod
    def default_owner_id() -> str:
        return f"{socket.gethostname()}:{os.getpid()}:{uuid4().hex}"

    @staticmethod
    def _key(workflow_id: str, identity_key: str) -> str:
        return hashlib.sha256(
            _canonical_json_bytes([workflow_id, identity_key])
        ).hexdigest()

    def _paths(self, workflow_id: str, identity_key: str) -> tuple[Path, Path]:
        key = self._key(workflow_id, identity_key)
        return self.root / f"{key}.json", self.root / f"{key}.lock"

    def acquire(
        self,
        workflow_id: str,
        identity_key: str,
        *,
        owner_id: str | None = None,
    ) -> IdentityLeaseHandle:
        record_path, lock_path = self._paths(workflow_id, identity_key)
        lock_path.parent.mkdir(parents=True, exist_ok=True)
        handle = lock_path.open("a+", encoding="utf-8")
        try:
            lock_file(handle, blocking=False)
        except BlockingIOError as exc:
            handle.close()
            raise RuntimeError(
                "reporting identity is already active: "
                f"workflow={workflow_id} identity={identity_key}"
            ) from exc

        previous_epoch = 0
        if record_path.is_file():
            try:
                previous_epoch = int(
                    json.loads(record_path.read_text(encoding="utf-8")).get(
                        "lease_epoch", 0
                    )
                )
            except (OSError, ValueError, TypeError):
                unlock_file(handle)
                handle.close()
                raise RuntimeError(f"identity lease record is invalid: {record_path}")

        lease = IdentityLease(
            workflow_id=workflow_id,
            identity_key=identity_key,
            owner_id=owner_id or self.default_owner_id(),
            lease_epoch=previous_epoch + 1,
            acquired_at_ns=time.time_ns(),
        )
        atomic_write_json(record_path, lease.model_dump(mode="json"))
        return IdentityLeaseHandle(self, lease, handle)

    def validate(self, lease: IdentityLease) -> None:
        record_path, _lock_path = self._paths(lease.workflow_id, lease.identity_key)
        try:
            current = IdentityLease.model_validate_json(
                record_path.read_text(encoding="utf-8")
            )
        except (OSError, ValueError) as exc:
            raise RuntimeError("identity lease record is missing or invalid") from exc
        if (
            current.status != "active"
            or current.owner_id != lease.owner_id
            or current.lease_epoch != lease.lease_epoch
        ):
            raise RuntimeError(
                "stale identity lease rejected: "
                f"expected owner={lease.owner_id} epoch={lease.lease_epoch}; "
                f"current owner={current.owner_id} epoch={current.lease_epoch} "
                f"status={current.status}"
            )

    def _release(self, lease: IdentityLease, handle: TextIO) -> None:
        record_path, _lock_path = self._paths(lease.workflow_id, lease.identity_key)
        try:
            self.validate(lease)
            released = lease.model_copy(
                update={"status": "released", "released_at_ns": time.time_ns()}
            )
            atomic_write_json(record_path, released.model_dump(mode="json"))
        finally:
            unlock_file(handle)
            handle.close()


class ProjectWriteLease(_StrictModel):
    project_id: str = Field(min_length=1)
    run_id: str = Field(min_length=1)
    operation: str = Field(min_length=1)
    owner_id: str = Field(min_length=1)
    lease_epoch: int = Field(ge=1)
    acquired_at_ns: int = Field(ge=1)
    released_at_ns: int | None = Field(default=None, ge=1)
    status: Literal["active", "released"] = "active"


class ProjectWriteLeaseHandle:
    def __init__(
        self,
        manager: "ProjectWriteLeaseManager",
        lease: ProjectWriteLease,
        handle: TextIO,
    ) -> None:
        self.manager = manager
        self.lease = lease
        self._handle = handle
        self._released = False

    def validate(self) -> None:
        self.manager.validate(self.lease)

    def release(self) -> None:
        if self._released:
            return
        self.manager._release(self.lease, self._handle)
        self._released = True


class ProjectWriteLeaseManager:
    """One fenced write operation per project workspace, independent of run id."""

    def __init__(self, workspace: Path) -> None:
        self.workspace = Path(workspace).resolve()
        self.root = self.workspace / "Work" / "leases" / "project-write"
        self.record_path = self.root / "current.json"
        self.lock_path = self.root / "active.lock"

    @property
    def project_id(self) -> str:
        return hashlib.sha256(str(self.workspace).encode("utf-8")).hexdigest()

    def acquire(
        self,
        run_id: str,
        operation: str,
        *,
        owner_id: str | None = None,
    ) -> ProjectWriteLeaseHandle:
        _safe_component(run_id, field="run_id")
        if not operation:
            raise ValueError("operation is required")
        self.root.mkdir(parents=True, exist_ok=True)
        handle = self.lock_path.open("a+", encoding="utf-8")
        try:
            lock_file(handle, blocking=False)
        except BlockingIOError as exc:
            handle.close()
            raise RuntimeError("project already has an active write operation") from exc
        previous_epoch = 0
        if self.record_path.is_file():
            try:
                previous_epoch = ProjectWriteLease.model_validate_json(
                    self.record_path.read_text(encoding="utf-8")
                ).lease_epoch
            except (OSError, ValueError) as exc:
                unlock_file(handle)
                handle.close()
                raise RuntimeError("project write lease record is invalid") from exc
        lease = ProjectWriteLease(
            project_id=self.project_id,
            run_id=run_id,
            operation=operation,
            owner_id=owner_id or IdentityLeaseManager.default_owner_id(),
            lease_epoch=previous_epoch + 1,
            acquired_at_ns=time.time_ns(),
        )
        atomic_write_json(self.record_path, lease.model_dump(mode="json"))
        return ProjectWriteLeaseHandle(self, lease, handle)

    def validate(self, lease: ProjectWriteLease) -> None:
        try:
            current = ProjectWriteLease.model_validate_json(
                self.record_path.read_text(encoding="utf-8")
            )
        except (OSError, ValueError) as exc:
            raise RuntimeError("project write lease is missing or invalid") from exc
        if (
            current.project_id != self.project_id
            or current.status != "active"
            or current.owner_id != lease.owner_id
            or current.lease_epoch != lease.lease_epoch
            or current.run_id != lease.run_id
            or current.operation != lease.operation
        ):
            raise RuntimeError(
                "stale project write lease rejected: "
                f"expected run={lease.run_id} owner={lease.owner_id} "
                f"epoch={lease.lease_epoch}; current run={current.run_id} "
                f"owner={current.owner_id} epoch={current.lease_epoch} "
                f"status={current.status}"
            )

    def _release(self, lease: ProjectWriteLease, handle: TextIO) -> None:
        try:
            self.validate(lease)
            released = lease.model_copy(
                update={"status": "released", "released_at_ns": time.time_ns()}
            )
            atomic_write_json(self.record_path, released.model_dump(mode="json"))
        finally:
            unlock_file(handle)
            handle.close()


_PROJECT_WRITE_LEASE: ContextVar[
    tuple[Path, ProjectWriteLease] | None
] = ContextVar("reporting_project_write_lease", default=None)


def validate_bound_project_write_lease(workspace: Path) -> None:
    bound = _PROJECT_WRITE_LEASE.get()
    if bound is None:
        return
    bound_workspace, lease = bound
    workspace = Path(workspace).resolve()
    if workspace != bound_workspace:
        raise RuntimeError("project write fence belongs to another workspace")
    ProjectWriteLeaseManager(workspace).validate(lease)


# ---------------------------------------------------------------------------
# Simple business-state recovery records
# ---------------------------------------------------------------------------


