"""Characterization for the Reporting preparation pipeline.

These tests describe the boundary that M6.5 extracted from the legacy
``Workflow._prepare`` method.  Preparation is a Capability-owned sequence of
ordinary program steps (written in Python since D2, ``flows/preparation.py``);
it must not invoke an Agent or a Provider, and its shared value is a typed
``PreparationContext``.
"""

from __future__ import annotations

from importlib import import_module
from typing import Any

import pytest

from manyselves.kernel.definitions import DefinitionKind, ToolDefinition, WorkflowDefinition
from manyselves.kernel.executors import RuntimeContext, build_builtin_executor_registry
from manyselves.kernel.workflow import (
    ActionKind,
    ConditionGroupAction,
    IfAction,
    InvokeToolAction,
    WorkflowCompiler,
    WorkflowState,
    WorkflowStatus,
)
from manyselves.runtime.state_store import InMemoryWorkflowStateStore
from manyselves.runtime.workflow_host import InMemoryWorkflowEventSink, WorkflowRuntimeHost

PREPARATION_WORKFLOW_ID = "distribution-reporting-preparation"
PREPARATION_CONTEXT_MODULE = (
    "manyselves.capabilities.distribution_reporting.runtime.models.preparation"
)
PREPARATION_TOOLS_MODULE = (
    "manyselves.capabilities.distribution_reporting.runtime.preparation_tools"
)
# The YAML's branch restoring a saved preparation never ran (it read a variable nothing set)
# and is not written in Python; its implementation stays in ``runtime/preparation_snapshot.py``.
PREPARATION_TOOL_IDS = (
    "build-manifest",
    "prepare-report-taxonomy",
    "parse-artifacts",
    "normalize-evidence",
    "evaluate-coverage",
    "load-special-topic-plan",
    "persist-preparation-snapshot",
    "finalize-preparation",
)
NORMAL_PREPARATION_TOOL_IDS = PREPARATION_TOOL_IDS


def _registry() -> Any:
    from manyselves.capabilities.distribution_reporting.pack import PACK

    _capability, registry = PACK.load()
    return registry


def _workflow(registry: Any) -> WorkflowDefinition:
    workflow = registry.require(DefinitionKind.WORKFLOW, PREPARATION_WORKFLOW_ID)
    assert isinstance(workflow, WorkflowDefinition)
    return workflow


def test_preparation_context_is_capability_owned_and_typed() -> None:
    preparation = import_module(PREPARATION_CONTEXT_MODULE)

    context_type = getattr(preparation, "PreparationContext")
    assert context_type.__module__ == PREPARATION_CONTEXT_MODULE

    # The context is a persisted carrier, not an untyped Reporting state dict.
    context = context_type.model_construct()
    assert isinstance(context, context_type)
    assert hasattr(context_type, "model_fields")


def test_the_pack_defines_eight_fine_grained_preparation_steps() -> None:
    registry = _registry()

    definitions = {
        definition.id: definition
        for definition in registry.all(DefinitionKind.TOOL)
        if isinstance(definition, ToolDefinition)
    }
    missing = sorted(set(PREPARATION_TOOL_IDS) - definitions.keys())
    assert not missing, f"preparation steps are missing: {missing}"
    assert "restore-preparation-snapshot" not in definitions

    for tool_id in PREPARATION_TOOL_IDS:
        definition = definitions[tool_id]
        assert definition.implementation.startswith(
            "capability:distribution-reporting:"
        )
        assert definition.input_contract == f"{tool_id}--input"
        assert definition.output_contract == "preparation_context"
        assert definition.model_visible is False

    workflow = _workflow(registry)
    tool_actions = [
        action
        for action in workflow.actions
        if action.get("kind") == ActionKind.INVOKE_TOOL
    ]
    referenced_tools = [action["tool"] for action in tool_actions]
    assert referenced_tools == list(PREPARATION_TOOL_IDS)
    assert not any(action.get("kind") == ActionKind.INVOKE_AGENT for action in workflow.actions)


def test_preparation_workflow_compiles_to_tool_only_plan() -> None:
    registry = _registry()
    workflow = _workflow(registry)

    plan = WorkflowCompiler(build_builtin_executor_registry()).compile(
        workflow,
        registry,
    )

    assert plan.workflow_id == PREPARATION_WORKFLOW_ID
    assert set(PREPARATION_TOOL_IDS) <= set(plan.tool_ids)
    assert plan.agent_ids == []
    assert plan.task_ids == []
    assert all(action.kind is not ActionKind.INVOKE_AGENT for action in plan.actions)

    invoke_tools = [
        action.tool
        for action in plan.actions
        if isinstance(action, InvokeToolAction)
    ]
    assert invoke_tools == list(NORMAL_PREPARATION_TOOL_IDS)


@pytest.mark.asyncio
async def test_preparation_workflow_emits_ordered_tool_events_without_agent_or_provider(
) -> None:
    """The normal path is executable through the generic Host as Tool effects only."""

    preparation = import_module(PREPARATION_CONTEXT_MODULE)
    context_type = getattr(preparation, "PreparationContext")
    context_value = context_type.model_validate(
        {
            "run_id": "preparation-characterization",
            "request": {
                "operation": "full_report",
                "instruction": "Characterize deterministic preparation",
            },
        }
    )

    registry = _registry()
    workflow = _workflow(registry)
    plan = WorkflowCompiler(build_builtin_executor_registry()).compile(
        workflow,
        registry,
    )

    calls: list[str] = []
    provider_calls: list[str] = []

    def tool(tool_id: str):
        def invoke(_arguments: Any) -> Any:
            calls.append(tool_id)
            return context_value.model_dump(mode="json")

        return invoke

    tools = {tool_id: tool(tool_id) for tool_id in PREPARATION_TOOL_IDS}
    initial_variables = dict(plan.initial_state)
    for action in plan.actions:
        if isinstance(action, InvokeToolAction):
            if action.input_variable is not None:
                initial_variables.setdefault(action.input_variable, context_value)
            for variable in action.input_variables.values():
                initial_variables.setdefault(variable, context_value)
        elif isinstance(action, IfAction):
            initial_variables.setdefault(action.condition.variable, False)
        elif isinstance(action, ConditionGroupAction):
            for branch in action.branches:
                initial_variables.setdefault(branch.condition.variable, False)

    # The test deliberately uses an in-memory Store.  No Provider, agent,
    # filesystem, lock, CAS or additional admission path is involved.
    events = InMemoryWorkflowEventSink()
    completed = await WorkflowRuntimeHost(
        build_builtin_executor_registry(),
        InMemoryWorkflowStateStore(),
        events,
    ).execute(
        plan,
        WorkflowState.for_plan(
            "preparation-characterization",
            plan,
            initial_variables=initial_variables,
        ),
        RuntimeContext(
            tools=tools,
            definitions=registry,
            agents={
                "provider-spy": lambda *_args, **_kwargs: provider_calls.append(
                    "agent"
                )
            },
        ),
    )

    assert completed.status is WorkflowStatus.COMPLETED
    assert calls == list(NORMAL_PREPARATION_TOOL_IDS)
    assert provider_calls == []
    assert plan.agent_ids == []
    assert completed.outputs["result"] == context_value.model_dump(mode="json")
    assert [
        event.data["tool_id"]
        for event in events.events
        if event.kind == "tool.invoked"
    ] == list(NORMAL_PREPARATION_TOOL_IDS)
