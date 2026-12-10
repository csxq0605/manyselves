"""Map, keyed record and conversation fork primitives on the generic Runtime."""

import asyncio
import time
from pathlib import Path
from typing import Any

import pytest

from manyselves.kernel.contracts import ContractValidationError, build_contract_adapter
from manyselves.kernel.definitions import (
    AgentDefinition,
    ContractDefinition,
    DefinitionRegistry,
    InteractionDefinition,
    ToolDefinition,
    WorkflowDefinition,
)
from manyselves.kernel.executors import RuntimeContext, build_builtin_executor_registry
from manyselves.kernel.workflow import (
    CompilerError,
    WorkflowCompiler,
    WorkflowInputError,
    WorkflowState,
    WorkflowStatus,
    resume_waiting_input,
)
from manyselves.runtime.state_store import FileWorkflowStateStore
from manyselves.runtime.workflow_host import (
    InMemoryWorkflowEventSink,
    WorkflowRuntimeHost,
)


def _registry() -> tuple[DefinitionRegistry, dict[str, Any]]:
    registry = DefinitionRegistry()
    value = ContractDefinition(
        id="value",
        version="1.0.0",
        description="Any JSON value",
        adapter="json_schema",
        schema={},
    )
    record = ContractDefinition(
        id="record",
        version="1.0.0",
        description="One object record with an id",
        adapter="json_schema",
        schema={
            "type": "object",
            "required": ["id"],
            "properties": {"id": {"type": "string"}},
        },
    )
    registry.register(value)
    registry.register(record)
    registry.register(
        ToolDefinition(
            id="score",
            version="1.0.0",
            description="Score one item",
            implementation="fixture:score",
            input_contract="value",
            output_contract="value",
        )
    )
    registry.register(
        AgentDefinition(
            id="reader",
            version="1.0.0",
            description="Neutral reader",
            instructions="Read.",
        )
    )
    contracts = {
        contract.id: build_contract_adapter(contract) for contract in (value, record)
    }
    return registry, contracts


def _item_workflow() -> WorkflowDefinition:
    return WorkflowDefinition(
        id="score-item",
        version="1.0.0",
        description="Score one item",
        state={"item": None, "item_key": None, "factor": None},
        actions=[
            {
                "id": "score",
                "kind": "invoke_tool",
                "tool": "score",
                "input_variables": {
                    "item": "item",
                    "key": "item_key",
                    "factor": "factor",
                },
                "output_variable": "scored",
            },
            {"id": "finish", "kind": "end_workflow", "output_variable": "scored"},
        ],
    )


def _map_parent(**map_overrides: Any) -> WorkflowDefinition:
    map_action = {
        "id": "score-all",
        "kind": "map",
        "items_variable": "items",
        "key_field": "id",
        "where": [{"field": "skip", "operator": "falsy"}],
        "workflow": "score-item",
        "key_input_variable": "item_key",
        "input_variables": {"factor": "factor"},
        "output_variable": "scores",
        "max_concurrency": 2,
    }
    map_action.update(map_overrides)
    return WorkflowDefinition(
        id="score-parent",
        version="1.0.0",
        description="Map over items",
        state={
            "factor": 10,
            "items": [
                {"id": "a", "n": 1},
                {"id": "b", "n": 2, "skip": True},
                {"id": "c", "n": 3},
            ],
        },
        actions=[
            map_action,
            {"id": "finish", "kind": "end_workflow", "output_variable": "scores"},
        ],
    )


def _compile(registry: DefinitionRegistry, workflow: WorkflowDefinition):
    registry.register(workflow)
    return WorkflowCompiler(build_builtin_executor_registry()).compile(workflow, registry)


def _host(tmp_path: Path) -> tuple[WorkflowRuntimeHost, FileWorkflowStateStore]:
    store = FileWorkflowStateStore(tmp_path)
    return (
        WorkflowRuntimeHost(
            build_builtin_executor_registry(),
            store,
            InMemoryWorkflowEventSink(),
        ),
        store,
    )


