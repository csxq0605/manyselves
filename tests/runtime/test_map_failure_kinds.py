"""What a Map does with a failed item depends on where the failure came from.

- infrastructure (rate limit, timeout, connection, refused request): the Map
  stops and the Run fails, resumable; the resume runs only unfinished items.
- business (``BusinessError``, a model turn without a usable result): the
  item is recorded under the Map's errors and the others go on.
- program (a Tool raised): recorded like business under the legacy policy;
  the strict policy stops the Map.
"""

from pathlib import Path
from typing import Any

import pytest

from manyselves.kernel.contracts import build_contract_adapter
from manyselves.kernel.definitions import (
    AgentDefinition,
    ContractDefinition,
    DefinitionRegistry,
    TaskDefinition,
    ToolDefinition,
    WorkflowDefinition,
)
from manyselves.kernel.executors import RuntimeContext, build_builtin_executor_registry
from manyselves.kernel.ports.agent import AgentInvocationOutcome
from manyselves.kernel.workflow import WorkflowCompiler, WorkflowState, WorkflowStatus
from manyselves.runtime.run_failure import (
    BusinessError,
    FailureKind,
    describe_failure,
    failure_kind,
    infrastructure_failure,
)
from manyselves.runtime.state_store import FileWorkflowStateStore
from manyselves.runtime.workflow_host import InMemoryWorkflowEventSink, WorkflowRuntimeHost

KEYS = ("a", "b", "c")


class RateLimited(Exception):
    status_code = 429


def _registry() -> tuple[DefinitionRegistry, dict[str, Any]]:
    registry = DefinitionRegistry()
    value = ContractDefinition(
        id="value", version="1.0.0", description="Any JSON value",
        adapter="json_schema", schema={},
    )
    registry.register(value)
    registry.register(ToolDefinition(
        id="score", version="1.0.0", description="Score one item",
        implementation="fixture:score", input_contract="value", output_contract="value",
    ))
    registry.register(AgentDefinition(
        id="reader", version="1.0.0", description="Neutral reader",
        instructions="Read.", accepts=["value"], produces=["value"],
    ))
    registry.register(TaskDefinition(
        id="read-item", version="1.0.0", description="Read one item", agent="reader",
        objective="Read.", input_contract="value", output_contract="value",
    ))
    return registry, {"value": build_contract_adapter(value)}


def _tool_item() -> WorkflowDefinition:
    return WorkflowDefinition(
        id="item", version="1.0.0", description="Score one item",
        state={"item": None, "item_key": None},
        actions=[
            {"id": "score", "kind": "invoke_tool", "tool": "score",
             "input_variables": {"item": "item", "key": "item_key"},
             "output_variable": "scored"},
            {"id": "finish", "kind": "end_workflow", "output_variable": "scored"},
        ],
    )


def _agent_item() -> WorkflowDefinition:
    return WorkflowDefinition(
        id="item", version="1.0.0", description="Read one item",
        tasks=["read-item"], state={"item": None, "item_key": None},
        actions=[
            {"id": "conversation", "kind": "create_conversation", "agent": "reader",
             "conversation_key": "item-reader", "output_variable": "conversation"},
            {"id": "read", "kind": "invoke_agent", "agent": "reader", "task": "read-item",
             "conversation_variable": "conversation", "input_variable": "item",
             "output_variable": "scored"},
            {"id": "finish", "kind": "end_workflow", "output_variable": "scored"},
        ],
    )


def _parent(*, concurrency: int, errors_variable: str | None = "errors") -> WorkflowDefinition:
    action: dict[str, Any] = {
        "id": "score-all", "kind": "map", "items_variable": "items", "key_field": "id",
        "workflow": "item", "key_input_variable": "item_key",
        "output_variable": "scores", "max_concurrency": concurrency,
    }
    if errors_variable is not None:
        action["errors_variable"] = errors_variable
    return WorkflowDefinition(
        id="parent", version="1.0.0", description="Map over three items",
        state={"items": [{"id": key, "n": index} for index, key in enumerate(KEYS, 1)]},
        actions=[action, {"id": "finish", "kind": "end_workflow", "output_variable": "scores"}],
    )


