"""Energy's migration baseline: what the four entrypoints do now, fixed before they are written another way.

- G1: each entrypoint's plan skeleton, against ``gates/skeleton-<entry>.txt``.
- G2: one chain of runs on the made-up site with a scripted analyst and
  writer that call the desk tools, each run's recording against
  ``gates/recording-<run>.json``.  It covers both diagnosis modes, a drafted
  register and one a person changed, a question checked and fixed, a fix
  round that fails and keeps the first draft, a question never answered, and
  a reader's objection fixed once.
- G3 (scripted): each run executed again in place with a model that answers
  no turn.  It may be asked only the turns that failed the first time (they
  left no record), and the runs must do and deliver the same.

``MANYSELVES_UPDATE_GATES=1`` writes the files again; the diff is the change
to review.
"""

from __future__ import annotations

import asyncio
import csv
import os
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest

from manyselves.capabilities.energy_efficiency.domain.diagnosis_assume import CHANGE, load_register
from manyselves.capabilities.energy_efficiency.domain.diagnosis_base import Numbers, load_base
from manyselves.capabilities.energy_efficiency.domain.diagnosis_choice import (
    CHOICE_BOOK,
    LEVEL_HEADER,
    choice_model,
)
from manyselves.capabilities.energy_efficiency.domain.ledger import compose
from manyselves.capabilities.energy_efficiency.domain.store import SiteData, read_json
from manyselves.capabilities.energy_efficiency.domain.workbook import CHOICE_HEADER, NOTE_HEADER
from manyselves.capabilities.energy_efficiency.pack import PACK
from manyselves.kernel.definitions import DefinitionKind
from manyselves.kernel.executors import build_builtin_executor_registry
from manyselves.kernel.workflow.compiler import WorkflowCompiler
from manyselves.packkit.testing import (
    ModelGuard,
    Recording,
    plan_skeleton,
    record_run,
    same_behaviour,
)
from manyselves.runtime.capability_binding import CapabilityRunInputError
from manyselves.runtime.loops.bus import MessageBus
from tests.capabilities.energy_efficiency.test_energy_diagnosis import (
    WRITER_TASKS,
    Writer,
    _fill,
    _left_open,
)
from tests.capabilities.energy_efficiency.test_energy_six_decisions import ToolAnalyst
from tests.capabilities.energy_efficiency.test_energy_workflow import (
    _binding,
    _input_of,
    _site,
    _task,
)

GATES = Path(__file__).with_name("gates")
UPDATE = os.environ.get("MANYSELVES_UPDATE_GATES") == "1"
ENTRYPOINTS = ("energy-candidates", "energy-report", "energy-diagnosis", "energy-diagnosis-report")


def _check(path: Path, actual: str) -> None:
    if UPDATE:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(actual, encoding="utf-8")
        return
    assert path.is_file(), f"no baseline {path.name}; write it with MANYSELVES_UPDATE_GATES=1"
    assert actual == path.read_text(encoding="utf-8"), f"{path.name} changed"


# -- G1 ---------------------------------------------------------------------------------


@pytest.mark.parametrize("entry", ENTRYPOINTS)
def test_g1_the_plan_skeleton_of_each_entrypoint(entry: str) -> None:
    # The capability as it runs: the pack, energy-diagnosis written in Python and the others in its YAML.
    _capability, registry = PACK.load()
    plan = WorkflowCompiler(build_builtin_executor_registry()).compile(registry.require(DefinitionKind.WORKFLOW, entry), registry)
    _check(GATES / f"skeleton-{entry}.txt", "\n".join(plan_skeleton(plan)) + "\n")


# -- the scripted models ---------------------------------------------------------------------


