"""Tests for manyselves.kernel.durable — pure stateless event-sourced kernel."""
from __future__ import annotations

import ast
import json
from pathlib import Path

import pytest

from manyselves.kernel.conversations import (
    ConversationKey,
    ConversationMode,
    ConversationRecord,
)
from manyselves.kernel.durable import (
    ConversationOpened,
    EmitEvent,
    InputProvided,
    InputRequested,
    NotifySettled,
    OutputPublished,
    PublishedOutput,
    RunCancelled,
    RunCompleted,
    RunFailed,
    RunStarted,
    RunState,
    RunStatus,
    StepCompleted,
    StepStarted,
    StepStatus,
    StorePut,
    SuspendForInput,
    WaitingInputRecord,
    gather_by_key,
    reduce_run_event,
    replay_events,
)

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

DURABLE_SRC = (
    Path(__file__).parent.parent.parent / "manyselves" / "kernel" / "durable.py"
)

FORBIDDEN_IMPORTS = {
    "os",
    "pathlib",
    "asyncio",
    "time",
    "datetime",
    "random",
    "uuid",
    "subprocess",
    "httpx",
    "manyselves.runtime",
    "manyselves.capabilities",
    "manyselves.webapi",
    "manyselves.application",
    "manyselves.packkit",
}


def _make_initial() -> RunState:
    return RunState.initial("run-1", "wf-diagnose", {"patient": "P001"})


def _started(state: RunState) -> RunState:
    s, _ = reduce_run_event(state, RunStarted(input_values={"patient": "P001"}))
    return s


# ---------------------------------------------------------------------------
# 1. Purity: AST import check
# ---------------------------------------------------------------------------


def test_no_forbidden_imports_in_durable_py() -> None:
    tree = ast.parse(DURABLE_SRC.read_text(encoding="utf-8"))
    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imported.add(alias.name)
        elif isinstance(node, ast.ImportFrom):
            if node.module:
                imported.add(node.module)
    for forbidden in FORBIDDEN_IMPORTS:
        matches = {m for m in imported if m == forbidden or m.startswith(forbidden + ".")}
        assert not matches, f"Forbidden import in durable.py: {matches}"


# ---------------------------------------------------------------------------
# 2. Immutability: reduce_run_event never mutates input state
# ---------------------------------------------------------------------------


def test_reduce_does_not_mutate_input_state() -> None:
    state = _make_initial()
    original_json = state.model_dump_json()

    reduce_run_event(state, RunStarted(input_values={"x": 1}))

    assert state.model_dump_json() == original_json, "input state was mutated"


def test_step_events_do_not_mutate_state() -> None:
    state = _started(_make_initial())
    original_json = state.model_dump_json()

    reduce_run_event(
        state,
        StepStarted(step_key="s1", step_kind="step", name="Step One"),
    )

    assert state.model_dump_json() == original_json


# ---------------------------------------------------------------------------
# 3. Deterministic replay
# ---------------------------------------------------------------------------


def test_replay_is_deterministic() -> None:
    events = [
        RunStarted(input_values={"patient": "P001"}),
        StepStarted(step_key="diag", step_kind="step", name="Diagnose"),
        StepCompleted(step_key="diag", step_kind="step", name="Diagnose", value={"ok": True}),
        RunCompleted(result="done"),
    ]
    initial = _make_initial()
    s1 = replay_events(initial, events)
    s2 = replay_events(initial, events)

    assert s1.model_dump(mode="json") == s2.model_dump(mode="json")
    assert s1.status is RunStatus.COMPLETED
    assert s1.result == "done"


# ---------------------------------------------------------------------------
# 4. Step memoization & digest invalidation
# ---------------------------------------------------------------------------


def test_completed_value_hit() -> None:
    state = _started(_make_initial())
    state, _ = reduce_run_event(
        state,
        StepCompleted(
            step_key="s1",
            step_kind="step",
            name="S",
            value=42,
            code_digest="abc",
        ),
    )
    ok, val = state.completed_value("s1")
    assert ok and val == 42


