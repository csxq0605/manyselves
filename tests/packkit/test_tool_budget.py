"""A model step's tool budget: from its input, free rejections, and what its fix round may still call."""

from __future__ import annotations

from pathlib import Path

import pytest

from manyselves.kernel.definitions import TaskDefinition
from manyselves.packkit.compiler.build import build
from manyselves.packkit.testing import ScriptedModel, Submit, UseTools, run_flow
from manyselves.runtime.definition_agent import turn_budget
from tests.packkit.fixtures.budget_pack.pack import PACK


def test_the_draft_takes_its_budget_from_the_input_and_the_fix_from_the_fix_request() -> None:
    compiled = build(PACK)
    tasks = {item.id: item for item in compiled.registry.all() if isinstance(item, TaskDefinition)}
    assert (tasks["count-up"].tool_budget, tasks["count-up"].free_rejections) == ("calls", 1)
    assert (tasks["count-up--fix"].tool_budget, tasks["count-up--fix"].free_rejections) == ("tool_budget", 1)
    assert turn_budget(tasks["count-up"], {"calls": 2}).limit == 2
    assert turn_budget(tasks["count-up--fix"], {"tool_budget": None}).limit is None
    with pytest.raises(ValueError, match="not a number"):
        turn_budget(tasks["count-up"], {"calls": "two"})


@pytest.mark.asyncio
async def test_calls_over_the_budget_are_not_run_and_the_fix_gets_what_was_left(tmp_path: Path) -> None:
    def draft(call):
        # Budget 2: a free rejection, two calls, a third not run.
        return UseTools([("budget-count", {"n": -1}), ("budget-count", {"n": 1}), ("budget-count", {"n": 2}),
                         ("budget-count", {"n": 3})],
                        then=lambda results: Submit({"key": call.input["key"], "note": ""}))

    def fix(call):
        assert call.input["tool_budget"] == 1  # 2 + 1 for the fix - 2 used; the free rejection and the one not run do not count
        return UseTools([("budget-count", {"n": 4}), ("budget-count", {"n": 5})],
                        then=lambda results: Submit({"key": call.origin_input["key"], "note": "数到 4"}))

    model = ScriptedModel({"count-up": draft, "count-up--fix": fix})
    run = await run_flow(PACK, "count", {"key": "a", "calls": 2}, model=model, workspace=tmp_path)
    assert run.status == "completed", run.failure
    assert run.result["value"]["note"] == "数到 4"
    states = [(entry.receipt, entry.state, entry.free) for entry in run.journal()]
    assert states == [("R1", "rejected", True), ("R2", "ok", False), ("R3", "ok", False), ("R4", "not_run", False),
                      ("R5", "ok", False), ("R6", "not_run", False)]


@pytest.mark.asyncio
async def test_a_scripted_answer_that_raises_fails_the_test_instead_of_hanging(tmp_path: Path) -> None:
    def broken(call):
        raise AssertionError("the script's own check")

    with pytest.raises(AssertionError, match="the script's own check"):
        await run_flow(PACK, "count", {"key": "a", "calls": 1}, model=ScriptedModel({"count-up": broken}),
                       workspace=tmp_path)
