"""Locate and classify why a Run stopped.

The classification only uses the plan's structure and the error text:

- ``temporary``: the Provider or the network failed (rate limit, timeout,
  connection, server error).  Running again is expected to work.
- ``model``: an Agent turn ended without a usable result (no submission,
  no progress, a result that kept failing its contract).  A fresh sample
  usually works, so running again is worth a bounded number of tries.
- ``cancelled``: someone stopped the Run.
- ``stopped``: the Run was started to stop before a given step and did;
  resuming it continues from that step.
- ``program``: a Tool or a workflow step failed.  Running again would fail
  the same way; it needs a code or input fix.
- ``provider``: the model service refused the request in a way retrying
  does not change (authentication, an invalid request).  It needs the model
  settings fixed first.
- ``business``: a step judged its own input unusable (``BusinessError``).
  Running again gives the same answer; the input has to change.

When the failed action recorded how it failed (the runtime's own verdict,
for example ``authentication`` and not retryable), that verdict decides; the
error text is only read for Runs recorded without one.

Nothing here knows a Capability.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import asdict, dataclass
from enum import StrEnum
from typing import Any

from manyselves.kernel.workflow import ResolvedPlan

from .runtime_errors import _status_code

_TEMPORARY = re.compile(
    r"rate.?limit|\b429\b|请求数限制|timed? ?out|timeout|超时|connection|connect error|"
    r"network|网络|\b50[0-9]\b|server error|服务端错误|overloaded|unavailable|"
    r"stream (?:ended|closed|idle)|incomplete chunked|remote ?protocol",
    re.IGNORECASE,
)
_CANCELLED = re.compile(r"cancelled by user|run cancelled", re.IGNORECASE)
# The Run was asked to stop before a step (a partial run); resume continues it.
_STOPPED = re.compile(r"stopped before step", re.IGNORECASE)
# A request larger than its task allows fails the same way every time.
_OVER_BUDGET = re.compile(r"attention budget exceeded", re.IGNORECASE)


class FailureKind(StrEnum):
    """Where one failure came from, which decides what a Map does with it.

    - ``business``: this item's own input or result was unusable (a step
      raised ``BusinessError``, or a model turn ended without a usable
      result).  The other items are unaffected; the Map records it and
      goes on.
    - ``infrastructure``: the model service, the network or a person's stop
      (rate limit, timeout, connection, server error, refused request,
      cancel).  Every other item would meet it too, so the Map stops and
      the Run fails; resuming runs only the unfinished items.
    - ``program``: a Tool or a workflow step raised.  The same code fails
      the same way; whether the Map stops depends on its policy.
    """

    BUSINESS = "business"
    INFRASTRUCTURE = "infrastructure"
    PROGRAM = "program"


class BusinessError(Exception):
    """A step found its input unusable for this item, and says so.

    Raised by a Tool (or any step) when the item itself is the reason, not
    the code or the outside world: a Map records the item under its errors
    and continues with the others.  Outside a Map it fails the Run with
    category ``business``.
    """

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.failure = {"category": "business", "retryable": False}


@dataclass(frozen=True)
class RunFailure:
    """Where a Run stopped and whether running it again may help."""

    path: list[str]
    action_kind: str | None
    error: str
    category: str
    retryable: bool

    def to_json(self) -> dict[str, Any]:
        return asdict(self)


def describe_failure(plan: ResolvedPlan, state: Mapping[str, Any]) -> RunFailure | None:
    """Return the deepest failed action of a failed Run, or None."""

    if str(state.get("status")) != "failed":
        return None
    found = _deepest(plan, state, [], plan.subworkflow_plans)
    if found is None:
        error = str(state.get("error") or "运行失败，未记录原因")
        return RunFailure([], None, error, *_classify(None, error))
    path, kind, error, failure = found
    return RunFailure(path, kind, error, *_classify(kind, error, failure))


# Runtime failure categories that a fresh model sample may fix.
_MODEL_OUTPUT_CATEGORIES = {"malformed_output"}
# Recorded failure categories that belong to the item and not to the world.
_BUSINESS_CATEGORIES = {"business", *_MODEL_OUTPUT_CATEGORIES}


def _classify(
    kind: str | None, error: str, failure: Mapping[str, Any] | None = None
) -> tuple[str, bool]:
    if _CANCELLED.search(error):
        return "cancelled", False
    if isinstance(failure, Mapping) and isinstance(failure.get("retryable"), bool):
        category = str(failure.get("category") or "")
        if category == "cancelled":
            return "cancelled", False
        if category == "business":
            return "business", False
        if not failure["retryable"]:
            return "provider", False
        if category in _MODEL_OUTPUT_CATEGORIES:
            return "model", True
        return "temporary", True
    if _STOPPED.search(error):
        return "stopped", False
    if _OVER_BUDGET.search(error):
        return "program", False
    if _TEMPORARY.search(error):
        return "temporary", True
    if kind == "invoke_agent":
        return "model", True
    return "program", False


def _deepest(
    plan: ResolvedPlan,
    state: Mapping[str, Any],
    path: list[str],
    bundle: Mapping[str, ResolvedPlan],
) -> tuple[list[str], str | None, str, Mapping[str, Any] | None] | None:
    """``bundle`` holds every child plan of the Run: a nested plan does not
    carry the plans of its own children."""

    actions = {action.id: action for action in plan.actions}
    for action_id, record in (state.get("actions") or {}).items():
        if not isinstance(record, Mapping) or record.get("status") != "failed":
            continue
        action = actions.get(action_id)
        kind = getattr(getattr(action, "kind", None), "value", None)
        here = [*path, action_id]
        workflow = getattr(action, "workflow", "") if action is not None else ""
        child_plan = plan.subworkflow_plans.get(workflow) or bundle.get(workflow)
        if child_plan is not None:
            children: list[tuple[str, Mapping[str, Any]]] = []
            sub = (state.get("subworkflow_states") or {}).get(action_id)
            if isinstance(sub, Mapping):
                children.append(("", sub))
            items = dict((state.get("map_states") or {}).get(action_id) or {})
            stopped_at = (record.get("failure") or {}).get("item")
            if stopped_at in items:
                # A Map stopped by one item may also hold failed items it
                # recorded and went past; the one that stopped it comes first.
                items = {stopped_at: items[stopped_at], **items}
            for key, item in items.items():
                if isinstance(item, Mapping):
                    children.append((f"[{key}]", item))
            for suffix, child in children:
                if child.get("status") != "failed":
                    continue
                deeper = _deepest(child_plan, child, [*here[:-1], action_id + suffix], bundle)
                if deeper is not None:
                    return deeper
        if kind == "parallel":
            # Branches run actions of this same plan from their own start.
            branches = (state.get("parallel_states") or {}).get(action_id) or {}
            for branch_id, branch in branches.items():
                if not isinstance(branch, Mapping) or branch.get("status") != "failed":
                    continue
                deeper = _deepest(plan, branch, [*path, f"{action_id}[{branch_id}]"], bundle)
                if deeper is not None:
                    return deeper
        failure = record.get("failure")
        return (
            here,
            kind,
            str(record.get("error") or ""),
            failure if isinstance(failure, Mapping) else None,
        )
    return None


def failure_kind(
    action_kind: str | None, error: str, failure: Mapping[str, Any] | None
) -> FailureKind:
    """Classify one recorded failure (see ``FailureKind``).

    A recorded verdict decides when there is one.  Without one, only an
    Agent's error text is read (the runtime writes it); a Tool's text is
    its own and may name anything, so a Tool failure without a verdict is a
    program failure.
    """

    if isinstance(failure, Mapping) and isinstance(failure.get("retryable"), bool):
        if str(failure.get("category") or "") in _BUSINESS_CATEGORIES:
            return FailureKind.BUSINESS
        return FailureKind.INFRASTRUCTURE
    if _CANCELLED.search(error) or _STOPPED.search(error):
        return FailureKind.INFRASTRUCTURE
    if action_kind == "invoke_agent":
        if _OVER_BUDGET.search(error):
            return FailureKind.PROGRAM
        if _TEMPORARY.search(error):
            return FailureKind.INFRASTRUCTURE
        return FailureKind.BUSINESS
    return FailureKind.PROGRAM


def workflow_failure(
    plan: ResolvedPlan,
    state: Mapping[str, Any],
    bundle: Mapping[str, ResolvedPlan] | None = None,
) -> tuple[FailureKind, dict[str, Any] | None]:
    """Classify the deepest failed action of a failed (child) workflow, and
    return the verdict recorded on it, if any."""

    found = _deepest(plan, state, [], bundle or plan.subworkflow_plans)
    if found is None:
        return failure_kind(None, str(state.get("error") or ""), None), None
    _path, kind, error, failure = found
    return failure_kind(kind, error, failure), dict(failure) if failure else None


# Exception type names of HTTP and SDK clients that report the outside world.
_INFRASTRUCTURE_TYPE_WORDS = ("timeout", "connect", "network", "remoteprotocol", "transport")


def infrastructure_failure(exc: BaseException) -> dict[str, Any] | None:
    """The verdict for an exception that is the outside world's, if it is one.

    Only structured signals count: the exception's type (or the type of an
    exception it was raised from) and an HTTP status it carries.  The
    message is not read, because a step's message may quote any data.
    """

    seen: set[int] = set()
    current: BaseException | None = exc
    while current is not None and id(current) not in seen and len(seen) < 8:
        seen.add(id(current))
        if isinstance(current, TimeoutError):
            return {"category": "timeout", "retryable": True}
        if isinstance(current, ConnectionError):
            return {"category": "connection", "retryable": True}
        code = _status_code(current)
        if code == 429:
            return {"category": "rate_limit", "retryable": True}
        if code in {408, 425}:
            return {"category": "timeout", "retryable": True}
        if code is not None and 500 <= code <= 599:
            return {"category": "server", "retryable": True}
        if code in {401, 403}:
            return {"category": "authentication", "retryable": False}
        name = type(current).__name__.casefold()
        if "timeout" in name:
            return {"category": "timeout", "retryable": True}
        if any(word in name for word in _INFRASTRUCTURE_TYPE_WORDS):
            return {"category": "connection", "retryable": True}
        current = current.__cause__ or current.__context__
    return None


__all__ = [
    "BusinessError",
    "FailureKind",
    "RunFailure",
    "describe_failure",
    "failure_kind",
    "infrastructure_failure",
    "workflow_failure",
]
