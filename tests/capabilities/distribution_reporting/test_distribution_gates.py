"""Distribution's migration baseline (D0): what the four entrypoints do now, fixed before they are written another way.

- G1: each entrypoint's plan skeleton, against ``gates/skeleton-<entry>.txt``.
- G2: one chain of runs with the scripted models of the capability's own
  tests, each run's recording against ``gates/recording-<run>.json``: the
  judgment-ledger report (the part of full-report after preparation, run
  directly as in ``test_ledger_report``), the writing lessons triaged from
  its findings with one correction round, the template Skills extracted
  from the expert report with one role sent back once, and render-existing
  on an approved Markdown.  full-report's front half (preparation, evidence
  readiness, photo reading) is recorded on a small project of its own,
  three runs stopped before the ledger: see "full-report's front half"
  below; the same project run to the end, and a revision of it, in "a
  whole full-report" (D5).
- G3 (scripted): each run executed again in place, in the order they ran,
  with a model that answers no turn.  It may be asked only the turns that
  failed the first time, the runs must do and deliver the same, and the
  program steps skipped and executed are as they are now (render-existing
  runs its two steps again: it freezes its source inside its first step, so
  the first run's records were keyed without it).  The replay tool
  (``manyselves-pack replay``) reaches the Runs through the binding the
  catalog names, which takes a model stand-in (``loop_builder``) for it.

Since D1 render-existing, extract-template-skills and triage-writing-lessons
are written in Python (``pack.py``) and run on the pack's binding; the
baselines are the D0 ones, word for word, with the role extraction's item
workflow put back under its YAML name (``ITEM_WORKFLOWS``).

- G4 (D7): on each chain, the Run files every program step that names its
  files (``@step(files=...)``) opens or lists are among those it names: a
  step is replayed by their content, so one it reads without naming would
  let it replay on stale input.  See "the files the program steps read"
  below.

``MANYSELVES_UPDATE_GATES=1`` writes the files again; the diff is the change
to review.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import shutil
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field, replace
from datetime import date
from pathlib import Path
from typing import Any
from unittest import mock
from uuid import UUID

import pytest

from manyselves.capabilities.distribution_reporting.domain.taxonomy import bound_report_taxonomy
from manyselves.capabilities.distribution_reporting.pack import PACK
from manyselves.capabilities.distribution_reporting.runtime import lesson_triage
from manyselves.capabilities.distribution_reporting.runtime.ledger_report import KEPT_ON_RERUN
from manyselves.capabilities.distribution_reporting.runtime.lesson_triage import LessonTriageTools
from manyselves.capabilities.distribution_reporting.runtime.models.reporting import ReportRequest
from manyselves.capabilities.distribution_reporting.runtime.run_taxonomy import project_taxonomy
from manyselves.capabilities.distribution_reporting.runtime.template_skills import (
    EXPERT_REPORT_REF,
    template_policy,
    template_roles,
)
from manyselves.capabilities.distribution_reporting.steps import front
from manyselves.config.schema import AgentDefaults
from manyselves.kernel.definitions import DefinitionKind
from manyselves.kernel.executors import build_builtin_executor_registry
from manyselves.kernel.workflow.compiler import WorkflowCompiler
from manyselves.packkit.file_trace import trace_run_files
from manyselves.packkit.replay import replay_run
from manyselves.packkit.testing import (
    ModelGuard,
    Recording,
    plan_skeleton,
    record_run,
    same_behaviour,
)
from manyselves.runtime.exemplar.extraction import role_packet, role_scope
from manyselves.runtime.exemplar.outline import document_outline
from manyselves.runtime.loops.bus import MessageBus
from manyselves.runtime.services import RuntimeServicesView
from manyselves.runtime.testing.scripted_loop import ScriptedLoop
from tests.capabilities.distribution_reporting import test_template_skill_extraction as extraction
from tests.capabilities.distribution_reporting.support import (
    ledger_binding,
    write_front_project,
    write_role_skill_fixture,
)
from tests.capabilities.distribution_reporting.test_ledger_report import (
    _answer,
    _evidence,
    _input_of,
    _task,
)

GATES = Path(__file__).with_name("gates")
UPDATE = os.environ.get("MANYSELVES_UPDATE_GATES") == "1"
ENTRYPOINTS = (
    "full-report",
    "render-existing",
    "extract-template-skills",
    "triage-writing-lessons",
)


def _check(path: Path, actual: str) -> None:
    if UPDATE:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(actual, encoding="utf-8")
        return
    assert path.is_file(), f"no baseline {path.name}; write it with MANYSELVES_UPDATE_GATES=1"
    assert actual == path.read_text(encoding="utf-8"), f"{path.name} changed"


# -- G1 ---------------------------------------------------------------------------------


# D6c: chapter 3's table check is the rule of the chief's turn, with one fix round in its conversation.
_CHAPTER_3_CHECKED = (
    "tool check-chief-tables",
    "if tool check-chief-tables.blocking eq true",
    "  then:",
    '    agent report-consultant revise-chief-actions in writer["chief"]',
    "  else:",
    "    (nothing)",
)
_CHAPTER_3_RULE = (
    "tool chief-chapter-3--check",
    "map over tool chief-chapter-3--check.requests key=key x1 errors",
    '  agent report-consultant chief-chapter-3--fix in writer["chief"]',
    "  tool chief-chapter-3--check",
    "  end_workflow result <- {value: agent chief-chapter-3--fix, check: tool chief-chapter-3--check}",
    "tool chief-chapter-3--settle",
)


def _chapter_3_as_rule(lines: list[str]) -> list[str]:
    out, index = [], 0
    while index < len(lines):
        line = lines[index]
        out.append(line)
        index += 1
        if line.strip() == 'agent report-consultant chief-chapter-3 in writer["chief"]':
            indent = " " * (len(line) - len(line.lstrip()))
            if tuple(item.removeprefix(indent) for item in lines[index:index + 6]) == _CHAPTER_3_CHECKED:
                out.extend(indent + item for item in _CHAPTER_3_RULE)
                index += 6
    return out


def _front_half_in_python(skeleton: str) -> str:
    """full-report's D0 skeleton with its front half (D2), the chief's flows (D4) and chapter 3's rule (D6c)
    as Python writes them.

    Nothing that runs differs:

    - D2: the YAML preparation's branch that restored a saved preparation
      read a variable nothing set (``resume``), so only its other branch ever
      ran and only that one is written; and a lane's list of readings is
      checked by the contract its type generates (``list-of-photo_reading``)
      instead of the YAML's ``photo_reading_list``.
    - D4: the chief's conversations are keyed by the value ``"chief"`` where
      the YAML read it from a state variable that held it (``chief_key``); and
      chapter 4 is null when there is no special topic as a branch of its own
      instead of the state variable's starting value (``$chapter4``).
    - D6c: chapter 3's table check is the rule CH-TABLES of chief-chapter-3:
      the check, a fix round in the chief's conversation (chief-chapter-3--fix,
      was revise-chief-actions) that checks the correction again, and the
      settle step that gives the correction when there is one.
    """

    lines, kept, index = skeleton.splitlines(), [], 0
    while index < len(lines):
        line = lines[index]
        if line.strip() != "if $resume truthy":
            kept.append(line)
            index += 1
            continue
        indent = len(line) - len(line.lstrip())
        else_at = lines.index(" " * (indent + 2) + "else:", index)
        index = else_at + 1
        while index < len(lines) and len(lines[index]) - len(lines[index].lstrip()) > indent + 2:
            kept.append(" " * indent + lines[index].lstrip())
            index += 1
    text = (
        "\n".join(kept)
        .replace("(photo_reading_list)", "(list-of-photo_reading)")
        .replace("[$chief_key]", '["chief"]')
        .replace("chapter4: $chapter4 | agent chief-chapter-4 | tool apply-story-lines.kept.chapter4,",
                 "chapter4: agent chief-chapter-4 | tool apply-story-lines.kept.chapter4 | null,")
        .replace("agent chief-chapter-3 | agent revise-chief-actions | tool apply-story-lines.kept.chapter3",
                 "tool apply-story-lines.kept.chapter3 | tool chief-chapter-3--settle.value")
    )
    return "\n".join(_chapter_3_as_rule(text.splitlines())) + "\n"


def _revisions_apart(skeleton: str) -> str:
    """The skeleton with each revision of a judging group's rows in a conversation of its own (12-08).

    This one changes what runs: the settle's three rounds and the fact check's
    row fix each open a conversation (``revise``, ``revise-again``,
    ``revise-last``, ``row-fix``) from the materials the group was judged
    from and its rows as they stand, where they resumed the author's judging
    conversation, which grew with the relating and every earlier round.
    """

    lines, out, rounds = skeleton.splitlines(), [], iter(("revise", "revise-again", "revise-last") * 2)
    for index, line in enumerate(lines):
        stripped, indent = line.strip(), line[: len(line) - len(line.lstrip())]
        following = lines[index + 1].strip() if index + 1 < len(lines) else ""
        if stripped.startswith("conv resolve author[") and following.startswith(
            "agent report-consultant revise-judgments in resolve author["
        ):
            continue  # the conversation is created with the turn, below
        if not stripped.startswith("agent report-consultant revise-judgments in resolve author["):
            out.append(line)
            continue
        key = stripped.split(" in resolve author", 1)[1]
        name = "row-fix" if "row_fix_items" in key else next(rounds)
        out += [f"{indent}conv create {name}{key}", f"{indent}agent report-consultant revise-judgments in {name}{key}"]
    return "\n".join(out) + "\n"


@pytest.mark.parametrize("entry", ENTRYPOINTS)
def test_g1_the_plan_skeleton_of_each_entrypoint(entry: str) -> None:
    _capability, registry = PACK.load()
    plan = WorkflowCompiler(build_builtin_executor_registry()).compile(
        registry.require(DefinitionKind.WORKFLOW, entry), registry
    )
    actual = "\n".join(plan_skeleton(plan)) + "\n"
    if entry == "full-report":
        # The D0 baseline stays as it is; the differences D2, D4, D6c and the revisions' own
        # conversations make are written out above.
        baseline = (GATES / "skeleton-full-report.txt").read_text(encoding="utf-8")
        assert actual == _revisions_apart(_front_half_in_python(baseline))
        return
    _check(GATES / f"skeleton-{entry}.txt", actual)


# -- the scripted models and the bindings ---------------------------------------------------------


# What the photo reader sees in every photo of the front half's project.
PHOTO_READING = {
    "kind": "photo_reading_submission",
    "visible": "柜内进线端子的热像图",
    "transcription": [{"label": "最高温度", "text": "35.1℃", "legible": True}],
    "photo_date": "2025-06-12 10:31",
    "needs_review": False,
}


def _models(message: Any) -> tuple[Any, ...]:
    """The scripted answers of the capability's own tests, each for its own tasks."""

    task = _task(message.content)
    if task == "photo-reading":
        return ("submit", [PHOTO_READING])
    if task in ("triage-lessons", "triage-lessons--fix"):
        return extraction._triage_answer(message)
    if task in ("extract-template-role", "extract-template-role--fix"):
        return extraction._extraction_answer(message)
    return _answer(message)


