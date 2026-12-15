"""Each role's material is assembled from the table's sites and objects."""

from __future__ import annotations

from typing import Any

from manyselves.capabilities.distribution_reporting.domain.judgment_ledger import JudgmentRow
from manyselves.capabilities.distribution_reporting.runtime.context_packs import (
    PROJECT_LEVEL,
    Sites,
    brief_row,
    compact,
    cross_batches,
    project_map,
    section_groups,
    writing_groups,
)
from manyselves.capabilities.distribution_reporting.runtime.ledger_stage_tools import (
    merged_finding,
)
from manyselves.capabilities.distribution_reporting.runtime.models.reporting import EvidenceItem
from manyselves.kernel.durable import gather_by_key


def _item(eid: str, module_id: str | None, subject: str, place: str | None, fact: str = "x=OK") -> EvidenceItem:
    return EvidenceItem(
        id=eid, subject=subject, place=place, fact=fact, module_id=module_id,
        source={"file_id": "t", "path": "Inputs/t.xlsx", "sheet": "s", "row": 1},
    )


def _row(rid: str, evidence: list[str], disposition: str = "concern", **extra: Any) -> JudgmentRow:
    module_id = rid.split("-")[1]
    values = {
        "id": rid, "submodule_id": f"{module_id}.1", "object": "对象", "checkpoint": "检查",
        "disposition": disposition, "evidence_status": "现场确认", "evidence_ids": evidence,
        "basis": "依据" * 100,
    }
    if disposition == "concern":
        values.update(
            risk_level="中", finding="温度偏高", hazard="可能过热",
            action={"measure": "复测", "priority": "一般", "timeframe": "一月内"},
        )
    if disposition == "undetermined":
        values.update(
            evidence_status="资料未提供",
            gap={"missing": "缺报告", "impact": "无法判断", "requested_input": "补报告"},
        )
    values.update(extra)
    return JudgmentRow.model_validate(values)


ITEMS = [
    _item("E-1", "2.2", "A房/1#柜", "A房", "温度=NG"),
    _item("E-2", "2.4", "A房/1#柜", "A房"),
    _item("E-3", "2.4", "B房/2#柜", "B房"),
    _item("E-4", "2.1", "评估总表 2.1", None),
    _item("E-5", None, "A房/1#柜", "A房"),
]
LEDGER = {
    "2.1": [_row("J-2.1-1", ["E-4"], "undetermined")],
    "2.2": [_row("J-2.2-1", ["E-1"])],
    "2.4": [_row("J-2.4-1", ["E-2"]), _row("J-2.4-2", ["E-3"], "no_concern")],
}


def _render(items) -> str:
    return "\n".join(f"{item.id} {item.fact}" for item in items)


def test_a_judge_sees_the_same_objects_elsewhere_and_the_project_level_records() -> None:
    sites = Sites(ITEMS)
    assert [i.id for i in sites.same_object_items("2.4")] == ["E-1"]
    assert [i.id for i in sites.project_items("2.4")] == ["E-4"]
    assert sites.site_of(LEDGER["2.4"][0]) == "A房"
    assert sites.site_of(LEDGER["2.1"][0]) == PROJECT_LEVEL


def test_the_map_places_records_and_flagged_rows_by_site_and_object() -> None:
    sites = Sites(ITEMS)
    facts = project_map(sites)
    assert "## A房" in facts and "- A房/1#柜｜记录 2.2:1(NG1) 2.4:1 待归属:1" in facts
    judged = project_map(sites, LEDGER)
    assert "  - J-2.2-1 2.2.1｜对象｜检查（关注，中）：温度偏高" in judged
    assert "- B房/2#柜｜记录 2.4:1｜另有 1 行判为无问题或不适用" in judged
    # A row on summary records only is listed on its own.
    assert "只引汇总表或项目级资料" in judged and "J-2.1-1" in judged


