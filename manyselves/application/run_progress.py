"""Project durable checkpoints and event timing into the public root/steps tree."""

from __future__ import annotations

import json
from collections import deque
from pathlib import Path
from typing import Any

from manyselves.runtime.run_failure import describe_failure

_EVENT_KINDS = {
    "workflow.started", "workflow.completed", "workflow.failed", "workflow.waiting",
    "workflow.cancelled", "input.provided", "agent.invoked", "tool.invoked",
    "map.item.completed", "map.item.failed", "output.published",
}
_PHASES = {"started": "running", "completed": "completed", "failed": "failed", "waiting": "waiting"}


def _stamp(path: Path) -> tuple[int, int] | None:
    try:
        stat = path.stat()
    except FileNotFoundError:
        return None
    return stat.st_mtime_ns, stat.st_size


class RunProgressReader:
    def __init__(self, workspace: Path) -> None:
        self._runs = Path(workspace) / "Work" / "runs"
        self._cache: dict[str, tuple[tuple[Any, ...], dict[str, Any]]] = {}

    def read(self, run_id: str) -> dict[str, Any]:
        directory = self._runs / run_id
        checkpoint = directory / "runtime-state.json"
        log = directory / "workflow-events.jsonl"
        stamp = (_stamp(checkpoint), _stamp(log))
        cached = self._cache.get(run_id)
        if cached and cached[0] == stamp:
            return cached[1]
        state = json.loads(checkpoint.read_text(encoding="utf-8"))
        workflow = state["workflow_id"]
        status = state["status"]
        if status == "waiting_input":
            status = "waiting"
        events, spans, observed = _history(log, run_id, workflow)
        root = _root(state, status, observed)
        view = {
            "run_id": run_id, "workflow_id": workflow, "status": status,
            "root": root, "events": events, "spans": spans,
        }
        self._cache[run_id] = stamp, view
        return view


def _root(state: dict[str, Any], status: str, observed: dict[str, str]) -> dict[str, Any]:
    records = state.get("steps", state.get("actions")) or {}
    current = state.get("current_step") or state.get("next_action_id")
    if status == "waiting":
        current = (state.get("waiting_input") or {}).get("step_key") or current
    failure = describe_failure(state)
    if failure and failure.path:
        current = failure.path[-1]
    order = dict.fromkeys(state.get("step_order") or observed)
    order.update(dict.fromkeys(records))
    order.update(dict.fromkeys(observed))
    if current:
        order[current] = None
    steps = []
    for key in order:
        record = records.get(key) or {}
        kind = record.get("kind") or ("wait_input" if current == key and status == "waiting" else "step")
        phase = record.get("status") or observed.get(key, "pending")
        if current == key and phase != "completed":
            phase = status
        steps.append({"id": key, "kind": kind, "status": phase})
    if not current and status in {"failed", "running"}:
        current = next((row["id"] for row in reversed(steps) if row["status"] == status), None)
    return {
        "workflow_id": state["workflow_id"], "status": status,
        "current": current, "steps": steps, "detail": None,
    }


def _history(path: Path, run_id: str, workflow: str):
    recent: deque[dict[str, Any]] = deque(maxlen=40)
    spans: dict[str, dict[str, str | None]] = {}
    observed: dict[str, str] = {}
    try:
        stream = path.open(encoding="utf-8", errors="replace")
    except FileNotFoundError:
        return [], spans, observed
    with stream:
        for line in stream:
            try:
                event = json.loads(line)
            except ValueError:
                continue
            if not isinstance(event, dict) or event.get("run_id") != run_id:
                continue
            kind = str(event.get("kind") or "")
            family, _, phase = kind.partition(".")
            owner = event.get("workflow_id") or workflow
            key = event.get("action_id") or event.get("step_key")
            ts = event.get("ts")
            if family in {"step", "action"} and phase in _PHASES:
                if key and owner == workflow:
                    observed[key] = _PHASES[phase]
                if key and ts and phase != "waiting":
                    span = spans.setdefault(f"{owner}/{key}", {"start": None, "end": None})
                    if phase == "started":
                        span["start"] = min(span["start"] or ts, ts)
                        span["end"] = None
                    else:
                        span["end"] = max(span["end"] or ts, ts)
            elif kind not in _EVENT_KINDS:
                continue
            data = event["data"] if isinstance(event.get("data"), dict) else {}
            error = event.get("error") or data.get("error")
            recent.appendleft({
                "kind": kind, "workflow_id": owner, "action_id": key, "ts": ts,
                "error": str(error)[:400] if error else None,
                "key": data.get("key"), "agent_id": data.get("agent_id"),
                "tool_id": data.get("tool_id"), "reused": data.get("reused"),
            })
    return list(recent), spans, observed