def _bindings(workspace: Path, bus: MessageBus, script: Any) -> dict[str, Any]:
    def services() -> RuntimeServicesView:
        return RuntimeServicesView(
            workspace=workspace,
            bus=bus,
            active_provider=object(),
            agent_defaults=AgentDefaults(),
            global_knowledge_root=None,
        )

    def build(**kwargs: Any) -> ScriptedLoop:
        return ScriptedLoop(bus, script, kwargs)

    # The ledger as test_ledger_report runs it: the facts seeded in the run, not prepared.
    ledger = ledger_binding(workspace, services(), loop_builder=build, kept_on_rerun=("preparation",))
    # The pack's entrypoints, on the binding the catalog names, one for the writing methods and one for full-report.
    methods = PACK(workspace=workspace, services=services(), loop_builder=build)
    report = PACK(workspace=workspace, services=services(), loop_builder=build)
    return {"ledger": ledger, "methods": methods, "report": report}


async def _with_bindings(
    workspace: Path, script: Any, steps: Callable[[dict[str, Any]], Awaitable[None]]
) -> None:
    bus = MessageBus()
    bindings = _bindings(workspace, bus, script)
    bus_task = asyncio.create_task(bus.process_queue())
    try:
        await steps(bindings)
        for binding in bindings.values():
            await binding.close()
    finally:
        bus.shutdown()
        await bus_task


# -- G2: the chain -----------------------------------------------------------------------------

APPROVED = """# 配电安全专家咨询报告

## 1 概况

现场共检查 4 台设备，记录见附表。

| 设备 | 结论 |
| --- | --- |
| 设备1 | 良好 |
| 设备4 | 温度偏高，待复测 |

## 2 建议

设备4 一周内复测温度。
"""


# Deliverables the runs' results do not name, relative to the run directory: the ledger the report
# is written from, and the files delivered to Outputs/ (outside the run).
OUTPUTS = "../../../Outputs/Reports/"
DELIVERED = {
    "report-ledger": (
        "ledger/judgments.json",
        "ledger/fact-row-fixes.json",
        "ledger/cross-module.json",
        "ledger/gap-entries.json",
        "ledger/section-texts.json",
        f"{OUTPUTS}配电安全专家咨询报告.md",
        f"{OUTPUTS}配电安全专家咨询报告.docx",
    ),
    "render-existing": (f"{OUTPUTS}approved.docx",),
}


