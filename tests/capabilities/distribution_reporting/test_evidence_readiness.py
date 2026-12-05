"""Characterization for the Distribution evidence readiness flow (written in Python, ``flows/readiness.py``)."""

from __future__ import annotations

from pathlib import Path

import pytest

from manyselves.capabilities.distribution_reporting.domain.coverage import (
    evaluate_coverage,
)
from manyselves.capabilities.distribution_reporting.runtime.models.reporting import (
    ReportRequest,
)
from manyselves.kernel.definitions import DefinitionKind, WorkflowDefinition
from manyselves.kernel.executors import build_builtin_executor_registry
from manyselves.kernel.workflow import ActionKind
from tests.capabilities.distribution_reporting.support import (
    front_half_frame,
    front_half_tools,
    front_half_workflow,
)

READINESS = "distribution-evidence-readiness"


def _request(policy: str) -> ReportRequest:
    return ReportRequest(
        operation="full_report",
        instruction="characterize evidence readiness",
        missing_evidence_policy=policy,
    )


def test_capability_readiness_policy_exposes_all_missing_evidence_actions() -> None:
    from manyselves.capabilities.distribution_reporting.domain.evidence_readiness import (
        evaluate_evidence_readiness,
    )
    from manyselves.capabilities.distribution_reporting.runtime.models.evidence_readiness import (
        EvidenceReadinessInput,
    )

    outcomes = {}
    for policy in ("ask", "block", "draft", "skip"):
        request = _request(policy)
        context = EvidenceReadinessInput(
            run_id=f"readiness-{policy}",
            request=request,
            coverage_matrix=evaluate_coverage(request, []),
        )
        outcomes[policy] = evaluate_evidence_readiness(context).status

    assert outcomes == {
        "ask": "waiting",
        "block": "blocked",
        "draft": "draft",
        "skip": "skipped",
    }


def test_readiness_workflow_compiles_to_generic_actions() -> None:
    registry, plan, _contracts = front_half_workflow(READINESS)
    workflow = registry.require(DefinitionKind.WORKFLOW, READINESS)
    assert isinstance(workflow, WorkflowDefinition)

    kinds = {action["kind"] for action in workflow.actions}
    assert {
        ActionKind.INVOKE_TOOL,
        ActionKind.IF,
        ActionKind.REQUEST_INPUT,
        ActionKind.PUBLISH_RESULT,
        ActionKind.FAIL_WORKFLOW,
        ActionKind.END_WORKFLOW,
    } <= kinds

    assert plan.workflow_id == READINESS
    assert plan.agent_ids == []
    assert plan.task_ids == []


@pytest.mark.asyncio
@pytest.mark.parametrize("policy", ["ask", "block", "draft", "skip"])
async def test_readiness_runtime_maps_policy_to_generic_wait_or_terminal_route(
    policy: str,
    tmp_path: Path,
) -> None:
    """The Host must expose WAITING for ask and use generic completion/failure paths."""

    from manyselves.capabilities.distribution_reporting.runtime.models.preparation import (
        PreparationContext,
    )
    from manyselves.kernel.executors import RuntimeContext, RuntimeExecutionError
    from manyselves.kernel.workflow import WorkflowState, WorkflowStatus
    from manyselves.runtime.state_store import InMemoryWorkflowStateStore
    from manyselves.runtime.workflow_host import (
        InMemoryWorkflowEventSink,
        WorkflowRuntimeHost,
    )

    registry, plan, contracts = front_half_workflow(READINESS)
    tools = front_half_tools(registry, plan, contracts, tmp_path)
    request = _request(policy)
    context = PreparationContext(
        run_id=f"host-{policy}",
        request=request,
        coverage_matrix=evaluate_coverage(request, []),
    )
    store = InMemoryWorkflowStateStore()
    host = WorkflowRuntimeHost(
        build_builtin_executor_registry(),
        store,
        InMemoryWorkflowEventSink(),
    )
    initial = WorkflowState.for_plan(
        f"host-{policy}",
        plan,
        initial_variables={"preparation-context": context.model_dump(mode="json")},
    )
    try:
        with front_half_frame(f"host-{policy}", tmp_path):
            state = await host.execute(
                plan,
                initial,
                RuntimeContext(tools=tools, contracts=contracts, definitions=registry),
            )
    except RuntimeExecutionError:
        state = store.load(f"host-{policy}")

    if policy == "ask":
        assert state.status is WorkflowStatus.WAITING
        assert state.waiting_input is not None
        assert state.waiting_input["interaction_id"] == "evidence-readiness-decision"
        assert state.outputs["readiness"]["status"] == "waiting"
        assert state.outputs["readiness"]["missing_evidence"]
        assert state.outputs["readiness"]["affected_modules"]
    elif policy == "block":
        assert state.status is WorkflowStatus.FAILED
    else:
        assert state.status is WorkflowStatus.COMPLETED
        assert state.outputs["result"]["status"] == {
            "draft": "draft",
            "skip": "skipped",
        }[policy]


