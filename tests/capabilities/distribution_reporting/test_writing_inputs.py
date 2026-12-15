"""What the program hands each writer beside the rows, and what it checks in the prose."""

from __future__ import annotations

from manyselves.capabilities.distribution_reporting.domain.judgment_ledger import (
    JudgmentRow,
    process_terms,
    report_check_findings,
)
from manyselves.capabilities.distribution_reporting.runtime.ledger_tools import (
    _section_brief,
    _section_state,
)
from manyselves.capabilities.distribution_reporting.runtime.rule_standards import (
    knowledge_units,
    section_standards,
    standards_coverage,
)

KNOWLEDGE = """# 评估方法论

### KU-2.1-01 负荷率评估
限值/阈值：未核实原标准条款。
相关标准：GB 50052-2009《供配电系统设计规范》
依据状态：相关标准仅为候选检索入口。

### KU-2.1-02 无功补偿
- **参考标准**：GB/T 12747
相关标准：无

## 附录
相关标准：不属于任何单元
"""


def _row(row_id: str, disposition: str, refs: list[str] | None = None) -> JudgmentRow:
    value = {
        "id": row_id, "submodule_id": "2.1.1", "object": "1#变压器", "checkpoint": "负荷率",
        "disposition": disposition, "evidence_status": "现场确认", "evidence_ids": ["E-1"],
        "basis": "b", "rule_refs": refs or [],
    }
    if disposition == "concern":
        value |= {"finding": "负荷率偏高", "risk_level": "中", "hazard": "h", "hazard_sources": ["E-1"],
                  "hazard_conditions": ["负荷持续偏高"],
                  "action": {"measure": "核查", "priority": "一般", "timeframe": "一月"}}
    if disposition == "undetermined":
        value |= {"gap": {"missing": "m", "impact": "i", "requested_input": "补资料"}}
    return JudgmentRow.model_validate(value)


async def test_group_writer_only_retries_missing_and_blank_sections() -> None:
    from unittest.mock import AsyncMock, Mock

    from manyselves.capabilities.distribution_reporting import ledger_workflow, types

    kept = {"submodule_id": "2.1.0", "text": "上版正文"}
    sections = [{"submodule_id": f"2.1.{n}"} for n in range(1, 5)]
    group = {"group_id": "2.1", "pack": "共用材料", "sections": sections, "kept_sections": [kept]}
    ctx = Mock(ask=AsyncMock(side_effect=[
        types.SectionSet(sections={"2.1.4": "丁", "2.1.3": "  ", "2.1.1": "甲", "2.1.0": "多余"}),
        types.SectionText(submodule_id="2.1.2", text="乙"),
        types.SectionText(submodule_id="2.1.3", text="丙"),
    ]))
    assert await ledger_workflow.module_writing(group, ctx) == [
        kept, *[{**s, "text": text} for s, text in zip(sections, "甲乙丙丁", strict=True)],
    ]
    batch, *fallbacks = ctx.ask.await_args_list
    assert batch.args == ("write-sections", {"sections": sections, "pack": "共用材料"})
    assert batch.kwargs["output_model"] is types.SectionSet
    assert batch.kwargs["static_first"] and batch.kwargs["context_fields"] == ["pack"]
    assert batch.kwargs["attention_budget_tokens"] == 250000 and batch.kwargs["reasoning_effort"] == "none"
    assert [call.args for call in fallbacks] == [("write-section", {**s, "pack": "共用材料"}) for s in sections[1:3]]


