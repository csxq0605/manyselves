"""The Tool calls models make in one Run version, and their replay.

Every call a model makes to a Capability Tool during a turn is written here
with a receipt number, its arguments, how it ended and what it returned:

- ``ok``: the Tool answered;
- ``failed``: the Tool answered with a non-ok status, or raised
  ``BusinessError`` (the reason goes back to the model);
- ``rejected``: the arguments did not fit the Tool, or it raised
  ``RejectedCall`` (the diagnostics go back to the model);
- ``not_run``: the turn's budget was used up, so it was not executed.

Receipt numbers run per conversation.  A forked conversation goes on from
the number its source had when the fork first answered: that is the history
the fork starts from (``DefinitionAgentInvoker._restore``), so one history
never shows two calls with the same number.

The journal of the version executing now is ``Work/runs/<run>/journal/``.
Re-executing a Run in place archives it with the version, so each version
starts with its own.

A Tool reads the call it serves through ``current_tool_call()``: the
receipt, the scope, the budget, the earlier calls, and ``keep()`` to attach
what it wants kept beside the answer.

A model turn that called Tools is replayed only when each call still gives
the recorded answer: the calls are executed again in order, on a scratch
journal (nothing is written), and compared; when all agree, the calls are
written to this version's journal as they were.  Only ``pure_read`` Tools
are executed again this way.

Nothing here knows a Capability.
"""

from __future__ import annotations

import hashlib
import json
import os
import threading
from collections.abc import Awaitable, Callable, Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from manyselves.kernel.contracts import ContractValidationError
from manyselves.kernel.definitions import ToolDefinition
from manyselves.kernel.ports import ToolInvocationOutcome

from .run_failure import BusinessError

JOURNAL_DIR = "journal"
CALLS_FILE = "calls.jsonl"
INDEX_FILE = "index.json"
# Only these Tools are executed again to check a recorded turn.
REPLAYABLE_SIDE_EFFECT = "pure_read"


class RejectedCall(Exception):  # noqa: N818 - the name says what the Tool does
    """A Tool turns this call back with diagnostics for the model.

    ``free`` asks that it not count against the turn's budget, which holds
    for the first ``Budget.free_rejections`` such calls of a turn.
    """

    def __init__(self, diagnostics: Any, *, free: bool = False) -> None:
        super().__init__(
            diagnostics if isinstance(diagnostics, str) else json.dumps(
                diagnostics, ensure_ascii=False, default=str
            )
        )
        self.diagnostics = diagnostics
        self.free = free


@dataclass(frozen=True)
class Budget:
    """How many Tool calls one turn may execute; None for no limit."""

    limit: int | None = None
    free_rejections: int = 0


@dataclass(frozen=True)
class BudgetView:
    limit: int | None
    used: int
    left: int | None


_SCOPE: ContextVar[str] = ContextVar("tool_journal_scope", default="")


def current_scope() -> str:
    """Where in the Run the executing step is, e.g. ``investigate[Q3]``."""

    return _SCOPE.get()


@contextmanager
def scope(part: str) -> Iterator[str]:
    """Enter a nested scope (a Map item) for the code run inside."""

    outer = _SCOPE.get()
    inner = f"{outer}/{part}" if outer else part
    token = _SCOPE.set(inner)
    try:
        yield inner
    finally:
        _SCOPE.reset(token)


@dataclass
class ToolCallContext:
    """The call a Tool is serving now."""

    run_id: str
    conversation_id: str
    scope: str
    receipt: str
    budget: BudgetView
    _turn: TurnJournal
    _kept: list[Any] = field(default_factory=list)

    def history(self) -> list[dict[str, Any]]:
        """Earlier calls of this conversation (and of its source before the fork)."""

        return self._turn.lineage()

    def run_entries(self) -> list[dict[str, Any]]:
        """Every call of this Run version so far, in the order they ended."""

        return self._turn.run_entries()

    def keep(self, detail: Any) -> None:
        """Keep ``detail`` with this call's entry (what the Tool needs later)."""

        self._kept[:] = [_plain(detail)]


_CALL: ContextVar[ToolCallContext | None] = ContextVar("tool_call", default=None)


def current_tool_call() -> ToolCallContext | None:
    """The journaled call the running Tool serves, or None outside one."""

    return _CALL.get()


