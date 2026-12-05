"""``Pack.start`` making the request, run variables, ``Pack.rerun`` and ``Pack.run_context`` (distribution's D5).

full-report projects its public form into the request its flow reads,
freezes the project when it starts, and is executed again as a revision of
the version just archived: the revision is a variable of the Run of its
own, read only by the ledger, so every step before the ledger sees the
same request and is replayed.  ``fixtures/rerun_pack`` does the same with
one step.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from manyselves.packkit import flow
from manyselves.packkit.compiler import build
from manyselves.packkit.errors import PackDefinitionError
from manyselves.packkit.testing import ScriptedModel, rerun_flow, run_flow
from tests.packkit.fixtures.rerun_pack.pack import PACK, Form

ENTRY = "echo-note"


def _start_input(run_dir: Path) -> dict:
    return json.loads((run_dir / "start-input.json").read_text(encoding="utf-8"))


def test_a_run_variable_is_state_of_the_entry_none_until_given() -> None:
    compiled = build(PACK)
    workflow = next(definition for definition in compiled.registry.all()
                    if definition.kind == "workflow" and definition.id == ENTRY)

    assert workflow.input_variable == "form"
    assert workflow.state == {"revision": None}
    assert compiled.workflows[ENTRY].run_variables == ["revision"]


def test_a_run_variable_defaults_to_none_and_the_request_is_the_one_positional_parameter() -> None:
    from manyselves.packkit import Pack

    @flow(id="given-default")
    def given_default(form: Form, *, revision: str | None = "first") -> Form:
        return form

    @flow(id="two-requests")
    def two_requests(form: Form, other: Form) -> Form:
        return form

    for entry in (given_default, two_requests):
        with pytest.raises(PackDefinitionError) as raised:
            build(Pack(id="bad-entry", version="1.0.0", description="bad", entrypoints=[entry]))
        assert raised.value.code == "PK023"


async def test_the_flow_reads_the_request_start_made_in_the_runs_context(tmp_path: Path) -> None:
    run = await run_flow(PACK, ENTRY, {"note": "  first note  "}, model=ScriptedModel({}), workspace=tmp_path)

    assert run.status == "completed", run.failure
    assert run.result == {"note": "first note", "operation": "echo", "ask": None, "base_version": None,
                          "scope": f"run {run.run_id}"}
    assert _start_input(run.run_dir) == {"form": {"note": "first note", "operation": "echo"}}


async def test_a_revision_is_a_run_variable_kept_when_the_run_is_executed_again(tmp_path: Path) -> None:
    first = await run_flow(PACK, ENTRY, {"note": "first note"}, model=ScriptedModel({}), workspace=tmp_path)

    revised = await rerun_flow(first, values={"ask": "shorter"})
    assert revised.status == "completed", revised.failure
    assert revised.version == 2
    assert revised.result["ask"] == "shorter" and revised.result["base_version"] == 1
    assert revised.result["note"] == "first note"
    assert _start_input(revised.run_dir) == {
        "form": {"note": "first note", "operation": "echo"},
        "revision": {"ask": "shorter", "base_version": 1},
    }

    # Executed again without a revision, the version stays the revision it was, on the same base.
    again = await rerun_flow(revised)
    assert again.status == "completed", again.failure
    assert again.version == 3
    assert (again.result["ask"], again.result["base_version"]) == ("shorter", 1)


async def test_a_revision_the_hook_turns_away_leaves_the_run_as_it_was(tmp_path: Path) -> None:
    from manyselves.runtime.capability_binding import CapabilityRunInputError

    first = await run_flow(PACK, ENTRY, {"note": "first note"}, model=ScriptedModel({}), workspace=tmp_path)
    (first.run_dir / "note.txt").unlink()

    with pytest.raises(CapabilityRunInputError, match="上一版没有写出要修改的内容"):
        await rerun_flow(first, values={"ask": "shorter"})
    # The archived version is put back.
    assert not (first.run_dir / "versions" / "v1").exists()
    assert _start_input(first.run_dir) == {"form": {"note": "first note", "operation": "echo"}}


async def test_a_run_started_before_its_entry_was_a_packs_drops_the_variables_the_entry_lacks(
    tmp_path: Path,
) -> None:
    first = await run_flow(PACK, ENTRY, {"note": "first note"}, model=ScriptedModel({}), workspace=tmp_path)
    saved = first.run_dir / "start-input.json"
    # As a YAML entrypoint saved it: the run id in a variable of its own.
    saved.write_text(json.dumps({**_start_input(first.run_dir), "run-id": first.run_id}), encoding="utf-8")

    again = await rerun_flow(first)
    assert again.status == "completed", again.failure
    assert _start_input(again.run_dir) == {"form": {"note": "first note", "operation": "echo"}, "revision": None}
