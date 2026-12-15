"""Unit tests for the 20-minute sharded distribution reporting execution paths."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

from manyselves.capabilities.distribution_reporting.domain.judgment_ledger import (
    ChiefChapter3Overview,
    DimensionPoints,
    JudgmentRow,
)
from manyselves.capabilities.distribution_reporting.runtime.context_packs import Sites
from manyselves.capabilities.distribution_reporting.runtime.ledger_tools import LedgerTools
from manyselves.capabilities.distribution_reporting.runtime.models.photo_reading import (
    PHOTO_READING_LANES,
)


async def test_ledger_reasoning_effort() -> None:
    from unittest.mock import AsyncMock, Mock

    from manyselves.capabilities.distribution_reporting import ledger_workflow as flow

    ctx = Mock(ask=AsyncMock())
    item = {"group_id": "G1", "batch_id": "B1", "review_id": "R1"}
    for step in (flow.module_judgment, flow.module_relate, flow.module_review, flow.cross_review, flow.joint_review):
        await step(item, ctx)
    await flow._revise(item, ctx, "author", "G1")
    assert [call.kwargs["reasoning_effort"] for call in ctx.ask.await_args_list] == ["low"] * 5 + ["none"]


def _action_group(idx: int) -> dict[str, Any]:
    return {"group_id": f"G-{idx:02d}", "priority": "高", "checkpoint": f"项{idx}", "row_ids": [f"J-2.1-{idx}"], "objects": [f"柜{idx}"], "measure": f"整改{idx}", "timeframe": "30天内"}


def _action_text(idx: int) -> dict[str, Any]:
    return {"group_id": f"G-{idx:02d}", "problem": f"柜{idx}异常", "hazard": "若继续运行，可能导致故障", "solution": f"建议30天内整改{idx}", "note": "", "interim": ""}


def test_row_fixes_share_one_snapshot_and_keep_siblings_in_case_order(tmp_path: Path, monkeypatch) -> None:
    tools = LedgerTools(tmp_path)
    reads = []
    sites = Sites(
        SimpleNamespace(id=key, source=SimpleNamespace(sheet="巡检"), checkpoint_field=key, measurements=[], summary_entry=False)
        for key in ("X", "Y")
    )

    def row(name, *refs):
        return JudgmentRow.model_construct(id=name, evidence_ids=list(refs))

    ledger = {
        "a": [row("one", "X", "Y"), row("two", "Y"), row("three", "X"), row("four", "X", "Y")],
        "b": [row("elsewhere", "X")],
    }

    def snapshot(run_id):
        reads.append(run_id)
        return sites

    monkeypatch.setattr(tools, "_ledger", lambda _: ledger)
    monkeypatch.setattr(tools, "_groups_file", lambda _: {})
    monkeypatch.setattr(tools, "_sites", snapshot)
    monkeypatch.setattr(tools, "_revision_material", lambda *args, **kwargs: {})
    assert tools._row_fix_items({"run_id": "run"}, {"unknown": {}}) == []
    assert reads == []
    packet, = tools._row_fix_items({"run_id": "run"}, {"one": {}, "four": {}})
    assert reads == ["run"]
    assert packet["same_case"] == {"one": ["three", "four", "two"], "four": ["one", "three", "two"]}


def test_photo_lanes_expanded_to_16() -> None:
    assert len(PHOTO_READING_LANES) == 16
    assert PHOTO_READING_LANES == tuple(str(i) for i in range(1, 17))


def test_plan_and_assemble_sharded_chief_chapter_3(tmp_path: Path) -> None:
    tools = LedgerTools(tmp_path)
    groups = [_action_group(i) for i in range(1, 21)]
    small = tools.plan_chief_chapter_3({"action_groups": groups[:10], "assignment": "a", "skill": "s", "map": "m", "rows": []})
    assert small["sharded"] is True
    assert [b["batch_id"] for b in small["action_batches"]] == ["A-1"]
    assert len(small["action_batches"][0]["action_groups"]) == 10

    large = tools.plan_chief_chapter_3({"action_groups": groups, "assignment": "a", "skill": "s", "map": "m", "rows": []})
    assert large["sharded"] is True
    assert [b["batch_id"] for b in large["action_batches"]] == ["A-1", "A-2"]
    assert len(large["action_batches"][0]["action_groups"]) == 16
    assert len(large["action_batches"][1]["action_groups"]) == 4

    overview = ChiefChapter3Overview(
        risk_summary=["主要风险1"],
        risk_details=[DimensionPoints(module_id="2.1", points=["2.1.1 存在问题"])],
        cross_findings=[],
        action_lead="改善行动如下。",
    ).model_dump(mode="json")
    batches = {
        "A-2": {"actions": [_action_text(i) for i in range(17, 20)]},  # G-20 omitted -> preserved deterministically
        "A-1": {"actions": [_action_text(i) for i in range(1, 17)]},
    }
    assembled = tools.assemble_chief_chapter_3({"ledger": {"action_groups": groups}, "overview": overview, "batches": batches})
    assert [a["group_id"] for a in assembled["actions"]] == [f"G-{i:02d}" for i in range(1, 21)]
    assert "柜20" in assembled["actions"][-1]["problem"]
    assert assembled["risk_details"][0]["module_id"] == "2.1"

    followup = tools.chief_chapter_1_followup({"ledger": {"action_groups": groups}, "chapter3": assembled, "note": "依据同上"})
    assert len(followup["chapter3_actions"]) == 20


def test_plan_chief_fix_disjoint_shards_and_prefix(tmp_path: Path) -> None:
    tools = LedgerTools(tmp_path)
    chapter1 = {
        "assessment_background": "背景段1。",
        "overall_assessment": "总评段1。",
        "regional_executive_summary": "区域段1。",
        "dimension_health": [{"module_id": "2.1", "status": "中", "key_indicators": "1项", "risk_level": "高"}],
        "key_risks": [{"description": "风险1", "hazard": "危害1", "action": "整改1", "row_ids": ["J-2.1-1"]}],
        "phases": [{"phase": "近期", "time": "30天内", "tasks": "整改1", "effect": "消除隐患", "row_ids": ["J-2.1-1"]}],
    }
    chapter3 = {
        "risk_summary": ["汇总1"],
        "risk_details": [{"module_id": "2.1", "points": ["要点1"]}],
        "cross_findings": [],
        "action_lead": "导语。",
        "actions": [_action_text(i) for i in range(1, 16)],
    }
    findings = {
        "1.1-段1": {"problem": "p1", "severity": "blocking", "suggestion": "s1"},
        "3.1-汇总-1": {"problem": "p3", "severity": "blocking", "suggestion": "s3"},
        "3.2-导语": {"problem": "导语需修订", "severity": "blocking", "suggestion": "核对口径"},
        **{f"3.2-G-{i:02d}": {"problem": f"pa{i}", "severity": "blocking", "suggestion": f"sa{i}"} for i in range(1, 16)},
    }
    planned = tools.plan_chief_fix({"fact_check": {"findings": findings, "blocking": True}, "chapter1": chapter1, "chapter3": chapter3, "prefix": "R-"})
    assert planned["sharded"] is True
    ids = [item["fix_id"] for item in planned["fix_items"]]
    assert ids == ["R-C1", "R-C3", "R-C3-A1", "R-C3-A2"]
    by_id = {item["fix_id"]: item for item in planned["fix_items"]}
    assert set(by_id["R-C1"]["findings"]) == {"1.1-段1"}
    assert "actions" not in by_id["R-C1"] and "cross_findings" not in by_id["R-C1"]
    assert set(by_id["R-C3"]["findings"]) == {"3.1-汇总-1", "3.2-导语"}
    assert by_id["R-C3"]["action_lead"] == chapter3["action_lead"]
    assert "health" not in by_id["R-C3"] and "actions" not in by_id["R-C3"]
    assert len(by_id["R-C3-A1"]["actions"]) == 12
    assert len(by_id["R-C3-A2"]["actions"]) == 3
    assert set(by_id["R-C3-A2"]["findings"]) == {"3.2-G-13", "3.2-G-14", "3.2-G-15"}


def test_apply_chief_fix_merges_single_and_sharded_and_shards_recheck(tmp_path: Path, monkeypatch: Any) -> None:
    tools = LedgerTools(tmp_path)
    merged_single = tools._merge_chief_fix({"fixes": {"units": {"1.1-段1": "新背景"}, "declined": {"3.1-汇总-1": "原句准确"}}})
    assert merged_single.units == {"1.1-段1": "新背景"}
    assert merged_single.declined == {"3.1-汇总-1": "原句准确"}

    merged_multi = tools._merge_chief_fix(
        {
            "fixes": {
                "C1": {"units": {"1.1-段1": "新背景"}, "declined": {"1.2-段1": "保留"}},
                "C3": {"units": {"3.1-汇总-1": "新汇总"}, "actions": [_action_text(1)]},
            }
        }
    )
    assert merged_multi.units == {"1.1-段1": "新背景", "3.1-汇总-1": "新汇总"}
    assert [a.group_id for a in merged_multi.actions] == ["G-01"]
    assert merged_multi.declined == {"1.2-段1": "保留"}

    # Verify settle_chief_recheck handles both single and sharded checks dicts
    monkeypatch.setattr(tools, "_ledger_material", lambda _run_id: {"J-2.1-1": "柜1｜问题｜concern｜已核实｜高｜依据"})
    monkeypatch.setattr(tools, "_record_hints", lambda *_args: None)
    draft = {"check_item": {"units": [{"unit_id": "1.1-段1"}, {"unit_id": "3.1-汇总-1"}]}, "reconciled": {}}
    single_res = tools.settle_chief_recheck(
        {
            "ledger": {"run_id": "r1"},
            "fact_check": {"findings": {}},
            "draft": draft,
            "checks": {"findings": {"1.1-段1": {"problem": "错了", "severity": "blocking", "grounds": {"J-2.1-1": "柜1"}}}},
        }
    )
    assert "1.1-段1" in single_res["fact_check"]["findings"]
    sharded_res = tools.settle_chief_recheck(
        {
            "ledger": {"run_id": "r1"},
            "fact_check": {"findings": {}},
            "draft": draft,
            "checks": {
                "chief-recheck-1": {"findings": {"1.1-段1": {"problem": "错1", "severity": "blocking", "grounds": {"J-2.1-1": "柜1"}}}},
                "chief-recheck-2": {"findings": {"3.1-汇总-1": {"problem": "错3", "severity": "blocking", "grounds": {"J-2.1-1": "柜1"}}}},
            },
        }
    )
    assert set(sharded_res["fact_check"]["findings"]) == {"1.1-段1", "3.1-汇总-1"}
