"""A pack without YAML keeps a flow's own workflow id (``Pack.named_flows``), as ``LegacyYaml.called`` did.

Distribution's item and chief flows keep the ids the YAML gave them once
the YAML is gone: the run page names a map's items by them, and a Run the
YAML started is executed again under them.
"""

from __future__ import annotations

from pathlib import Path

from manyselves.packkit.compiler import build
from manyselves.packkit.testing import ScriptedModel, run_flow
from tests.packkit.fixtures.named_flows.pack import PACK

TEXT = {"text": "Hello Quiet World"}


def _workflows(pack) -> dict[str, object]:
    return {definition.id: definition for definition in build(pack).registry.all() if definition.kind == "workflow"}


def test_a_named_flow_is_one_workflow_under_its_own_id_that_each_and_a_call_reach() -> None:
    compiled = build(PACK)
    workflows = _workflows(PACK)

    assert {"mark-all", "mark-word", "join-marks"} <= set(workflows)
    assert not [workflow for workflow in workflows if "--" in workflow or "/" in workflow]
    (mapped,) = [action for action in compiled.actions["mark-all"] if action["kind"] == "map"]
    assert mapped["workflow"] == "mark-word"
    assert mapped["item_input_variable"] == "item" and mapped["key_input_variable"] == "item_key"
    (called,) = [action for action in compiled.actions["mark-all"] if action["kind"] == "subworkflow"]
    assert called["workflow"] == "join-marks"
    # Each parameter is read under its own name, as a YAML item workflow and subworkflow read them.
    item, joined = workflows["mark-word"], workflows["join-marks"]
    assert set(item.state) == {"item", "item_key"} and set(joined.state) == {"marks", "request"}


async def test_each_and_the_call_run_the_named_workflows(tmp_path: Path) -> None:
    run = await run_flow(PACK, "mark-all", TEXT, model=ScriptedModel({}), workspace=tmp_path)

    assert run.status == "completed", run.failure
    assert run.result == {"text": TEXT["text"], "marks": ["w1:HELLO", "w2:QUIET", "w3:WORLD"]}