class ToolWriter(Writer):
    """The diagnosis writer, reading data while it investigates and reviews; one question it never answers."""

    def __call__(self, message: Any) -> tuple[Any, ...]:
        task = _task(message.content)
        if task == "plan-diagnosis":
            answer = super().__call__(message)
            # A search question with no difference of its own: investigated, never answered.
            answer[1][0]["questions"].append({"id": "Q3", "question": "还有没看到的吗？", "rows": [], "checks": ["自己组计算链"]})
            return answer
        if task == "investigate-question" and _input_of(message.content)["question"]["id"] == "Q3":
            self.seen.setdefault(task, []).append(_input_of(message.content))
            return ("say", "这一题我说不清。")
        if task == "investigate-question--fix" and not _left_open(_input_of(message.content)):
            # Q2's fix round fails: the first draft stays.
            self.seen.setdefault(task, []).append(_input_of(message.content))
            return ("say", "不改了。")
        answer = super().__call__(message)
        value = _input_of(message.content) if task else {}
        if task == "investigate-question" and value["question"]["id"] == "Q1":
            meter = self.base["differences"][0]["meter"]
            table = next(entry["id"] for entry in self.base["unread_columns"] if "工单状态" in entry["not_read"])
            calls = [
                ("energy-meter-reading", {"meter": meter, "start": "2026-03-02", "end": "2026-03-08", "step": "day"}),
                ("energy-source-records", {"table": table, "group_by": ["工单状态"]}),
                ("energy-source-records", {"table": table, "columns": ["没有这列"]}),
                # A chain the check sends back: free the first times.
                ("energy-compute-chain", {"purpose": "试一条", "steps": [{"id": "s1", "op": "没有这个算子"}]}),
            ]
            return ("tools_then_submit", calls, answer[1])
        if task == "review-diagnosis":
            meter = self.base["differences"][0]["meter"]
            calls = [("energy-meter-reading", {"meter": meter, "start": "2026-03-09", "end": "2026-03-09", "step": "hour"})]
            return ("tools_then_submit", calls, answer[1])
        if task == "fix-diagnosis":
            # The writer's fix has no calls to make: not run, and the fix goes on.
            meter = self.base["differences"][0]["meter"]
            return ("tools_then_submit", [("energy-meter-reading", {"meter": meter, "start": "2026-03-09", "end": "2026-03-09"})], answer[1])
        return answer


class Models:
    """The analyst and the writer, each answering its own tasks."""

    def __init__(self) -> None:
        self.analyst, self.writer = ToolAnalyst(), ToolWriter()

    def __call__(self, message: Any) -> tuple[Any, ...]:
        task = _task(message.content)
        return self.writer(message) if task in WRITER_TASKS else self.analyst(message)


# -- G2: the chain -----------------------------------------------------------------------------


@dataclass
class Chain:
    workspace: Path
    runs: dict[str, str] = field(default_factory=dict)  # name -> run id, in the order they ran

    def recordings(self) -> dict[str, Recording]:
        return {name: record_run(self.workspace, run_id) for name, run_id in self.runs.items()}


async def _with_binding(workspace: Path, script: Any, steps: Callable[[Any], Awaitable[None]]) -> None:
    bus = MessageBus()
    binding = _binding(workspace, bus, script)
    bus_task = asyncio.create_task(bus.process_queue())
    try:
        await steps(binding)
        await binding.close()
    finally:
        bus.shutdown()
        await bus_task


def _marks(workspace: Path, candidates: str) -> dict[str, str]:
    """A person's marks: two cards kept, the others but the lights' dropped; a rule for the lights."""

    register = read_json(workspace / "Work/runs" / candidates / "energy/register.json")
    by_row = {row: entry for entry in register["events"] for row in entry["row_ids"]}
    night, stop = by_row["M-night-AC1"], by_row["L1-AC1-stop"]
    with (workspace / "marks.csv").open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["编号", "核对码", "取舍", "理由", "选定参照或载体"])
        writer.writerow([night["id"], night["check_code"], "保留", "夜里不用气", "保压"])
        writer.writerow([stop["id"], stop["check_code"], "保留", "停产时空压机没降", ""])
        for event in register["events"]:
            if event["id"] not in (night["id"], stop["id"]) and not any("LT1" in row for row in event["row_ids"]):
                writer.writerow([event["id"], event["check_code"], "不保留", "现场说要保温", ""])
    (workspace / "rules.yaml").write_text(
        "rules:\n- when:\n  - {field: meter_ids, op: contains, value: LT1}\n  decision: follow_suggestion\n  note: 照明的件先按模型的建议\n",
        encoding="utf-8",
    )
    return {"marks_file": "marks.csv", "rules_file": "rules.yaml"}


