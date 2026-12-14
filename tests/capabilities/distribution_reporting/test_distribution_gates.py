"""Scripted durable report delivery and in-place revision."""
from __future__ import annotations

import asyncio
import hashlib
import json
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest

from manyselves.capabilities.distribution_reporting.domain.taxonomy import bound_report_taxonomy
from manyselves.capabilities.distribution_reporting.pack import PACK
from manyselves.capabilities.distribution_reporting.runtime.run_taxonomy import project_taxonomy
from manyselves.config.schema import AgentDefaults
from manyselves.runtime.loops.bus import MessageBus
from manyselves.runtime.services import RuntimeServicesView
from manyselves.runtime.testing.scripted_loop import ScriptedLoop
from tests.capabilities.distribution_reporting.support import (
    write_front_project,
    write_role_skill_fixture,
)
from tests.capabilities.distribution_reporting.test_ledger_report import (
    _answer,
    _input_of,
    _task,
    run_ledger_report,
)
from tests.capabilities.distribution_reporting.test_public_entrypoint_contracts import (
    PUBLIC_ENTRYPOINTS,
)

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

    return {"report": PACK(workspace=workspace, services=services(), loop_builder=build)}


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

FRONT_REQUEST = {"instruction": "写一份完整报告。", "missing_evidence_policy": "ask"}
async def _settled(binding: Any, run_id: str, tries: int = 3000) -> dict[str, Any]:
    for _ in range(tries):
        if not binding.active:
            return binding.get_run(run_id)
        await asyncio.sleep(0.01)
    raise AssertionError(f"run {run_id} did not settle")


async def _decide(binding: Any, run_id: str, number: int, decisions: tuple[dict[str, Any], ...],
                  tries: int = 3000) -> None:
    """Answer the readiness question once per decision, as a person would."""

    for offset, values in enumerate(decisions):
        projection = await _settled(binding, run_id, tries)
        (waiting,) = projection["waiting_input"]
        assert waiting["input_id"] == f"evidence-readiness-decision-{offset}", waiting
        await binding.provide_input(
            UUID(f"60000000-0000-4000-8000-0000000{number:03d}{offset:02d}"),
            run_id,
            input_id=waiting["input_id"],
            values=values,
        )
    projection = await _settled(binding, run_id, tries)
    assert projection["waiting_input"] == [], projection["waiting_input"]


DRAFTED = ({"action": "draft", "decision_note": "其余资料现场补"},)
REVISION = {
    "instruction": "改写 2.1.1 的措辞。",
    "changes": [{"target": "2.1.1", "instruction": "语气更客观。", "scope": "text"}],
}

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



@pytest.mark.asyncio
async def test_full_report_delivery_and_revision(tmp_path: Path):
    write_front_project(tmp_path)
    write_role_skill_fixture(tmp_path)

    assert tuple(PACK.flow_map()) == PUBLIC_ENTRYPOINTS

    async def run(bindings):
        binding = bindings["report"]
        started = await binding.start(UUID(int=14), "full-report", FRONT_REQUEST)
        run_id = started["run_id"]
        for version in (1, 2):
            if version == 2:
                await binding.rerun(UUID(int=15), run_id, REVISION)
            await _decide(binding, run_id, version, DRAFTED, WHOLE_TRIES)
            run = binding.get_run(run_id)
            assert run["run"]["status"] == "completed", run["state"].get("error")
            assert binding.current_version(run_id) == version
            outputs = binding.get_outputs(run_id)["outputs"]
            artifacts = [out for out in outputs if out["kind"] == "artifact"]
            assert artifacts and all(out["exists"] for out in artifacts)
            root = tmp_path / "Work/runs" / run_id
            steps = binding.state_store.load(run_id).step_order
            assert steps.index("reduce-photo-reading") < steps.index("prepare_context")
            assert (root / "ledger/judgments.json").stat().st_size
            if version == 2:
                saved = json.loads((root / "start-input.json").read_bytes())
                assert saved["revision"]["changes"] == REVISION["changes"]
                assert saved["instruction"] == FRONT_REQUEST["instruction"]
            assert (root / "preparation/photo-readings.json").stat().st_size
            assert (root / "versions/v1").exists() == (version == 2)

    await _with_bindings(tmp_path, _whole_models(tmp_path), run)


# A wrong row id twice and an internal id in the revised prose trigger corrections.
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
    if task == "chief-chapter-3-overview":
        _CHIEF_SEEN["groups"] = value.get("action_groups") or []
        kind, (answer,) = _models(message)
        return (kind, [{**answer, "actions": []}])
    if task == "chief-chapter-3-actions":
        kind, (answer,) = _models(message)
        actions = [
            {"group_id": group["group_id"], "problem": "温度偏高", "hazard": "若温度持续偏高，可能过热",
             "solution": "复测温度"}
            for group in _CHIEF_SEEN["groups"]
        ]
        return (kind, [{**answer, "actions": actions}])
    if task == "review-joint" and value.get("review_id") and "blocking" in str(value.get("findings", {})):
        _CHIEF_SEEN["recheck"] = True
        unit = value["units"][0]["unit_id"] if value.get("units") else None
        if unit:
            return ("submit", [{"findings": {unit: {
                "problem": "改后的说法和所引行不符。", "severity": "blocking", "suggestion": "按所引行写。",
                "grounds": ["J-2.4-1"],
            }}}])
    if task == "revise-chief-facts" and "recheck" in _CHIEF_SEEN:
        (key,) = value["key_risks"]
        risk = {**value["key_risks"][key], "description": "个别对象温度偏高，待复测确认"}
        return ("submit", [{"key_risks": {key: risk}}])
    if task == "chief-chapter-4":
        return ("submit", [{"special_topic_analysis": "### 4.1 首个专项\n\n现有资料只记录了温度偏高一项，专项所需的运行数据和整改记录均未提供，本节如实写明资料不足，待补充后再分析。"}])
    return _models(message)



@pytest.mark.asyncio
async def test_rejected_patches_and_prose_are_sent_back(tmp_path):
    _RECHECKED.clear()
    binding, started, loops = await run_ledger_report(tmp_path, answer=_rechecks)
    assert binding.get_run(started["run_id"])["run"]["status"] == "completed"
    turns = [[_task(m.content) for m in loop.received] for loop in loops]
    assert turns.count(["revise-judgments"]) == 4
    assert len(_RECHECKED) == 1
    assert sum(tasks.count("revise-sections") == 2 for tasks in turns) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("topic", [False, True])
async def test_chief_table_correction_and_joint_recheck(tmp_path, topic):
    _CHIEF_SEEN.clear()

    def script(message):
        if not topic and _task(message.content) == "review-joint":
            return ("submit", [{"findings": {}}])
        return _chief(message)

    extra = {"special_topic_plan": _topic_plan(tmp_path)} if topic else {}
    binding, started, loops = await run_ledger_report(tmp_path, answer=script, extra_state=extra)
    assert binding.get_run(started["run_id"])["run"]["status"] == "completed"
    turns = [[_task(m.content) for m in loop.received] for loop in loops]
    all_tasks = [t for tasks in turns for t in tasks]
    assert "chief-chapter-3-overview" in all_tasks
    assert "chief-chapter-3-actions" in all_tasks
    assert "chief-chapter-1" in all_tasks
    assert all_tasks.count("chief-chapter-4") == int(topic)
    fixes = [tasks for tasks in turns if "revise-chief-facts" in tasks]
    assert fixes == ([["revise-chief-facts"]] if topic else [])
