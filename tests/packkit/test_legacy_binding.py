"""LegacyTask and LegacySchema: a YAML capability written as a pack, the model seeing the same (09 S5, review §5.2).

The pack in ``fixtures/legacy_param`` is the built-in parameter-adjustment
capability in migration phase M: its workflow and Tool are written again in
Python, its agent, task and contracts are still the YAML ones.  The three
gates of the migration are checked on it: the same plan skeleton (G1), the
same behaviour with the same scripted model (G2), and a Run of the YAML
capability executed again with the pack's plan without asking the model (G3).
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

from manyselves.capabilities import load_builtin_capability_catalog
from manyselves.capabilities.parameter_adjustment.adapters.runtime import build_runtime_binding
from manyselves.kernel.definitions import DefinitionKind
from manyselves.kernel.executors import build_builtin_executor_registry
from manyselves.kernel.workflow import WorkflowCompiler
from manyselves.packkit.compiler import build
from manyselves.packkit.replay import compare_runs, replay_run
from manyselves.packkit.testing import ScriptedModel, Submit, plan_skeleton, run_flow
from tests.packkit.fixtures.legacy_param.pack import PACK

ENTRY = "parameter-adjustment"


def _model() -> ScriptedModel:
    return ScriptedModel({"adjust-parameter": lambda call: Submit({"value": max(10, call.input["value"])})})


def _turns(run_dir: Path) -> list[dict[str, Any]]:
    """What each recorded turn's key is made of."""

    records = [json.loads(path.read_text(encoding="utf-8")) for path in sorted((run_dir / "agent-memo").glob("*.json"))]
    return sorted(({"key": record["key"], **record["parts"]} for record in records), key=lambda item: item["key"])


def test_the_plan_is_the_yaml_one_but_its_check_of_the_tool_output() -> None:
    loaded = load_builtin_capability_catalog().require(ENTRY)
    yaml_plan = WorkflowCompiler(build_builtin_executor_registry()).compile(
        loaded.registry.require(DefinitionKind.WORKFLOW, ENTRY), loaded.registry)

    old = plan_skeleton(yaml_plan)
    # The YAML checks the Tool's output against its contract once more; a step's output is checked when it returns.
    assert old.pop(old.index("validate parameter-value")) == "validate parameter-value"
    assert plan_skeleton(build(PACK).plans[ENTRY]) == old


async def test_the_model_sees_what_it_saw_and_the_runs_do_the_same(tmp_path: Path) -> None:
    yaml_model, pack_model = _model(), _model()
    old = await run_flow(build_runtime_binding, ENTRY, {"value": 3}, model=yaml_model, workspace=tmp_path / "yaml")
    new = await run_flow(PACK, ENTRY, {"value": 3}, model=pack_model, workspace=tmp_path / "pack")

    assert old.status == new.status == "completed"
    assert old.result == new.result == 10
    assert [(call.step, call.input) for call in pack_model.calls] == [(call.step, call.input) for call in yaml_model.calls]
    assert [call.input for call in pack_model.calls] == [{"value": 3}]
    # Agent instructions, task message, Tool declarations, output structure and history: the turn's key is the same.
    assert _turns(new.run_dir) == _turns(old.run_dir)
    assert compare_runs(tmp_path / "yaml", old.run_id, new.run_id, other_workspace=tmp_path / "pack") == []


def test_a_run_of_the_yaml_capability_executed_with_the_pack_asks_the_model_nothing(tmp_path: Path) -> None:
    old = asyncio.run(run_flow(build_runtime_binding, ENTRY, {"value": 3}, model=_model(), workspace=tmp_path / "yaml"))

    report = replay_run(tmp_path / "yaml", old.run_id, into=tmp_path / "copy", factory=PACK)

    assert report.status == "completed"
    assert report.asked == [] and report.needs_model == []
    assert report.replayed_turns == ["adjust-parameter"]
    assert report.differences == []


def test_an_entry_may_keep_the_yaml_name_of_its_request_and_a_router_may_be_its_runtime() -> None:
    """A YAML request variable need not be a Python name; a pack whose YAML entrypoints keep their own
    binding names the router that sends each entrypoint to its binding (distribution's D1)."""

    from dataclasses import replace

    from manyselves.packkit import flow
    from manyselves.packkit.flow import Flow

    entry = PACK.entrypoints[0]
    assert isinstance(entry, Flow)
    renamed = flow(id=entry.id, max_iterations=entry.max_iterations, input_variable="parameter-request")(entry.fn)
    pack = replace(PACK, entrypoints=[renamed], runtime="some.module:route", module=PACK.module)

    compiled = build(pack)
    workflow = compiled.registry.require(DefinitionKind.WORKFLOW, ENTRY)
    assert workflow.input_variable == "parameter-request"
    assert compiled.plans[ENTRY].input_variable == "parameter-request"
    assert plan_skeleton(compiled.plans[ENTRY]) == plan_skeleton(build(PACK).plans[ENTRY])
    assert compiled.capability.runtime == "some.module:route"
    assert build(PACK).capability.runtime == f"{PACK.module}:PACK"
