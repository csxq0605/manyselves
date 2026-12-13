"""The migration gates: plan skeletons, recordings of finished runs, the model guard."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from manyselves.kernel.workflow.models import ResolvedPlan
from manyselves.packkit.testing import (
    ModelGuard,
    Recording,
    plan_skeleton,
    record_run,
    same_behaviour,
)


def _plan(workflow_id: str, actions: list[dict[str, Any]], **extra: Any) -> ResolvedPlan:
    return ResolvedPlan.model_validate({"workflow_id": workflow_id, "workflow_version": "1", "actions": actions, **extra})


def _item_plan() -> ResolvedPlan:
    return _plan(
        "per-question",
        [
            {"id": "fork", "kind": "fork_conversation", "source_variable": "shared", "conversation_key": "ask", "key_variable": "key", "output_variable": "mine"},
            {"id": "ask", "kind": "invoke_agent", "agent": "writer", "task": "investigate", "conversation_variable": "mine", "input_variable": "item", "output_variable": "found"},
            {"id": "done", "kind": "end_workflow", "output_variable": "found"},
        ],
        initial_state={"shared": None, "item": None, "key": None},
    )


def _root_plan() -> ResolvedPlan:
    return _plan(
        "diagnose",
        [
            {"id": "pack", "kind": "set_variable", "variable": "base_input", "value_variables": {"request": "request"}},
            {"id": "base", "kind": "invoke_tool", "tool": "old-base", "input_variable": "base_input", "output_variable": "base"},
            {"id": "mode", "kind": "set_variable", "variable": "mode", "value_variable": "base", "field": "mode"},
            {"id": "open", "kind": "create_conversation", "agent": "writer", "conversation_key": "reading", "output_variable": "conversation"},
            {"id": "route", "kind": "if", "condition": {"variable": "mode", "operator": "eq", "value": "direct"}, "then": "write", "otherwise": "plan"},
            {"id": "plan", "kind": "invoke_tool", "tool": "plan-questions", "input_variable": "base", "output_variable": "plan"},
            {"id": "questions", "kind": "set_variable", "variable": "questions", "value_variable": "plan", "field": "questions"},
            {"id": "each", "kind": "map", "items_variable": "questions", "key_field": "key", "workflow": "per-question", "key_input_variable": "key", "input_variables": {"shared": "conversation"}, "output_variable": "findings", "errors_variable": "failed", "max_concurrency": 4},
            {"id": "write", "kind": "invoke_agent", "agent": "writer", "task": "write", "conversation_variable": "conversation", "input_variable": "base", "output_variable": "draft"},
            {"id": "check", "kind": "invoke_tool", "tool": "check", "input_variable": "draft", "output_variable": "checked"},
            {"id": "again", "kind": "if", "condition": {"variable": "checked", "operator": "falsy"}, "then": "write", "otherwise": "end"},
            {"id": "end", "kind": "end_workflow", "output_variable": "checked"},
        ],
        input_variable="request",
        subworkflow_plans={"per-question": _item_plan()},
    )


def test_a_skeleton_has_one_line_per_step_in_control_flow_order() -> None:
    lines = plan_skeleton(_root_plan(), tool_map={"old-base": "prepare-base"})

    assert lines == [
        "tool prepare-base",
        "conv create reading",
        'if tool prepare-base.mode eq "direct"',
        "  then:",
        "    (nothing)",
        "  else:",
        "    tool plan-questions",
        "    map over tool plan-questions.questions key=key x4 errors",
        "      conv fork ask[key of tool plan-questions.questions] from reading",
        "      agent writer investigate in ask[key of tool plan-questions.questions] < reading",
        "      end_workflow result <- agent investigate",
        "agent writer write in reading",
        "tool check",
        "if tool check falsy",
        "  then:",
        "    again from: agent writer write in reading",
        "  else:",
        "    (nothing)",
        "end_workflow result <- tool check",
    ]


def test_a_skeleton_ignores_how_values_are_carried() -> None:
    # The same steps, the values carried through other variables and action ids.
    plan = _root_plan()
    renamed = plan.model_copy(deep=True)
    for action in renamed.actions:
        action.id = f"x-{action.id}"
        if action.kind == "if":
            action.then, action.otherwise = f"x-{action.then}", f"x-{action.otherwise}"
    assert plan_skeleton(renamed, tool_map={"old-base": "prepare-base"}) == plan_skeleton(plan, tool_map={"old-base": "prepare-base"})


def test_loops_parallel_branches_and_cases() -> None:
    plan = _plan(
        "lanes",
        [
            {"id": "split", "kind": "parallel", "branches": {"a": "read-a", "b": "read-b"}, "join": "join"},
            {"id": "read-a", "kind": "invoke_tool", "tool": "read", "input_variable": "x", "output_variable": "ra"},
            {"id": "to-join", "kind": "goto", "target": "join"},
            {"id": "read-b", "kind": "for_each", "items_variable": "photos", "item_variable": "photo", "body": "look", "after": "join"},
            {"id": "look", "kind": "invoke_tool", "tool": "look", "input_variable": "photo", "output_variable": "seen"},
            {"id": "next", "kind": "goto", "target": "read-b"},
            {"id": "join", "kind": "join", "parallel": "split", "inputs": {"a": "ra", "b": "seen"}, "output_variable": "both"},
            {"id": "pick", "kind": "condition_group", "branches": [{"condition": {"variable": "both", "operator": "truthy"}, "target": "ask"}], "default": "end"},
            {"id": "ask", "kind": "request_input", "interaction": "decide", "output_variable": "answer"},
            {"id": "end", "kind": "end_workflow", "output_variable": "both"},
        ],
        initial_state={"x": None, "photos": []},
    )
    assert plan_skeleton(plan) == [
        "together x2",
        "  branch a:",
        "    tool read",
        "  branch b:",
        "    each $photos",
        "      tool look",
        "cases",
        "  when {a: tool read, b: tool look} truthy:",
        "    request_input decide",
        "  otherwise:",
        "    (nothing)",
        "end_workflow result <- {a: tool read, b: tool look}",
    ]


# -- recordings -------------------------------------------------------------------------------

RUN = "diagnose-60000000000040008000000000000002"
SOURCE = "candidates-60000000000040008000000000000001"


def _run_dir(workspace: Path, *, turns: list[tuple[str, str]], page: str, failed: bool = False) -> Path:
    run_dir = workspace / "Work" / "runs" / RUN
    (run_dir / "out").mkdir(parents=True)
    (run_dir / "journal").mkdir()
    (run_dir / "resolved-plan.json").write_text(_root_plan().model_dump_json(), encoding="utf-8")
    page_path = f"Work/runs/{RUN}/out/page.md"
    state = {"status": "completed", "outputs": {"report": {"run_id": RUN, "source": SOURCE, "at": "2026-12-03T01:02:03.456+00:00", "files": [page_path], "where": str(workspace / page_path)}}}
    (run_dir / "runtime-state.json").write_text(json.dumps(state), encoding="utf-8")
    (run_dir / "out" / "page.md").write_text(page.replace("<run>", RUN), encoding="utf-8", newline="")
    events = [{"kind": "conversation.forked", "workflow_id": "diagnose", "data": {"conversation_id": f"run:{RUN}:writer:ask:Q1", "forked_from": f"run:{RUN}:writer:reading"}}]
    events += [{"kind": "agent.invoked", "workflow_id": "diagnose", "data": {"task_id": task, "conversation_id": f"run:{RUN}:writer:{conv}"}} for task, conv in turns]
    events += [{"kind": "tool.invoked", "workflow_id": "diagnose", "data": {"tool_id": "check"}}]
    if failed:
        events.append({"kind": "action.failed", "workflow_id": "per-question", "action_id": "ask"})
    (run_dir / "workflow-events.jsonl").write_text("".join(json.dumps(event) + "\n" for event in events), encoding="utf-8")
    calls = [{"conversation_id": f"run:{RUN}:writer:ask:Q1", "number": 1, "tool": "read-data", "state": "ok"}]
    (run_dir / "journal" / "calls.jsonl").write_text("".join(json.dumps(call) + "\n" for call in calls), encoding="utf-8")
    return run_dir


def test_a_recording_reads_a_finished_run_with_ids_and_times_replaced(tmp_path: Path) -> None:
    _run_dir(tmp_path, turns=[("investigate", "ask:Q1"), ("write", "reading")], page="# <run>\r\nline\r\n", failed=True)

    recording = record_run(tmp_path, RUN)

    assert recording.turns == [("investigate", "writer:ask:Q1", "writer:reading"), ("write", "writer:reading", "")]
    assert recording.failed_turns == [("per-question", "investigate")]
    assert recording.tool_calls == [("writer:ask:Q1", "read-data", "ok")]
    assert recording.steps == ["diagnose:check"]
    assert recording.outputs == {"report": {"run_id": "<run>", "source": "<candidates>", "at": "<time>", "files": ["Work/runs/<run>/out/page.md"], "where": "<workspace>/Work/runs/<run>/out/page.md"}}
    assert list(recording.files) == ["out/page.md"]
    assert Recording.from_json(recording.to_json()) == recording


def test_same_behaviour_lists_what_differs(tmp_path: Path) -> None:
    old = record_run(_run_dir(tmp_path / "a", turns=[("investigate", "ask:Q1"), ("write", "reading")], page="# <run>\nline\n").parents[2], RUN)
    # Line endings and the order turns of different conversations finished in do not count.
    same = record_run(_run_dir(tmp_path / "b", turns=[("write", "reading"), ("investigate", "ask:Q1")], page="# <run>\r\nline\r\n").parents[2], RUN)
    assert same_behaviour(old, same) == []

    other = record_run(_run_dir(tmp_path / "c", turns=[("investigate-v2", "ask:Q1"), ("write", "reading")], page="# <run>\nother\n").parents[2], RUN)
    differences = same_behaviour(old, other)
    assert differences == ["turns in writer:ask:Q1: ['investigate'] -> ['investigate-v2']", "file out/page.md: content differs"]
    assert same_behaviour(old, other, renamed={"investigate": "investigate-v2"}) == ["file out/page.md: content differs"]



def _with_json(run_dir: Path, data: str, lines: str) -> Path:
    (run_dir / "out" / "data.json").write_text(data, encoding="utf-8")
    (run_dir / "out" / "rows.jsonl").write_text(lines, encoding="utf-8")
    return run_dir.parents[2]


def test_json_members_may_come_in_any_order_but_arrays_and_lines_keep_theirs(tmp_path: Path) -> None:
    files = ["out/data.json", "out/rows.jsonl"]
    turns = [("write", "reading")]

    def recorded(name: str, data: str, lines: str) -> Recording:
        return record_run(_with_json(_run_dir(tmp_path / name, turns=turns, page="x\n"), data, lines), RUN, files=files)

    old = recorded("a", '{"hints": {"2.1": ["a", "b"], "2.3": []}, "run": "%s"}' % RUN, '{"k": 1, "v": 2}\n{"k": 2}\n')
    same = recorded("b", '{\n "run": "%s",\n "hints": {"2.3": [], "2.1": ["a", "b"]}\n}' % RUN, '{"v": 2, "k": 1}\n{"k": 2}\n')
    assert same_behaviour(old, same) == []

    other = recorded("c", '{"hints": {"2.1": ["b", "a"], "2.3": []}, "run": "%s"}' % RUN, '{"k": 2}\n{"k": 1, "v": 2}\n')
    assert same_behaviour(old, other) == ["file out/data.json: content differs", "file out/rows.jsonl: content differs"]


def _with_resets(workspace: Path, numbers: dict[str, list[int]]) -> Path:
    run_dir = workspace / "Work" / "runs" / RUN
    events = [
        {"kind": "agent.invoked", "workflow_id": "diagnose", "data": {"task_id": f"read-{lane}", "conversation_id": f"run:{RUN}:reader:{lane}:reset:{number}"}}
        for number, lane in sorted((number, lane) for lane, found in numbers.items() for number in found)
    ]
    with (run_dir / "workflow-events.jsonl").open("a", encoding="utf-8") as stream:
        stream.writelines(json.dumps(event) + "\n" for event in events)
    return workspace


def test_resets_are_numbered_per_conversation_whatever_order_the_lanes_ran_in(tmp_path: Path) -> None:
    def recorded(name: str, numbers: dict[str, list[int]]) -> Recording:
        _run_dir(tmp_path / name, turns=[], page="x\n")
        return record_run(_with_resets(tmp_path / name, numbers), RUN)

    old = recorded("a", {"photo-1": [1, 3], "photo-2": [2, 4]})
    assert [conv for _task, conv, _source in old.turns] == [
        "reader:photo-1:reset:1", "reader:photo-2:reset:1", "reader:photo-1:reset:2", "reader:photo-2:reset:2"]
    assert same_behaviour(old, recorded("b", {"photo-1": [1, 2], "photo-2": [3, 4]})) == []

    other = recorded("c", {"photo-1": [1], "photo-2": [2, 3, 4]})
    assert same_behaviour(old, other) == [
        "turns in reader:photo-1:reset:2: ['read-photo-1'] -> []",
        "turns in reader:photo-2:reset:3: [] -> ['read-photo-2']",
    ]


def test_names_value_leaves_prose_with_backslash_unchanged(tmp_path: Path) -> None:
    run_dir = _run_dir(tmp_path, turns=[], page="x\n")
    workspace = run_dir.parents[2]
    state_path = run_dir / "runtime-state.json"
    state = json.loads(state_path.read_text(encoding="utf-8"))
    state["outputs"]["note"] = "see note\\there"  # backslash in prose, not a path
    state_path.write_text(json.dumps(state), encoding="utf-8")
    recording = record_run(workspace, RUN)
    assert recording.outputs["note"] == "see note\\there"


def test_names_value_sibling_prefix_keeps_backslash_and_child_becomes_workspace_path(tmp_path: Path) -> None:
    from manyselves.packkit.testing import _Names

    # Use a real _Names instance initialized from tmp_path, then override workspace to
    # simulate a Windows-style root portably: the "\\" guard in value() triggers based on
    # the root string, not the host OS.
    names = _Names(tmp_path, RUN)
    names.workspace = [r"C:\work", "C:/work"]  # mirrors what __init__ builds on Windows

    # A sibling directory shares the prefix "C:\work" but its next char is "e", not a
    # separator, so backslash normalisation is skipped.  text() still redacts the common
    # prefix — intentional legacy behaviour — leaving the trailing backslash literal.
    assert names.value(r"C:\worker\x") == names.text(r"C:\worker\x") == r"<workspace>er\x"

    # A path directly under workspace has backslashes normalised and the root replaced.
    assert names.value(r"C:\work\file.txt") == "<workspace>/file.txt"


def test_the_guard_answers_nothing_and_remembers_the_tasks() -> None:
    guard = ModelGuard()

    class Turn:
        content = '<task id="write">\n...'

    class Correction:
        content = "<submission_correction>..."

    assert guard(Turn()) == ("say", "") and guard(Correction()) == ("say", "")
    assert guard.asked == ["write"] and guard.prompts == 2