def outcome_digest(state: str, result: Any, detail: Any) -> str:
    payload = json.dumps(
        {"state": state, "result": result, "detail": detail},
        ensure_ascii=False,
        sort_keys=True,
        default=str,
    )
    return "sha256:" + hashlib.sha256(payload.encode("utf-8")).hexdigest()


class ToolJournal:
    """The journal of one Run version, kept in memory and appended to disk."""

    def __init__(self, run_dir: Path, run_id: str) -> None:
        self.root = Path(run_dir) / JOURNAL_DIR
        self.run_id = run_id
        self._lock = threading.RLock()
        self._entries: list[dict[str, Any]] = read_entries(run_dir)
        self._index: dict[str, dict[str, Any]] = _read_index(self.root)
        self._next: dict[str, int] = {}

    # Reading -----------------------------------------------------------------
    def entries(self, conversation_id: str | None = None) -> list[dict[str, Any]]:
        with self._lock:
            if conversation_id is None:
                return [dict(entry) for entry in self._entries]
            return [dict(entry) for entry in self._lineage(conversation_id, self._entries)]

    def _lineage(
        self, conversation_id: str, entries: list[dict[str, Any]]
    ) -> list[dict[str, Any]]:
        fork = self._index.get(conversation_id) or {}
        parent = fork.get("parent")
        inherited = (
            self._lineage(parent, entries)[: int(fork.get("upto") or 0)] if parent else []
        )
        own = sorted(
            (entry for entry in entries if entry.get("conversation_id") == conversation_id),
            key=lambda entry: int(entry.get("number") or 0),
        )
        return [*inherited, *own]

    # Turns -------------------------------------------------------------------
    def begin_turn(
        self,
        conversation_id: str,
        *,
        forked_from: str | None = None,
        scope: str = "",
        budget: Budget | None = None,
        scratch: bool = False,
    ) -> TurnJournal:
        with self._lock:
            self._register(conversation_id, forked_from)
            start = self._next.get(conversation_id)
            if start is None:
                start = len(self._lineage(conversation_id, self._entries)) + 1
                self._next[conversation_id] = start
        return TurnJournal(
            self,
            conversation_id,
            scope=scope,
            budget=budget or Budget(),
            scratch=scratch,
        )

    def _register(self, conversation_id: str, forked_from: str | None) -> None:
        """Note where a fork's numbers go on from, the first time it is seen."""

        if not forked_from or conversation_id in self._index:
            return
        if any(entry.get("conversation_id") == conversation_id for entry in self._entries):
            return
        self._index[conversation_id] = {
            "parent": forked_from,
            "upto": len(self._lineage(forked_from, self._entries)),
        }
        self.root.mkdir(parents=True, exist_ok=True)
        path = self.root / INDEX_FILE
        temporary = path.with_suffix(".json.tmp")
        temporary.write_text(
            json.dumps({"forks": self._index}, ensure_ascii=False, indent=1),
            encoding="utf-8",
        )
        os.replace(temporary, path)

    def _allocate(self, conversation_id: str, scratch_next: list[int] | None) -> int:
        with self._lock:
            if scratch_next is not None:
                number = scratch_next[0]
                scratch_next[0] += 1
                return number
            number = self._next[conversation_id]
            self._next[conversation_id] = number + 1
            return number

    def _append(self, entries: list[dict[str, Any]]) -> None:
        with self._lock:
            self.root.mkdir(parents=True, exist_ok=True)
            with (self.root / CALLS_FILE).open("a", encoding="utf-8") as handle:
                for entry in entries:
                    entry = {**entry, "seq": len(self._entries) + 1}
                    handle.write(json.dumps(entry, ensure_ascii=False, default=str) + "\n")
                    self._entries.append(entry)
                    conversation = str(entry["conversation_id"])
                    number = int(entry.get("number") or 0)
                    if self._next.get(conversation, 0) <= number:
                        self._next[conversation] = number + 1