def test_the_cross_review_shares_one_prefix_or_splits_by_site() -> None:
    sites = Sites(ITEMS)
    (whole,) = cross_batches(LEDGER, sites, _render, prefix_chars=100_000)
    assert [r["id"] for r in whole["rows"]] == ["J-2.1-1", "J-2.2-1", "J-2.4-1"]
    assert sorted(whole["focus_rows"]) == ["J-2.1-1", "J-2.2-1", "J-2.4-1"]
    split = cross_batches(LEDGER, sites, _render, prefix_chars=10)
    assert [p["scope"] for p in split] == ["配电房：A房", split[-1]["scope"]]
    assert [r["id"] for r in split[0]["rows"]] == ["J-2.2-1", "J-2.4-1"]
    system = split[-1]
    assert [r["id"] for r in system["rows"]] == ["J-2.1-1"]
    assert [line.split()[0] for line in system["other_rows"]] == ["J-2.2-1", "J-2.4-1", "J-2.4-2"]
    assert [line.split()[0] for line in split[0]["other_rows"]] == ["J-2.1-1", "J-2.4-2"]


def test_slices_of_one_scope_differ_only_in_what_they_decide() -> None:
    from manyselves.capabilities.distribution_reporting.runtime import context_packs

    relations = [
        {"row_id": "J-2.4-1", "relation": f"关系{n}", "reason": "同一柜"} for n in range(17)
    ]
    ledger = {**LEDGER, "2.2": [_row("J-2.2-1", ["E-1"], relations=relations)]}
    batches = cross_batches(ledger, Sites(ITEMS), _render, prefix_chars=100_000)
    assert len(batches) >= 2
    shared = ("rows", "facts")
    assert all(b[key] == batches[0][key] for b in batches for key in shared)
    checked = [r for b in batches for r in b["relations"]]
    assert len(checked) == 17
    assert all(len(b["relations"]) <= context_packs.CROSS_SLICE_RELATIONS for b in batches)
    assert sorted(r for b in batches for r in b["focus_rows"]) == ["J-2.1-1", "J-2.2-1", "J-2.4-1"]


def test_relations_go_to_the_cross_review_with_both_rows() -> None:
    ledger = {
        **LEDGER,
        "2.2": [_row("J-2.2-1", ["E-1"], relations=[
            {"row_id": "J-2.4-2", "relation": "负荷—发热", "reason": "同一柜"},
        ])],
    }
    (batch,) = cross_batches(ledger, Sites(ITEMS), _render, prefix_chars=100_000)
    assert batch["relations"] == [
        {"for_row": "J-2.2-1", "row_id": "J-2.4-2", "relation": "负荷—发热", "reason": "同一柜"}
    ]
    # The other end is in the prefix in full, though it is not flagged.
    assert "J-2.4-2" in {r["id"] for r in batch["rows"]}
    assert "E-3 x=OK" in batch["facts"]


def test_rows_lose_their_empty_fields_and_the_chief_reads_them_briefly() -> None:
    assert compact({"a": "", "b": [], "c": {"d": None}, "e": [{"f": ""}], "g": 0}) == {
        "e": [{}], "g": 0,
    }
    brief = brief_row(LEDGER["2.4"][0])
    assert brief["basis"].endswith("…") and len(brief["basis"]) == 121
    assert "evidence_ids" not in brief and brief["finding"] == "温度偏高"


def test_sections_are_grouped_within_a_budget_in_order() -> None:
    sections = [{"id": str(n), "text": "字" * 40} for n in range(5)]
    groups = writing_groups("2.4", sections, budget_chars=130)
    assert [[s["id"] for s in g] for g in groups] == [["0", "1"], ["2", "3"], ["4"]]


