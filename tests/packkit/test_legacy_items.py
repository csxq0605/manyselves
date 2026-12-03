"""Migration phase M: a pack's flow running an item workflow still written in YAML, and what came with it.

The pack in ``fixtures/legacy_items`` notes every text of a batch; the
note of one text is the YAML workflow ``note-item``, run by
``each(..., LegacyFlow("note-item", key="note_key"))``.  It also builds a
step's request from flow values (``value({...})``), calls a step that reads
only its Run, and has a strict entry whose failed note fails the Run
(``on_error="fail"``).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from manyselves.packkit import LegacyFlow, each, flow, value
from manyselves.packkit.compiler import build
from manyselves.packkit.errors import PackDefinitionError, TraceError
from manyselves.packkit.testing import Say, ScriptedModel, Submit, plan_skeleton, run_flow
from tests.packkit.fixtures.legacy_items.pack import PACK, Batch

TEXTS = Batch(texts=["一", "二", "三"])


def _map(entry: str) -> dict[str, Any]:
    (action,) = [action for action in build(PACK).actions[entry] if action["kind"] == "map"]
    return action


def test_the_yaml_item_workflow_is_mapped_over_by_its_own_id_and_key_variable() -> None:
    action = _map("notes")

    assert action["workflow"] == "note-item"
    assert action["item_input_variable"] == "item"
    assert action["key_input_variable"] == "note_key"
    assert set(action["input_variables"]) == {"prefix"}
    assert "errors_variable" in action and action["max_concurrency"] == 2
    # The strict entry keeps no errors: an item that fails fails the Run.
    assert "errors_variable" not in _map("notes-strict")
    skeleton = plan_skeleton(build(PACK).plans["notes"])
    assert "  conv create note[key of tool split-texts.items]" in skeleton
    assert any(line.startswith("tool gather-notes") for line in skeleton)


def test_a_record_of_flow_values_and_a_step_without_parameters_are_plain_kernel_actions() -> None:
    actions = build(PACK).actions["notes"]
    stamp = next(action for action in actions if action.get("tool") == "stamp-run")
    assert set(stamp) >= {"input_variable"} and "input_variables" not in stamp
    records = [action for action in actions if action["kind"] == "set_variable" and action.get("value_variables")]
    assert [sorted(action["value_variables"]) for action in records] == [["failed", "stamp", "written"]]


async def test_the_notes_are_written_by_the_yaml_workflow_and_a_failed_one_is_named(tmp_path: Path) -> None:
    model = _model()
    run = await run_flow(PACK, "notes", TEXTS, model=model, workspace=tmp_path)

    assert run.status == "completed"
    assert sorted(run.result["notes"]) == ["T1", "T3"]
    assert run.result["notes"]["T3"] == {"key": "T3", "note": "注：三"}
    assert list(run.result["errors"]) == ["T2"]
    assert run.result["stamp"] == run.run_id
    assert sorted({call.input["key"] for call in model.asked("write-note")}) == ["T1", "T2", "T3"]


async def test_with_on_error_fail_a_failed_note_fails_the_run(tmp_path: Path) -> None:
    run = await run_flow(PACK, "notes-strict", TEXTS, model=_model(), workspace=tmp_path)

    assert run.status == "failed"


def test_a_yaml_workflow_that_is_not_there_is_named() -> None:
    @flow(id="missing")
    def missing(batch: Batch) -> Any:
        return each(value([{"key": "a"}], type=list[dict[str, Any]]), LegacyFlow("no-such-workflow"), key="key").results

    from dataclasses import replace

    with pytest.raises(PackDefinitionError, match="no-such-workflow"):
        build(replace(PACK, entrypoints=[missing]))


def test_a_list_holding_flow_values_is_refused() -> None:
    @flow(id="listed")
    def listed(batch: Batch) -> Any:
        return value({"texts": [batch.texts]})

    from dataclasses import replace

    with pytest.raises((PackDefinitionError, TraceError), match="列表"):
        build(replace(PACK, entrypoints=[listed]))


def _model() -> ScriptedModel:
    def note(call: Any) -> Any:
        request = call.input
        return Say() if request["key"] == "T2" else Submit({"key": request["key"], "note": f"注：{request['text']}"})

    return ScriptedModel({"write-note": note})