def _plan(item: WorkflowDefinition, parent: WorkflowDefinition):
    registry, contracts = _registry()
    registry.register(item)
    registry.register(parent)
    plan = WorkflowCompiler(build_builtin_executor_registry()).compile(parent, registry)
    return plan, registry, contracts


def _host(tmp_path: Path, **options: Any):
    store = FileWorkflowStateStore(tmp_path)
    events = InMemoryWorkflowEventSink()
    return WorkflowRuntimeHost(build_builtin_executor_registry(), store, events, **options), store


class _Calls:
    def __init__(self) -> None:
        self.count = {key: 0 for key in KEYS}

    def hit(self, key: str) -> int:
        self.count[key] += 1
        return self.count[key]


def _score_tool(calls: _Calls, fail_b_once: BaseException | None):
    def score(arguments: dict[str, Any]) -> dict[str, Any]:
        key = arguments["key"]
        if calls.hit(key) == 1 and key == "b" and fail_b_once is not None:
            raise fail_b_once
        return {"total": arguments["item"]["n"]}

    return score


async def _run_tool_map(tmp_path, error, *, concurrency=3, errors_variable="errors", **options):
    plan, registry, contracts = _plan(_tool_item(), _parent(
        concurrency=concurrency, errors_variable=errors_variable,
    ))
    calls = _Calls()
    host, store = _host(tmp_path, **options)
    context = RuntimeContext(
        tools={"score": _score_tool(calls, error)}, contracts=contracts, definitions=registry,
    )
    try:
        state = await host.execute(plan, WorkflowState.for_plan("run-1", plan), context)
    except Exception:  # noqa: BLE001 - the saved state is what is checked
        state = store.load("run-1")
    return plan, host, context, state, calls


# -- infrastructure: the Map stops, resume runs only the unfinished items -------


@pytest.mark.asyncio
async def test_rate_limited_tool_item_stops_the_map_and_resume_reruns_only_it(tmp_path):
    plan, host, context, failed, calls = await _run_tool_map(
        tmp_path, RateLimited("Error code: 429"),
    )

    assert failed.status is WorkflowStatus.FAILED
    failure = describe_failure(plan, failed.model_dump(mode="json"))
    assert failure is not None
    assert (failure.category, failure.retryable) == ("temporary", True)
    assert failure.path == ["score-all[b]", "score"]
    # The outage is not hidden as a missing item.
    assert "errors" not in failed.variables or failed.variables["errors"] in (None, {})

    completed = await host.execute(plan, failed, context)

    assert completed.status is WorkflowStatus.COMPLETED
    assert completed.outputs["result"] == {"a": {"total": 1}, "b": {"total": 2}, "c": {"total": 3}}
    assert completed.variables["errors"] == {}
    assert calls.count == {"a": 1, "b": 2, "c": 1}


@pytest.mark.asyncio
async def test_after_a_stop_items_not_started_wait_for_the_resume(tmp_path):
    plan, host, context, failed, calls = await _run_tool_map(
        tmp_path, TimeoutError(), concurrency=1,
    )

    assert failed.status is WorkflowStatus.FAILED
    assert calls.count == {"a": 1, "b": 1, "c": 0}
    assert "c" not in failed.map_states["score-all"]
    failure = describe_failure(plan, failed.model_dump(mode="json"))
    assert failure is not None and failure.category == "temporary"

    completed = await host.execute(plan, failed, context)

    assert completed.status is WorkflowStatus.COMPLETED
    assert set(completed.outputs["result"]) == set(KEYS)
    assert calls.count == {"a": 1, "b": 2, "c": 1}


