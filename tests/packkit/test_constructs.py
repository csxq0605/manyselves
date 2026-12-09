"""together, cases, in_order, repeat / again and stop: the plan they compile to, and a Run of it.

The plan is compared with the same flow written by hand in the YAML way
(``plan_skeleton``, 08 §4.2): a pack rewritten with these constructs must
give the same skeleton as the workflow it replaces.
"""

from __future__ import annotations

import asyncio
import json
import re
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest
import yaml

from manyselves.config.schema import AgentDefaults
from manyselves.kernel.definitions import DefinitionRegistry, WorkflowDefinition
from manyselves.kernel.executors import build_builtin_executor_registry
from manyselves.kernel.executors.base import RuntimeExecutionError
from manyselves.kernel.workflow import WorkflowCompiler
from manyselves.packkit.compiler import build
from manyselves.packkit.testing import plan_skeleton
from manyselves.runtime.loops.bus import MessageBus
from manyselves.runtime.services import RuntimeServicesView
from manyselves.runtime.testing.scripted_loop import ScriptedLoop
from tests.packkit.fixtures.constructs.pack import PACK
from tests.packkit.fixtures.constructs.roles import WRITER
from tests.packkit.fixtures.constructs.types import Item, Note

BY_HAND = """
id: run-all-by-hand
version: 0.1.0
description: the constructs flow, written as actions
input_variable: request
input_contract: request
output_contract: result
outputs: [constructs-result]
tasks: [note-item]
recovery: [typed-turn-recovery]
actions:
- {id: items, kind: invoke_tool, tool: split, input_variables: {request: request}, output_variable: items}
- {id: fan-out, kind: parallel, branches: {words: count, first: first}, join: gather}
- {id: count, kind: invoke_tool, tool: count-words, input_variables: {request: request}, output_variable: words}
- {id: count-done, kind: goto, target: gather}
- {id: first, kind: invoke_tool, tool: first-line, input_variables: {items: items}, output_variable: first}
- {id: first-done, kind: goto, target: gather}
- {id: gather, kind: join, parallel: fan-out, inputs: {words: words, first: first}, output_variable: both}
- {id: route-of, kind: set_variable, variable: route, value_variable: request, field: route}
- id: route
  kind: condition_group
  branches:
  - {condition: {variable: route, operator: eq, value: a}, target: mark-a}
  - {condition: {variable: route, operator: eq, value: b}, target: mark-b}
  default: mark-c
- {id: mark-a, kind: set_variable, variable: mark, value: 甲}
- {id: label-a, kind: invoke_tool, tool: route-label, input_variables: {request: request, mark: mark}, output_variable: label}
- {id: a-done, kind: goto, target: give-up-of}
- {id: mark-b, kind: set_variable, variable: mark, value: 乙}
- {id: label-b, kind: invoke_tool, tool: route-label, input_variables: {request: request, mark: mark}, output_variable: label}
- {id: b-done, kind: goto, target: give-up-of}
- {id: mark-c, kind: set_variable, variable: mark, value: 丙}
- {id: label-c, kind: invoke_tool, tool: route-label, input_variables: {request: request, mark: mark}, output_variable: label}
- {id: give-up-of, kind: set_variable, variable: give_up, value_variable: request, field: give_up}
- {id: give-up, kind: if, condition: {variable: give_up, operator: truthy}, then: stop, otherwise: open-notes}
- {id: stop, kind: fail_workflow, message: 按请求放弃}
- {id: open-notes, kind: create_conversation, agent: note-writer, conversation_key: notes, mode: run, output_variable: notes}
- {id: item-list, kind: set_variable, variable: item_list, value_variable: items, field: items}
- {id: notes-start, kind: set_variable, variable: written, value: []}
- {id: each-item, kind: for_each, items_variable: item_list, item_variable: item, body: note, after: words-of}
- {id: note, kind: invoke_agent, agent: note-writer, task: note-item, conversation_variable: notes, input_variable: item, output_variable: note}
- {id: keep-note, kind: append_variable, variable: written, value_variable: note}
- {id: next-item, kind: goto, target: each-item}
- {id: words-of, kind: set_variable, variable: count, value_variable: both, field: words}
- {id: bump, kind: invoke_tool, tool: bump, input_variables: {count: count, request: request}, output_variable: bumped}
- {id: done-of, kind: set_variable, variable: done, value_variable: bumped, field: done}
- {id: enough, kind: if, condition: {variable: done, operator: truthy}, then: first-of, otherwise: again}
- {id: again, kind: set_variable, variable: count, value_variable: bumped}
- {id: loop, kind: goto, target: bump}
- {id: first-of, kind: set_variable, variable: first_label, value_variable: both, field: first}
- {id: finish, kind: invoke_tool, tool: finish, input_variables: {words: bumped, first: first_label, route: label, notes: written}, output_variable: result}
- {id: publish, kind: publish_result, output: constructs-result, input_variable: result, output_name: constructs-result}
- {id: end, kind: end_workflow, output_variable: result, output_name: result}
"""


def test_the_constructs_compile_to_the_skeleton_of_the_hand_written_workflow() -> None:
    compiled = build(PACK)
    registry = DefinitionRegistry()
    for definition in compiled.registry.all():
        registry.register(definition)
    by_hand = WorkflowDefinition.model_validate(yaml.safe_load(BY_HAND))
    registry.register(by_hand)
    plan = WorkflowCompiler(build_builtin_executor_registry()).compile(by_hand, registry)

    generated = plan_skeleton(compiled.plans["run-all"])
    assert generated == plan_skeleton(plan)
    # Each construct is there, as its own kind of action.
    kinds = [action["kind"] for action in compiled.actions["run-all"]]
    for kind in ("parallel", "join", "condition_group", "for_each", "append_variable", "fail_workflow"):
        assert kind in kinds
    assert "again from: tool bump" in "\n".join(generated)