def _seed_ledger(workspace: Path, run_id: str, **extra: Any) -> dict[str, Any]:
    """report-ledger's state as test_ledger_report starts it: the facts seeded in the run, not prepared."""

    evidence = _evidence()
    seeded = workspace / f"Work/runs/{run_id}/preparation/evidence.jsonl"
    seeded.parent.mkdir(parents=True, exist_ok=True)
    seeded.write_text(
        "".join(item.model_dump_json() + "\n" for item in evidence), encoding="utf-8"
    )
    return {
        "run_id": run_id,
        "request": ReportRequest(instruction="写一份完整报告。").model_dump(mode="json"),
        "evidence_items": [item.model_dump(mode="json") for item in evidence],
        "photo_assets": [],
        **extra,
    }


@dataclass
class Chain:
    workspace: Path
    runs: dict[str, tuple[str, str]] = field(
        default_factory=dict
    )  # name -> (binding, run id), in the order they ran

    def recordings(self) -> dict[str, Recording]:
        return {
            name: record_run(self.workspace, run_id, files=DELIVERED.get(name, ()))
            for name, (_binding, run_id) in self.runs.items()
        }


# The pack's item workflows are named after where they are called; the recordings are compared word
# for word with their YAML names put back.
ITEM_WORKFLOWS = {
    "distribution-reporting/extract-template-skills--template-role-extraction": "template-role-extraction",
    **{f"distribution-reporting/distribution-photo-reading-lane-{lane}": f"distribution-photo-reading-lane-{lane}"
       for lane in "12345678"},
}


def _as_baseline(recording: Recording) -> Recording:
    """The recording as a baseline keeps it: item workflows under their YAML names, steps counted (sorted), and
    turns grouped by conversation, each conversation's in the order they ran.  Turns of different
    conversations side by side finish in whatever order the scheduler gives them (``same_behaviour`` compares
    them the same way)."""

    def flow(name: str) -> str:
        return ITEM_WORKFLOWS.get(name, name)

    return replace(
        recording,
        turns=sorted(recording.turns, key=lambda turn: turn[1]),
        failed_turns=[(flow(workflow), task) for workflow, task in recording.failed_turns],
        steps=sorted(
            f"{flow(step.partition(':')[0])}:{step.partition(':')[2]}" for step in recording.steps
        ),
    )


async def _chain(workspace: Path) -> Chain:
    # Every input is in place before the first run: the workspace's files are the program steps' sources.
    write_role_skill_fixture(workspace)
    (workspace / EXPERT_REPORT_REF).parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(extraction.TEMPLATE, workspace / EXPERT_REPORT_REF)
    (workspace / "Inputs/approved.md").write_text(APPROVED, encoding="utf-8")
    outline = document_outline(extraction.TEMPLATE)
    role = next(role for role in template_roles() if role.id == "author-2.1")
    extraction.REVISED["author-2.1"] = extraction._good_entries(
        role_packet(outline, role_scope(outline, role), template_policy())
    )
    chain = Chain(workspace)

    async def steps(bindings: dict[str, Any]) -> None:
        async def start(name: str, which: str, number: int, entry: str, values: Any) -> str:
            binding = bindings[which]
            run_id = (
                await binding.start(
                    UUID(f"60000000-0000-4000-8000-0000000000{number:02d}"), entry, values
                )
            )["run_id"]
            chain.runs[name] = (which, run_id)
            assert binding.get_run(run_id)["run"]["status"] == "completed", binding.get_run(run_id)[
                "state"
            ].get("error")
            return run_id

        ledger = bindings["ledger"].run_id_for(
            UUID("60000000-0000-4000-8000-000000000001"), "report-ledger"
        )
        await start("report-ledger", "ledger", 1, "report-ledger", _seed_ledger(workspace, ledger))
        # The triage's correction round names the findings of this report.
        context = LessonTriageTools(workspace).prepare(
            {"run_id": "probe", "request": {"source_run_id": ledger}}
        )
        extraction.TRIAGE_IDS[:] = [finding["id"] for finding in context["packet"]["findings"]]
        await start(
            "triage-writing-lessons",
            "methods",
            2,
            "triage-writing-lessons",
            {"source_run_id": ledger},
        )
        await start("extract-template-skills", "methods", 3, "extract-template-skills", {})
        await start(
            "render-existing",
            "methods",
            4,
            "render-existing",
            {
                "operation": "render_existing",
                "instruction": "把审定稿排成 DOCX。",
                "source_markdown_ref": "Inputs/approved.md",
                "output_filename": "approved.docx",
            },
        )

    # A lesson candidate records the day it was drafted: the baseline's.
    with mock.patch.object(lesson_triage, "date", _BaselineDay):
        await _with_bindings(workspace, _models, steps)
    return chain


class _BaselineDay(date):
    @classmethod
    def today(cls) -> date:
        return date(2026, 12, 4)


def _tasks(recording: Recording) -> list[str]:
    return [task for task, _conversation, _source in recording.turns]


@pytest.mark.asyncio
async def test_g2_the_recorded_behaviour_of_a_chain_of_runs(tmp_path: Path) -> None:
    recordings = (await _chain(tmp_path)).recordings()
    # The scenarios the recordings are meant to hold.
    assert len(recordings["report-ledger"].turns) > 20 and recordings["report-ledger"].files
    assert _tasks(recordings["triage-writing-lessons"]) == ["triage-lessons", "triage-lessons--fix"]
    assert _tasks(recordings["extract-template-skills"]).count("extract-template-role--fix") == 1
    assert (
        recordings["render-existing"].turns == [] and len(recordings["render-existing"].steps) == 2
    )
    for name, recording in recordings.items():
        assert recording.status == "completed" and recording.failed_turns == [], name
        assert set(DELIVERED.get(name, ())) <= set(recording.files), name
        _check(GATES / f"recording-{name}.json", _as_baseline(recording).to_json())


@pytest.mark.asyncio
async def test_g2_recordings_do_not_depend_on_the_workspace(tmp_path: Path) -> None:
    old = (await _chain(tmp_path / "one")).recordings()
    new = (await _chain(tmp_path / "two")).recordings()
    assert {name: same_behaviour(old[name], new[name]) for name in old} == {
        name: [] for name in old
    }


# -- G3 (scripted): executed again in place, the model asked nothing new ------------------------


