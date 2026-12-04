"""Migration phase M: a YAML entrypoint over a flow already written in Python (D2's front half).

The pack in ``fixtures/legacy_called`` keeps a YAML entrypoint (``review``)
that calls the Python flow ``tidy-text`` by its workflow id
(``LegacyYaml.called``).  The YAML part's Tool gets the platform's services
and runs in its run context; the flow reads a text two ways side by side
(one of them an ``async def`` step), passes ``together``'s results on whole,
and hands the kernel a YAML contract's value as its step made it.  A YAML
map runs a Python item flow, which reads the item and its key under the
YAML's names, and a Python subworkflow takes two of the YAML's variables
(D3's ledger items).  A Python ``each`` over that item flow runs the same
workflow under its own id (D4's chief, whose maps the run page names by it).
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

from manyselves.packkit.compiler import build
from manyselves.packkit.testing import ScriptedModel, run_flow
from tests.packkit.fixtures.legacy_called.pack import PACK

TEXT = {"text": "Hello Quiet World"}
TIDIED = "HELLO QUIET WORLD / hello quiet world"


async def _run(entry: str, workspace: Path, *, knowledge: Path | None = None, **options: Any):
    """``run_flow`` with the platform's knowledge base set (``global_knowledge_root``)."""

    from manyselves.config.schema import AgentDefaults
    from manyselves.packkit.flowtest import _flow_run, _settle
    from manyselves.runtime.loops.bus import MessageBus
    from manyselves.runtime.services import RuntimeServicesView

    if knowledge is None:
        return await run_flow(PACK, entry, TEXT, model=ScriptedModel({}), workspace=workspace, **options)
    bus = MessageBus()
    services = RuntimeServicesView(workspace=workspace, bus=bus, active_provider=object(),
                                   agent_defaults=AgentDefaults(), global_knowledge_root=knowledge)
    binding = PACK(workspace=workspace, services=services)
    task = asyncio.create_task(bus.process_queue())
    try:
        from uuid import UUID

        command = UUID("70000000-0000-4000-8000-000000000001")
        run_id = binding.run_id_for(command, entry)
        await _settle(binding, run_id, lambda: binding.start(command, entry, TEXT), {})
        return _flow_run(PACK, entry, workspace, binding, run_id, None)
    finally:
        await binding.close()
        bus.shutdown()
        await task


def test_the_called_flow_is_one_workflow_under_its_own_id_reading_the_yamls_variable() -> None:
    compiled = build(PACK)
    workflows = {definition.id: definition for definition in compiled.registry.all() if definition.kind == "workflow"}

    assert "tidy-text" in workflows and "legacy-called/tidy-text" not in workflows
    assert workflows["tidy-text"].input_variable == "text-in"
    # Not an entrypoint of its own: only the YAML and the Python flows call it.
    assert set(compiled.capability.entrypoints) == {"tidy-direct", "confirm", "mark-all", "review",
                                                    "review-items"}
    # A Python call reaches the same workflow, its text where the YAML puts it.
    (call,) = [action for action in compiled.actions["tidy-direct"] if action["kind"] == "subworkflow"]
    assert call["workflow"] == "tidy-text"
    assert list(call["input_variables"]) == ["text-in"]


async def test_the_yaml_entry_runs_the_python_flow_with_its_own_tools_and_context(tmp_path: Path) -> None:
    run = await _run("review", tmp_path, knowledge=tmp_path / "kb")

    assert run.status == "completed", run.failure
    assert run.result == {
        "text": TIDIED,
        # The step read the knowledge base; the YAML part's Tool got the services and its run context.
        "knowledge": "kb",
        "services_knowledge": "kb",
        "scope": f"run {run.run_id}",
    }


async def test_a_python_call_of_the_called_flow_reaches_it_too(tmp_path: Path) -> None:
    run = await _run("tidy-direct", tmp_path)

    assert run.status == "completed", run.failure
    # The kernel kept the value its step made: checked again, it would refuse itself.
    assert run.result == {"reading": {"text": TIDIED}, "knowledge": None}


async def test_ask_and_publish_keep_the_names_they_are_given(tmp_path: Path) -> None:
    actions = [action["id"] for action in build(PACK).actions["confirm"]]
    assert "confirm-it" in actions and "show-it" in actions

    waiting = await run_flow(PACK, "confirm", TEXT, model=ScriptedModel({}), workspace=tmp_path / "wait")
    assert waiting.status == "waiting"
    assert [item["input_id"] for item in waiting.state.waiting_input and [waiting.state.waiting_input]] == ["confirm-it"]

    done = await run_flow(PACK, "confirm", TEXT, model=ScriptedModel({}), workspace=tmp_path / "done",
                          answers_for_ask={"confirm-text": {"text": "ok"}})
    assert done.status == "completed"
    assert done.outputs["shown-text"] == {"text": "ok"}


def test_called_flows_of_several_parameters_read_each_under_its_own_name() -> None:
    workflows = {definition.id: definition for definition in build(PACK).registry.all() if definition.kind == "workflow"}

    item, joined = workflows["mark-word"], workflows["join-marks"]
    # As a YAML item workflow declares them: no request of its own, its variables in its state.
    assert item.input_variable is None and item.input_contract is None
    assert set(item.state) == {"item", "item_key"}
    assert joined.input_variable is None and set(joined.state) == {"marks", "request"}
    assert joined.output_contract is not None


async def test_a_yaml_map_runs_the_python_item_flow_with_its_key(tmp_path: Path) -> None:
    run = await _run("review-items", tmp_path)

    assert run.status == "completed", run.failure
    assert run.result == {"text": TEXT["text"], "marks": ["w1:HELLO", "w2:QUIET", "w3:WORLD"]}


def test_each_over_a_called_flow_maps_that_workflow_under_its_own_id() -> None:
    compiled = build(PACK)
    workflows = {definition.id for definition in compiled.registry.all() if definition.kind == "workflow"}

    (mapped,) = [action for action in compiled.actions["mark-all"] if action["kind"] == "map"]
    # The one item workflow the YAML maps, reading the item and its key where the YAML puts them.
    assert mapped["workflow"] == "mark-word"
    assert mapped["item_input_variable"] == "item" and mapped["key_input_variable"] == "item_key"
    assert not [workflow for workflow in workflows if "--" in workflow]


async def test_each_over_a_called_flow_gives_what_the_yaml_map_gives(tmp_path: Path) -> None:
    run = await run_flow(PACK, "mark-all", TEXT, model=ScriptedModel({}), workspace=tmp_path)

    assert run.status == "completed", run.failure
    assert run.result == {"text": TEXT["text"], "marks": ["w1:HELLO", "w2:QUIET", "w3:WORLD"]}
