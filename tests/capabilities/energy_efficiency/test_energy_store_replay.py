"""Replay a persisted energy diagnosis and invalidate its check by code digest."""
from pathlib import Path

import pytest

from manyselves.capabilities.energy_efficiency import workflows
from manyselves.capabilities.energy_efficiency.pack import PACK
from manyselves.capabilities.energy_efficiency.types import DiagnosisReport, WriteSet
from manyselves.runtime.durable import RunContext
from manyselves.runtime.durable_binding import _RunDriver
from tests.capabilities.energy_efficiency.test_energy_gates import _chain, assert_delivery


@pytest.mark.asyncio
async def test_diagnosis_step_replay_and_code_change(tmp_path: Path) -> None:
    chain, _ = await _chain(tmp_path)
    run_id = chain.runs["diagnosis-questions"]
    binding = PACK(workspace=tmp_path, services=None)
    state = binding.state_store.load(run_id)
    assert state.steps["plan-diagnosis-combined"].status == "completed"
    assert "draft-diagnosis-assumptions" not in state.steps and "plan-diagnosis" not in state.steps
    assert {workflows.SITE, workflows.REGISTER, workflows.PLAN, workflows.FINDINGS} <= state.store.keys()
    ctx = RunContext(_RunDriver(binding, state))
    draft_value = state.steps.get("diagnosis-assemble", state.steps.get("write-diagnosis")).value
    draft = DiagnosisReport.model_validate(draft_value)
    written = ctx.read(workflows.FINDINGS, WriteSet).request
    calls = []

    def check():
        calls.append("check")
        return workflows.diagnosis_check(ctx, draft, written)

    original = state.steps["diagnosis-check"].value
    assert await ctx.step("diagnosis-check", check, code_digest="v1") == original
    assert not calls
    assert await ctx.step("diagnosis-check", check, code_digest="v2") == original
    assert calls == ["check"]
    updated = binding.state_store.load(run_id)
    assert updated.steps["diagnosis-check"].code_digest == "v2"
    replay = RunContext(_RunDriver(binding, updated))
    assert await replay.step("diagnosis-check", check, code_digest="v2") == original
    assert calls == ["check"]
    assert updated.published == state.published
    await binding.close()
    for name, rid in chain.runs.items():
        assert_delivery(tmp_path, name, rid)