@pytest.mark.asyncio
async def test_business_errors_recorded_before_a_stop_stay_settled_on_resume(tmp_path):
    plan, registry, contracts = _plan(_tool_item(), _parent(concurrency=3))
    calls = _Calls()

    def score(arguments: dict[str, Any]) -> dict[str, Any]:
        key = arguments["key"]
        attempt = calls.hit(key)
        if key == "a":
            raise BusinessError("item a has no readings")
        if key == "b" and attempt == 1:
            raise RateLimited("Error code: 429")
        return {"total": arguments["item"]["n"]}

    host, store = _host(tmp_path)
    context = RuntimeContext(tools={"score": score}, contracts=contracts, definitions=registry)
    with pytest.raises(Exception, match="stopped at item b"):
        await host.execute(plan, WorkflowState.for_plan("run-1", plan), context)
    failed = store.load("run-1")
    failure = describe_failure(plan, failed.model_dump(mode="json"))
    # The item that stopped the Map is reported, not the item it went past.
    assert failure is not None and failure.path[0] == "score-all[b]"
    assert failure.category == "temporary"

    completed = await host.execute(plan, failed, context)

    assert completed.outputs["result"] == {"b": {"total": 2}, "c": {"total": 3}}
    assert list(completed.variables["errors"]) == ["a"]
    assert "no readings" in completed.variables["errors"]["a"]
    assert calls.count == {"a": 1, "b": 2, "c": 1}


@pytest.mark.asyncio
async def test_rate_limited_agent_item_stops_the_map(tmp_path):
    plan, registry, contracts = _plan(_agent_item(), _parent(concurrency=3))
    calls = _Calls()

    class Reader:
        async def invoke(self, agent, task, value, conversation, *, task_id):
            key = value["id"]
            if calls.hit(key) == 1 and key == "b":
                return AgentInvocationOutcome(
                    status="failed", error="请求频率受限（429）：Error code: 429",
                    failure={"category": "rate_limit", "retryable": True},
                )
            return AgentInvocationOutcome(result={"total": value["n"]})

    host, store = _host(tmp_path)
    context = RuntimeContext(agents={"reader": Reader()}, contracts=contracts, definitions=registry)
    with pytest.raises(Exception, match="stopped at item b"):
        await host.execute(plan, WorkflowState.for_plan("run-1", plan), context)
    failed = store.load("run-1")
    failure = describe_failure(plan, failed.model_dump(mode="json"))
    assert failure is not None
    assert (failure.category, failure.retryable) == ("temporary", True)

    completed = await host.execute(plan, failed, context)

    assert set(completed.outputs["result"]) == set(KEYS)
    assert calls.count == {"a": 1, "b": 2, "c": 1}


# -- business: recorded under errors, the others go on ----------------------------


@pytest.mark.asyncio
async def test_agent_turn_without_a_result_is_recorded_and_the_run_completes(tmp_path):
    plan, registry, contracts = _plan(_agent_item(), _parent(concurrency=3))

    class Reader:
        async def invoke(self, agent, task, value, conversation, *, task_id):
            if value["id"] == "b":
                return AgentInvocationOutcome(
                    status="incomplete", error="Agent turn ended without a typed result",
                )
            return AgentInvocationOutcome(result={"total": value["n"]})

    host, _store = _host(tmp_path)
    completed = await host.execute(
        plan, WorkflowState.for_plan("run-1", plan),
        RuntimeContext(agents={"reader": Reader()}, contracts=contracts, definitions=registry),
    )

    assert completed.status is WorkflowStatus.COMPLETED
    assert set(completed.outputs["result"]) == {"a", "c"}
    assert list(completed.variables["errors"]) == ["b"]


@pytest.mark.asyncio
async def test_business_error_is_recorded_and_the_run_completes(tmp_path):
    _plan_, _host_, _context, completed, calls = await _run_tool_map(
        tmp_path, BusinessError("item b: meter readings missing"),
    )

    assert completed.status is WorkflowStatus.COMPLETED
    assert set(completed.outputs["result"]) == {"a", "c"}
    assert completed.variables["errors"] == {"b": "item b: meter readings missing"}
    assert calls.count == {"a": 1, "b": 1, "c": 1}