@pytest.mark.asyncio
async def test_g3_each_run_executed_again_in_place_asks_only_what_failed(tmp_path: Path) -> None:
    chain = await _chain(tmp_path)
    before = chain.recordings()
    asked: dict[str, list[str]] = {}
    steps: dict[str, dict[str, int]] = {}
    for number, (name, (which, run_id)) in enumerate(chain.runs.items(), start=50):
        guard = ModelGuard()

        async def again(
            bindings: dict[str, Any], which: str = which, run_id: str = run_id, number: int = number
        ) -> None:
            await bindings[which].rerun(
                UUID(f"60000000-0000-4000-8000-0000000000{number:02d}"), run_id
            )

        await _with_bindings(tmp_path, guard, again)
        asked[name] = sorted(guard.asked)
        last = json.loads(
            (tmp_path / "Work/runs" / run_id / "step-memo/last-execution.json").read_text(
                encoding="utf-8"
            )
        )
        steps[name] = {"skipped": last["skipped"], "executed": last["executed"]}
    assert asked == {
        name: sorted(task for _workflow, task in recording.failed_turns)
        for name, recording in before.items()
    }
    after = chain.recordings()
    assert {name: same_behaviour(before[name], after[name]) for name in before} == {
        name: [] for name in before
    }
    # Nothing changed between the runs and their second execution: every program step is replayed,
    # but render-existing's two (see the module's docstring).
    assert steps == {
        "report-ledger": {"skipped": len(before["report-ledger"].steps), "executed": 0},
        "triage-writing-lessons": {
            "skipped": len(before["triage-writing-lessons"].steps),
            "executed": 0,
        },
        "extract-template-skills": {
            "skipped": len(before["extract-template-skills"].steps),
            "executed": 0,
        },
        "render-existing": {"skipped": 0, "executed": 2},
    }


def test_g3_the_replay_tool_reaches_the_runs_through_the_capability_binding(tmp_path: Path) -> None:
    """``manyselves-pack replay`` on a copy, through the binding the catalog names (the pack's).

    report-ledger is reached only from full-report, so the two Runs of the
    writing-method entries are replayed here; full-report is replayed on the
    laptop's recorded runs.
    """

    chain = asyncio.run(_chain(tmp_path / "project"))
    ledger = chain.runs["report-ledger"][1]
    for number, name in enumerate(("triage-writing-lessons", "extract-template-skills")):
        report = replay_run(
            chain.workspace,
            chain.runs[name][1],
            with_runs=(ledger,) if name == "triage-writing-lessons" else (),
            into=tmp_path / f"copy-{number}",
        )
        assert report.status == "completed", name
        assert report.needs_model == [] and report.differences == [], report.render()
        assert report.executed_steps == [] and report.replayed_steps, report.render()


# -- report-ledger with the editor and the fact check apart (D3) --------------------------------
#
# The chain writes in the default joint review (ledger-joint-draft); review_mode "separate" keeps the
# editor (ledger-edit-pass) beside the chief's draft and its fact check, as test_ledger_report's
# first test runs it.  Recorded on a workspace of its own: it delivers to the same Outputs/ files.

SEPARATE = "report-ledger-separate"


async def _separate_chain(workspace: Path) -> Chain:
    write_role_skill_fixture(workspace)
    chain = Chain(workspace)

    async def steps(bindings: dict[str, Any]) -> None:
        binding = bindings["ledger"]
        command = UUID("60000000-0000-4000-8000-000000000081")
        run_id = binding.run_id_for(command, "report-ledger")
        await binding.start(command, "report-ledger", _seed_ledger(workspace, run_id, review_mode="separate"))
        chain.runs[SEPARATE] = ("ledger", run_id)
        run = binding.get_run(run_id)
        assert run["run"]["status"] == "completed", run["state"].get("error")

    await _with_bindings(workspace, _models, steps)
    return chain


def _separate_recording(chain: Chain) -> Recording:
    return record_run(chain.workspace, chain.runs[SEPARATE][1], files=DELIVERED["report-ledger"])


@pytest.mark.asyncio
async def test_g2_the_recorded_behaviour_of_the_ledger_in_separate_review(tmp_path: Path) -> None:
    recording = _separate_recording(await _separate_chain(tmp_path))
    tasks = _tasks(recording)
    assert "edit-sections" in tasks and "chief-chapter-1" in tasks
    assert recording.status == "completed" and recording.failed_turns == []
    assert set(DELIVERED["report-ledger"]) <= set(recording.files)
    _check(GATES / f"recording-{SEPARATE}.json", _as_baseline(recording).to_json())


@pytest.mark.asyncio
async def test_g3_the_ledger_in_separate_review_executed_again_in_place_asks_nothing(
    tmp_path: Path,
) -> None:
    chain = await _separate_chain(tmp_path)
    before = _separate_recording(chain)
    run_id = chain.runs[SEPARATE][1]
    guard = ModelGuard()

    async def again(bindings: dict[str, Any]) -> None:
        await bindings["ledger"].rerun(UUID("60000000-0000-4000-8000-000000000082"), run_id)

    await _with_bindings(tmp_path, guard, again)
    assert guard.asked == []
    assert same_behaviour(before, _separate_recording(chain)) == []
    last = json.loads(
        (tmp_path / "Work/runs" / run_id / "step-memo/last-execution.json").read_text(encoding="utf-8")
    )
    assert {"skipped": last["skipped"], "executed": last["executed"]} == {
        "skipped": len(before.steps), "executed": 0,
    }


# -- report-ledger whose revisions the program sends back (D3) ----------------------------------
#
# The chain's answers, but 2.4's author gets its revision wrong twice (a patch to a row that does
# not exist) and 2.1's writer once (an internal id in its revised prose): the program's recheck
# sends the author back twice (ledger-module-settle's revise-again and revise-last) and the writer
# once (ledger-section-revise's revise-again).  The default joint review, on a workspace of its own.

RECHECKS = "report-ledger-rechecks"
_RECHECKED: list[str] = []


def _rechecks(message: Any) -> tuple[Any, ...]:
    task = _task(message.content)
    value = _input_of(message.content)
    if task == "revise-judgments" and not value.get("fact_check"):
        if value.get("recheck"):
            _RECHECKED.append(task)
            fields = {"basis": "记录显示温度偏高，需要复测。"}
            row_id = "J-2.4-9" if len(_RECHECKED) == 1 else "J-2.4-1"
            return ("submit", [{"patches": [{"row_id": row_id, "fields": fields}]}])
        if "J-2.4-1" in (value.get("findings") or {}):
            (offer,) = value["proposed"]["J-2.4-1"]
            return ("submit", [{
                "patches": [{"row_id": "J-2.4-9", "fields": {"basis": "记录显示温度偏高，需要复测。"}}],
                "relations": {"J-2.4-1": [{
                    "row_id": offer["row_id"], "relation": offer["relation"],
                    "reason": "缺少SOP使温度偏高的处置无法核对。",
                    "mechanism": "处置依据缺失", "condition": "两边都缺同一类资料",
                }]},
            }])
    if task == "revise-sections":
        ((section_id, finding),) = value["findings"].items()
        if section_id.startswith("2.1") and "内部流程用语" not in str(finding.get("problem", "")):
            return ("submit", [{"sections": {section_id: "设备1检查情况良好（见 J-2.1-1），无需处理。"}}])
    return _models(message)


