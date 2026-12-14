"""Durable entrypoints and scripted energy delivery baselines."""
from __future__ import annotations

import asyncio
import hashlib
import json
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from uuid import UUID

import openpyxl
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
from manyselves.runtime.capability_binding import CapabilityRunInputError
from manyselves.runtime.durable_binding import FileDurableStateStore
from manyselves.runtime.loops.bus import MessageBus
from manyselves.runtime.tool_journal import ToolJournal
from tests.capabilities.energy_efficiency.test_energy_diagnosis import (
    WRITER_TASKS,
    Writer,
    _fill,
    _left_open,
)
from tests.capabilities.energy_efficiency.test_energy_workflow import (
    Analyst,
    _binding,
    _input_of,
    _site,
    _task,
)

GATES = Path(__file__).with_name("gates")
ENTRYPOINTS = ("energy-candidates", "energy-diagnosis", "energy-diagnosis-report")


@pytest.mark.parametrize("entry", ENTRYPOINTS)
def test_g1_durable_entrypoint(entry: str) -> None:
    capability, registry = PACK.load()
    assert tuple(capability.entrypoints) == ENTRYPOINTS
    flow = PACK.flow_map()[entry]
    assert asyncio.iscoroutinefunction(flow.fn)
    definition = registry.require(DefinitionKind.WORKFLOW, entry)
    assert definition.input_contract == f"{entry}.input"
    assert definition.output_contract == f"{entry}.output"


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
    """The drafter and the writer, each answering its own tasks."""

    def __init__(self) -> None:
        self.analyst, self.writer = Analyst(), ToolWriter()

    def __call__(self, message: Any) -> tuple[Any, ...]:
        task = _task(message.content)
        return self.writer(message) if task in WRITER_TASKS else self.analyst(message)


# -- G2: the chain -----------------------------------------------------------------------------


@dataclass
class Chain:
    workspace: Path
    runs: dict[str, str] = field(default_factory=dict)  # name -> run id, in the order they ran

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
    for section in final["report"]["sections"]:
        if section["id"] != "Q1":
            marks[section["id"]] = {CHOICE_HEADER: "不保留", NOTE_HEADER: "忽略"}
    return {"marks_file": _fill(book, workspace / "filled/marks.xlsx", marks)}


async def _chain(workspace: Path) -> tuple[Chain, Models]:
    _site(workspace / "data/site")
    path = workspace / "data/site/production.csv"  # a column of the production report the manifest does not name
    header, *lines = path.read_text(encoding="utf-8-sig").strip().splitlines()
    # The run record contains the byte length and SHA-256 of each input.
    path.write_text("\n".join([header + ",工单状态", *(line + (",已结案" if number % 3 else ",试制") for number, line in enumerate(lines))]) + "\n", encoding="utf-8", newline="")
    chain, models = Chain(workspace), Models()

    async def steps(binding: Any) -> None:
        async def start(name: str, number: int, entry: str, values: dict[str, Any]) -> str:
            run_id = (await binding.start(UUID(f"60000000-0000-4000-8000-0000000000{number:02d}"), entry, values))["run_id"]
            chain.runs[name] = run_id
            assert binding.get_run(run_id)["run"]["status"] == "completed", binding.get_run(run_id)["run"]
            return run_id

        candidates = await start("candidates", 1, "energy-candidates", {"input_dir": "data/site"})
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
    state = FileDurableStateStore(tmp_path).load(chain.runs["diagnosis-questions"])
    assert state.steps["questions:ask-Q3/investigate-question"].status == "failed"
    assert state.steps["questions:ask-Q2/investigate-question"].value["fix_error"]
    assert len(models.writer.seen["draft-diagnosis-assumptions"]) == 1
    assert len(models.writer.seen["fix-diagnosis"]) >= 1
    assert models.writer.seen["rewrite-diagnosis-section"]
    for name, run_id in chain.runs.items():
        assert_delivery(tmp_path, name, run_id)


def _file_text(path: Path) -> str:
    if path.suffix != ".xlsx":
        return path.read_text(encoding="utf-8-sig")
    book = openpyxl.load_workbook(path, read_only=True, data_only=False)
    try:
        sheets = {sheet.title: list(sheet.values) for sheet in book.worksheets}
        return json.dumps(sheets, default=str, ensure_ascii=False, sort_keys=True)
    finally:
        book.close()