class TurnJournal:
    """The calls of one model turn.  A scratch turn writes nothing."""

    def __init__(
        self,
        journal: ToolJournal,
        conversation_id: str,
        *,
        scope: str,
        budget: Budget,
        scratch: bool,
    ) -> None:
        self.journal = journal
        self.conversation_id = conversation_id
        self.scope = scope
        self.budget = budget
        self.scratch = scratch
        self.entries: list[dict[str, Any]] = []
        self._scratch_next = [journal._next[conversation_id]] if scratch else None

    def lineage(self) -> list[dict[str, Any]]:
        own = [*self.journal.entries(), *self.entries] if self.scratch else None
        if own is None:
            return self.journal.entries(self.conversation_id)
        with self.journal._lock:
            return [dict(entry) for entry in self.journal._lineage(self.conversation_id, own)]

    def run_entries(self) -> list[dict[str, Any]]:
        if self.scratch:
            return [*self.journal.entries(), *(dict(entry) for entry in self.entries)]
        return self.journal.entries()

    def _view(self) -> BudgetView:
        used = sum(
            1
            for entry in self.entries
            if entry["state"] in {"ok", "failed"}
            or (entry["state"] == "rejected" and not entry.get("free"))
        )
        limit = self.budget.limit
        return BudgetView(limit, used, None if limit is None else max(0, limit - used))

    async def call(
        self,
        definition: ToolDefinition,
        arguments: Any,
        invoke: Callable[[], Awaitable[ToolInvocationOutcome]],
    ) -> ToolInvocationOutcome:
        """Number the call, check the budget, execute it and record it."""

        number = self.journal._allocate(self.conversation_id, self._scratch_next)
        receipt = f"R{number}"
        budget = self._view()
        context = ToolCallContext(
            run_id=self.journal.run_id,
            conversation_id=self.conversation_id,
            scope=self.scope,
            receipt=receipt,
            budget=budget,
            _turn=self,
        )
        free = False
        raised: BaseException | None = None
        if budget.left == 0:
            state = "not_run"
            outcome = ToolInvocationOutcome(
                status="blocked",
                error=f"工具额度已用完（本回合 {budget.limit} 次），用已有结果写",
            )
        else:
            token = _CALL.set(context)
            try:
                outcome = await invoke()
                state = "ok" if outcome.status == "ok" else "failed"
            except RejectedCall as exc:
                state = "rejected"
                used_free = sum(1 for entry in self.entries if entry.get("free"))
                free = exc.free and used_free < self.budget.free_rejections
                outcome = ToolInvocationOutcome(status="correction", error=str(exc))
            except BusinessError as exc:
                state = "failed"
                outcome = ToolInvocationOutcome(status="failed", error=str(exc))
            except ContractValidationError as exc:
                # The model sees the contract error exactly as before.
                state = "rejected"
                outcome = ToolInvocationOutcome(status="correction", error=str(exc))
                raised = exc
            finally:
                _CALL.reset(token)
        result = _plain(outcome.result if state == "ok" else outcome.error)
        detail = context._kept[0] if context._kept else None
        entry = {
            "receipt": receipt,
            "number": number,
            "conversation_id": self.conversation_id,
            "scope": self.scope,
            "tool": definition.id,
            "arguments": _plain(arguments),
            "state": state,
            "result": result,
            "detail": detail,
            "result_sha": outcome_digest(state, result, detail),
            "free": free,
            # What the call read is not declared yet, so a replay executes it
            # again to compare instead of trusting unchanged inputs.
            "legacy": True,
        }
        self.entries.append(entry)
        if not self.scratch:
            self.journal._append([entry])
        if raised is not None:
            raise raised
        return outcome

    def commit(self) -> None:
        """Write a checked scratch turn's calls to the journal."""

        if self.scratch and self.entries:
            self.journal._append(self.entries)
            self.scratch = False


def read_entries(run_dir: Path) -> list[dict[str, Any]]:
    """The calls recorded for the Run version whose directory this is."""

    path = Path(run_dir) / JOURNAL_DIR / CALLS_FILE
    if not path.is_file():
        return []
    entries: list[dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            entry = json.loads(line)
        except ValueError:
            continue  # a line cut off by a crash
        if isinstance(entry, dict):
            entries.append(entry)
    return entries


def _read_index(root: Path) -> dict[str, dict[str, Any]]:
    try:
        payload = json.loads((root / INDEX_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    forks = payload.get("forks") if isinstance(payload, Mapping) else None
    return {str(key): dict(value) for key, value in (forks or {}).items()}


def _plain(value: Any) -> Any:
    if hasattr(value, "model_dump"):
        value = value.model_dump(mode="json")
    return json.loads(json.dumps(value, ensure_ascii=False, default=str))


__all__ = [
    "Budget",
    "BudgetView",
    "JOURNAL_DIR",
    "REPLAYABLE_SIDE_EFFECT",
    "RejectedCall",
    "ToolCallContext",
    "ToolJournal",
    "TurnJournal",
    "current_scope",
    "current_tool_call",
    "outcome_digest",
    "read_entries",
    "scope",
]