def test_completed_value_digest_match() -> None:
    state = _started(_make_initial())
    state, _ = reduce_run_event(
        state,
        StepCompleted(step_key="s1", step_kind="step", name="S", value=7, code_digest="v1"),
    )
    ok, val = state.completed_value("s1", expected_digest="v1")
    assert ok and val == 7


def test_completed_value_digest_mismatch() -> None:
    state = _started(_make_initial())
    state, _ = reduce_run_event(
        state,
        StepCompleted(step_key="s1", step_kind="step", name="S", value=7, code_digest="v1"),
    )
    ok, _ = state.completed_value("s1", expected_digest="v2")
    assert not ok


def test_completed_value_missing_step() -> None:
    state = _started(_make_initial())
    ok, _ = state.completed_value("nonexistent")
    assert not ok


def test_completed_value_no_digest_on_record_always_passes() -> None:
    state = _started(_make_initial())
    state, _ = reduce_run_event(
        state,
        StepCompleted(step_key="s1", step_kind="step", name="S", value=99),
    )
    ok, val = state.completed_value("s1", expected_digest="anything")
    assert ok and val == 99


# ---------------------------------------------------------------------------
# 5. WAITING_INPUT flow
# ---------------------------------------------------------------------------


def test_waiting_input_suspend_and_resume() -> None:
    state = _started(_make_initial())

    # Start a wait_input step
    state, _ = reduce_run_event(
        state,
        StepStarted(step_key="ask-name", step_kind="wait_input", name="Ask Name"),
    )

    waiting = WaitingInputRecord(input_id="inp-1", step_key="ask-name", prompt="Your name?")
    state, effects = reduce_run_event(state, InputRequested(waiting=waiting))
    assert state.status is RunStatus.WAITING_INPUT
    assert state.waiting_input is not None
    assert any(isinstance(e, SuspendForInput) for e in effects)

    # Reject wrong input_id
    with pytest.raises(ValueError, match="mismatch"):
        reduce_run_event(state, InputProvided(input_id="wrong", step_key="ask-name", value="Alice"))

    # Accept correct input
    state, _ = reduce_run_event(
        state,
        InputProvided(input_id="inp-1", step_key="ask-name", value="Alice"),
    )
    assert state.status is RunStatus.RUNNING
    assert state.waiting_input is None
    assert state.provided_inputs["ask-name"] == "Alice"
    assert state.steps["ask-name"].status is StepStatus.COMPLETED

    # Complete run
    state, effects = reduce_run_event(state, RunCompleted(result="Alice"))
    assert state.status is RunStatus.COMPLETED
    assert any(isinstance(e, NotifySettled) for e in effects)


def test_input_provided_in_wrong_status_raises() -> None:
    state = _started(_make_initial())
    with pytest.raises(ValueError, match="status"):
        reduce_run_event(
            state,
            InputProvided(input_id="x", step_key="s", value="v"),
        )


# ---------------------------------------------------------------------------
# 6. ConversationOpened: idempotency and fork lineage
# ---------------------------------------------------------------------------


def _make_conv(cid: str, agent: str = "agent-a", forked_from: str | None = None) -> ConversationRecord:
    return ConversationRecord(
        conversation_id=cid,
        key=ConversationKey(agent_id=agent, value="topic", mode=ConversationMode.RUN),
        run_id="run-1",
        forked_from=forked_from,
    )


def test_conversation_opened_stores_record() -> None:
    state = _started(_make_initial())
    rec = _make_conv("conv-1")
    state, _ = reduce_run_event(state, ConversationOpened(record=rec))
    assert state.conversations["conv-1"] == rec


def test_conversation_opened_idempotent() -> None:
    state = _started(_make_initial())
    rec = _make_conv("conv-1")
    state, _ = reduce_run_event(state, ConversationOpened(record=rec))
    state, _ = reduce_run_event(state, ConversationOpened(record=rec))
    assert len(state.conversations) == 1


def test_conversation_conflict_raises() -> None:
    state = _started(_make_initial())
    rec1 = _make_conv("conv-1")
    rec2 = _make_conv("conv-1", agent="agent-b")
    state, _ = reduce_run_event(state, ConversationOpened(record=rec1))
    with pytest.raises(ValueError, match="Conflicting"):
        reduce_run_event(state, ConversationOpened(record=rec2))