def test_group_material_deduplicates_own_and_related_facts(tmp_path, monkeypatch) -> None:
    import json
    from types import SimpleNamespace

    from manyselves.capabilities.distribution_reporting.runtime.context_packs import Sites
    from manyselves.capabilities.distribution_reporting.runtime.ledger_tools import LedgerTools

    tools = LedgerTools(tmp_path)
    sites = Sites([SimpleNamespace(id=e) for e in ("E-1", "E-2", "E-3")])
    monkeypatch.setattr(tools, "_sites", lambda _: sites)
    monkeypatch.setattr(tools, "_renderer", lambda *a, **kw: lambda items: "|".join(i.id for i in items))
    monkeypatch.setattr(tools, "_reference", lambda _: {
        "numbers": "统计", "length_reference": "篇幅", "author_skills": {"2.1": "模块方法"},
    })
    own = _row("J-2.1-1", "no_concern").model_dump()
    sibling = {**own, "id": "J-2.1-2", "submodule_id": "2.1.2", "evidence_ids": ["E-1", "E-2"]}
    other = {**own, "id": "J-2.2-1", "submodule_id": "2.2.1", "evidence_ids": ["E-3"]}
    briefs = [{"submodule_id": r["submodule_id"], "rows": [r], "related_rows": [{"row_id": other["id"]}]}
              for r in (own, sibling)]
    final = {"run_id": "r", "ledger": {"2.1": [own, sibling], "2.2": [other]},
             "writing_items": [{"module_id": "2.1", "title": "模块", "sections": briefs}]}
    (group,) = tools.apply_story({"ledger": final})["writing_items"]
    assert group["pack"].endswith("E-1|E-2|E-3")
    assert all(group["pack"].count(label) == 1 for label in ("统计", "篇幅", "模块方法", "E-1", "E-3"))
    assert group["sections"] == briefs
    saved = json.loads((tmp_path / "Work/runs/r/ledger/writing-inputs.json").read_bytes())
    assert saved["sections"] == {b["submodule_id"]: b for b in briefs}


def test_cited_knowledge_units_reach_the_writer_as_standard_names() -> None:
    units = knowledge_units([KNOWLEDGE])
    # The knowledge base's own status line travels with its standards.
    # The unit's limits travel too, as the boundary the judgment kept to.
    assert units["KU-2.1-01"] == {
        "title": "负荷率评估", "standards": "GB 50052-2009《供配电系统设计规范》",
        "status": "相关标准仅为候选检索入口。", "limits": "未核实原标准条款。",
    }
    assert units["KU-2.1-02"]["standards"] == "GB/T 12747"  # list and bold form; "无" ignored
    rows = [_row("J-2.1-1", "concern", ["KU-2.1-01", "KU-9.9-99"]), _row("J-2.1-2", "no_concern", ["KU-2.1-01"])]
    (entry,) = section_standards(rows, units)
    assert entry == {"rule": "负荷率评估", "standards": "GB 50052-2009《供配电系统设计规范》",
                     "status": "相关标准仅为候选检索入口。", "limits": "未核实原标准条款。",
                     "for_rows": ["J-2.1-1", "J-2.1-2"]}
    coverage = standards_coverage({"2.1": rows}, units)
    assert coverage["units_with_standards"] == 1 and coverage["unresolved"] == ["KU-9.9-99"]


def test_the_brief_says_how_much_a_section_has_to_say_and_where_its_data_lives() -> None:
    assert _section_state([]) == "no_rows"
    assert _section_state([_row("J-2.1-8", "no_concern")]) == "no_concern"
    assert _section_state([_row("J-2.1-8", "undetermined"), _row("J-2.1-9", "undetermined")]) == "undetermined_only"
    assert _section_state([_row("J-2.1-8", "concern"), _row("J-2.1-9", "no_concern")]) == "mixed"
    rows = [_row("J-2.1-1", "concern", ["KU-2.1-01"])]
    brief = _section_brief(
        {"id": "2.1.1", "title": "t"}, rows, ledger={"2.1": rows},
        units=knowledge_units([KNOWLEDGE]), elsewhere={"J-2.1-1": ["2.2.2.1"], "J-9": ["x"]},
    )
    assert brief["section_state"] == "mixed"
    assert brief["rule_standards"][0]["rule"] == "负荷率评估"
    assert brief["data_elsewhere"] == {"J-2.1-1": ["2.2.2.1"]}


