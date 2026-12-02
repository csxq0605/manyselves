"""Checklist review runs on the same Kernel and Runtime as every Capability."""

from __future__ import annotations

import asyncio
import json
import re
import shutil
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest
import yaml

from manyselves.capabilities.checklist_review import CAPABILITY_FILE
from manyselves.capabilities.checklist_review.adapters.runtime import (
    build_runtime_binding,
)
from manyselves.config.schema import AgentDefaults
from manyselves.kernel.definitions import load_capability
from manyselves.runtime.loops.bus import MessageBus
from manyselves.runtime.services import RuntimeServicesView
from tests.runtime.scripted_loop import ScriptedLoop

DOCUMENT = "\n".join(
    [
        "# 设备维护规程",
        "## 巡检",
        "每月巡检一次，记录温度。",
        "## 应急",
        "停电时由值班人员负责切换备用电源。",
    ]
)
CHECKLIST = [
    {"id": "c1", "question": "是否规定了巡检周期？"},
    {"id": "c2", "question": "是否规定了备件库存？"},
    {"id": "c3", "question": "是否说明了停电时谁负责？"},
]


def _input_of(content: str) -> dict[str, Any]:
    match = re.search(r"<input contract=\"[^\"]+\">\n(.*?)\n</input>", content, re.S)
    assert match is not None
    return json.loads(match.group(1))


def _answer(message):
    content = message.content
    if '<task id="read-document">' in content:
        return (
            "submit",
            [
                {
                    "summary": "一份设备维护规程。",
                    "sections": [
                        {"title": "巡检", "points": ["每月一次"]},
                        {"title": "应急", "points": ["值班人员切换备用电源"]},
                    ],
                }
            ],
        )
    if '<task id="check-item">' in content:
        item = _input_of(content)
        if item["id"] == "c3":
            return ("say", "我觉得应该是值班人员。")
        verdict = {"c1": "met", "c2": "insufficient"}[item["id"]]
        evidence = ["每月巡检一次，记录温度。"] if verdict == "met" else []
        return (
            "submit",
            [
                {
                    "item_id": item["id"],
                    "verdict": verdict,
                    "evidence": evidence,
                    "note": "" if evidence else "文件没有写备件库存。",
                }
            ],
        )
    if '<task id="review-findings">' in content:
        table = _input_of(content)
        assert set(table) == {"c1", "c2"}
        return (
            "submit",
            [
                {
                    "findings": {
                        "c1": {
                            "problem": "依据只写了记录温度，没有引用周期。",
                            "severity": "blocking",
                            "suggestion": "引用“每月巡检一次”。",
                        },
                        "c2": {
                            "problem": "说明可以更具体。",
                            "severity": "minor",
                            "suggestion": "写明缺的是库存数量。",
                        },
                    }
                }
            ],
        )
    if '<task id="revise-finding">' in content:
        severity = _input_of(content)["severity"]
        if severity == "minor":
            return ("submit", [{
                "item_id": "c2", "verdict": "insufficient", "evidence": [],
                "note": "文件没有给出备件库存数量。",
            }])
        assert severity == "blocking"
        return (
            "submit",
            [
                {
                    "item_id": "c1",
                    "verdict": "met",
                    "evidence": ["每月巡检一次"],
                    "note": "按复核意见改为引用巡检周期。",
                }
            ],
        )
    return ("say", "still talking")


def test_definitions_are_neutral() -> None:
    _capability, registry = load_capability(CAPABILITY_FILE)
    serialized = "\n".join(item.model_dump_json() for item in registry.all()).casefold()
    for term in ("reporting", "editor", "auditor", "cross", "chief", "module-2."):
        assert term not in serialized