@pytest.mark.asyncio
async def test_map_runs_one_child_per_selected_item_keyed_by_field(
    tmp_path: Path,
) -> None:
    registry, contracts = _registry()
    registry.register(_item_workflow())
    plan = _compile(registry, _map_parent())
    calls: list[str] = []

    def score(arguments: dict[str, Any]) -> dict[str, Any]:
        calls.append(arguments["key"])
        return {"total": arguments["item"]["n"] * arguments["factor"]}

    host, _store = _host(tmp_path)
    completed = await host.execute(
        plan,
        WorkflowState.for_plan("map-run", plan),
        RuntimeContext(tools={"score": score}, contracts=contracts, definitions=registry),
    )

    assert completed.status is WorkflowStatus.COMPLETED
    assert completed.outputs["result"] == {"a": {"total": 10}, "c": {"total": 30}}
    assert sorted(calls) == ["a", "c"]
    assert completed.map_states == {}



@pytest.mark.asyncio
async def test_map_routes_waiting_inputs_after_restart_without_repeating_siblings(tmp_path):
    registry, contracts = _registry()
    registry.register(InteractionDefinition(
        id="clarify", version="1", description="Supply item evidence",
        title="Item evidence", input_contract="record",
    ))
    child = _item_workflow()
    child.interactions = ["clarify"]
    child.actions[1:1] = [
        {"id": "needs-evidence", "kind": "if",
         "condition": {"variable": "item_key", "operator": "eq", "value": "ready"},
         "then": "finish", "otherwise": "ask"},
        {"id": "ask", "kind": "request_input", "interaction": "clarify", "output_variable": "evidence"},
        {"id": "use-evidence", "kind": "end_workflow", "output_variable": "evidence"},
    ]
    registry.register(child)
    parent = _map_parent(errors_variable="errors", lead_seconds=1)
    parent.state["items"] = [{"id": key} for key in ("room/a", "bad", "ready", "room:b")]
    # Exercise routing through a subworkflow before reaching the Map.
    map_plan = _compile(registry, parent)
    plan = _compile(registry, WorkflowDefinition(
        id="outer", version="1", description="Nested map", state={"factor": 10},
        actions=[
            {"id": "batch", "kind": "subworkflow", "workflow": map_plan.workflow_id,
             "input_variables": {"factor": "factor"}, "output_variable": "results"},
            {"id": "end", "kind": "end_workflow", "output_variable": "results"},
        ],
    ))
    calls = []

    def score(arguments):
        key = arguments["key"]
        calls.append(key)
        if key == "bad":
            raise ValueError("unreadable")
        return {"id": key}

    context = RuntimeContext(tools={"score": score}, contracts=contracts, definitions=registry)
    host, store = _host(tmp_path)
    run_id = "evidence-run"
    await host.execute(plan, WorkflowState.for_plan(run_id, plan), context)
    previous_id = None
    for key in ("room/a", "room:b"):
        host, store = _host(tmp_path)
        state = store.load(run_id)
        assert state.status is WorkflowStatus.WAITING
        waiting = state.waiting_input
        assert waiting["path"] == [
            {"kind": "subworkflow", "action_id": "batch", "workflow_id": "score-parent"},
            {"kind": "map", "action_id": "score-all", "item_key": key},
        ]
        if previous_id:
            with pytest.raises(WorkflowInputError, match="waiting for input"):
                resume_waiting_input(plan, state, input_id=previous_id, values={}, contracts={})
        previous_id = waiting["input_id"]
        with pytest.raises(ContractValidationError):
            resume_waiting_input(plan, state, input_id=previous_id, values={}, contracts={})
        assert store.load(run_id) == state
        resumed = resume_waiting_input(
            plan, state, input_id=previous_id, values={"id": "reply-" + key}, contracts={},
        )
        await host.execute(plan, resumed, context)

    completed = store.load(run_id)
    assert completed.status is WorkflowStatus.COMPLETED
    assert completed.outputs["result"] == {
        "room/a": {"id": "reply-room/a"}, "ready": {"id": "ready"},
        "room:b": {"id": "reply-room:b"},
    }
    assert sorted(calls) == ["bad", "ready", "room/a", "room:b"]


@pytest.mark.asyncio
async def test_map_lead_item_starts_before_the_others(tmp_path: Path) -> None:
    registry, contracts = _registry()
    registry.register(_item_workflow())
    plan = _compile(registry, _map_parent(lead_seconds=60))
    started: dict[str, float] = {}
    finished: dict[str, float] = {}

    def score(arguments: dict[str, Any]) -> dict[str, Any]:
        started[arguments["key"]] = time.monotonic()
        finished[arguments["key"]] = time.monotonic()
        return {"total": arguments["item"]["n"]}

    host, _store = _host(tmp_path)
    completed = await host.execute(
        plan,
        WorkflowState.for_plan("map-lead", plan),
        RuntimeContext(tools={"score": score}, contracts=contracts, definitions=registry),
    )

    assert completed.status is WorkflowStatus.COMPLETED
    # The second item waited for the lead, which finished well within its head start.
    assert started["c"] >= finished["a"]
    assert started["c"] - started["a"] < 30