async def _rechecks_chain(workspace: Path) -> Chain:
    write_role_skill_fixture(workspace)
    _RECHECKED.clear()
    chain = Chain(workspace)

    async def steps(bindings: dict[str, Any]) -> None:
        binding = bindings["ledger"]
        command = UUID("60000000-0000-4000-8000-000000000091")
        run_id = binding.run_id_for(command, "report-ledger")
        await binding.start(command, "report-ledger", _seed_ledger(workspace, run_id))
        chain.runs[RECHECKS] = ("ledger", run_id)
        run = binding.get_run(run_id)
        assert run["run"]["status"] == "completed", run["state"].get("error")

    await _with_bindings(workspace, _rechecks, steps)
    return chain


def _rechecks_recording(chain: Chain) -> Recording:
    return record_run(chain.workspace, chain.runs[RECHECKS][1], files=DELIVERED["report-ledger"])


@pytest.mark.asyncio
async def test_g2_the_recorded_behaviour_of_the_ledger_whose_revisions_are_sent_back(tmp_path: Path) -> None:
    recording = _rechecks_recording(await _rechecks_chain(tmp_path))
    turns = [(task, conversation) for task, conversation, _source in recording.turns]
    # 2.4's settle revises three times and the fact check fixes one of its rows, 2.5's settle once:
    # each in a conversation of its own that opens with the group's materials and rows, none in
    # the group's judging conversation.
    assert sorted(conversation for task, conversation in turns if task == "revise-judgments") == [
        "report-consultant:revise-again:2.4", "report-consultant:revise-last:2.4",
        "report-consultant:revise:2.4", "report-consultant:revise:2.5", "report-consultant:row-fix:2.4",
    ]
    # 2.1's writer revised once and sent back once.
    assert turns.count(("revise-sections", "report-consultant:writer:2.1")) == 2
    assert recording.status == "completed" and recording.failed_turns == []
    _check(GATES / f"recording-{RECHECKS}.json", _as_baseline(recording).to_json())


@pytest.mark.asyncio
async def test_g3_the_ledger_whose_revisions_are_sent_back_executed_again_asks_nothing(tmp_path: Path) -> None:
    chain = await _rechecks_chain(tmp_path)
    before = _rechecks_recording(chain)
    run_id = chain.runs[RECHECKS][1]
    guard = ModelGuard()

    async def again(bindings: dict[str, Any]) -> None:
        await bindings["ledger"].rerun(UUID("60000000-0000-4000-8000-000000000092"), run_id)

    await _with_bindings(tmp_path, guard, again)
    assert guard.asked == []
    assert same_behaviour(before, _rechecks_recording(chain)) == []


# -- report-ledger's chief branches (D4) ---------------------------------------------------------
#
# No recording above reaches these branches of the chief's flows:
#
# - chief: the default joint review, with a special topic.  The chief's first chapter 3 leaves out
#   the actions, so the program's table check sends it back (chief-chapter-3--fix); the check of
#   the chief's fix finds the changed key risk unfaithful once, so the chief fixes it again in the
#   same conversation; chapter 4 is written.
# - chief-clean: the separate review.  The first chapter 3 leaves out the actions as above (in
#   ledger-chief); the fact check finds nothing, so the chief has nothing to fix.

CHIEF = "report-ledger-chief"
CHIEF_CLEAN = "report-ledger-chief-clean"
TOPIC = "# 专项\n\n## 首个专项\n\n要求一\n"
_CHIEF_SEEN: dict[str, Any] = {}


def _topic_plan(workspace: Path) -> dict[str, Any]:
    source = workspace / "Inputs/topic.md"
    source.parent.mkdir(parents=True, exist_ok=True)
    source.write_bytes(TOPIC.encode("utf-8"))
    return {
        "source_ref": "Inputs/topic.md",
        "source_sha256": hashlib.sha256(TOPIC.encode("utf-8")).hexdigest(),
        "sections": [{"section_id": "4.1", "title": "首个专项", "requirement": "要求一"}],
    }


def _chief(message: Any) -> tuple[Any, ...]:
    task = _task(message.content)
    value = _input_of(message.content)
    if task == "chief-chapter-3":
        # Chapter 3 without its actions: the table check sends it back.
        _CHIEF_SEEN["groups"] = value.get("action_groups") or []
        kind, (answer,) = _models(message)
        return (kind, [{**answer, "actions": []}])
    if task == "chief-chapter-3--fix":
        kind, (answer,) = _models(message)
        actions = [
            {"group_id": group["group_id"], "problem": "温度偏高", "hazard": "若温度持续偏高，可能过热",
             "solution": "复测温度"}
            for group in _CHIEF_SEEN["groups"]
        ]
        return (kind, [{**answer, "actions": actions}])
    if task == "review-joint" and value.get("review_id") == "chief-recheck" and "recheck" not in _CHIEF_SEEN:
        # The changed key risk does not hold to the row it cites, once.
        _CHIEF_SEEN["recheck"] = True
        unit = value["units"][0]["unit_id"]
        return ("submit", [{"findings": {unit: {
            "problem": "改后的说法和所引行不符。", "severity": "blocking", "suggestion": "按所引行写。",
            "grounds": ["J-2.4-1"],
        }}}])
    if task == "revise-chief-facts" and "recheck" in _CHIEF_SEEN:
        (key,) = value["key_risks"]
        risk = {**value["key_risks"][key], "description": "个别对象温度偏高，待复测确认"}
        return ("submit", [{"key_risks": {key: risk}}])
    if task == "check-chief-facts":
        return ("submit", [{"findings": {}}])
    if task == "chief-chapter-4":
        return ("submit", [{"special_topic_analysis": "### 4.1 首个专项\n\n现有资料只记录了温度偏高一项，专项所需的运行数据和整改记录均未提供，本节如实写明资料不足，待补充后再分析。"}])
    return _models(message)


async def _chief_chain(workspace: Path, name: str, number: int, **seed: Any) -> Chain:
    write_role_skill_fixture(workspace)
    _CHIEF_SEEN.clear()
    chain = Chain(workspace)

    async def steps(bindings: dict[str, Any]) -> None:
        binding = bindings["ledger"]
        command = UUID(f"60000000-0000-4000-8000-0000000001{number:02d}")
        run_id = binding.run_id_for(command, "report-ledger")
        await binding.start(command, "report-ledger", _seed_ledger(workspace, run_id, **seed))
        chain.runs[name] = ("ledger", run_id)
        run = binding.get_run(run_id)
        assert run["run"]["status"] == "completed", run["state"].get("error")

    await _with_bindings(workspace, _chief, steps)
    return chain


