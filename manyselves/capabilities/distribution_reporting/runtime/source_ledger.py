"""Capability-owned persistent E/R/W source registry for one reporting run."""

from __future__ import annotations

import hashlib
import json
import threading
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath
from typing import Any, Literal

from manyselves.capabilities.distribution_reporting.runtime.models.agentic import (
    SourceKind,
    SourceRecord,
)
from manyselves.runtime.files import atomic_write_json, atomic_write_text, exclusive_lock

_LOCKS_GUARD = threading.Lock()
_PATH_LOCKS: dict[Path, threading.RLock] = {}

def _lock_for(path: Path) -> threading.RLock:
    with _LOCKS_GUARD:
        return _PATH_LOCKS.setdefault(path, threading.RLock())

class SourceLedger:
    """Register sources with stable per-kind identifiers and durable metadata."""
    def __init__(self, workspace: Path, run_id: str):
        workspace = Path(workspace).resolve()
        safe_run_id = Path(run_id).name
        if not run_id or safe_run_id != run_id:
            raise ValueError("run_id must be a single safe path component")
        run_path = workspace / "Work/runs" / safe_run_id
        self.workspace, self.run_id = workspace, safe_run_id
        self.path = run_path / "ledgers/sources.json"
        self.content_root = run_path / "sources"
        self.process_lock_path = self.path.with_suffix(".lock")
        self._lock = _lock_for(self.path)
    def _load(self) -> list[SourceRecord]:
        return [] if not self.path.exists() else [SourceRecord.model_validate(item) for item in json.loads(self.path.read_text(encoding="utf-8"))]
    @property
    def records(self) -> list[SourceRecord]:
        with self._lock, exclusive_lock(self.process_lock_path):
            return self._load()
    def _persist(self, records: list[SourceRecord]) -> None:
        atomic_write_json(self.path, [r.model_dump(mode="json") for r in records])
    def _persist_content(self, source_id: str, content: str) -> Path:
        if Path(source_id).name != source_id or not source_id:
            raise ValueError("source id must be one safe path component")
        return atomic_write_text(self.content_root / f"{source_id}.txt", content).relative_to(self.workspace)
    def content_ref(self, source_id: str) -> Path | None:
        path = self.content_root / f"{Path(source_id).name}.txt"
        return path.relative_to(self.workspace) if path.is_file() else None
    @staticmethod
    def _digest(content: str) -> str:
        return hashlib.sha256(content.encode("utf-8")).hexdigest()
    @staticmethod
    def _next_id(records: list[SourceRecord], kind: SourceKind) -> str:
        prefix = {SourceKind.LOCAL_REFERENCE: "R-", SourceKind.WEB: "W-"}[kind]
        nums = [int(r.id.removeprefix(prefix)) for r in records if r.kind == kind and r.id.removeprefix(prefix).isdigit()]
        return f"{prefix}{max(nums, default=0) + 1:03d}"
    def _original_project_content(self, record: SourceRecord, candidate: str) -> str | None:
        """Reuse old bytes when only the JSON source path's slash format changed."""
        try:
            original = (self.content_root / f"{record.id}.txt").read_text(encoding="utf-8")
            old_p, new_p = json.loads(original), json.loads(candidate)
            old_path, new_path = old_p["source"]["path"], new_p["source"]["path"]
        except (OSError, ValueError, KeyError, TypeError):
            return None
        if not isinstance(old_path, str) or not isinstance(new_path, str):
            return None
        if old_path.replace("\\", "/") != new_path.replace("\\", "/"):
            return None
        new_p["source"]["path"] = old_path
        return original if old_p == new_p and self._digest(original) == record.content_sha256 else None
    def _validate_local_locator(self, locator: str, *, namespace: Literal["project", "global"] = "project") -> None:
        path = locator.split("；", 1)[0].split("#", 1)[0]
        if namespace == "project":
            resolved, root = (self.workspace / path).resolve(), (self.workspace / "Knowledge").resolve()
            if not resolved.is_relative_to(root) or resolved == root:
                raise ValueError("local references must be located beneath project Knowledge")
        else:
            p = PurePosixPath(path)
            if p.is_absolute() or "\\" in path or len(p.parts) < 2 or p.parts[0] != "GlobalKnowledge" or any(x in {"", ".", ".."} for x in p.parts):
                raise ValueError("global references must use a GlobalKnowledge locator")
    def register_many(self, entries: list[dict[str, Any]]) -> list[SourceRecord]:
        """Register an ordered batch with one lock, id allocation, and registry write.

        Each entry uses ``kind`` plus ``title``, ``locator`` and ``content``.
        Project evidence additionally supplies ``evidence_id``; web entries may
        supply publisher/published_at/scope_note.  Validation completes for the
        entire batch before the registry is replaced, so a bad later item cannot
        partially allocate R/W identifiers.
        """
        if not entries:
            return []
        normalized = []
        for raw in entries:
            entry = dict(raw)
            try:
                kind = SourceKind(entry["kind"])
                title, locator, content = str(entry["title"]).strip(), str(entry["locator"]).strip(), str(entry["content"])
            except (KeyError, TypeError, ValueError) as exc:
                raise ValueError("source batch entry is incomplete or invalid") from exc
            if not title or not locator:
                raise ValueError("source title and locator must be non-empty")
            ns = str(entry.get("namespace") or "project")
            if ns not in {"project", "global"}:
                raise ValueError("local reference namespace must be project or global")
            if kind is SourceKind.LOCAL_REFERENCE:
                self._validate_local_locator(locator, namespace=ns)
            eid = str(entry.get("evidence_id") or "") if kind is SourceKind.PROJECT_EVIDENCE else ""
            if kind is SourceKind.PROJECT_EVIDENCE and not eid.startswith("E-"):
                raise ValueError("project evidence id must start with E-")
            normalized.append({
                **entry, "kind": kind, "title": title, "locator": locator, "content": content,
                "content_sha256": self._digest(content), "evidence_id": eid, "namespace": ns,
                "scope_note": (f"knowledge_namespace={ns}" if kind is SourceKind.LOCAL_REFERENCE else entry.get("scope_note")),
            })
        with self._lock, exclusive_lock(self.process_lock_path):
            records = self._load()
            results, pending = [], []
            for entry in normalized:
                kind, digest, locator, content = entry["kind"], entry["content_sha256"], entry["locator"], entry["content"]
                existing = None
                if kind is SourceKind.PROJECT_EVIDENCE:
                    existing = next((r for r in records if r.id == entry["evidence_id"]), None)
                    if existing and (existing.locator != locator or existing.content_sha256 != digest):
                        orig = self._original_project_content(existing, content) if existing.locator == locator else None
                        if orig is None:
                            raise ValueError(f"conflicting project evidence id: {entry['evidence_id']}")
                        content = orig
                else:
                    existing = next((r for r in records if r.kind == kind and r.locator == locator and r.content_sha256 == digest), None)
                if existing and kind is SourceKind.LOCAL_REFERENCE and existing.scope_note != entry["scope_note"]:
                    idx = records.index(existing)
                    existing = existing.model_copy(update={"scope_note": entry["scope_note"]})
                    records[idx] = existing
                if existing is None:
                    sid = entry["evidence_id"] if kind is SourceKind.PROJECT_EVIDENCE else self._next_id(records, kind)
                    existing = SourceRecord(id=sid, kind=kind, title=entry["title"], locator=locator,
                        publisher=entry.get("publisher"), published_at=entry.get("published_at"),
                        accessed_at=datetime.now(UTC).date().isoformat() if kind is SourceKind.WEB else None,
                        scope_note=entry.get("scope_note"), content_sha256=digest)
                    records.append(existing)
                results.append(existing)
                pending.append((existing.id, content))
            for sid, content in pending:
                self._persist_content(sid, content)
            self._persist(records)
            return results
    def register_local(self, title: str, locator: str, content: str, *, namespace: Literal["project", "global"] = "project") -> SourceRecord:
        return self.register_many([{"kind": SourceKind.LOCAL_REFERENCE, "title": title, "locator": locator, "content": content, "namespace": namespace}])[0]
