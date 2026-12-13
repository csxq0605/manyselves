"""Evidence policies, durable suspension and supplementary preparation."""

from __future__ import annotations

from dataclasses import replace
from uuid import UUID

import pytest

from manyselves.capabilities.distribution_reporting import workflows
from manyselves.capabilities.distribution_reporting.domain.coverage import (
    evaluate_coverage,
)
from manyselves.capabilities.distribution_reporting.pack import PACK
from manyselves.capabilities.distribution_reporting.runtime.models.preparation import (
    PreparationContext,
)
from manyselves.capabilities.distribution_reporting.runtime.models.reporting import (
    ReportRequest,
)
from manyselves.config.schema import AgentDefaults
from manyselves.runtime.durable import BusinessError, durable_flow
from manyselves.runtime.loops.bus import MessageBus
from manyselves.runtime.services import RuntimeServicesView
from tests.capabilities.distribution_reporting.support import write_front_project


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



def _binding(tmp_path):
    @durable_flow("readiness")
    async def readiness(values, ctx):
        request = _request(values["policy"])
        context = PreparationContext(
            run_id=ctx.run_id, request=request, coverage_matrix=evaluate_coverage(request, []),
        )
        return await workflows.evidence_readiness(context, ctx)

    pack = replace(PACK, entrypoints=[readiness], start=None, rerun=None)
    services = RuntimeServicesView(
        workspace=tmp_path, bus=MessageBus(), active_provider=None, agent_defaults=AgentDefaults(),
        global_knowledge_root=None,
    )
    return pack(workspace=tmp_path, services=services)


@pytest.mark.asyncio
@pytest.mark.parametrize("policy", ["draft", "skip", "block"])
async def test_policy_routes_without_a_model(tmp_path, policy):
    binding = _binding(tmp_path)
    command = UUID(int=1)
    run_id = binding.run_id_for(command, "readiness")
    if policy == "block":
        with pytest.raises(BusinessError, match="blocked"):
            await binding.start(command, "readiness", {"policy": policy})
        assert binding.get_run(run_id)["run"]["status"] == "failed"
    else:
        await binding.start(command, "readiness", {"policy": policy})
        assert binding.get_run(run_id)["run"]["status"] == "completed"
        assert binding.state_store.load(run_id).result["request"]["missing_evidence_policy"] == policy
    await binding.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("action", ["draft", "skip", "stop"])
async def test_ask_resumes_the_same_run(tmp_path, action):
    binding = _binding(tmp_path)
    run_id = (await binding.start(UUID(int=1), "readiness", {"policy": "ask"}))["run_id"]
    waiting, = binding.get_run(run_id)["waiting_input"]
    readiness = binding.state_store.load(run_id).published["readiness"].value
    assert readiness["status"] == "waiting"
    assert readiness["missing_evidence"] and readiness["affected_modules"]
    await binding.close()
    binding = _binding(tmp_path)
    await binding.provide_input(UUID(int=2), run_id, input_id=waiting["input_id"], values={"action": action})
    await binding.close()
    state = binding.state_store.load(run_id)
    assert state.status.value == ("failed" if action == "stop" else "completed")
    assert state.waiting_input is None
    assert state.provided_inputs[waiting["input_id"]]["action"] == action


@pytest.mark.asyncio
async def test_supplement_repeats_preparation_before_asking_again(tmp_path):
    write_front_project(tmp_path)
    binding = PACK(workspace=tmp_path, services=_binding(tmp_path).services)
    request = {"instruction": "Prepare report", "missing_evidence_policy": "ask"}
    run_id = (await binding.start(UUID(int=1), "full-report", request))["run_id"]
    waiting, = binding.get_run(run_id)["waiting_input"]
    await binding.provide_input(
        UUID(int=2), run_id, input_id=waiting["input_id"],
        values={"action": "supplement", "supplements": [{"id": "US-1", "content": "new evidence"}]},
    )
    await binding.close()
    state = binding.state_store.load(run_id)
    assert state.waiting_input is not None, state.error
    assert state.waiting_input.input_id != waiting["input_id"]
    assert "supplement-1/evaluate_coverage" in state.steps
    assert state.published["readiness"].value["request"]["user_supplements"][0]["content"] == "new evidence"
    assert not state.conversations