def _diagnosis_marks(workspace: Path, diagnosis: str) -> dict[str, str]:
    """Keep the first question with another reference for its main amount: that section is written again."""

    site = SiteData(workspace, diagnosis)
    final = read_json(site.path("analysis/diagnosis-final.json"))
    numbers = Numbers(load_base(site), compose(site), read_json(site.path("analysis/diagnosis-findings.json"))["receipts"], load_register(site))
    model = choice_model(final, numbers)
    main = next(row for row in model["rows"] if row["question"] == "Q1" and row["use"] == "carrier")
    other = next(label for label in main["labels"] if label != main["level"])
    book = workspace / "Work/runs" / diagnosis / "energy-diagnosis" / CHOICE_BOOK
    marks = {"Q1": {CHOICE_HEADER: "保留", NOTE_HEADER: "同意"}, main["id"]: {LEVEL_HEADER: other}, "AS-1": {CHANGE: "停的时候保压，按 3 kW 算"}}
    return {"marks_file": _fill(book, workspace / "filled/marks.xlsx", marks)}


async def _chain(workspace: Path) -> tuple[Chain, Models]:
    _site(workspace / "data/site")
    path = workspace / "data/site/production.csv"  # a column of the production report the manifest does not name
    header, *lines = path.read_text(encoding="utf-8-sig").strip().splitlines()
    path.write_text("\n".join([header + ",工单状态", *(line + (",已结案" if number % 3 else ",试制") for number, line in enumerate(lines))]) + "\n", encoding="utf-8")
    chain, models = Chain(workspace), Models()

    async def steps(binding: Any) -> None:
        async def start(name: str, number: int, entry: str, values: dict[str, Any]) -> str:
            run_id = (await binding.start(UUID(f"60000000-0000-4000-8000-0000000000{number:02d}"), entry, values))["run_id"]
            chain.runs[name] = run_id
            assert binding.get_run(run_id)["run"]["status"] == "completed", binding.get_run(run_id)["run"]
            return run_id

        candidates = await start("candidates", 1, "energy-candidates", {"input_dir": "data/site"})
        await start("report", 2, "energy-report", {"source_run_id": candidates, **_marks(workspace, candidates)})
        diagnosis = await start("diagnosis-questions", 3, "energy-diagnosis", {"source_run_id": candidates, "mode": "questions"})
        marks = _diagnosis_marks(workspace, diagnosis)
        await start("diagnosis-report", 4, "energy-diagnosis-report", {"source_run_id": diagnosis, **marks})
        # The register a person changed, taken as it is: nothing drafted, written directly.
        await start("diagnosis-direct", 5, "energy-diagnosis", {"source_run_id": candidates, "mode": "direct", "assumptions_file": marks["marks_file"]})

    await _with_binding(workspace, models, steps)
    return chain, models


@pytest.mark.asyncio
async def test_g2_the_recorded_behaviour_of_a_chain_of_runs(tmp_path: Path) -> None:
    chain, models = await _chain(tmp_path)
    recordings = chain.recordings()
    writer = models.writer
    # The scenarios the recordings are meant to hold.
    questions = recordings["diagnosis-questions"]
    assert sorted(task for _workflow, task in questions.failed_turns) == ["investigate-question", "investigate-question--fix"]
    assert [task for task, _conv, _source in questions.turns].count("fix-diagnosis") == 1
    assert {conv for conv, tool, state in questions.tool_calls} == {"energy-diagnostician:diagnosis-ask:ask-Q1", "energy-diagnostician:diagnosis-review"}
    assert "draft-diagnosis-assumptions" not in [task for task, _conv, _source in recordings["diagnosis-direct"].turns]
    assert len(writer.seen["draft-diagnosis-assumptions"]) == 1
    assert recordings["candidates"].tool_calls and "rewrite-diagnosis-section" in [task for task, _c, _s in recordings["diagnosis-report"].turns]
    for name, recording in recordings.items():
        _check(GATES / f"recording-{name}.json", _as_baseline(recording).to_json())


