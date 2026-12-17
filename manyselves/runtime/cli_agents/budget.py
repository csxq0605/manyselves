"""A shared, file-locked budget ledger for scarce resources.

Agents that run as separate CLI processes cannot see each other's spending, and
a limit written only into a prompt is advisory.  The ledger is the single place
where a run's limits and uses live: tool gateways charge it before an expensive
call, and CLI steps are admitted only while enough of their token budget is
left.  Every charge, granted or refused, is appended to the ledger's event list
so that the resource use of each agent can be reconstructed after the run.
"""
from __future__ import annotations

import json
import os
import time
from collections.abc import Mapping
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from manyselves.runtime.file_lock import lock_file, unlock_file


class BudgetExhaustedError(RuntimeError):
    """Raised when a step cannot be admitted because its budget is used up."""


class Grant(BaseModel):
    resource: str
    principal: str
    amount: float
    granted: bool
    used: float
    limit: float | None
    seq: int

    @property
    def remaining(self) -> float | None:
        return None if self.limit is None else self.limit - self.used


class LedgerState(BaseModel):
    limits: dict[str, float] = Field(default_factory=dict)
    used: dict[str, float] = Field(default_factory=dict)
    events: list[dict[str, Any]] = Field(default_factory=list)


class BudgetLedger:
    """Limits and uses of named resources, safe across processes.

    Resource names are free-form, e.g. ``"rig"`` for whole-machine tests,
    ``"tokens"`` for model tokens or ``"cli_seconds"`` for wall time.  A limit
    applies to the whole run; ``pool:principal`` style names can be used when a
    limit should apply to one agent only.
    """

    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self._lock_path = self.path.with_name(self.path.name + ".lock")

    @classmethod
    def open(cls, path: Path, limits: Mapping[str, float] | None = None) -> BudgetLedger:
        """Open a ledger, creating it with ``limits`` if it does not exist yet.

        An existing ledger keeps its recorded use, so a resumed run does not get
        its budget back.  Limits given here must match the stored ones.
        """
        ledger = cls(path)
        with ledger._locked():
            state = ledger._read()
            if not ledger.path.exists():
                state.limits = {k: float(v) for k, v in (limits or {}).items()}
                ledger._write(state)
            elif limits is not None and {k: float(v) for k, v in limits.items()} != state.limits:
                raise ValueError(f"ledger {path} already holds limits {state.limits}, not {dict(limits)}")
        return ledger

    @contextmanager
    def _locked(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._lock_path.open("a+b") as handle:
            lock_file(handle)
            try:
                yield
            finally:
                unlock_file(handle)

    def _read(self) -> LedgerState:
        if not self.path.exists():
            return LedgerState()
        return LedgerState.model_validate_json(self.path.read_text(encoding="utf-8"))

    def _write(self, state: LedgerState) -> None:
        tmp = self.path.with_name(f"{self.path.name}.{os.getpid()}.tmp")
        tmp.write_text(state.model_dump_json(indent=1), encoding="utf-8")
        os.replace(tmp, self.path)

    def state(self) -> LedgerState:
        with self._locked():
            return self._read()

    def remaining(self, resource: str) -> float | None:
        state = self.state()
        if resource not in state.limits:
            return None
        return state.limits[resource] - state.used.get(resource, 0.0)

    def charge(self, resource: str, amount: float, *, principal: str, enforce: bool = True, note: Mapping[str, Any] | None = None) -> Grant:
        """Record use of ``amount`` units of ``resource`` by ``principal``.

        With ``enforce`` the charge is refused, and nothing is used, when it
        would take the resource over its limit.  Without it the charge is always
        recorded; this is how usage that is only known afterwards (tokens) is
        booked, and an overrun then shows in ``used`` exceeding ``limit``.
        """
        with self._locked():
            state = self._read()
            limit = state.limits.get(resource)
            used = state.used.get(resource, 0.0)
            granted = not (enforce and limit is not None and used + amount > limit + 1e-9)
            if granted:
                used += amount
                state.used[resource] = used
            seq = len(state.events) + 1
            state.events.append({
                "seq": seq, "at": time.time(), "resource": resource, "principal": principal,
                "amount": amount, "granted": granted, "used": used, "limit": limit,
                **({"note": dict(note)} if note else {}),
            })
            self._write(state)
        return Grant(resource=resource, principal=principal, amount=amount, granted=granted, used=used, limit=limit, seq=seq)

    def annotate(self, seq: int, **note: Any) -> None:
        """Attach the outcome of a granted call to its ledger event."""
        with self._locked():
            state = self._read()
            for event in state.events:
                if event["seq"] == seq:
                    event.setdefault("note", {}).update(note)
                    break
            self._write(state)

    def events(self, *, principal: str | None = None, resource: str | None = None) -> list[dict[str, Any]]:
        return [e for e in self.state().events
                if (principal is None or e["principal"] == principal) and (resource is None or e["resource"] == resource)]

    def admit(self, resource: str, reserve: float, *, principal: str) -> None:
        """Raise :class:`BudgetExhaustedError` unless at least ``reserve`` units remain."""
        left = self.remaining(resource)
        if left is not None and left < reserve:
            self.charge(resource, 0, principal=principal, enforce=False, note={"refused_admission": reserve})
            raise BudgetExhaustedError(f"{principal}: {resource} has {left:g} left, step needs a reserve of {reserve:g}")


def summary(ledger: BudgetLedger) -> dict[str, Any]:
    """Per-resource and per-principal totals, for reports."""
    state = ledger.state()
    by_principal: dict[str, dict[str, float]] = {}
    refused: dict[str, int] = {}
    for event in state.events:
        if event["granted"]:
            slot = by_principal.setdefault(event["principal"], {})
            slot[event["resource"]] = slot.get(event["resource"], 0.0) + event["amount"]
        else:
            refused[event["resource"]] = refused.get(event["resource"], 0) + 1
    return {"limits": state.limits, "used": state.used, "by_principal": by_principal, "refused": refused}


def dump(ledger: BudgetLedger) -> str:
    return json.dumps(summary(ledger), ensure_ascii=False, indent=1)
