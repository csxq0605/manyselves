"""Characterization for the public Distribution Reporting runtime binding: the pack's own."""

import asyncio
from pathlib import Path
from types import SimpleNamespace
from uuid import UUID

import pytest

from manyselves.capabilities.distribution_reporting.pack import PACK
from manyselves.config.schema import AgentDefaults
from manyselves.kernel.workflow import ResolvedPlan, WorkflowState, WorkflowStatus
from manyselves.runtime.loops.bus import MessageBus
from manyselves.runtime.services import RuntimeServicesView
from manyselves.webapi.routes.workflows import _projection


def test_web_projection_reuses_the_account_runtime_catalog() -> None:
    projection = object()
    state = SimpleNamespace(workflow_projection=projection)
    request = SimpleNamespace(state=SimpleNamespace(tenant_runtime=state))

    assert _projection(request) is projection
    assert _projection(request) is projection


def test_full_report_binding_runs_the_ledger_flow_on_the_generic_binding(
    tmp_path: Path,
) -> None:
    from manyselves.runtime.generic_binding import GenericCapabilityRuntimeBinding

    services = RuntimeServicesView(
        workspace=tmp_path,
        bus=MessageBus(),
        active_provider=object(),
        agent_defaults=AgentDefaults(),
        global_knowledge_root=None,
    )
    runtime = PACK(workspace=tmp_path, services=services)

    assert isinstance(runtime, GenericCapabilityRuntimeBinding)
    from manyselves.runtime.generic_binding import _contracts

    registry, plan = runtime._compile("full-report")
    tools = runtime._tools(plan, _contracts(registry), None)
    assert {
        "prepare-ledger-context",
        "build-judgment-ledger",
        "finalize-judgment-ledger",
        "check-report",
        "compose-report",
    } <= tools.keys()
    assert "distribution-reporting-tail" not in plan.subworkflow_plans


@pytest.mark.asyncio
async def test_render_start_returns_after_initial_state_is_persisted(
    tmp_path: Path,
) -> None:
    source = tmp_path / "Inputs" / "approved.md"
    source.parent.mkdir(parents=True)
    source.write_text("# Approved\n", encoding="utf-8")
    binding = PACK(
        workspace=tmp_path,
        services=RuntimeServicesView(
            workspace=tmp_path,
            bus=MessageBus(),
            active_provider=None,
            agent_defaults=AgentDefaults(),
            global_knowledge_root=None,
        ),
    )
    runtime = binding
    started = asyncio.Event()
    release = asyncio.Event()
    finished = asyncio.Event()

    async def blocked_execute(plan, state, registry):
        del plan, registry
        runtime.state_store.save(
            state.model_copy(update={"status": WorkflowStatus.RUNNING})
        )
        started.set()
        await release.wait()
        runtime.state_store.save(
            state.model_copy(update={"status": WorkflowStatus.COMPLETED})
        )
        finished.set()

    runtime._execute = blocked_execute
    command_id = UUID("50000000-0000-4000-8000-000000000002")
    operation = asyncio.create_task(
        binding.start_detached(
            command_id,
            "render-existing",
            {
                "operation": "render_existing",
                "instruction": "Render the approved Markdown as DOCX.",
                "source_markdown_ref": "Inputs/approved.md",
                "output_filename": "approved.docx",
            },
        )
    )
    await asyncio.wait_for(started.wait(), timeout=1)
    accepted = await asyncio.wait_for(operation, timeout=1)

    assert accepted == {
        "run_id": f"render-existing-{command_id.hex}",
        "task_id": None,
    }
    assert binding.get_run(accepted["run_id"])["run"]["status"] == "running"
    assert binding.get_run(accepted["run_id"])["run"]["active"] is True

    release.set()
    await asyncio.wait_for(finished.wait(), timeout=1)
    assert binding.get_run(accepted["run_id"])["run"]["status"] == "completed"
    assert binding.get_run(accepted["run_id"])["run"]["active"] is False
    await binding.close()


@pytest.mark.asyncio
async def test_a_render_is_told_only_to_a_listener_of_every_run(tmp_path: Path) -> None:
    binding = PACK(
        workspace=tmp_path,
        services=RuntimeServicesView(
            workspace=tmp_path,
            bus=MessageBus(),
            active_provider=None,
            agent_defaults=AgentDefaults(),
            global_knowledge_root=None,
        ),
    )
    for workflow_id in ("render-existing", "full-report"):
        plan = ResolvedPlan(workflow_id=workflow_id, workflow_version="1.0.0", actions=[])
        binding.state_store.save(WorkflowState.for_plan(f"{workflow_id}-run", plan))
    told: list[str] = []
    every: list[str] = []
    binding.add_settled_listener(told.append)
    binding.add_settled_listener(every.append, every_run=True)

    await binding._settled("render-existing-run")
    await binding._settled("full-report-run")

    assert told == ["full-report-run"]
    assert every == ["render-existing-run", "full-report-run"]