# -- program: legacy records it, strict stops ------------------------------------


@pytest.mark.asyncio
async def test_tool_bug_is_recorded_under_the_legacy_policy(tmp_path):
    _plan_, _host_, _context, completed, _calls = await _run_tool_map(
        tmp_path, KeyError("meter"),
    )

    assert completed.status is WorkflowStatus.COMPLETED
    assert list(completed.variables["errors"]) == ["b"]


@pytest.mark.asyncio
async def test_tool_bug_stops_the_map_under_the_strict_policy(tmp_path):
    plan, host, context, failed, calls = await _run_tool_map(
        tmp_path, KeyError("meter"), concurrency=1, map_failures="strict",
    )

    assert failed.status is WorkflowStatus.FAILED
    failure = describe_failure(plan, failed.model_dump(mode="json"))
    assert failure is not None
    assert (failure.category, failure.retryable) == ("program", False)
    assert calls.count == {"a": 1, "b": 1, "c": 0}


@pytest.mark.asyncio
async def test_tool_message_naming_network_words_is_not_an_outage(tmp_path):
    _plan_, _host_, _context, completed, _calls = await _run_tool_map(
        tmp_path, ValueError("网络拓扑 row 503: connection table empty"),
    )

    assert completed.status is WorkflowStatus.COMPLETED
    assert list(completed.variables["errors"]) == ["b"]


@pytest.mark.asyncio
async def test_map_without_errors_variable_still_fails_on_a_business_error(tmp_path):
    plan, _host_, _context, failed, _calls = await _run_tool_map(
        tmp_path, BusinessError("item b unusable"), errors_variable=None,
    )

    assert failed.status is WorkflowStatus.FAILED
    assert "map score-all item b failed: item b unusable" in failed.actions["score-all"].error
    failure = describe_failure(plan, failed.model_dump(mode="json"))
    assert failure is not None and failure.category == "business"


# -- classification -------------------------------------------------------------


def test_recorded_verdicts_decide_the_kind() -> None:
    def kind(category: str, retryable: bool, action_kind: str = "invoke_agent"):
        return failure_kind(action_kind, "", {"category": category, "retryable": retryable})

    assert kind("business", False) is FailureKind.BUSINESS
    assert kind("malformed_output", True) is FailureKind.BUSINESS
    for category, retryable in (
        ("rate_limit", True), ("timeout", True), ("server", True),
        ("authentication", False), ("invalid_request", False), ("unknown", False),
    ):
        assert kind(category, retryable) is FailureKind.INFRASTRUCTURE


def test_without_a_verdict_only_agent_text_is_read() -> None:
    assert failure_kind("invoke_agent", "Agent turn ended without a typed result", None) is (
        FailureKind.BUSINESS
    )
    assert failure_kind("invoke_agent", "request timed out", None) is FailureKind.INFRASTRUCTURE
    assert failure_kind("invoke_tool", "request timed out", None) is FailureKind.PROGRAM


def test_infrastructure_is_read_from_types_and_status_codes_only() -> None:
    class ConnectError(Exception):
        pass

    class ServerError(Exception):
        status_code = 503

    assert infrastructure_failure(TimeoutError())["category"] == "timeout"
    assert infrastructure_failure(ConnectionResetError())["category"] == "connection"
    assert infrastructure_failure(ConnectError("x"))["category"] == "connection"
    assert infrastructure_failure(ServerError("x"))["category"] == "server"
    assert infrastructure_failure(RateLimited("x"))["category"] == "rate_limit"
    try:
        try:
            raise ConnectError("refused")
        except ConnectError as inner:
            raise RuntimeError("could not load meter data") from inner
    except RuntimeError as wrapped:
        assert infrastructure_failure(wrapped)["category"] == "connection"
    assert infrastructure_failure(ValueError("network 503 timeout")) is None
    assert infrastructure_failure(KeyError("connect")) is None