def _chief_recording(chain: Chain, name: str) -> Recording:
    return record_run(chain.workspace, chain.runs[name][1], files=DELIVERED["report-ledger"])


CHIEF_RUNS: dict[str, tuple[int, Callable[[Path], dict[str, Any]]]] = {
    CHIEF: (1, lambda workspace: {"special_topic_plan": _topic_plan(workspace)}),
    CHIEF_CLEAN: (3, lambda workspace: {"review_mode": "separate"}),
}


@pytest.mark.asyncio
@pytest.mark.parametrize("name", list(CHIEF_RUNS))
async def test_g2_the_recorded_behaviour_of_the_chiefs_branches(tmp_path: Path, name: str) -> None:
    number, seed = CHIEF_RUNS[name]
    recording = _chief_recording(await _chief_chain(tmp_path, name, number, **seed(tmp_path)), name)
    turns = [(task, conversation) for task, conversation, _source in recording.turns]
    chief = "report-consultant:writer:chief"
    assert turns.count(("chief-chapter-3--fix", chief)) == 1
    if name == CHIEF:
        assert turns.count(("revise-chief-facts", "report-consultant:chief-fix:chief")) == 2
        assert turns.count(("chief-chapter-4", chief)) == 1
    else:
        assert "check-chief-facts" in _tasks(recording)
        assert not {"revise-chief-facts", "chief-chapter-4"} & set(_tasks(recording))
    assert recording.status == "completed" and recording.failed_turns == []
    _check(GATES / f"recording-{name}.json", _as_baseline(recording).to_json())


@pytest.mark.asyncio
@pytest.mark.parametrize("name", list(CHIEF_RUNS))
async def test_g3_the_chiefs_branches_executed_again_ask_nothing(tmp_path: Path, name: str) -> None:
    number, seed = CHIEF_RUNS[name]
    chain = await _chief_chain(tmp_path, name, number, **seed(tmp_path))
    before = _chief_recording(chain, name)
    run_id = chain.runs[name][1]
    guard = ModelGuard()

    async def again(bindings: dict[str, Any]) -> None:
        await bindings["ledger"].rerun(UUID(f"60000000-0000-4000-8000-0000000001{number + 1:02d}"), run_id)

    await _with_bindings(tmp_path, guard, again)
    assert guard.asked == []
    assert same_behaviour(before, _chief_recording(chain, name)) == []


# -- full-report's front half: preparation, evidence readiness, photo reading (D2) -------------
#
# A small project (``support.write_front_project``): five modules, two sections
# whose summary is only a placeholder, three conclusions with an in-cell photo
# each.  With the "ask" policy the readiness check waits for a person, who
# decides once; each run stops before the ledger (the chain above records it).
#
# - draft: go on with what there is; the three photos are read, one per lane.
# - supplement: add a fact and prepare again.  A supplement is the person's
#   words, not a table cell, so the same sections are still missing and the
#   question is asked again; the person goes on with a draft, and the photos
#   are read as in the draft run.
# - stop: the person stops the report; the Run fails as readiness blocked it.

FRONT_STOP = ("run-report-ledger",)
FRONT_REQUEST = {"instruction": "写一份完整报告。", "missing_evidence_policy": "ask"}
FRONT_RUNS: dict[str, tuple[int, tuple[dict[str, Any], ...]]] = {
    "full-report-draft": (11, ({"action": "draft", "decision_note": "其余资料现场补"},)),
    "full-report-supplement": (12, ({
        "action": "supplement",
        "supplements": [{"id": "US-front-1", "content": "防小动物措施：门口设挡鼠板，现场完好。"}],
    }, {"action": "draft", "decision_note": "补了一条，其余现场补"})),
    "full-report-stop": (13, ({"action": "stop", "decision_note": "资料不全，先不出稿"},)),
}
FRONT_FILES = tuple(
    f"preparation/{name}"
    for name in (
        "completion.json", "coverage.json", "evidence.jsonl", "manifest.json", "mapping-gaps.json",
        "photo-evidence-adjacency.json", "photo-expected.json", "photo-manifest.json",
        "photo-readings.json", "report-taxonomy.json",
    )
)


async def _settled(binding: Any, run_id: str, tries: int = 3000) -> dict[str, Any]:
    for _ in range(tries):
        projection = binding.get_run(run_id)
        if not projection["run"].get("active"):
            return projection
        await asyncio.sleep(0.01)
    raise AssertionError(f"run {run_id} did not settle")


async def _decide(binding: Any, run_id: str, number: int, decisions: tuple[dict[str, Any], ...],
                  tries: int = 3000) -> None:
    """Answer the readiness question once per decision, as a person would."""

    for offset, values in enumerate(decisions):
        projection = await _settled(binding, run_id, tries)
        (waiting,) = projection["waiting_input"]
        assert waiting["interaction_id"] == "evidence-readiness-decision", waiting
        await binding.provide_input(
            UUID(f"60000000-0000-4000-8000-0000000{number:03d}{offset:02d}"),
            run_id,
            input_id=waiting["input_id"],
            values=values,
        )
    projection = await _settled(binding, run_id, tries)
    assert projection["waiting_input"] == [], projection["waiting_input"]


async def _front_chain(workspace: Path) -> Chain:
    write_front_project(workspace)
    chain = Chain(workspace)

    async def steps(bindings: dict[str, Any]) -> None:
        router = bindings["report"]
        for name, (number, decisions) in FRONT_RUNS.items():
            started = await router.start(
                UUID(f"60000000-0000-4000-8000-0000000000{number:02d}"),
                "full-report",
                FRONT_REQUEST,
                stop_before=FRONT_STOP,
            )
            run_id = started["run_id"]
            chain.runs[name] = ("report", run_id)
            await _decide(router, run_id, number, decisions)

    await _with_bindings(workspace, _models, steps)
    return chain


def _front_recordings(chain: Chain) -> dict[str, Recording]:
    return {
        name: record_run(chain.workspace, run_id, files=FRONT_FILES)
        for name, (_binding, run_id) in chain.runs.items()
    }