def assert_delivery(workspace: Path, name: str, run_id: str) -> None:
    store = FileDurableStateStore(workspace)
    state = store.load(run_id)
    root = store.run_dir(run_id)

    # Verify completion and published outputs exist
    assert state.status == "completed", f"Expected completed status, got {state.status}"
    assert all(item.value is not None for item in state.published.values()), "All published outputs should exist"

    # Verify delivered artifacts exist and are non-empty
    artifact_patterns = ["**/*.xlsx", "**/*.html", "**/*.md"]
    artifacts_found = []
    for pattern in artifact_patterns:
        for path in root.glob(pattern):
            if path.is_file() and path.stat().st_size > 0:
                artifacts_found.append(path)
    assert len(artifacts_found) > 0, f"No non-empty artifacts found for {name}"

    # For diagnosis-questions specific checks
    if name == "diagnosis-questions":
        # Verify no read-diagnosis-base turn exists
        for path in (root / "agent-results").glob("*/*.json"):
            result = read_json(path)
            if result["status"] == "completed":
                assert result["task_id"] != "read-diagnosis-base", "read-diagnosis-base should not be called"

        # Verify investigate-question conversations have independent scope (forked_from == "")
        for path in (root / "agent-results").glob("*/*.json"):
            result = read_json(path)
            if result["status"] == "completed" and result["task_id"].startswith("investigate-question"):
                cid = result["conversation_id"]
                assert not state.conversations[cid].forked_from, f"investigate-question should be in independent conversation, forked_from={state.conversations[cid].forked_from}"

        # Verify required tasks were completed
        required_tasks = {"write-diagnosis-section", "synthesize-diagnosis", "review-diagnosis", "fix-diagnosis"}
        completed_tasks = set()
        for path in (root / "agent-results").glob("*/*.json"):
            result = read_json(path)
            if result["status"] == "completed":
                completed_tasks.add(result["task_id"])
        assert required_tasks <= completed_tasks, f"Missing required tasks: {required_tasks - completed_tasks}"

        # Verify ToolJournal recorded the expected tools
        journal = ToolJournal(root, run_id)
        tools_used = {entry["tool"] for entry in journal.entries()}
        expected_tools = {"energy-meter-reading", "energy-source-records", "energy-compute-chain"}
        assert expected_tools <= tools_used, f"Missing expected tools: {expected_tools - tools_used}"


@pytest.mark.asyncio
async def test_g2_recordings_do_not_depend_on_the_workspace(tmp_path: Path) -> None:
    file_hashes = {}
    for folder in ("one", "two"):
        chain, _ = await _chain(tmp_path / folder)
        for name, run_id in chain.runs.items():
            assert_delivery(chain.workspace, name, run_id)
            root = FileDurableStateStore(chain.workspace).run_dir(run_id)
            for path in root.glob("**/*"):
                if path.is_file() and path.suffix in (".xlsx", ".html", ".md"):
                    content = _file_text(path)
                    content = re.sub(r'/(one|two)/', "/WORKSPACE/", content)
                    content = re.sub(r'\b[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}\b', "RUN_ID", content)
                    content = re.sub(r'\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}', "TIMESTAMP", content)
                    file_hash = hashlib.sha256(content.encode()).hexdigest()
                    rel_path = str(path.relative_to(tmp_path / folder))
                    rel_path = re.sub(r'[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}', "RUN_ID", rel_path)
                    if rel_path not in file_hashes:
                        file_hashes[rel_path] = file_hash
                    else:
                        assert file_hashes[rel_path] == file_hash, f"File {rel_path} differs between workspaces"


@pytest.mark.asyncio
async def test_g3_each_run_executed_again_in_place_asks_only_what_failed(tmp_path: Path) -> None:
    chain, _ = await _chain(tmp_path)

    for number, (name, run_id) in enumerate(chain.runs.items(), start=50):
        asked = []

        def guard(message):
            task = _task(message.content)
            if task:
                asked.append(task)
            return ("say", "")

        async def again(binding, run_id=run_id, number=number):
            await binding.rerun(UUID(int=number), run_id)

        await _with_binding(tmp_path, guard, again)
        # For diagnosis-questions, only the failed turns should be asked again
        # For other runs, no turns should be asked (since they should be cached)
        if name == "diagnosis-questions":
            assert sorted(asked) == ["investigate-question", "investigate-question--fix"], f"Expected failed turns, got {asked}"
        else:
            assert asked == [], f"Expected no turns for {name}, but got {asked}"
        assert_delivery(tmp_path, name, run_id)

    for name, source in (("diagnosis-questions", "candidates"), ("diagnosis-report", "diagnosis-questions"),
                         ("diagnosis-direct", "candidates")):
        run = tmp_path / "Work/runs" / chain.runs[name]
        assert read_json(run / "versions/v1/sources.json") == {chain.runs[source]: 1}
        assert read_json(run / "sources.json") == {chain.runs[source]: 2}

    async def revised(binding):
        with pytest.raises(CapabilityRunInputError, match="does not accept rerun values"):
            await binding.rerun(UUID(int=99), chain.runs["diagnosis-direct"], {"mode": "questions"})

    await _with_binding(tmp_path, guard, revised)
