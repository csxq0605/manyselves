from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import asdict, dataclass
from typing import Any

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


class BusinessError(Exception):
    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.failure = {"category": "business", "retryable": False}


@dataclass(frozen=True)
class RunFailure:
    path: list[str]
    action_kind: str | None
    error: str
    category: str
    retryable: bool

    def to_json(self) -> dict[str, Any]:
        return asdict(self)


def describe_failure(plan: Any = None, state: Mapping[str, Any] | None = None) -> RunFailure | None:
    if state is None:
        state = plan
    if not isinstance(state, Mapping) or state.get("status") != "failed":
        return None
    steps = state.get("steps") or state.get("actions") or {}
    key = state.get("error_step") or state.get("error_action_id")
    if steps.get(key, {}).get("status") != "failed":
        order = state.get("step_order") or list(steps)
        failed = [k for k in reversed(order) if steps.get(k, {}).get("status") == "failed"]
        matching = [k for k in failed if steps[k].get("error") == state.get("error")]
        if matching or (failed and not key):
            key = (matching or failed)[0]
    step = steps.get(key, {})
    kind = step.get("kind")
    error = str(step.get("error") or state.get("error") or "运行失败，未记录原因")
    failure = step.get("failure") or (step.get("meta") or {}).get("failure") or state.get("failure")
    return RunFailure([key] if key else [], kind, error, *_classify(kind, error, failure))


def _classify(kind: str | None, error: str, failure: Mapping[str, Any] | None = None) -> tuple[str, bool]:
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
        if category == "malformed_output":
            return "model", True
        return "temporary", True
    if _STOPPED.search(error):
        return "stopped", False
    if _OVER_BUDGET.search(error):
        return "program", False
    if _TEMPORARY.search(error):
        return "temporary", True
    if kind in {"ask", "invoke_agent"}:
        return "model", True
    return "program", False
