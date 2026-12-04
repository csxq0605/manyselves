"""The diagnosis's steps after its base, replayed by content (E6): a changed step executes again, and what reads its result only if it changed.

The site the Tools and the steps read is kept in the Run's store
(``snapshot-site``); the register, the plan and the findings are published
there.  Executing a diagnosis again in place executes its base again (it
copies the source run's latest version) and keeps the site again; the same
content, so every step after it is replayed from its record unless its own
code changed, or what it reads did.  The model is asked nothing it was not
asked before.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest

from manyselves.capabilities.energy_efficiency.steps import diagnosis
from manyselves.packkit.testing import ModelGuard, same_behaviour
from manyselves.runtime.retrievals import PROGRAM_STEP_REPLAY
from tests.capabilities.energy_efficiency.test_energy_gates import _chain, _with_binding

BEFORE_THE_CHECK = {"diagnosis-assume", "diagnosis-plan", "investigate-question--check", "diagnosis-found",
                    "diagnosis-write-request"}
AFTER_THE_CHECK = {"diagnosis-fix-request", "diagnosis-settle"}


def _steps(workspace: Path, run_id: str) -> tuple[set[str], set[str]]:
    """The program steps of the Run's current version replayed from a record, and those executed."""

    path = workspace / "Work/runs" / run_id / "workflow-events.jsonl"
    events = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    invoked = [event["data"] for event in events if event.get("kind") == "tool.invoked"]
    replayed = {str(event["data"]["tool_id"]) for event in events
                if event.get("kind") == "result.retrieved" and event["data"].get("rule") == PROGRAM_STEP_REPLAY}
    return replayed, {str(data["tool_id"]) for data in invoked if not data.get("reused")}


@pytest.fixture
def _restore(monkeypatch: pytest.MonkeyPatch):
    version = diagnosis.diagnosis_check.version
    yield monkeypatch
    diagnosis.diagnosis_check.version = version


async def _again(workspace: Path, run_id: str) -> list[str]:
    guard = ModelGuard()

    async def again(binding: Any) -> None:
        await binding.rerun(UUID("60000000-0000-4000-8000-000000000070"), run_id)

    await _with_binding(workspace, guard, again)
    return sorted(guard.asked)


@pytest.mark.asyncio
async def test_a_changed_step_executes_and_what_reads_it_only_when_its_result_changed(tmp_path: Path, _restore: Any) -> None:
    chain, _models = await _chain(tmp_path)
    run_id = chain.runs["diagnosis-questions"]
    before = chain.recordings()["diagnosis-questions"]
    # The question that failed the first time is asked again and fails again; nothing else is asked.
    asked = ["investigate-question", "investigate-question--fix"]

    # The check's code changed, its result did not: the steps that read it are replayed.
    diagnosis.diagnosis_check.version = "changed"
    assert await _again(tmp_path, run_id) == asked
    replayed, executed = _steps(tmp_path, run_id)
    assert {"diagnosis-base", "snapshot-site", "diagnosis-check"} <= executed
    assert BEFORE_THE_CHECK | AFTER_THE_CHECK <= replayed
    assert not executed & (BEFORE_THE_CHECK | AFTER_THE_CHECK)

    # Its result changed too: they execute again, and nothing before it does.
    check_step = diagnosis.check_step
    _restore.setattr(diagnosis, "check_step", lambda site, draft: {**check_step(site, draft), "note": "changed"})
    diagnosis.diagnosis_check.version = "changed again"
    assert await _again(tmp_path, run_id) == asked
    replayed, executed = _steps(tmp_path, run_id)
    assert {"diagnosis-check"} | AFTER_THE_CHECK <= executed
    assert BEFORE_THE_CHECK <= replayed
    assert not executed & BEFORE_THE_CHECK
    assert same_behaviour(before, chain.recordings()["diagnosis-questions"]) == []
