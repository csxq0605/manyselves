"""What a step, a Tool or a rule sees of the Run while it executes.

The runtime binding enters ``run_frame`` around every execution of a Run;
the wrappers in ``bridge`` build these contexts from it, the scope of the
Map item being executed (``tool_journal.current_scope``) and, for a Tool,
the journaled call it serves.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any, TypeVar

from manyselves.runtime.run_store import RunStore, StoredRef, StoreMissingError, delivered

from .errors import PackRuntimeError
from .types import JournalEntry

T = TypeVar("T")


@dataclass(frozen=True)
class RunFrame:
    run_id: str
    workspace: Path
    version: Callable[[], int]
    # The platform's knowledge base outside the workspace (the services' ``global_knowledge_root``).
    knowledge_root: Path | None = None

    @property
    def run_dir(self) -> Path:
        return self.workspace / "Work" / "runs" / self.run_id


_FRAME: ContextVar[RunFrame | None] = ContextVar("packkit_run_frame", default=None)


def current_frame() -> RunFrame:
    frame = _FRAME.get()
    if frame is None:
        raise PackRuntimeError("这一步在运行之外被调用：没有运行编号")
    return frame


@contextmanager
def run_frame(frame: RunFrame) -> Iterator[RunFrame]:
    token = _FRAME.set(frame)
    try:
        yield frame
    finally:
        _FRAME.reset(token)


@dataclass(frozen=True)
class LegacyFiles:
    """Migration: direct access to the workspace and the Run directory.

    ``knowledge_root`` is the platform's knowledge base outside the workspace,
    which the domain functions a step wraps may read (None when there is none).
    """

    workspace: Path
    run_dir: Path
    knowledge_root: Path | None = None


class FrozenInputs:
    """Inputs frozen into the Run when it started (read only)."""

    def __init__(self, run_dir: Path) -> None:
        self.root = Path(run_dir) / "inputs"

    def path(self, name: str) -> Path:
        path = (self.root / name).resolve()
        if not path.is_relative_to(self.root.resolve()):
            raise PackRuntimeError(f"冻结输入越界：{name}")
        return path

    def read_text(self, name: str) -> str:
        return self.path(name).read_text(encoding="utf-8")

    def read_bytes(self, name: str) -> bytes:
        return self.path(name).read_bytes()


class ArtifactWriter:
    """Deliverable files a step writes, relative to the workspace.

    Their content is kept in the Run's store too, so a replay of the step
    writes them back (``delivered``): ``write`` keeps it at once, a path
    handed out by ``path_for`` when the step returns (``settle``).
    """

    def __init__(self, workspace: Path, store: RunStore | None = None) -> None:
        self.workspace = Path(workspace)
        self._store = store
        self._handed: dict[str, Path] = {}

    def path_for(self, relative: str) -> Path:
        path = (self.workspace / relative).resolve()
        if not path.is_relative_to(self.workspace.resolve()):
            raise PackRuntimeError(f"交付物路径越界：{relative}")
        path.parent.mkdir(parents=True, exist_ok=True)
        self._handed[relative] = path
        return path

    def write(self, relative: str, data: str | bytes) -> str:
        path = self.path_for(relative)
        content = data.encode("utf-8") if isinstance(data, str) else data
        path.write_bytes(content)
        self._handed.pop(relative, None)
        if self._store is not None:
            delivered(self._store, relative, content)
        return relative

    def settle(self) -> None:
        """Keep the files written through ``path_for``."""

        if self._store is None:
            return
        for relative, path in self._handed.items():
            if path.is_file():
                delivered(self._store, relative, path.read_bytes())
        self._handed.clear()


@lru_cache(maxsize=8)
def _stored_value(root: str, sha: str, type_: type) -> Any:
    """A value read from a Run's store, once per process: Stored values are read-only."""

    value = RunStore(Path(root).parent).get(StoredRef(sha, "", 0))
    return type_.model_validate(value) if hasattr(type_, "model_validate") else value