# Since E1 energy-diagnosis, since E2 energy-diagnosis-report and since E3 energy-candidates are
# written in Python: their item workflows are named after where they are called.  The recordings are compared word for word with
# these names put back; nothing else differs.  Since E5 the diagnosis's model turns are Python ones (its fix round is
# investigate-question--round, its Tools the stateless ones): its recordings were written again then, and so were the
# formal report's (its fix round is rewrite-diagnosis-section--round), and the candidates' as their turns moved
# (the drafters' correction rounds are draft-manifest--round and draft-assumptions--round).
ITEM_WORKFLOWS = {
    "energy-efficiency/energy-diagnosis--investigate-question": "investigate-question",
    "energy-efficiency/energy-diagnosis--investigate-question--revise-finding": "revise-finding",
    "energy-efficiency/energy-diagnosis-report--rewrite-section": "rewrite-section",
    "energy-efficiency/energy-candidates--draft-manifest": "draft-manifest",
    "energy-efficiency/energy-candidates--draft-manifest--fix-manifest": "correct-manifest",
    "energy-efficiency/energy-candidates--draft-assumptions": "draft-assumptions",
    "energy-efficiency/energy-candidates--draft-assumptions--fix-assumptions": "correct-assumptions",
    "energy-efficiency/energy-candidates--judge-system": "judge-system",
    "energy-efficiency/energy-candidates--judge-system--judge-event": "judge-event",
    "energy-efficiency/energy-candidates--judge-system--judge-event--correct-event": "correct-event",
    "energy-efficiency/energy-candidates--draft-attention": "draft-attention",
    "energy-efficiency/energy-candidates--look-system": "look-system",
    "energy-efficiency/energy-candidates--look-system--correct-look": "correct-look",
    "energy-efficiency/energy-candidates--look-system--look-items": "look-items",
    "energy-efficiency/energy-candidates--look-system--look-items--correct-items": "correct-items",
    "energy-efficiency/energy-candidates--residual-round": "residual-round",
    "energy-efficiency/energy-candidates--residual-round--look-residual": "look-residual",
    "energy-efficiency/energy-candidates--residual-round--look-residual--correct-residual": "correct-residual",
}


def _as_baseline(recording: Recording) -> Recording:
    def flow(name: str) -> str:
        return ITEM_WORKFLOWS.get(name, name)

    return replace(
        recording,
        failed_turns=[(flow(workflow), task) for workflow, task in recording.failed_turns],
        steps=sorted(f"{flow(step.partition(':')[0])}:{step.partition(':')[2]}" for step in recording.steps),
    )


@pytest.mark.asyncio
async def test_g2_recordings_do_not_depend_on_the_workspace(tmp_path: Path) -> None:
    first, _models = await _chain(tmp_path / "one")
    second, _models = await _chain(tmp_path / "two")
    old, new = first.recordings(), second.recordings()
    assert {name: same_behaviour(old[name], new[name]) for name in old} == {name: [] for name in old}


# -- G3 (scripted): executed again in place, the model asked nothing new ------------------------


@pytest.mark.asyncio
async def test_g3_each_run_executed_again_in_place_asks_only_what_failed(tmp_path: Path) -> None:
    chain, _models = await _chain(tmp_path)
    before = chain.recordings()
    asked: dict[str, list[str]] = {}
    for number, (name, run_id) in enumerate(chain.runs.items(), start=50):
        guard = ModelGuard()

        async def again(binding: Any, run_id: str = run_id, number: int = number) -> None:
            await binding.rerun(UUID(f"60000000-0000-4000-8000-0000000000{number:02d}"), run_id)

        await _with_binding(tmp_path, guard, again)
        asked[name] = sorted(guard.asked)
    # Only the turns that failed the first time are asked again, and they fail again the same way.
    assert asked == {name: sorted(task for _workflow, task in recording.failed_turns) for name, recording in before.items()}
    assert asked["diagnosis-questions"] == ["investigate-question", "investigate-question--fix"]
    after = chain.recordings()
    assert {name: same_behaviour(before[name], after[name]) for name in before} == {name: [] for name in before}
    # Each version of a diagnosis and of its report notes which version of its source run it copied (C@2):
    # the sources were executed again first, so the second versions copied their second versions.
    runs = tmp_path / "Work/runs"
    for name, source in (("diagnosis-questions", "candidates"), ("diagnosis-report", "diagnosis-questions"),
                         ("diagnosis-direct", "candidates")):
        run = runs / chain.runs[name]
        assert read_json(run / "versions/v1/sources.json") == {chain.runs[source]: 1}
        assert read_json(run / "sources.json") == {chain.runs[source]: 2}
    # energy-report's copy of the register is a frozen input: kept, and so is the version it was taken from.
    report = runs / chain.runs["report"]
    assert read_json(report / "versions/v1/sources.json") == {chain.runs["candidates"]: 1}
    assert read_json(report / "sources.json") == {chain.runs["candidates"]: 1}

    async def revised(binding: Any) -> None:
        with pytest.raises(CapabilityRunInputError, match="takes no revision input"):
            await binding.rerun(UUID("60000000-0000-4000-8000-000000000099"), chain.runs["diagnosis-direct"], {"mode": "questions"})

    await _with_binding(tmp_path, ModelGuard(), revised)