@pytest.mark.asyncio
@pytest.mark.parametrize("include_minor", [False, True], ids=["default", "also-revise-minor"])
async def test_review_reads_once_forks_per_item_reviews_and_reworks_in_place(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, include_minor: bool,
) -> None:
    if include_minor:
        # Edit only the author-facing workflow in an isolated copy.
        pack = tmp_path / "capabilities" / "checklist_review"
        shutil.copytree(CAPABILITY_FILE.parent, pack)
        standard = (CAPABILITY_FILE.parent / "../../definitions/standard").resolve()
        shutil.copytree(standard, tmp_path / "definitions" / "standard")
        manifest = pack / CAPABILITY_FILE.name
        workflow = pack / "workflows" / "checklist-review.yaml"
        source = yaml.safe_load(workflow.read_text(encoding="utf-8"))
        step = next(step for step in source["steps"] if "回到该条原对话返工" in step)
        step["回到该条原对话返工"]["意见级别"].append("minor")
        workflow.write_text(yaml.safe_dump(source, allow_unicode=True), encoding="utf-8")
        monkeypatch.setattr("manyselves.capabilities.checklist_review.adapters.runtime.CAPABILITY_FILE", manifest)
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs/rules.md").write_text(DOCUMENT, encoding="utf-8")
    bus = MessageBus()
    loops: list[ScriptedLoop] = []

    def build(**kwargs: Any) -> ScriptedLoop:
        loop = ScriptedLoop(bus, _answer, kwargs)
        loops.append(loop)
        return loop

    binding = build_runtime_binding(
        workspace=tmp_path,
        services=RuntimeServicesView(
            workspace=tmp_path,
            bus=bus,
            active_provider=object(),
            agent_defaults=AgentDefaults(),
            global_knowledge_root=None,
        ),
        loop_builder=build,
    )
    bus_task = asyncio.create_task(bus.process_queue())
    try:
        accepted = await binding.start(
            UUID("50000000-0000-4000-8000-000000000001"),
            "checklist-review",
            {"document_path": "docs/rules.md", "checklist": CHECKLIST},
        )
    finally:
        await binding.close()
        bus.shutdown()
        await bus_task

    run = binding.get_run(accepted["run_id"])
    outputs = {
        item["id"]: item["value"]
        for item in binding.get_outputs(accepted["run_id"])["outputs"]
    }
    report = outputs["report"]

    assert run["run"]["status"] == "completed"
    assert report["counts"] == {"met": 1, "not_met": 0, "insufficient": 1, "failed": 1}
    assert report["open_items"] == ["c2"]
    assert [item["verdict"] for item in report["items"]] == ["met", "insufficient", "failed"]
    assert report["items"][2]["note"]
    assert outputs["result"] == report
    first, second, _third = report["items"]
    assert first["evidence"] == ["每月巡检一次"]
    assert first["review"]["reworked"] is True
    assert second["review"] == {
        "problem": "说明可以更具体。",
        "severity": "minor",
        "suggestion": "写明缺的是库存数量。",
        "reworked": include_minor,
    }
    if include_minor:
        assert second["note"] == "文件没有给出备件库存数量。"

    reading_loop = loops[0]
    assert len(reading_loop.received) == 1
    assert "停电时由值班人员负责切换备用电源。" in reading_loop.received[0].content
    item_loops = loops[1:4]
    review_loop = loops[4]
    assert len(loops) == 5
    for loop in [*item_loops, review_loop]:
        # Item and review conversations all start from the reading conversation.
        assert loop.restored[0][0].content == reading_loop.received[0].content
    c1_loop = next(
        loop for loop in item_loops if _input_of(loop.received[0].content)["id"] == "c1"
    )
    # The blocking finding is reworked in the conversation that judged c1.
    assert ['<task id="revise-finding">' in message.content for message in c1_loop.received] == [
        False,
        True,
    ]
    revised_ids = {"c1", "c2"} if include_minor else {"c1"}
    for loop in item_loops:
        item_id = _input_of(loop.received[0].content)["id"]
        revisions = [msg for msg in loop.received if '<task id="revise-finding">' in msg.content]
        assert len(revisions) == int(item_id in revised_ids)
    state = run["state"]
    assert set(state["variables"]["findings"]) == {"c1", "c2"}
    assert set(state["variables"]["item_errors"]) == {"c3"}
    assert set(state["variables"]["revised_findings"]) == revised_ids
    assert state["variables"]["rework_errors"] == {}
    # Map children's conversations are kept in the parent state for resume.
    assert any(name.startswith("check-all[c1].") for name in state["conversations"])