def read_stored(run_dir: Path, ref: StoredRef | Mapping[str, Any], type_: type[T]) -> T:
    found = StoredRef.of(ref)
    store = RunStore(run_dir)
    try:
        return _stored_value(str(store.root), found.sha, type_)
    except StoreMissingError as exc:
        raise PackRuntimeError(str(exc)) from exc


def _entries(run_dir: Path, run_id: str, conversation_id: str | None) -> list[JournalEntry]:
    from manyselves.runtime.tool_journal import ToolJournal

    journal = ToolJournal(run_dir, run_id)
    rows = journal.entries(conversation_id) if conversation_id else journal.entries()
    return [
        JournalEntry.model_validate(
            {
                **row,
                "receipt": str(row.get("receipt") or f"R{row.get('number', 0)}"),
                "seq": int(row.get("number") or 0),
                "tool": str(row.get("tool") or ""),
                "arguments": row.get("arguments") or {},
                "state": str(row.get("state") or ""),
                "result": row.get("result"),
            }
        )
        for row in rows
    ]


class _Base:
    # The published values a test gives (``for_test``) instead of the Run's store.
    _given: Mapping[str, Any] | None = None

    def __init__(self, frame: RunFrame, scope: str, reads: Iterable[str] = ()) -> None:
        self.run_id = frame.run_id
        self.scope = scope
        self._frame = frame
        self._reads = frozenset(reads)
        self.inputs = FrozenInputs(frame.run_dir)

    def read(self, name: str, type_: type[T]) -> T:
        """A named value a step published (``publishes``), as this step or Tool declared (``reads``)."""

        if name not in self._reads:
            raise PackRuntimeError(f"读 {name} 要先在 reads 里写上它（这样它变了，读它的步骤才重新执行）")
        if self._given is not None:
            value = self._given[name]
            if isinstance(type_, type) and isinstance(value, type_):
                return value
            return type_.model_validate(value) if hasattr(type_, "model_validate") else value
        try:
            ref = RunStore(self._frame.run_dir).entry(name)
        except StoreMissingError as exc:
            raise PackRuntimeError(str(exc)) from exc
        return read_stored(self._frame.run_dir, ref, type_)

    def find(self, name: str, type_: type[T]) -> T | None:
        """``read``, or None when no step published the name in this version (a branch that did not run)."""

        if name not in self._reads:
            raise PackRuntimeError(f"读 {name} 要先在 reads 里写上它（这样它变了，读它的步骤才重新执行）")
        if self._given is not None:
            return self.read(name, type_) if name in self._given else None
        if name not in RunStore(self._frame.run_dir).entries():
            return None
        return self.read(name, type_)

    def folder(self, files: Mapping[str, str]) -> Path:
        """Files a step kept (``StepContext.keep_files``) as a folder, the same for the same content; read only."""

        try:
            return RunStore(self._frame.run_dir).folder(files)
        except StoreMissingError as exc:
            raise PackRuntimeError(str(exc)) from exc