@pytest.mark.asyncio
@pytest.mark.unbound_taxonomy  # a Run reads its own tree, as in production
async def test_g2_the_recorded_behaviour_of_full_reports_front_half(tmp_path: Path) -> None:
    chain = await _front_chain(tmp_path)
    recordings = _front_recordings(chain)
    # The scenarios the recordings are meant to hold.
    draft = recordings["full-report-draft"]
    assert _tasks(draft) == ["photo-reading"] * 3 and len(draft.files) == len(FRONT_FILES)
    assert {conversation for _task, conversation, _source in draft.turns} == {
        f"photo-reader:photo-reading-lane-{lane}:reset:1" for lane in (1, 2, 3)
    }
    supplement = recordings["full-report-supplement"]
    assert _tasks(supplement) == ["photo-reading"] * 3 and len(supplement.files) == len(FRONT_FILES)
    # The person's supplement is in the request the ledger starts from.
    state = json.loads(
        (tmp_path / "Work/runs" / chain.runs["full-report-supplement"][1] / "runtime-state.json").read_text(
            encoding="utf-8"
        )
    )
    assert [item["id"] for item in state["variables"]["build-reporting-state"]["request"]["user_supplements"]] == [
        "US-front-1"
    ]
    assert _tasks(recordings["full-report-stop"]) == []
    for name, recording in recordings.items():
        assert recording.status == "failed" and recording.failed_turns == [], name
        _check(GATES / f"recording-{name}.json", _as_baseline(recording).to_json())


@pytest.mark.asyncio
@pytest.mark.unbound_taxonomy  # a Run reads its own tree, as in production
async def test_g2_front_half_recordings_do_not_depend_on_the_workspace(tmp_path: Path) -> None:
    old = _front_recordings(await _front_chain(tmp_path / "one"))
    new = _front_recordings(await _front_chain(tmp_path / "two"))
    assert {name: same_behaviour(old[name], new[name]) for name in old} == {name: [] for name in old}


@pytest.mark.asyncio
@pytest.mark.unbound_taxonomy  # a Run reads its own tree, as in production
async def test_g3_the_front_half_executed_again_in_place_asks_nothing(tmp_path: Path) -> None:
    """Each run again, in the order they ran, with the same decisions: no model turn is asked."""

    chain = await _front_chain(tmp_path)
    before = _front_recordings(chain)
    asked: dict[str, list[str]] = {}
    for name, (_which, run_id) in chain.runs.items():
        number, decisions = FRONT_RUNS[name]
        guard = ModelGuard()

        async def again(
            bindings: dict[str, Any], run_id: str = run_id, number: int = number,
            decisions: tuple[dict[str, Any], ...] = decisions,
        ) -> None:
            router = bindings["report"]
            await router.rerun(UUID(f"60000000-0000-4000-8000-0000000000{number + 50:02d}"), run_id)
            await _decide(router, run_id, number + 50, decisions)

        await _with_bindings(tmp_path, guard, again)
        asked[name] = sorted(guard.asked)
    assert asked == {name: [] for name in before}
    after = _front_recordings(chain)
    assert {name: same_behaviour(before[name], after[name]) for name in before} == {
        name: [] for name in before
    }


# -- G2, G3: a whole full-report, and a revision of it (D5) --------------------------------------------
#
# The front half's project run to the end through the router, as the application starts it: the person
# lets the report be drafted from what there is, the ledger writes and delivers it; then the person asks
# for a revision of one section, which is a new version of the same Run, and the readiness question is
# answered again.  Executed again in place without a revision, the version stays that revision.  The
# ledger's scripted answers were written for test_ledger_report's facts; on this project an author's
# revision they did not expect changes nothing.

WHOLE, REVISED = "full-report-whole", "full-report-revised"
DRAFTED = ({"action": "draft", "decision_note": "其余资料现场补"},)
REVISION = {
    "instruction": "改写 2.1.1 的措辞。",
    "changes": [{"target": "2.1.1", "instruction": "语气更客观。", "scope": "text"}],
}
WHOLE_FILES = (*DELIVERED["report-ledger"], *FRONT_FILES)
# A whole report takes longer than the front half to settle.
WHOLE_TRIES = 30000
_UNEXPECTED = {"revise-judgments": {"patches": []}, "revise-chief-facts": {}}


def _whole_models(workspace: Path) -> Callable[[Any], tuple[Any, ...]]:
    tree = project_taxonomy(workspace)

    def script(message: Any) -> tuple[Any, ...]:
        # A scripted turn runs outside the Run: it reads the project's tree, as the Run does.
        with bound_report_taxonomy(tree):
            try:
                return _models(message)
            except AssertionError:
                task = _task(message.content)
                if task not in _UNEXPECTED:
                    raise
                return ("submit", [_UNEXPECTED[task]])

    return script


async def _whole_chain(workspace: Path) -> tuple[str, dict[str, Recording]]:
    write_front_project(workspace)
    write_role_skill_fixture(workspace)
    recordings: dict[str, Recording] = {}
    found: dict[str, str] = {}

    async def whole(bindings: dict[str, Any]) -> None:
        router = bindings["report"]
        started = await router.start(UUID("60000000-0000-4000-8000-000000000014"), "full-report", FRONT_REQUEST)
        found["run_id"] = started["run_id"]
        await _decide(router, found["run_id"], 14, DRAFTED, WHOLE_TRIES)

    async def revise(bindings: dict[str, Any]) -> None:
        router = bindings["report"]
        await router.rerun(UUID("60000000-0000-4000-8000-000000000015"), found["run_id"], REVISION)
        await _decide(router, found["run_id"], 15, DRAFTED, WHOLE_TRIES)

    await _with_bindings(workspace, _whole_models(workspace), whole)
    recordings[WHOLE] = record_run(workspace, found["run_id"], files=WHOLE_FILES)
    await _with_bindings(workspace, _whole_models(workspace), revise)
    recordings[REVISED] = record_run(workspace, found["run_id"], files=WHOLE_FILES)
    return found["run_id"], recordings


def _start_input(workspace: Path, run_id: str) -> dict[str, Any]:
    return json.loads((workspace / "Work/runs" / run_id / "start-input.json").read_text(encoding="utf-8"))


@pytest.mark.asyncio
@pytest.mark.unbound_taxonomy  # a Run reads its own tree, as in production
async def test_g2_the_recorded_behaviour_of_a_whole_full_report_and_its_revision(tmp_path: Path) -> None:
    run_id, recordings = await _whole_chain(tmp_path)
    whole, revised = recordings[WHOLE], recordings[REVISED]
    assert whole.status == revised.status == "completed"
    assert whole.failed_turns == revised.failed_turns == []
    assert set(DELIVERED["report-ledger"]) <= set(whole.files)
    # The revision is the Run's second version, of the first, with the same request.
    saved = _start_input(tmp_path, run_id)
    assert saved["revision"]["base_version"] == 1 and saved["revision"]["changes"][0]["target"] == "2.1.1"
    assert saved["request"]["instruction"] == FRONT_REQUEST["instruction"]
    for name, recording in recordings.items():
        _check(GATES / f"recording-{name}.json", _as_baseline(recording).to_json())