@pytest.mark.asyncio
async def test_map_others_start_after_the_leads_first_response(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import asyncio

    from manyselves.runtime import workflow_host
    from manyselves.runtime.prefix_lead import notify_first_response

    monkeypatch.setattr(workflow_host, "LEAD_CACHE_SETTLE_SECONDS", 0.2)
    registry, contracts = _registry()
    registry.register(_item_workflow())
    plan = _compile(registry, _map_parent(lead_seconds=60))
    marks: dict[str, float] = {}

    async def score(arguments: dict[str, Any]) -> dict[str, Any]:
        key = arguments["key"]
        marks[f"{key}-start"] = time.monotonic()
        if key == "a":
            await asyncio.sleep(0.3)  # the provider reads the prompt
            marks["a-first"] = time.monotonic()
            notify_first_response()
            await asyncio.sleep(2.0)  # the lead keeps answering
        marks[f"{key}-end"] = time.monotonic()
        return {"total": arguments["item"]["n"]}

    host, _store = _host(tmp_path)
    completed = await host.execute(
        plan,
        WorkflowState.for_plan("map-lead-first", plan),
        RuntimeContext(tools={"score": score}, contracts=contracts, definitions=registry),
    )

    assert completed.status is WorkflowStatus.COMPLETED
    # c started after the lead's first response plus the settle time, and
    # long before the lead finished.
    assert marks["c-start"] - marks["a-first"] >= 0.2
    assert marks["c-start"] < marks["a-end"] - 1.0


@pytest.mark.asyncio
async def test_map_multiple_followers_start_with_increasing_stagger(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Second follower starts at least LEAD_FOLLOWER_STAGGER_SECONDS after the first follower."""
    from manyselves.runtime import workflow_host
    from manyselves.runtime.prefix_lead import notify_first_response

    monkeypatch.setattr(workflow_host, "LEAD_CACHE_SETTLE_SECONDS", 0.0)
    monkeypatch.setattr(workflow_host, "LEAD_FOLLOWER_STAGGER_SECONDS", 0.1)
    monkeypatch.setattr(workflow_host, "LEAD_FOLLOWER_STAGGER_CAP_SECONDS", 2.0)

    registry, contracts = _registry()
    registry.register(_item_workflow())
    parent = _map_parent(lead_seconds=60, max_concurrency=4)
    parent.state["items"] = [
        {"id": "a", "n": 1},
        {"id": "c", "n": 3},
        {"id": "d", "n": 4},
    ]
    plan = _compile(registry, parent)
    marks: dict[str, float] = {}

    async def score(arguments: dict[str, Any]) -> dict[str, Any]:
        key = arguments["key"]
        marks[f"{key}-start"] = time.monotonic()
        if key == "a":
            await asyncio.sleep(0.15)  # real lead: elapsed >= LEAD_FOLLOWER_STAGGER_SECONDS
            notify_first_response()
        return {"total": arguments["item"]["n"]}

    host, _store = _host(tmp_path)
    completed = await host.execute(
        plan,
        WorkflowState.for_plan("map-stagger", plan),
        RuntimeContext(tools={"score": score}, contracts=contracts, definitions=registry),
    )

    assert completed.status is WorkflowStatus.COMPLETED
    # c is follower-0 (index 0): no extra stagger; d is follower-1 (index 1): +0.1 s
    assert marks["d-start"] >= marks["c-start"] + 0.08


@pytest.mark.asyncio
async def test_map_instant_lead_skips_follower_stagger(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Followers do not stagger when the lead responds instantly (scripted tests)."""
    from manyselves.runtime import workflow_host
    from manyselves.runtime.prefix_lead import notify_first_response

    monkeypatch.setattr(workflow_host, "LEAD_CACHE_SETTLE_SECONDS", 0.0)
    monkeypatch.setattr(workflow_host, "LEAD_FOLLOWER_STAGGER_SECONDS", 0.1)
    monkeypatch.setattr(workflow_host, "LEAD_FOLLOWER_STAGGER_CAP_SECONDS", 2.0)

    registry, contracts = _registry()
    registry.register(_item_workflow())
    parent = _map_parent(lead_seconds=60, max_concurrency=4)
    parent.state["items"] = [
        {"id": "a", "n": 1},
        {"id": "c", "n": 3},
        {"id": "d", "n": 4},
    ]
    plan = _compile(registry, parent)
    marks: dict[str, float] = {}

    async def score(arguments: dict[str, Any]) -> dict[str, Any]:
        key = arguments["key"]
        marks[f"{key}-start"] = time.monotonic()
        if key == "a":
            notify_first_response()  # instant — no sleep
        return {"total": arguments["item"]["n"]}

    host, _store = _host(tmp_path)
    completed = await host.execute(
        plan,
        WorkflowState.for_plan("map-instant-lead", plan),
        RuntimeContext(tools={"score": score}, contracts=contracts, definitions=registry),
    )

    assert completed.status is WorkflowStatus.COMPLETED
    # Instant lead: stagger is skipped — d–c gap must be well under 0.1 s
    assert marks["d-start"] - marks["c-start"] < 0.05


@pytest.mark.asyncio
async def test_map_records_item_errors_and_completes_other_items(
    tmp_path: Path,
) -> None:
    registry, contracts = _registry()
    registry.register(_item_workflow())
    plan = _compile(registry, _map_parent(errors_variable="score_errors"))

    def score(arguments: dict[str, Any]) -> dict[str, Any]:
        if arguments["key"] == "a":
            raise RuntimeError("item a is unreadable")
        return {"total": arguments["item"]["n"]}

    host, _store = _host(tmp_path)
    completed = await host.execute(
        plan,
        WorkflowState.for_plan("map-errors", plan),
        RuntimeContext(tools={"score": score}, contracts=contracts, definitions=registry),
    )

    assert completed.outputs["result"] == {"c": {"total": 3}}
    assert list(completed.variables["score_errors"]) == ["a"]
    assert "item a is unreadable" in completed.variables["score_errors"]["a"]


@pytest.mark.asyncio
async def test_map_same_run_resume_reuses_completed_items(tmp_path: Path) -> None:
    registry, contracts = _registry()
    registry.register(_item_workflow())
    plan = _compile(registry, _map_parent(max_concurrency=1))
    calls: dict[str, int] = {"a": 0, "c": 0}

    def score(arguments: dict[str, Any]) -> dict[str, Any]:
        key = arguments["key"]
        calls[key] += 1
        if key == "c" and calls[key] == 1:
            raise RuntimeError("injected item failure")
        return {"total": arguments["item"]["n"]}

    host, store = _host(tmp_path)
    context = RuntimeContext(
        tools={"score": score},
        contracts=contracts,
        definitions=registry,
    )
    with pytest.raises(RuntimeError, match="injected item failure"):
        await host.execute(plan, WorkflowState.for_plan("map-resume", plan), context)

    failed = store.load("map-resume")
    assert failed.map_states["score-all"]["a"]["status"] == "completed"
    assert failed.map_states["score-all"]["c"]["status"] == "failed"

    completed = await host.execute(plan, failed, context)

    assert completed.outputs["result"] == {"a": {"total": 1}, "c": {"total": 3}}
    assert calls == {"a": 1, "c": 2}


@pytest.mark.asyncio
async def test_map_user_cancel_keeps_completed_items_for_resume(tmp_path: Path) -> None:
    from manyselves.runtime.workflow_host import RUN_CANCEL_REQUESTED

    registry, contracts = _registry()
    registry.register(_item_workflow())
    plan = _compile(registry, _map_parent(max_concurrency=1))
    calls: dict[str, int] = {"a": 0, "c": 0}
    entered = asyncio.Event()

    async def score(arguments: dict[str, Any]) -> dict[str, Any]:
        key = arguments["key"]
        calls[key] += 1
        if key == "c" and calls[key] == 1:
            entered.set()
            await asyncio.Event().wait()
        return {"total": arguments["item"]["n"]}

    host, store = _host(tmp_path)
    context = RuntimeContext(tools={"score": score}, contracts=contracts, definitions=registry)
    task = asyncio.create_task(
        host.execute(plan, WorkflowState.for_plan("map-cancel", plan), context)
    )
    await asyncio.wait_for(entered.wait(), 5)
    task.cancel(RUN_CANCEL_REQUESTED)
    with pytest.raises(asyncio.CancelledError):
        await task

    cancelled = store.load("map-cancel")
    assert cancelled.status is WorkflowStatus.FAILED
    assert cancelled.map_states["score-all"]["a"]["status"] == "completed"

    completed = await host.execute(plan, cancelled, context)

    assert completed.outputs["result"] == {"a": {"total": 1}, "c": {"total": 3}}
    assert calls == {"a": 1, "c": 2}


@pytest.mark.asyncio
async def test_records_are_upserted_by_key_and_selected_by_condition(
    tmp_path: Path,
) -> None:
    registry, contracts = _registry()
    workflow = WorkflowDefinition(
        id="ledger",
        version="1.0.0",
        description="Keyed record table",
        state={
            "table": {"x": {"id": "x", "status": "open", "note": "first"}},
            "incoming": [
                {"id": "x", "status": "done"},
                {"id": "y", "status": "open"},
            ],
        },
        actions=[
            {
                "id": "upsert",
                "kind": "upsert_records",
                "table_variable": "table",
                "records_variable": "incoming",
                "key_field": "id",
                "merge": "update",
                "record_contract": "record",
            },
            {
                "id": "open-keys",
                "kind": "select_records",
                "table_variable": "table",
                "where": [{"field": "status", "operator": "eq", "value": "open"}],
                "output": "keys",
                "output_variable": "open_keys",
            },
            {
                "id": "finish",
                "kind": "end_workflow",
                "output_variable": "table",
            },
        ],
    )
    plan = _compile(registry, workflow)
    host, _store = _host(tmp_path)

    completed = await host.execute(
        plan,
        WorkflowState.for_plan("ledger-run", plan),
        RuntimeContext(contracts=contracts, definitions=registry),
    )

    assert completed.outputs["result"] == {
        "x": {"id": "x", "status": "done", "note": "first"},
        "y": {"id": "y", "status": "open"},
    }
    assert completed.variables["open_keys"] == ["y"]


@pytest.mark.asyncio
async def test_record_contract_rejects_invalid_records(tmp_path: Path) -> None:
    registry, contracts = _registry()
    workflow = WorkflowDefinition(
        id="bad-ledger",
        version="1.0.0",
        description="Invalid record",
        state={"table": {}, "incoming": [{"status": "open"}]},
        actions=[
            {
                "id": "upsert",
                "kind": "upsert_records",
                "table_variable": "table",
                "records_variable": "incoming",
                "record_contract": "record",
            },
            {"id": "finish", "kind": "end_workflow", "output_variable": "table"},
        ],
    )
    plan = _compile(registry, workflow)
    host, _store = _host(tmp_path)

    with pytest.raises(RuntimeError):
        await host.execute(
            plan,
            WorkflowState.for_plan("bad-ledger-run", plan),
            RuntimeContext(contracts=contracts, definitions=registry),
        )


@pytest.mark.asyncio
async def test_fork_inside_map_gives_each_item_its_own_child_conversation(
    tmp_path: Path,
) -> None:
    registry, contracts = _registry()
    child = WorkflowDefinition(
        id="fork-item",
        version="1.0.0",
        description="Fork one conversation per item",
        state={"item": None, "item_key": None, "shared": None},
        actions=[
            {
                "id": "fork",
                "kind": "fork_conversation",
                "source_variable": "shared",
                "conversation_key": "item-reader",
                "key_variable": "item_key",
                "output_variable": "conversation",
            },
            {
                "id": "finish",
                "kind": "end_workflow",
                "output_variable": "conversation",
            },
        ],
    )
    parent = WorkflowDefinition(
        id="fork-parent",
        version="1.0.0",
        description="Shared prefix, then one fork per item",
        state={"items": {"p": {"n": 1}, "q": {"n": 2}}},
        actions=[
            {
                "id": "shared",
                "kind": "create_conversation",
                "agent": "reader",
                "conversation_key": "shared-context",
                "output_variable": "shared",
            },
            {
                "id": "fan-out",
                "kind": "map",
                "items_variable": "items",
                "workflow": "fork-item",
                "key_input_variable": "item_key",
                "input_variables": {"shared": "shared"},
                "output_variable": "forks",
            },
            {"id": "finish", "kind": "end_workflow", "output_variable": "forks"},
        ],
    )
    registry.register(child)
    plan = _compile(registry, parent)
    host, _store = _host(tmp_path)

    completed = await host.execute(
        plan,
        WorkflowState.for_plan("fork-run", plan),
        RuntimeContext(contracts=contracts, definitions=registry),
    )

    shared_id = completed.variables["shared"].conversation_id
    forks = completed.outputs["result"]
    assert set(forks) == {"p", "q"}
    ids = {key: value["conversation_id"] for key, value in forks.items()}
    assert len(set(ids.values())) == 2
    assert all(value.endswith(f"item-reader:{key}") for key, value in ids.items())
    assert {value["forked_from"] for value in forks.values()} == {shared_id}
    assert {value["key"]["agent_id"] for value in forks.values()} == {"reader"}


def test_compiler_rejects_map_reading_undefined_items() -> None:
    registry, _contracts = _registry()
    registry.register(_item_workflow())
    parent = _map_parent(items_variable="missing")
    registry.register(parent)

    with pytest.raises(CompilerError, match="undefined variable: missing"):
        WorkflowCompiler(build_builtin_executor_registry()).compile(parent, registry)


def test_compiler_rejects_map_inputs_overwriting_the_item() -> None:
    registry, _contracts = _registry()
    registry.register(_item_workflow())
    parent = _map_parent(input_variables={"item": "factor"})
    registry.register(parent)

    with pytest.raises(CompilerError, match="overwrite the item"):
        WorkflowCompiler(build_builtin_executor_registry()).compile(parent, registry)


def test_map_child_plan_is_frozen_into_the_parent_plan() -> None:
    registry, _contracts = _registry()
    registry.register(_item_workflow())
    plan = _compile(registry, _map_parent())

    assert "score-item" in plan.workflow_ids
    assert "score-item" in plan.subworkflow_plans
    assert "workflow:score-item" in plan.definition_snapshots


@pytest.mark.asyncio
async def test_set_variable_copies_a_field_of_another_variable(tmp_path: Path) -> None:
    registry, contracts = _registry()
    workflow = WorkflowDefinition(
        id="copy-field",
        version="1.0.0",
        description="Copy one field",
        state={"request": {"inner": {"items": [1, 2]}}},
        actions=[
            {
                "id": "copy",
                "kind": "set_variable",
                "variable": "items",
                "value_variable": "request",
                "field": "inner.items",
            },
            {"id": "finish", "kind": "end_workflow", "output_variable": "items"},
        ],
    )
    plan = _compile(registry, workflow)
    host, _store = _host(tmp_path)

    completed = await host.execute(
        plan,
        WorkflowState.for_plan("copy-run", plan),
        RuntimeContext(contracts=contracts, definitions=registry),
    )

    assert completed.outputs["result"] == [1, 2]


@pytest.mark.asyncio
async def test_map_keeps_child_conversations_so_a_later_map_resolves_them(
    tmp_path: Path,
) -> None:
    """Forks made inside a Map survive into the parent state.

    A later Map, run with a fresh conversation registry as after a restart,
    resolves each item's own conversation by key.
    """

    registry, contracts = _registry()
    registry.register(
        WorkflowDefinition(
            id="fork-item",
            version="1.0.0",
            description="Fork one conversation per item",
            state={"item": None, "item_key": None, "shared": None},
            actions=[
                {
                    "id": "fork",
                    "kind": "fork_conversation",
                    "source_variable": "shared",
                    "conversation_key": "item-reader",
                    "key_variable": "item_key",
                    "output_variable": "conversation",
                },
                {"id": "finish", "kind": "end_workflow", "output_variable": "conversation"},
            ],
        )
    )
    registry.register(
        WorkflowDefinition(
            id="resolve-item",
            version="1.0.0",
            description="Resolve the item's own conversation",
            state={"item": None, "item_key": None},
            actions=[
                {
                    "id": "resolve",
                    "kind": "resolve_conversation",
                    "agent": "reader",
                    "conversation_key": "item-reader",
                    "key_variable": "item_key",
                    "output_variable": "conversation",
                },
                {"id": "finish", "kind": "end_workflow", "output_variable": "conversation"},
            ],
        )
    )
    first = _compile(
        registry,
        WorkflowDefinition(
            id="fork-parent",
            version="1.0.0",
            description="Fork one conversation per item",
            state={"items": {"p": {"n": 1}, "q": {"n": 2}}},
            actions=[
                {
                    "id": "shared",
                    "kind": "create_conversation",
                    "agent": "reader",
                    "conversation_key": "shared-context",
                    "output_variable": "shared",
                },
                {
                    "id": "fan-out",
                    "kind": "map",
                    "items_variable": "items",
                    "workflow": "fork-item",
                    "key_input_variable": "item_key",
                    "input_variables": {"shared": "shared"},
                    "output_variable": "forks",
                },
                {"id": "finish", "kind": "end_workflow", "output_variable": "forks"},
            ],
        ),
    )
    host, _store = _host(tmp_path)
    forked = await host.execute(
        first,
        WorkflowState.for_plan("resume-run", first),
        RuntimeContext(contracts=contracts, definitions=registry),
    )
    assert {"fan-out[p].conversation", "fan-out[q].conversation"} <= set(
        forked.conversations
    )

    second = _compile(
        registry,
        WorkflowDefinition(
            id="resolve-parent",
            version="1.0.0",
            description="Resolve each item's conversation",
            state={"items": {"p": {"n": 1}, "q": {"n": 2}}},
            actions=[
                {
                    "id": "fan-in",
                    "kind": "map",
                    "items_variable": "items",
                    "workflow": "resolve-item",
                    "key_input_variable": "item_key",
                    "output_variable": "resolved",
                },
                {"id": "finish", "kind": "end_workflow", "output_variable": "resolved"},
            ],
        ),
    )
    state = WorkflowState.for_plan("resume-run", second)
    state.conversations = forked.conversations
    restarted_host, _restarted_store = _host(tmp_path / "restarted")
    resolved = await restarted_host.execute(
        second,
        state,
        RuntimeContext(contracts=contracts, definitions=registry),
    )

    assert {
        key: value["conversation_id"] for key, value in resolved.outputs["result"].items()
    } == {key: value["conversation_id"] for key, value in forked.outputs["result"].items()}


@pytest.mark.asyncio
async def test_set_variable_builds_an_object_from_variables(tmp_path: Path) -> None:
    registry, contracts = _registry()
    workflow = WorkflowDefinition(
        id="build-object",
        version="1.0.0",
        description="Build one object",
        state={"left": 1, "right": {"n": 2}},
        actions=[
            {
                "id": "build",
                "kind": "set_variable",
                "variable": "pair",
                "value_variables": {"a": "left", "b": "right"},
            },
            {"id": "finish", "kind": "end_workflow", "output_variable": "pair"},
        ],
    )
    plan = _compile(registry, workflow)
    host, _store = _host(tmp_path)

    completed = await host.execute(
        plan,
        WorkflowState.for_plan("build-run", plan),
        RuntimeContext(contracts=contracts, definitions=registry),
    )

    assert completed.outputs["result"] == {"a": 1, "b": {"n": 2}}


@pytest.mark.asyncio
async def test_map_saves_running_items_at_most_once_a_second(tmp_path: Path) -> None:
    import asyncio

    registry, contracts = _registry()
    registry.register(_item_workflow())
    plan = _compile(
        registry,
        _map_parent(max_concurrency=10),
    )
    saved: list[WorkflowState] = []

    class CountingStore(FileWorkflowStateStore):
        def save(self, state: WorkflowState) -> None:
            saved.append(state)
            super().save(state)

    async def score(arguments: dict[str, Any]) -> dict[str, Any]:
        await asyncio.sleep(0.05)
        return {"total": arguments["item"]["n"]}

    store = CountingStore(tmp_path)
    host = WorkflowRuntimeHost(build_builtin_executor_registry(), store, InMemoryWorkflowEventSink())
    state = WorkflowState.for_plan("map-saves", plan)
    state.variables["items"] = [{"id": f"i{n}", "n": n} for n in range(20)]
    completed = await host.execute(
        plan, state, RuntimeContext(tools={"score": score}, contracts=contracts, definitions=registry),
    )

    assert completed.status is WorkflowStatus.COMPLETED
    assert len(completed.outputs["result"]) == 20
    running_saves = [
        s for s in saved
        if s.map_states.get("score-all")
        and all(v.get("status") == WorkflowStatus.RUNNING for v in s.map_states["score-all"].values())
    ]
    # 20 items start together: their running steps share one save, not one each.
    assert len(running_saves) <= 2
    assert completed.map_states == {}