def test_new_group_limits_bound_judging_and_writing_batches() -> None:
    assert section_groups([str(n) for n in range(7)], {str(n): 5 for n in range(7)}, budget_records=26, max_sections=5) == [["0", "1", "2", "3", "4"], ["5", "6"]]
    assert section_groups([str(n) for n in range(5)], {str(n): 1 for n in range(5)}, budget_records=26, max_sections=5) == [["0", "1", "2", "3", "4"]]
    sections = [{"id": str(n), "text": "x" * 100, "rows": [{"id": f"r-{n}-{k}"} for k in range(3)]} for n in range(5)]
    assert [[s["id"] for s in group] for group in writing_groups("2.4", sections, budget_chars=20_000, max_sections=2)] == [["0", "1"], ["2", "3"], ["4"]]
    tiny = [{"id": str(n), "text": "x" * 100, "rows": [{"id": f"r-{n}"}]} for n in range(3)]
    assert [[s["id"] for s in group] for group in writing_groups("2.1", tiny, budget_chars=20_000, max_sections=2)] == [["0", "1"], ["2"]]


def test_lens_findings_on_one_row_are_merged_and_labelled() -> None:
    gathered = gather_by_key(
        {
            "module": {"J-2.4-1": {"problem": "依据不足", "severity": "minor", "suggestion": "补"}},
            "relation": {"J-2.4-1": {"problem": "铭牌不符", "severity": "blocking", "suggestion": "改"}},
        }
    )
    merged = merged_finding(gathered["J-2.4-1"])
    assert merged["severity"] == "blocking"
    assert merged["problem"] == "（模块切面）依据不足；（关联切面）铭牌不符"


def test_pending_relations_are_marked_for_the_light_check_and_join_no_story_line() -> None:
    from manyselves.capabilities.distribution_reporting.runtime.ledger_stage_tools import (
        relation_lines,
    )

    ledger = {
        **LEDGER,
        "2.2": [_row("J-2.2-1", ["E-1"], relations=[
            {"row_id": "J-2.4-1", "relation": "负荷—发热", "reason": "同一柜"},
            {"row_id": "J-2.4-2", "relation": "温升—绝缘", "reason": "同房",
             "status": "待核实", "missing": "缺红外复测"},
        ])],
    }
    (batch,) = cross_batches(ledger, Sites(ITEMS), _render, prefix_chars=100_000)
    held, pending = batch["relations"]
    assert "status" not in held
    assert pending["status"] == "待核实" and pending["missing"] == "缺红外复测"
    (line,) = relation_lines(ledger)
    assert line.row_ids == ["J-2.2-1", "J-2.4-1"] and line.title == "负荷—发热"


def test_static_first_batches_share_byte_identical_prefix_before_cache_boundary() -> None:
    """Two review-cross-module batches (X-01, X-02) must have a byte-identical prefix."""
    from types import SimpleNamespace

    from manyselves.kernel.definitions import TaskDefinition
    from manyselves.runtime.definition_agent import DefinitionAgentInvoker
    from manyselves.runtime.providers.openai_provider import CACHE_BOUNDARY_MARKER

    shared_map = "bigmap"
    task = TaskDefinition(
        id="review-cross-module",
        version="1.0",
        description="cross-module review task",
        agent="dist-reviewer",
        objective="检查关联",
        input_contract="cross-batch",
        output_contract="cross-result",
        context_fields=["map", "batch_id"],
        static_first=True,
        shared_fields=["map"],
    )
    tools = SimpleNamespace(get=lambda name: None, get_all=lambda: {})

    prompt_x01 = DefinitionAgentInvoker._prompt(task, {"map": shared_map, "batch_id": "X-01"}, tools)
    prompt_x02 = DefinitionAgentInvoker._prompt(task, {"map": shared_map, "batch_id": "X-02"}, tools)

    assert CACHE_BOUNDARY_MARKER in prompt_x01
    assert CACHE_BOUNDARY_MARKER in prompt_x02
    prefix_x01 = prompt_x01.split(CACHE_BOUNDARY_MARKER)[0]
    prefix_x02 = prompt_x02.split(CACHE_BOUNDARY_MARKER)[0]
    assert prefix_x01 == prefix_x02, "Shared prefix must be byte-identical across batches"
    assert "X-01" not in prefix_x01
    assert "X-01" in prompt_x01.split(CACHE_BOUNDARY_MARKER, 1)[1]
    assert "X-02" in prompt_x02.split(CACHE_BOUNDARY_MARKER, 1)[1]
