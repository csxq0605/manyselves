"""The progress view reads where a Run is from its persisted state tree."""

from __future__ import annotations

import json
from pathlib import Path

from manyselves.application.run_progress import RunProgressReader


def _write(tmp_path: Path, state: dict, events: list[dict] | None = None) -> RunProgressReader:
    run_dir = tmp_path / "Work" / "runs" / "run-1"
    run_dir.mkdir(parents=True)
    (run_dir / "runtime-state.json").write_text(json.dumps(state), encoding="utf-8")
    if events is not None:
        (run_dir / "workflow-events.jsonl").write_text(
            "".join(json.dumps(event) + "\n" for event in events), encoding="utf-8"
        )
    return RunProgressReader(tmp_path)


def test_map_shows_scoped_items_in_checkpoint_order(tmp_path: Path) -> None:
    reader = _write(tmp_path, {
        "run_id": "run-1", "workflow_id": "root", "status": "running",
        "current_step": "fan:G2/write",
        "step_order": ["fan:G1", "fan:G2/write", "fan:G3/write"],
        "steps": {
            "fan:G3/write": {"kind": "ask", "status": "running"},
            "fan:G1": {"kind": "map", "status": "completed"},
            "fan:G2/write": {"kind": "ask", "status": "running"},
        },
    })
    root = reader.read("run-1")["root"]
    assert root["current"] == "fan:G2/write"
    assert root["steps"] == [
        {"id": "fan:G1", "kind": "map", "status": "completed"},
        {"id": "fan:G2/write", "kind": "ask", "status": "running"},
        {"id": "fan:G3/write", "kind": "ask", "status": "running"},
    ]


def test_parallel_branches_report_their_own_steps(tmp_path: Path) -> None:
    reader = _write(tmp_path, {
        "run_id": "run-1", "workflow_id": "root", "status": "waiting_input",
        "steps": {"a/write": {"kind": "ask", "status": "completed"}},
        "waiting_input": {"step_key": "b/approve"},
    })
    root = reader.read("run-1")["root"]
    assert root["status"] == "waiting"
    assert root["current"] == "b/approve"
    assert root["steps"] == [
        {"id": "a/write", "kind": "ask", "status": "completed"},
        {"id": "b/approve", "kind": "wait_input", "status": "waiting"},
    ]


def test_a_failed_run_shows_where_it_stopped_and_the_newest_events_first(
    tmp_path: Path,
) -> None:
    reader = _write(
        tmp_path,
        {
            "run_id": "run-1",
            "workflow_id": "root",
            "status": "failed",
            "current_step": "compose",
            "steps": {
                "prep": {"status": "completed"},
                "fan": {"status": "completed"},
                "step-a": {"status": "completed"},
                "compose": {"status": "failed", "error": "boom"},
            },
        },
        events=[
            {"kind": "step.started", "run_id": "run-1", "workflow_id": "root",
             "action_id": "compose", "data": {}},
            {"kind": "map.item.completed", "run_id": "run-1", "workflow_id": "root",
             "action_id": "fan", "data": {"key": "G1"}, "ts": "2026-10-23T14:00:00+00:00"},
            {"kind": "step.failed", "run_id": "run-1", "workflow_id": "root",
             "action_id": "compose", "error": "boom", "data": {}},
            {"kind": "workflow.failed", "run_id": "other", "workflow_id": "root", "data": {}},
        ],
    )

    view = reader.read("run-1")
    statuses = {s["id"]: s["status"] for s in view["root"]["steps"]}
    assert statuses["compose"] == "failed"
    assert statuses["step-a"] == "completed"
    assert [(e["kind"], e["key"]) for e in view["events"]] == [
        ("step.failed", None),
        ("map.item.completed", "G1"),
        ("step.started", None),
    ]
    assert view["events"][0]["error"] == "boom"


def test_reading_is_cached_until_the_state_file_changes(tmp_path: Path) -> None:
    state = {"run_id": "run-1", "workflow_id": "root", "status": "running",
             "current_step": "prep", "steps": {}}
    reader = _write(tmp_path, state)
    first = reader.read("run-1")
    assert reader.read("run-1") is first
    path = tmp_path / "Work" / "runs" / "run-1" / "runtime-state.json"
    path.write_text(json.dumps({**state, "status": "completed"}) + " ", encoding="utf-8")
    assert reader.read("run-1")["status"] == "completed"


def test_workflow_agents_count_as_busy_until_they_go_idle() -> None:
    from manyselves.application.runtime_state import RuntimeStateProjection
    from manyselves.interfaces.types import AgentStatus, StatusChange

    projection = RuntimeStateProjection()
    writer = "distribution-reporting:full-report-1:report-consultant:writer:2.4#1"
    projection.observe(StatusChange(agent_type=writer, status=AgentStatus.THINKING))
    projection.observe(StatusChange(agent_type="main", status=AgentStatus.THINKING))

    assert projection.busy_agents(known={"main": "idle"}) == {writer: "thinking"}

    projection.observe(StatusChange(agent_type=writer, status=AgentStatus.IDLE))
    assert projection.busy_agents(known={"main": "idle"}) == {}
    assert projection.busy_agents(known=(), stale_after_seconds=-1) == {}


def test_spans_time_each_step_from_its_first_start_to_its_last_finish(tmp_path: Path) -> None:
    def event(kind: str, action: str, ts: str | None) -> dict:
        row = {"kind": kind, "run_id": "run-1", "workflow_id": "root", "action_id": action, "data": {}}
        if ts:
            row["ts"] = ts
        return row

    reader = _write(
        tmp_path,
        {"run_id": "run-1", "workflow_id": "root", "status": "running",
         "current_step": "fan", "steps": {}},
        events=[
            event("step.started", "prep", None),
            event("step.started", "fan", "2026-10-23T14:00:00+00:00"),
            event("step.started", "fan", "2026-10-23T14:00:05+00:00"),
            event("step.completed", "fan", "2026-10-23T14:01:00+00:00"),
            event("step.completed", "fan", "2026-10-23T14:00:30+00:00"),
        ],
    )

    spans = reader.read("run-1")["spans"]
    assert spans == {
        "root/fan": {"start": "2026-10-23T14:00:00+00:00", "end": "2026-10-23T14:01:00+00:00"}
    }