def test_the_method_map_has_a_stage_per_construct() -> None:
    stages = build(PACK).method_maps["run-all"]["stages"]

    kinds = {path.rsplit("/", 1)[-1]: stage["kind"] for path, stage in stages.items()}
    assert kinds["together-1"] == "together"
    assert kinds["cases-1"] == "cases"
    assert kinds["note-item"] == "in_order"
    assert kinds["repeat-1"] == "repeat"
    assert kinds["stop-1"] == "stop"
    assert stages["run-all/together-1"]["detail"] == {"branches": ["words", "first"]}
    # The loop's jump back belongs to the repeat.
    assert "run-all#repeat-1--loop" in stages["run-all/repeat-1"]["actionIds"]


def _writer(message: Any) -> tuple[Any, ...]:
    found = re.search(r'"key":\s*"(i\d)"', message.content)
    if '<task id="note-item">' not in message.content or found is None:
        return ("say", "")
    return ("submit", [{"key": found.group(1), "note": f"记 {found.group(1)}"}])


async def _run(workspace: Path, request: dict[str, Any]) -> tuple[Any, str]:
    bus = MessageBus()
    services = RuntimeServicesView(workspace=workspace, bus=bus, active_provider=object(),
                                   agent_defaults=AgentDefaults(), global_knowledge_root=None)
    binding = PACK(workspace=workspace, services=services,
                   loop_builder=lambda **kwargs: ScriptedLoop(bus, _writer, kwargs))
    task = asyncio.create_task(bus.process_queue())
    try:
        accepted = await binding.start(UUID("60000000-0000-4000-8000-000000000003"), "run-all", request)
        return binding, accepted["run_id"]
    finally:
        await binding.close()
        bus.shutdown()
        await task


@pytest.mark.parametrize(("route", "mark"), [("a", "甲"), ("b", "乙"), ("c", "丙")])
async def test_a_run_takes_every_construct(tmp_path: Path, route: str, mark: str) -> None:
    binding, run_id = await _run(tmp_path, {"text": "one two\nthree\nfour five six", "route": route, "rounds": 3})

    assert binding.get_run(run_id)["run"]["status"] == "completed"
    outputs = {item["id"]: item["value"] for item in binding.get_outputs(run_id)["outputs"]}
    assert outputs["constructs-result"] == {
        "words": 6 + 3,  # six words, three rounds
        "first": "one two",
        "route": f"{route}:{mark}",
        "notes": ["记 i1", "记 i2", "记 i3"],  # in order, one conversation
    }
    conversations = list((tmp_path / "Work" / "runs" / run_id / "conversations").glob("*.json"))
    assert len(conversations) == 1


async def test_stop_fails_the_run_with_its_message(tmp_path: Path) -> None:
    command = UUID("60000000-0000-4000-8000-000000000003")
    with pytest.raises(RuntimeExecutionError, match="按请求放弃"):
        await _run(tmp_path, {"text": "one", "give_up": True})

    bus = MessageBus()
    services = RuntimeServicesView(workspace=tmp_path, bus=bus, active_provider=object(),
                                   agent_defaults=AgentDefaults(), global_knowledge_root=None)
    binding = PACK(workspace=tmp_path, services=services)
    run = binding.get_run(binding.run_id_for(command, "run-all"))
    assert run["run"]["status"] == "failed"
    assert "按请求放弃" in json.dumps(run, ensure_ascii=False)


def test_a_pack_without_yaml_stops_an_each_on_a_program_error_unless_it_keeps_the_old_way(tmp_path: Path) -> None:
    from dataclasses import replace

    from manyselves.capabilities.energy_efficiency.pack import PACK as ENERGY

    services = RuntimeServicesView(workspace=tmp_path, bus=MessageBus(), active_provider=object(),
                                   agent_defaults=AgentDefaults(), global_knowledge_root=None)
    assert PACK(workspace=tmp_path, services=services)._map_failures == "strict"
    kept = replace(PACK, map_failures="legacy", module=PACK.module)
    assert kept(workspace=tmp_path, services=services)._map_failures == "legacy"
    # Energy keeps its items' program errors among their errors, as with its YAML (S4).
    assert ENERGY.map_failures == "legacy"


def test_duplicate_model_step_ids_raise_pk003() -> None:
    from dataclasses import replace

    from manyselves.packkit import conversation, flow, model_step
    from manyselves.packkit.errors import PackDefinitionError

    @model_step(id="dup-step", agent=WRITER, prompt="prompts/note-item.md")
    def first(item: Item) -> Note:
        """First."""

    @model_step(id="dup-step", agent=WRITER, prompt="prompts/note-item.md")
    def second(item: Item) -> Note:
        """Second."""

    @flow(id="dup-flow")
    def dup_flow(item: Item) -> Note:
        c = conversation(WRITER, key="main")
        first(item, conversation=c)
        return second(item, conversation=c)

    dup_pack = replace(PACK, entrypoints=[dup_flow], module=PACK.module)
    with pytest.raises(PackDefinitionError) as exc_info:
        build(dup_pack)
    assert exc_info.value.code == "PK003"