class StepContext(_Base):
    def __init__(self, frame: RunFrame, scope: str, *, legacy_files: bool, reads: Iterable[str] = ()) -> None:
        super().__init__(frame, scope, reads)
        self.version = frame.version()
        self.artifacts = ArtifactWriter(frame.workspace, RunStore(frame.run_dir))
        self._legacy = LegacyFiles(frame.workspace, frame.run_dir, frame.knowledge_root) if legacy_files else None

    @property
    def legacy(self) -> LegacyFiles:
        if self._legacy is None:
            raise PackRuntimeError("只有 legacy_files=True 的步骤能直接读写运行目录")
        return self._legacy

    def journal(self, conversation_id: str | None = None) -> list[JournalEntry]:
        return _entries(self._frame.run_dir, self.run_id, conversation_id)

    def keep_files(self, files: Mapping[str, Path]) -> dict[str, str]:
        """Keep files in the Run's store by content (relative path → blob), e.g. as a Stored value's field."""

        return RunStore(self._frame.run_dir).keep_files(files)

    @classmethod
    def for_test(cls, root: Path, *, inputs: Mapping[str, bytes | str] | None = None,
                 entries: Mapping[str, Any] | None = None, version: int = 1) -> StepContext:
        """A context for calling a step outside a Run (04 §6.2).

        ``root`` is the workspace; ``inputs`` are files written under the Run's
        directory (``{"inputs/document.txt": text}`` is what ``ctx.inputs``
        reads); ``entries`` are the published values ``ctx.read`` gives.
        """

        frame = RunFrame("test-run", Path(root), version=lambda: version)
        for relative, data in (inputs or {}).items():
            target = frame.run_dir / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            if isinstance(data, bytes):
                target.write_bytes(data)
            else:
                target.write_text(data, encoding="utf-8")
        given = dict(entries or {})
        ctx = cls(frame, "", legacy_files=True, reads=tuple(given))
        ctx._given = given
        return ctx


class ToolContext(_Base):
    def __init__(self, frame: RunFrame, scope: str, call: Any, reads: Iterable[str] = ()) -> None:
        super().__init__(frame, scope, reads)
        self._call = call
        self.conversation_id = getattr(call, "conversation_id", "")
        self.receipt = getattr(call, "receipt", "")
        self.budget = getattr(call, "budget", None)
        self.legacy = LegacyFiles(frame.workspace, frame.run_dir)

    @property
    def history(self) -> list[JournalEntry]:
        if self._call is None:
            return []
        return [JournalEntry.model_validate({**row, "receipt": str(row.get("receipt") or ""),
                                             "seq": int(row.get("number") or 0)})
                for row in self._call.history()]

    def keep(self, detail: Any) -> None:
        if self._call is not None:
            self._call.keep(detail)


class RuleContext(_Base):
    def __init__(self, frame: RunFrame, scope: str, *, inputs: Mapping[str, Any], conversation_id: str | None,
                 reads: Iterable[str] = ()) -> None:
        super().__init__(frame, scope, reads)
        self.frozen = self.inputs
        self.inputs = inputs  # type: ignore[assignment] - the model step's input, as the spec names it
        self.conversation_id = conversation_id
        # A model step that names what its rules read (``reads``) is checked from the Run's store only.
        self._legacy = None if self._reads else LegacyFiles(frame.workspace, frame.run_dir, frame.knowledge_root)

    @property
    def legacy(self) -> LegacyFiles:
        if self._legacy is None:
            raise PackRuntimeError("模型步骤写了 reads，它的规则只从运行仓库读（ctx.read），不读运行目录")
        return self._legacy

    # The receipts a test gives (``for_test``) instead of the Run's journal.
    _given_receipts: list[JournalEntry] | None = None

    @property
    def receipts(self) -> list[JournalEntry]:
        if self._given_receipts is not None:
            return list(self._given_receipts)
        return _entries(self._frame.run_dir, self.run_id, self.conversation_id)

    @classmethod
    def for_test(cls, *, inputs: Mapping[str, Any] | None = None, receipts: Iterable[JournalEntry] = (),
                 entries: Mapping[str, Any] | None = None, conversation_id: str | None = None) -> RuleContext:
        """A context for applying rules outside a Run (04 §6.2): the step's input by parameter name, the Tool
        calls of its conversation and the published values ``ctx.read`` gives."""

        given = dict(entries or {})
        frame = RunFrame("test-run", Path("."), version=lambda: 0)
        ctx = cls(frame, "", inputs=dict(inputs or {}), conversation_id=conversation_id, reads=tuple(given))
        ctx._given = given
        ctx._given_receipts = list(receipts)
        return ctx


__all__ = [
    "ArtifactWriter",
    "FrozenInputs",
    "LegacyFiles",
    "RuleContext",
    "RunFrame",
    "StepContext",
    "ToolContext",
    "current_frame",
    "read_stored",
    "run_frame",
]