def test_conversation_fork_lineage() -> None:
    state = _started(_make_initial())
    parent = _make_conv("conv-parent")
    child = _make_conv("conv-child", forked_from="conv-parent")
    state, _ = reduce_run_event(state, ConversationOpened(record=parent))
    state, _ = reduce_run_event(state, ConversationOpened(record=child))
    assert state.conversations["conv-child"].forked_from == "conv-parent"


# ---------------------------------------------------------------------------
# 7. Terminal events, StorePut, OutputPublished, gather_by_key
# ---------------------------------------------------------------------------


def test_run_cancelled() -> None:
    state = _started(_make_initial())
    state, effects = reduce_run_event(state, RunCancelled(reason="user abort"))
    assert state.status is RunStatus.CANCELLED
    assert state.current_step is None
    kinds = {type(e).__name__ for e in effects}
    assert "PersistState" in kinds
    assert "NotifySettled" in kinds
    settled = next(e for e in effects if isinstance(e, NotifySettled))
    assert settled.status is RunStatus.CANCELLED


def test_run_failed_records_error_and_step() -> None:
    state = _started(_make_initial())
    state, _ = reduce_run_event(
        state,
        StepStarted(step_key="bad-step", step_kind="step", name="Bad"),
    )
    state, effects = reduce_run_event(
        state,
        RunFailed(error="something broke", error_step="bad-step"),
    )
    assert state.status is RunStatus.FAILED
    assert state.error == "something broke"
    assert state.error_step == "bad-step"
    assert state.current_step is None
    emit = next(e for e in effects if isinstance(e, EmitEvent))
    assert emit.error == "something broke"


def test_store_put() -> None:
    state = _started(_make_initial())
    state, _ = reduce_run_event(state, StorePut(name="cache", value={"hits": 3}))
    assert state.store["cache"] == {"hits": 3}


def test_store_put_does_not_mutate_old_state() -> None:
    state = _started(_make_initial())
    old = state
    state, _ = reduce_run_event(state, StorePut(name="k", value=1))
    assert "k" not in old.store


def test_output_published() -> None:
    state = _started(_make_initial())
    out = PublishedOutput(name="report", contract="ReportContract", value={"score": 9})
    state, _ = reduce_run_event(state, OutputPublished(output=out))
    assert state.published["report"].value == {"score": 9}
    rt = state.to_runtime_dict()
    assert rt["published_results"]["report"] == {"score": 9}


def test_gather_by_key_basic() -> None:
    sources = {
        "reviewer-a": {"item-1": "good", "item-2": "ok"},
        "reviewer-b": {"item-1": "great"},
    }
    result = gather_by_key(sources)
    assert result["item-1"] == {"reviewer-a": "good", "reviewer-b": "great"}
    assert result["item-2"] == {"reviewer-a": "ok"}


def test_gather_by_key_none_source_treated_as_empty() -> None:
    sources = {"r-a": {"x": 1}, "r-b": None}
    result = gather_by_key(sources)
    assert result == {"x": {"r-a": 1}}


# ---------------------------------------------------------------------------
# 8. to_runtime_dict projection
# ---------------------------------------------------------------------------


def test_to_runtime_dict_shape() -> None:
    state = _started(_make_initial())
    state, _ = reduce_run_event(
        state,
        StepCompleted(step_key="s1", step_kind="step", name="S", value="out"),
    )
    d = state.to_runtime_dict()
    assert d["run_id"] == "run-1"
    assert d["workflow_id"] == "wf-diagnose"
    assert d["status"] == "running"
    assert d["next_action_id"] == d["current_step"]
    assert isinstance(d["steps"], dict)
    assert d["steps"]["s1"]["value"] == "out"
    assert json.dumps(d)  # must be JSON-serialisable


# ---------------------------------------------------------------------------
# 9. step_order reflects insertion order
# ---------------------------------------------------------------------------


def test_step_order_insertion() -> None:
    state = _started(_make_initial())
    for key in ("a", "b", "c"):
        state, _ = reduce_run_event(
            state,
            StepCompleted(step_key=key, step_kind="step", name=key, value=None),
        )
    assert state.step_order == ["a", "b", "c"]