def test_internal_workflow_words_in_prose_are_found_by_the_program() -> None:
    assert process_terms("该冲突提交联合审查，参照KU-2.1-01，见D-003。") == ["联合审查", "KU-2.1-01", "D-003"]
    # Trade words with their own meaning stay.
    assert process_terms("另一模块对低压回路逐条实测（E-12、J-2.4-3）。") == ["另一模块", "E-12", "J-2.4-3"]
    assert process_terms("设备台账完整，故障件已返修，详见 2.4.3.1。") == []
    findings = report_check_findings(
        sections={"2.1.1": "两个模块结论不同，已提交联合审查。"},
        rows_by_submodule={}, slots={},
    )
    assert "联合审查" in findings["2.1.1"]["problem"]
    assert findings["2.1.1"]["severity"] == "blocking"


def test_rule_refs_written_with_a_source_id_still_reach_their_standard() -> None:
    units = knowledge_units([KNOWLEDGE])
    rows = [_row("J-2.1-1", "concern", ["R-001（KU-2.1-01）"]), _row("J-2.1-2", "concern", ["R-001"])]
    assert section_standards(rows, units)[0]["for_rows"] == ["J-2.1-1"]
    assert standards_coverage({"2.1": rows}, units)["rows_without_standard"] == 1


def test_row_text_is_checked_for_workflow_words_and_missing_knowledge_units() -> None:
    from manyselves.capabilities.distribution_reporting.domain.judgment_ledger import (
        JudgmentSet,
        ledger_findings,
    )

    leaky = _row("J-2.1-1", "concern", ["KU-2.1-01"]).model_copy(update={"finding": "该冲突提交联合审查"})
    bare = _row("J-2.1-2", "undetermined")
    fine = _row("J-2.1-3", "no_concern")
    only_id = _row("J-2.1-4", "concern", ["KU-2.1-01"]).model_copy(update={"hazard": "按 R-001 判断"})
    findings = ledger_findings(
        JudgmentSet(module_id="2.1", rows=[leaky, bare, fine, only_id]),
        submodule_ids=["2.1.1"], module_evidence_ids=["E-1"], known_evidence_ids=["E-1"],
        known_photo_ids=[],
    )
    assert "联合审查" in findings["J-2.1-1"]["problem"] and findings["J-2.1-1"]["severity"] == "blocking"
    assert findings["J-2.1-2"]["severity"] == "minor" and "KU" in findings["J-2.1-2"]["problem"]
    assert "J-2.1-3" not in findings
    # An id alone is minor; workflow words hold up the revision.
    assert findings["J-2.1-4"]["severity"] == "minor" and "R-001" in findings["J-2.1-4"]["problem"]


def test_a_revision_is_checked_once_more_by_the_program(tmp_path) -> None:
    from manyselves.capabilities.distribution_reporting.runtime.ledger_tools import LedgerTools

    tools = LedgerTools(tmp_path)
    item = {"owner": "2.5", "sections": {"2.5.5": "原文。", "2.5.6": "原文。"}}
    revision = {"sections": {"2.5.5": "该冲突提交联合审查。"}}
    checked = tools.recheck_edit({"item": item, "merged": {"findings": {}}, "revision": revision})
    assert checked["blocking"] is True and set(checked["findings"]) == {"2.5.5"}
    clean = tools.recheck_edit({"item": item, "merged": {"findings": {}}, "revision": {"sections": {"2.5.5": "见 2.4.1.3。"}}})
    assert clean["blocking"] is False
    closed = tools.close_edit({
        "item": item, "merged": {"findings": {}}, "revision": revision, "recheck": checked,
        "recheck_revision": {"sections": {"2.5.5": "改好的。"}},
    })
    assert closed["sections"] == {"2.5.5": "改好的。", "2.5.6": "原文。"}
    assert "2.5.5" in closed["recheck_findings"]