@pytest.mark.asyncio
@pytest.mark.unbound_taxonomy  # a Run reads its own tree, as in production
async def test_g3_a_revised_full_report_executed_again_asks_nothing_and_stays_the_revision(tmp_path: Path) -> None:
    run_id, before = await _whole_chain(tmp_path)
    guard = ModelGuard()

    async def again(bindings: dict[str, Any]) -> None:
        router = bindings["report"]
        await router.rerun(UUID("60000000-0000-4000-8000-000000000016"), run_id)
        await _decide(router, run_id, 16, DRAFTED, WHOLE_TRIES)

    await _with_bindings(tmp_path, guard, again)
    assert sorted(guard.asked) == []
    after = record_run(tmp_path, run_id, files=WHOLE_FILES)
    assert same_behaviour(before[REVISED], after) == []
    assert _start_input(tmp_path, run_id)["revision"]["base_version"] == 1


@pytest.mark.asyncio
@pytest.mark.unbound_taxonomy  # a Run reads its own tree, as in production
async def test_g3_a_revised_full_report_executed_again_after_its_code_changed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The first executions after an upgrade: the program steps really run again, on the revision's files.

    The revision put back the preparation's records, among them the photos the first version had put in
    the content store, whose trusted handles name those files as they were.  The first execution fails
    in the preparation (the disk is full); the next one starts from a version without the Run's own tree
    and reads the preparation's context in the tree it carries.
    """

    run_id, before = await _whole_chain(tmp_path)
    # Changed code matches none of the steps' records: the steps run again from the first.
    shutil.rmtree(tmp_path / "Work/runs" / run_id / "step-memo")
    guard = ModelGuard()

    def full(*_args: Any, **_kwargs: Any) -> Any:
        raise OSError("No space left on device")

    async def again(bindings: dict[str, Any], number: int) -> dict[str, Any]:
        router = bindings["report"]
        await router.rerun(UUID(f"60000000-0000-4000-8000-0000000000{number}"), run_id)
        return await _settled(router, run_id, WHOLE_TRIES)

    monkeypatch.setattr(front, "snapshot_content", full)
    front._front.cache_clear()
    try:
        failed: dict[str, Any] = {}

        async def first(bindings: dict[str, Any]) -> None:
            failed.update(await again(bindings, 17))

        await _with_bindings(tmp_path, guard, first)
    finally:
        monkeypatch.undo()
        front._front.cache_clear()
    assert failed["run"]["status"] == "failed", failed["run"]

    async def second(bindings: dict[str, Any]) -> None:
        await again(bindings, 18)
        await _decide(bindings["report"], run_id, 18, DRAFTED, WHOLE_TRIES)

    await _with_bindings(tmp_path, guard, second)
    assert sorted(guard.asked) == []
    after = record_run(tmp_path, run_id, files=WHOLE_FILES)
    assert after.status == "completed"
    assert same_behaviour(before[REVISED], after) == []


# -- D7: a revision executes the program steps whose input changed and replays the rest ------------------
#
# A program step that reads the Run's files used to be replayed only while every program step before it
# had been: the readiness question stops the Run, and after the person's answer the revision executed all
# 48 program steps after it again.  Each now names the files it reads (``steps/run_files.py``) and is
# replayed by their content and its arguments: the revision of 2.1.1's wording executes the steps its plan
# reaches (the ledger's context carries the plan; the version starts from the first one's delivered rows,
# so the fact check's row fixes and the one section revision they caused differ) and replays the rest,
# the item steps of the modules nothing reached among them (merge-review-findings 5 of 5, recheck 4 of 5,
# close 5 of 6).

REVISION_EXECUTES = sorted([
    "prepare", "build-ledger", "plan-relate", "apply-relations", "plan-review", "finalize-ledger", "apply-story",
    "check-1", "plan-review", "apply-review", "apply-row-fixes", "apply-fix", "recheck", "close",
    "merge-section-revisions", "compose",
])


@pytest.mark.asyncio
@pytest.mark.unbound_taxonomy  # a Run reads its own tree, as in production
async def test_g3_a_revision_executes_only_the_program_steps_whose_input_changed(tmp_path: Path) -> None:
    run_id, _recordings = await _whole_chain(tmp_path)
    # The revision's last execution: after the person answered the readiness question again.
    last = json.loads((tmp_path / "Work/runs" / run_id / "step-memo/last-execution.json").read_text(encoding="utf-8"))
    assert sorted(task for task, _seconds in last["steps"]) == REVISION_EXECUTES
    assert (last["executed"], last["skipped"]) == (16, 35)


# --- the files the program steps read (G4) -------------------------------------------------------------------

# The gates' chains that run full-report's program steps; with them every step that names its files runs.
G4_CHAINS: dict[str, Callable[[Path], Awaitable[Any]]] = {
    "ledger": lambda workspace: _chain(workspace),
    SEPARATE: lambda workspace: _separate_chain(workspace),
    RECHECKS: lambda workspace: _rechecks_chain(workspace),
    CHIEF: lambda workspace: _chief_chain(workspace, CHIEF, 1, special_topic_plan=_topic_plan(workspace)),
    CHIEF_CLEAN: lambda workspace: _chief_chain(workspace, CHIEF_CLEAN, 3, review_mode="separate"),
}
G4_WHOLE: dict[str, Callable[[Path], Awaitable[Any]]] = {
    "front": lambda workspace: _front_chain(workspace),
    "whole": lambda workspace: _whole_chain(workspace),
}
# The ledger's runs above start from a seeded state, without a frozen input snapshot: they read the project's
# own Skill package and build the workspace's knowledge index, where a full-report Run reads its frozen copies
# (frozen-project/, its own indexes/knowledge, which "front" and "whole" read).
G4_SEEDED = ("Inputs/report-template-role-skills", "Work/indexes/knowledge")


async def _g4(workspace: Path, run: Callable[[Path], Awaitable[Any]]) -> None:
    with trace_run_files(workspace, kept=KEPT_ON_RERUN, seeded=G4_SEEDED) as trace:
        await run(workspace)
    assert {call.step for call in trace.calls}, "no step that names its files ran"
    undeclared = trace.undeclared()
    assert undeclared == {}, json.dumps(undeclared, ensure_ascii=False, indent=1)


@pytest.mark.asyncio
@pytest.mark.parametrize("name", list(G4_CHAINS))
async def test_g4_the_program_steps_read_only_the_run_files_they_name(tmp_path: Path, name: str) -> None:
    await _g4(tmp_path, G4_CHAINS[name])


@pytest.mark.asyncio
@pytest.mark.unbound_taxonomy  # a Run reads its own tree, as in production
@pytest.mark.parametrize("name", list(G4_WHOLE))
async def test_g4_full_report_s_program_steps_read_only_the_run_files_they_name(tmp_path: Path, name: str) -> None:
    await _g4(tmp_path, G4_WHOLE[name])
