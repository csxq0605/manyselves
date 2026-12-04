"""Pure steps through the Run's store: a rerun executes only what a change reaches."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest

from manyselves.runtime.retrievals import PROGRAM_STEP_REPLAY
from tests.packkit.fixtures.store_pack import steps
from tests.packkit.fixtures.store_pack.pack import PACK

START = UUID("60000000-0000-4000-8000-000000000001")


@pytest.fixture(autouse=True)
def _clean():
    steps.CALLS.clear()
    steps.OFFSET[0] = 0
    version = steps.add_up.version
    yield
    steps.add_up.version = version
    steps.OFFSET[0] = 0


def _replayed(workspace: Path, run_id: str) -> list[str]:
    path = workspace / "Work" / "runs" / run_id / "workflow-events.jsonl"
    events = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    return [str(event.get("action_id")) for event in events
            if event.get("kind") == "result.retrieved" and (event.get("data") or {}).get("rule") == PROGRAM_STEP_REPLAY]


async def _start(workspace: Path) -> tuple[Any, str]:
    binding = PACK(workspace=workspace, services=None)
    accepted = await binding.start(START, "add-numbers", {"numbers": [1, 2, 3]})
    return binding, accepted["run_id"]


async def _again(workspace: Path, run_id: str, **options: Any) -> Any:
    binding = PACK(workspace=workspace, services=None)
    steps.CALLS.clear()
    await binding.rerun(START, run_id, **options)
    return binding


def _line(binding: Any, run_id: str) -> str:
    return next(item["value"] for item in binding.get_outputs(run_id)["outputs"] if item["id"] == "report")["line"]


async def test_a_step_runs_again_only_when_its_own_input_changed(tmp_path: Path) -> None:
    binding, run_id = await _start(tmp_path)
    assert binding.get_run(run_id)["run"]["status"] == "completed"
    assert steps.CALLS == ["load-table", "add-up", "write-report"]
    state = json.loads((tmp_path / "Work/runs" / run_id / "runtime-state.json").read_text(encoding="utf-8"))
    assert "$ref" in json.dumps(state)  # the table is in the store, the state holds its reference

    # Nothing changed: everything replays.
    binding = await _again(tmp_path, run_id)
    assert steps.CALLS == []
    assert _line(binding, run_id) == "3 个数，合计 6"

    # add-up changed, its output did not: it runs, write-report replays.
    steps.add_up.version = "2"
    binding = await _again(tmp_path, run_id)
    assert steps.CALLS == ["add-up"]
    assert sorted(_replayed(tmp_path, run_id)) == ["load-table", "write-report"]

    # add-up changed and so did its output: write-report runs too; load-table still replays.
    steps.add_up.version = "3"
    steps.OFFSET[0] = 1
    binding = await _again(tmp_path, run_id)
    assert steps.CALLS == ["add-up", "write-report"]
    assert _line(binding, run_id) == "3 个数，合计 7"


async def test_a_replay_writes_the_delivered_file_back_and_publishes_again(tmp_path: Path) -> None:
    binding, run_id = await _start(tmp_path)
    report = tmp_path / "Outputs/report.txt"
    assert report.read_text(encoding="utf-8") == "3 个数，合计 6"
    report.unlink()
    await _again(tmp_path, run_id)
    assert steps.CALLS == []
    assert report.read_text(encoding="utf-8") == "3 个数，合计 6"
    run_dir = tmp_path / "Work/runs" / run_id
    entries = json.loads((run_dir / "store/entries.json").read_text(encoding="utf-8"))
    assert entries["table"]["by"] == "load-table" and entries["table"]["version"] == 2
    # The first version's names went with it.
    assert json.loads((run_dir / "versions/v1/store/entries.json").read_text(encoding="utf-8"))["table"]["version"] == 1


async def test_fresh_steps_run_whatever_their_record(tmp_path: Path) -> None:
    _binding, run_id = await _start(tmp_path)
    await _again(tmp_path, run_id, fresh=["load-table"])
    assert steps.CALLS == ["load-table"]
    await _again(tmp_path, run_id, fresh="all")
    assert steps.CALLS == ["load-table", "add-up", "write-report"]


async def test_why_names_the_part_of_a_pure_step_that_changed(tmp_path: Path) -> None:
    from manyselves.packkit.replay import why

    _binding, run_id = await _start(tmp_path)
    steps.add_up.version = "2"
    steps.OFFSET[0] = 1
    await _again(tmp_path, run_id)
    assert "代码" in why(tmp_path, run_id, "add-up")
    assert "参数 total" in why(tmp_path, run_id, "write-report")
    assert "重放" in why(tmp_path, run_id, "load-table")


def test_a_name_is_found_only_once_published_and_a_checked_step_with_reads_has_no_run_directory(tmp_path: Path) -> None:
    from manyselves.packkit.context import RuleContext, RunFrame, StepContext
    from manyselves.packkit.errors import PackRuntimeError
    from manyselves.runtime.run_store import RunStore

    frame = RunFrame("run-1", tmp_path, version=lambda: 1)
    store = RunStore(frame.run_dir)
    store.publish("table", store.put({"rows": [1, 2]}, type_name="m:Table"), by="load-table", scope="", version=1)
    ctx = StepContext(frame, "", legacy_files=False, reads=("table", "plan"))
    assert ctx.find("table", dict) == {"rows": [1, 2]}
    assert ctx.find("plan", dict) is None  # a branch that did not run published nothing
    with pytest.raises(PackRuntimeError, match="reads"):
        ctx.find("other", dict)
    # A model step that names what its rules read is checked from the store only.
    with pytest.raises(PackRuntimeError, match="reads"):
        RuleContext(frame, "", inputs={}, conversation_id=None, reads=("table",)).legacy
    assert RuleContext(frame, "", inputs={}, conversation_id=None).legacy.run_dir == frame.run_dir