@pytest.mark.asyncio
@pytest.mark.parametrize("decision", ["draft", "skip"])
async def test_ask_waiting_input_resumes_same_run_to_draft_or_skip(
    decision: str,
    tmp_path: Path,
) -> None:
    from manyselves.capabilities.distribution_reporting.runtime.models.preparation import (
        PreparationContext,
    )
    from manyselves.kernel.executors import RuntimeContext
    from manyselves.kernel.workflow import (
        WorkflowState,
        WorkflowStatus,
        resume_waiting_input,
    )
    from manyselves.runtime.state_store import InMemoryWorkflowStateStore
    from manyselves.runtime.workflow_host import (
        InMemoryWorkflowEventSink,
        WorkflowRuntimeHost,
    )

    registry, plan, contracts = front_half_workflow(READINESS)
    tools = front_half_tools(registry, plan, contracts, tmp_path)
    run_id = f"ask-resume-{decision}"
    request = _request("ask")
    input_value = PreparationContext(
        run_id=run_id,
        request=request,
        coverage_matrix=evaluate_coverage(request, []),
    )
    store = InMemoryWorkflowStateStore()
    host = WorkflowRuntimeHost(
        build_builtin_executor_registry(),
        store,
        InMemoryWorkflowEventSink(),
    )
    context = RuntimeContext(tools=tools, contracts=contracts, definitions=registry)
    with front_half_frame(run_id, tmp_path):
        waiting = await host.execute(
            plan,
            WorkflowState.for_plan(
                run_id,
                plan,
                initial_variables={"preparation-context": input_value.model_dump(mode="json")},
            ),
            context,
        )
    assert waiting.status is WorkflowStatus.WAITING
    resumed = resume_waiting_input(
        plan,
        waiting,
        input_id="request-evidence-decision",
        values={"action": decision},
        contracts=contracts,
    )

    with front_half_frame(run_id, tmp_path):
        completed = await host.execute(plan, resumed, context)

    assert completed.run_id == run_id
    assert completed.status is WorkflowStatus.COMPLETED
    assert completed.waiting_input is None
    assert completed.outputs["result"]["status"] == {
        "draft": "draft",
        "skip": "skipped",
    }[decision]
    assert completed.outputs["result"]["selected_action"] == decision


def _ready_coverage(request: ReportRequest):
    from manyselves.capabilities.distribution_reporting.runtime.models.reporting import (
        CoverageStatus,
    )

    current = evaluate_coverage(request, [])
    return current.model_copy(
        update={
            "entries": {
                module_id: entry.model_copy(
                    update={
                        "status": CoverageStatus.READY,
                        "gaps": [],
                        "submodules": {
                            submodule_id: submodule.model_copy(
                                update={
                                    "status": CoverageStatus.READY,
                                    "gaps": [],
                                }
                            )
                            for submodule_id, submodule in entry.submodules.items()
                        },
                    }
                )
                for module_id, entry in current.entries.items()
            }
        }
    )


@pytest.mark.asyncio
async def test_supplement_waiting_resumes_through_preparation_subworkflow(
    tmp_path: Path,
) -> None:
    """A supplement must rerun the existing preparation workflow in this Run."""

    from manyselves.capabilities.distribution_reporting.runtime.models.preparation import (
        PreparationContext,
    )
    from manyselves.capabilities.distribution_reporting.runtime.models.reporting import (
        UserSupplement,
    )
    from manyselves.kernel.executors import RuntimeContext
    from manyselves.kernel.workflow import (
        SubworkflowAction,
        WorkflowState,
        WorkflowStatus,
        resume_waiting_input,
    )
    from manyselves.runtime.state_store import InMemoryWorkflowStateStore
    from manyselves.runtime.workflow_host import (
        InMemoryWorkflowEventSink,
        WorkflowRuntimeHost,
    )

    registry, plan, readiness_contracts = front_half_workflow(READINESS)
    preparation_actions = [
        action
        for action in plan.actions
        if isinstance(action, SubworkflowAction)
        and action.workflow == "distribution-reporting-preparation"
    ]
    assert preparation_actions

    request = _request("ask")
    run_id = "readiness-supplement-run"
    prepared = PreparationContext(
        run_id=run_id,
        request=request,
        coverage_matrix=evaluate_coverage(request, []),
    )
    tool_calls: list[str] = []
    provider_calls: list[str] = []

    def preparation_tool(tool_id: str):
        def invoke(arguments: dict) -> dict:
            tool_calls.append(tool_id)
            context = PreparationContext.model_validate(arguments["context"])
            return context.model_copy(
                update={"coverage_matrix": _ready_coverage(context.request)}
            ).model_dump(mode="json")

        return invoke

    preparation_plan = plan.subworkflow_plans["distribution-reporting-preparation"]
    tools = front_half_tools(
        registry,
        plan,
        readiness_contracts,
        tmp_path,
        replace={tool_id: preparation_tool(tool_id) for tool_id in preparation_plan.tool_ids},
    )
    host = WorkflowRuntimeHost(
        build_builtin_executor_registry(),
        InMemoryWorkflowStateStore(),
        InMemoryWorkflowEventSink(),
    )
    context = RuntimeContext(
        tools=tools,
        contracts=readiness_contracts,
        definitions=registry,
        agents={"provider-spy": lambda *_args, **_kwargs: provider_calls.append("agent")},
    )
    with front_half_frame(run_id, tmp_path):
        waiting = await host.execute(
            plan,
            WorkflowState.for_plan(
                run_id,
                plan,
                initial_variables={"preparation-context": prepared.model_dump(mode="json")},
            ),
            context,
        )
    assert waiting.status is WorkflowStatus.WAITING
    resumed = resume_waiting_input(
        plan,
        waiting,
        input_id="request-evidence-decision",
        values={
            "action": "supplement",
            "supplements": [UserSupplement(content="new evidence")],
        },
        contracts=readiness_contracts,
    )

    with front_half_frame(run_id, tmp_path):
        completed = await host.execute(plan, resumed, context)

    assert completed.run_id == run_id
    assert completed.status is WorkflowStatus.COMPLETED
    assert completed.outputs["result"]["status"] == "ready"
    assert tool_calls
    assert "evaluate-coverage" in tool_calls
    assert provider_calls == []
    assert plan.agent_ids == []
