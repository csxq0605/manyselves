"""The judgment-ledger report runs end to end on the generic Runtime.

Every Agent turn is scripted; Tools, conversations, forks, map, parallel,
targeted revisions and delivery are the production ones.
"""

from __future__ import annotations

import asyncio
import json
import re
import zipfile
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest

from manyselves.capabilities.distribution_reporting.domain.taxonomy import (
    REPORT_TAXONOMY,
    bound_report_taxonomy,
    example_report_taxonomy,
)
from manyselves.capabilities.distribution_reporting.runtime.models.reporting import (
    REPORT_MODULE_IDS,
    EvidenceItem,
    ReportRequest,
)
from manyselves.config.schema import AgentDefaults
from manyselves.runtime.loops.bus import MessageBus
from manyselves.runtime.services import RuntimeServicesView
from tests.capabilities.distribution_reporting.support import (
    ledger_binding,
)
from tests.capabilities.distribution_reporting.support import (
    write_role_skill_fixture as _write_complete_template_skill_fixture,
)
from tests.runtime.scripted_loop import ScriptedLoop

# The kernel's run id: the ledger keeps its files in the Run's own directory, the one its steps name
# (``steps/run_files.py``), as inside full-report.
RUN_ID = "report-ledger-60000000000040008000000000000001"
W_NS = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
MEDIA_TYPES = {
    "png": "image/png",
    "jpg": "image/jpeg",
    "jpeg": "image/jpeg",
    "gif": "image/gif",
    "bmp": "image/bmp",
    "tif": "image/tiff",
    "tiff": "image/tiff",
    "emf": "image/x-emf",
    "wmf": "image/x-wmf",
}


def assert_media_parts_are_named_by_type(docx: Path) -> None:
    """Every image part ends with the extension its content type declares."""

    from xml.etree import ElementTree

    with zipfile.ZipFile(docx) as archive:
        types = ElementTree.fromstring(archive.read("[Content_Types].xml"))
        ns = "{http://schemas.openxmlformats.org/package/2006/content-types}"
        defaults = {
            node.get("Extension").lower(): node.get("ContentType")
            for node in types.iter(f"{ns}Default")
        }
        overrides = {
            node.get("PartName"): node.get("ContentType")
            for node in types.iter(f"{ns}Override")
        }
        media = [name for name in archive.namelist() if name.startswith("word/media/")]
    for name in media:
        stem, dot, extension = name.rpartition(".")
        assert dot and stem and extension, name
        assert extension.lower() in MEDIA_TYPES, name
        declared = overrides.get(f"/{name}") or defaults.get(extension.lower())
        assert declared == MEDIA_TYPES[extension.lower()], (name, declared)


def _semantic(text: str) -> str:
    text = re.sub(r"\[\^\d+\]", "", text).replace("**", "")
    text = re.sub(r"^#{1,6}\s*|^[-*]\s+|^\d+(?:\.\d+)*\.?\s+", "", text.strip())
    return re.sub(r"\s+", "", text)


def markdown_text_lines(markdown: str) -> list[str]:
    """Visible content of the delivered Markdown, one entry per block or cell."""

    values = []
    for line in markdown.splitlines():
        stripped = line.strip()
        if not stripped or re.match(r"^\[\^\d+\]:", stripped) or stripped.startswith("#"):
            continue
        if stripped.startswith("|"):
            cells = [cell.strip() for cell in stripped.strip("|").split("|")]
            if all(re.fullmatch(r":?-{3,}:?", cell) for cell in cells):
                continue
            values.extend(cell for cell in cells if cell)
            continue
        values.append(stripped)
    return [value for value in (_semantic(item) for item in values) if value]


def docx_body_text_lines(docx: Path) -> list[str]:
    """Visible body content of the DOCX after the table of contents."""

    from docx import Document
    from docx.oxml.table import CT_Tbl
    from docx.oxml.text.paragraph import CT_P
    from docx.table import Table
    from docx.text.paragraph import Paragraph

    document = Document(docx)
    children = list(document.element.body.iterchildren())

    def style_of(child: Any) -> str:
        paragraph = Paragraph(child, document)
        return paragraph.style.name if paragraph.style is not None else ""

    toc = [
        index
        for index, child in enumerate(children)
        if isinstance(child, CT_P) and style_of(child).lower().startswith("toc")
    ]
    values: list[str] = []
    for child in children[toc[-1] + 1 :]:
        if isinstance(child, CT_P):
            if not style_of(child).startswith("Heading"):
                values.append(Paragraph(child, document).text)
        elif isinstance(child, CT_Tbl):
            for row in Table(child, document).rows:
                values.extend(cell.text for cell in row.cells if cell.text.strip())
    return [value for value in (_semantic(item) for item in values) if value]


def _evidence() -> list[EvidenceItem]:
    items = []
    for number, module_id in enumerate(REPORT_MODULE_IDS, start=1):
        submodule_id = next(iter(REPORT_TAXONOMY[module_id].submodules))
        items.append(
            EvidenceItem(
                id=f"E-{number:04d}",
                subject=f"设备{number}",
                fact=f"设备{number}现场检查记录完整",
                source={"file_id": "table", "path": "Inputs/table.xlsx", "row": number},
                module_id=module_id,
                submodule_id=submodule_id,
            )
        )
    return items


def _input_of(content: str) -> dict[str, Any]:
    match = re.search(r"<input contract=\"[^\"]+\">\n(.*?)\n</input>", content, re.S)
    assert match is not None
    return json.loads(match.group(1))


def _task(content: str) -> str:
    match = re.search(r'<task id="([^"]+)">', content)
    assert match is not None
    return match.group(1)


def _row(module_id: str, number: int) -> dict[str, Any]:
    submodule_id = next(iter(REPORT_TAXONOMY[module_id].submodules))
    row = {
        "id": f"J-{module_id}-1",
        "submodule_id": submodule_id,
        "object": f"设备{number}",
        "checkpoint": "外观",
        "disposition": "no_concern",
        "evidence_status": "现场确认",
        "evidence_ids": [f"E-{number:04d}"],
        "basis": "记录完整。",
    }
    if module_id == "2.5":
        # A data gap: with the default "draft" policy the report is a draft.
        row.update(
            disposition="undetermined",
            evidence_status="资料未提供",
            gap={
                "missing": "缺少SOP文件",
                "impact": "无法判断操作规程是否完善",
                "requested_input": "提供现行SOP/EOP文件",
            },
        )
    if module_id == "2.4":
        row.update(
            disposition="concern",
            risk_level="中",
            finding="温度偏高",
            hazard="可能过热，待核实。",
            hazard_conditions=["温度持续偏高"],
            action={"measure": "复测温度", "priority": "重要，紧急", "timeframe": "一周内"},
        )
    return row


def _answer(message):
    content = message.content
    task = _task(content)
    value = _input_of(content)
    if task == "review-cross-module":
        # The rows are in the shared prefix; the slice says what to decide.
        if "J-2.4-1" in value["focus_rows"] and "J-2.5-1" in content:
            return ("submit", [{"findings": {}, "proposals": [{
                "row_id": "J-2.4-1", "other_row_id": "J-2.5-1", "relation": "缺资料影响判断",
                "reason": "缺少SOP使温度偏高的处置无法核对。",
                "mechanism": "处置依据缺失", "condition": "两边都缺同一类资料",
            }]}])
        return ("submit", [{"findings": {}, "proposals": []}])
    if task == "review-objects":
        return ("submit", [{"findings": {}}])
    if task == "judge-module":
        module_id = value["module_id"]
        number = REPORT_MODULE_IDS.index(module_id) + 1
        return ("submit", [{"module_id": module_id, "rows": [_row(module_id, number)]}])
    if task == "review-judgments":
        findings = {}
        if value["module_id"] == "2.4":
            findings["J-2.4-1"] = {
                "problem": "依据没有说明温度。",
                "severity": "blocking",
                "suggestion": "写明依据。",
            }
        return ("submit", [{"findings": findings}])
    if task == "revise-judgments":
        offers = value.get("proposed") or {}
        if value.get("fact_check"):
            assert set(value["findings"]) == {"J-2.4-1"}
            return ("submit", [{"patches": [
                {"row_id": "J-2.4-1", "fields": {"finding": "温度偏高，待复测确认。"}}
            ]}])
        if not value["findings"]:
            # Only a proposal sends 2.5 back; it takes it too.
            assert set(offers) == {"J-2.5-1"}
            (offer,) = offers["J-2.5-1"]
            return ("submit", [{"relations": {"J-2.5-1": [{
                "row_id": offer["row_id"], "relation": offer["relation"],
                "reason": "温度偏高的处置要按SOP核对。",
                "mechanism": "处置依据缺失", "condition": "两边都缺同一类资料",
            }]}}])
        # Only blocking findings send an author back, with the proposals on its rows.
        assert set(value["findings"]) == {"J-2.4-1"}
        (offer,) = offers["J-2.4-1"]
        return ("submit", [{
            "patches": [
                {"row_id": "J-2.4-1", "fields": {"basis": "记录显示温度偏高，需要复测。"}}
            ],
            "relations": {"J-2.4-1": [{
                "row_id": offer["row_id"], "relation": offer["relation"],
                "reason": "缺少SOP使温度偏高的处置无法核对。",
                "mechanism": "处置依据缺失", "condition": "两边都缺同一类资料",
            }]},
        }])
    if task in {"write-section", "write-sections"}:
        def prose(brief):
            objects = "、".join(row["object"] for row in brief["rows"]) or "本节"
            return f"{objects}检查情况如下。"

        if task == "write-sections":
            return ("submit", [{"sections": {b["submodule_id"]: prose(b) for b in value["sections"]}}])
        return ("submit", [{"submodule_id": value["submodule_id"], "text": prose(value)}])
    if task == "judge-module--fix":
        return ("submit", [value["draft"]])
    if task == "chief-chapter-3-overview":
        return (
            "submit",
            [
                {
                    "risk_summary": ["总体风险可控。"],
                    "risk_details": [{"module_id": "2.4", "points": ["温度偏高，需复测。"]}],
                    "cross_findings": [],
                    "action_lead": "建议措施如下。",
                }
            ],
        )
    if task == "chief-chapter-3-actions":
        return (
            "submit",
            [
                {
                    "actions": [
                        {
                            "group_id": group["group_id"],
                            "problem": "温度偏高",
                            "hazard": "若温度持续偏高，可能过热",
                            "solution": "复测温度",
                        }
                        for group in (value.get("action_groups") or [])
                    ]
                }
            ],
        )
    if task in {"chief-chapter-3", "chief-chapter-3--fix"}:
        return (
            "submit",
            [
                {
                    "risk_summary": ["总体风险可控。"],
                    "risk_details": [{"module_id": "2.4", "points": ["温度偏高，需复测。"]}],
                    "action_lead": "建议措施如下。",
                    "actions": [
                        {
                            "group_id": group["group_id"],
                            "problem": "温度偏高",
                            "hazard": "若温度持续偏高，可能过热",
                            "solution": "复测温度",
                        }
                        for group in (value.get("action_groups") or [])
                    ],
                }
            ],
        )
    if task == "revise-chief-facts":
        # One turn answers the fact check of both chapters, on the version checked.
        # The chapter 1 finding, and, when the row's author changed J-2.4-1,
        # the 3.2 group resting on it (a fixed row reaches every unit citing it).
        assert set(value["findings"]) - {"3.2-G-01"} == {"1.2-重点风险-1"}
        assert value["findings"]["1.2-重点风险-1"]["grounds"]["J-2.4-1"]
        if "3.2-G-01" in value["findings"]:
            assert "判断行 J-2.4-1" in json.dumps(value["findings"]["3.2-G-01"], ensure_ascii=False)
        # Only what the findings point at, by place id: the risk itself and
        # the 3.2 group that cites the same row (same_elsewhere); no section text.
        assert value["units"] == {}
        assert set(value["key_risks"]) == {"1.2-重点风险-1"}
        assert "chapter1" not in value and "texts" not in value
        assert [action["group_id"] for action in value["actions"]] == ["G-01"]
        risk = {**value["key_risks"]["1.2-重点风险-1"], "description": "个别对象温度偏高需复测"}
        # The 3.2 group did not use the row's old words: declined, so the
        # reconciliation does not send it back.
        declined = {"3.2-G-01": "本组没有沿用原来的说法"} if "3.2-G-01" in value["findings"] else {}
        return ("submit", [{"key_risks": {"1.2-重点风险-1": risk}, "declined": declined}])
    if task in {"chief-chapter-1", "chief-chapter-1-alone"}:
        return (
            "submit",
            [
                {
                    "assessment_background": "本次评估覆盖五个维度。",
                    "overall_assessment": "总体良好。",
                    "dimension_health": [
                        {
                            "module_id": module_id,
                            "status": "良好",
                            "key_indicators": "记录完整",
                            "risk_level": "中" if module_id == "2.4" else "低",
                        }
                        for module_id in REPORT_MODULE_IDS
                    ],
                    "key_risks": [
                        {
                            "description": "温度偏高",
                            "hazard": "可能过热",
                            "action": "复测",
                            "row_ids": ["J-2.4-1"],
                        }
                    ],
                    "regional_executive_summary": "各区域情况正常。",
                }
            ],
        )
    if task == "review-joint" and str(value.get("review_id", "")).endswith("-recheck"):
        # The check after a revision finds the changed text faithful.
        return ("submit", [{"findings": {}}])
    if task == "review-joint":
        # The editor's and the fact check's answers, in one review.
        findings = {}
        for unit in value.get("units") or []:
            if unit["unit_id"] == "1.2-重点风险-1":
                findings[unit["unit_id"]] = {
                    "problem": "风险等级写重了。",
                    "severity": "blocking",
                    "suggestion": "按所引行写。",
                    "grounds": ["J-2.4-1"],
                    "rows_also": ["J-2.4-1"],
                }
        if value.get("owner") in {"2.1", "2.1.1"} and value.get("sections"):
            findings[next(iter(value["sections"]))] = {
                "problem": "表述太简单。",
                "severity": "blocking",
                "suggestion": "补一句结论。",
                "grounds": ["J-2.1-1"],
            }
        return ("submit", [{"findings": findings}])
    if task == "revise-sections":
        (section_id,) = value["findings"]
        return ("submit", [{"sections": {section_id: "设备1检查情况良好，无需处理。"}}])
    raise AssertionError(f"unexpected task {task}")


async def run_ledger_report(
    tmp_path: Path, answer=None, evidence=None, extra_state=None, run_id: str = RUN_ID
):
    """Run the ledger report with scripted agents; return binding, run id and loops."""

    answer = answer or _answer
    _write_complete_template_skill_fixture(tmp_path)
    evidence = evidence or _evidence()
    evidence_path = tmp_path / f"Work/runs/{run_id}/preparation/evidence.jsonl"
    evidence_path.parent.mkdir(parents=True, exist_ok=True)
    evidence_path.write_text(
        "".join(item.model_dump_json() + "\n" for item in evidence), encoding="utf-8"
    )
    state = {
        "run_id": run_id,
        "request": ReportRequest(instruction="写一份完整报告。").model_dump(mode="json"),
        "evidence_items": [item.model_dump(mode="json") for item in evidence],
        "photo_assets": [],
        **(extra_state or {}),
    }

    bus = MessageBus()
    loops: list[ScriptedLoop] = []

    def build(**kwargs: Any) -> ScriptedLoop:
        loop = ScriptedLoop(bus, answer, kwargs)
        loops.append(loop)
        return loop

    binding = ledger_binding(
        tmp_path,
        RuntimeServicesView(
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
            UUID("60000000-0000-4000-8000-000000000001"), "report-ledger", state
        )
    finally:
        await binding.close()
        bus.shutdown()
        await bus_task
    return binding, accepted, loops


@pytest.mark.asyncio
async def test_ledger_report_judges_reviews_writes_once_and_delivers(tmp_path: Path) -> None:
    binding, accepted, loops = await run_ledger_report(
        tmp_path
    )
    run = binding.get_run(accepted["run_id"])
    assert run["run"]["status"] == "completed", run["state"].get("error")
    outputs = binding.get_outputs(accepted["run_id"])["outputs"]
    result = next(item["value"] for item in outputs if item["id"] == "result")
    assert result["delivery_status"]
    artifacts = [item for item in outputs if item["kind"] == "artifact"]
    assert artifacts and all(item["exists"] for item in artifacts)

    # Rendering verification is reported with the delivered result.
    assert result["render_verification"]["protected_prose_verified"] is True
    assert result["render_verification"]["validation_warnings"] == []
    completion = json.loads(
        (tmp_path / result["delivery_completion_ref"]).read_text(encoding="utf-8")
    )
    assert completion["render_verification"] == result["render_verification"]

    markdown = (tmp_path / "Outputs/Reports/配电安全专家咨询报告.md").read_text(
        encoding="utf-8"
    )
    # The chief's answer to the fact check reaches the report.
    assert "个别对象温度偏高需复测" in markdown
    docx = tmp_path / "Outputs/Reports/配电安全专家咨询报告.docx"
    # The draft is marked the same way in both files.
    assert markdown.startswith("# 配电安全专家咨询报告（草稿）\n\n草稿：本报告存在资料缺口")
    with zipfile.ZipFile(docx) as archive:
        document_xml = archive.read("word/document.xml").decode("utf-8")
        footnotes_xml = archive.read("word/footnotes.xml").decode("utf-8")
        headers = "".join(
            archive.read(name).decode("utf-8")
            for name in archive.namelist()
            if re.fullmatch(r"word/header\d*\.xml", name)
        )
        rels = archive.read("word/_rels/document.xml.rels").decode("utf-8")
        content_types = archive.read("[Content_Types].xml").decode("utf-8")
        visible = "".join(
            text
            for name in archive.namelist()
            if re.fullmatch(r"word/[a-z]+\d*\.xml", name)
            for text in re.findall(
                r"<w:t(?: [^>]*)?>([^<]*)</w:t>", archive.read(name).decode("utf-8")
            )
        )
    assert "配电安全专家咨询报告（草稿）" in document_xml
    assert "草稿：本报告存在资料缺口" in headers
    # The cover carries no template placeholder; unknown facts say 待补.
    assert not re.search(r"X{3,}|〈[^〉]*〉", visible)
    assert "待补" in document_xml
    # Citations are Word footnotes with the source of each cited claim.
    assert 'relationships/footnotes" Target="footnotes.xml"' in rels
    assert "/word/footnotes.xml" in content_types
    assert document_xml.count("<w:footnoteReference ") == 5
    assert "E-0001 设备1（Inputs/table.xlsx）" in footnotes_xml
    assert "设备1检查情况良好，无需处理。[^1]" in markdown
    assert "[^1]: E-0001 设备1（Inputs/table.xlsx）" in markdown
    assert "[[CITE" not in markdown and "[^" not in visible
    # The DOCX shows exactly the delivered Markdown's text.
    assert docx_body_text_lines(docx) == markdown_text_lines(markdown)
    assert_media_parts_are_named_by_type(docx)

    ledger_dir = tmp_path / f"Work/runs/{RUN_ID}/ledger"
    final = json.loads((ledger_dir / "judgments.json").read_text(encoding="utf-8"))
    assert final["2.4"][0]["basis"] == "记录显示温度偏高，需要复测。"
    fixed = json.loads((ledger_dir / "fact-row-fixes.json").read_text(encoding="utf-8"))
    assert [row["id"] for row in fixed["rows"]] == ["J-2.4-1"]
    assert fixed["rows"][0]["finding"] == "温度偏高，待复测确认。"
    assert list(fixed["sections"]) == ["2.4"]

    def tasks_of(loop: ScriptedLoop) -> list[str]:
        return [_task(message.content) for message in loop.received]

    authors = {
        _input_of(loop.received[0].content)["module_id"]: loop
        for loop in loops
        if tasks_of(loop)[:1] == ["judge-module"]
    }
    assert set(authors) == set(REPORT_MODULE_IDS)
    for module_id, loop in authors.items():
        # Every author starts a conversation of its own from its materials:
        # the project map, its records and the same objects' records elsewhere.
        assert not loop.restored
        first = loop.received[0].content
        assert '<context name="materials">' in first and "# 项目图谱" in first
        assert f"E-{REPORT_MODULE_IDS.index(module_id) + 1:04d}" in first
    # The cross reviewer discovers links directly on the built rows.
    crosses = [loop for loop in loops if tasks_of(loop) == ["review-cross-module"]]
    assert len(crosses) == 1 and not crosses[0].restored
    cross = crosses[0].received[0].content
    # Shared prefix first, then the task, then what this slice decides.
    assert cross.index('<context name="rows">') < cross.index("<task id=") < cross.index("<input contract=")
    assert all("relate-judgments" not in tasks_of(loop) for loop in loops)
    assert set(_input_of(cross)["focus_rows"]) == {"J-2.4-1", "J-2.5-1"}
    assert "E-0004" in cross and "E-0005" in cross
    for loop in authors.values():
        assert tasks_of(loop) == ["judge-module"]
    # Every revision of a group's rows is a conversation of its own, one turn,
    # that opens with the materials the group was judged from and carries the
    # group's rows as they stand.
    revisers = [loop for loop in loops if tasks_of(loop)[:1] == ["revise-judgments"]]
    for loop in revisers:
        assert not loop.restored and tasks_of(loop) == ["revise-judgments"]
        first = loop.received[0].content
        assert first.index('<context name="materials">') < first.index("<task id=")
        assert ("项目事实清单" in first or "# 项目图谱" in first) and '<context name="materials">' not in first.split("<task id=")[1]
    revisions = [_input_of(loop.received[0].content) for loop in revisers]
    settles = {
        revision["rows"][0]["id"].split("-")[1]: revision
        for revision in revisions if not revision.get("fact_check")
    }
    # 2.4 revised on its blocking finding with the proposal on its row; 2.1
    # had nothing blocking and no proposal; 2.5 revised for the proposal alone.
    assert set(settles) == {"2.4", "2.5"}
    settle_24 = settles["2.4"]
    assert [row["id"] for row in settle_24["rows"]] == ["J-2.4-1"]
    assert settle_24["rows"][0]["basis"] == "记录完整。"
    # The fact check's row fix reads the row as the settled ledger has it.
    (fix_24,) = [revision for revision in revisions if revision.get("fact_check")]
    assert fix_24["rows"][0]["basis"] == "记录显示温度偏高，需要复测。"
    (offer,) = settle_24["proposed"]["J-2.4-1"]
    assert offer["row_id"] == "J-2.5-1" and offer["other_row"]["id"] == "J-2.5-1"
    assert "J-2.5-1" in settle_24["proposal_facts"] or settle_24["proposal_facts"]
    outcome = json.loads((ledger_dir / "cross-proposals-outcome.json").read_text(encoding="utf-8"))
    assert outcome["proposals_kept"] == 1
    # Both ends took the proposal, but J-2.5-1 could not be judged and the
    # pair is project level: the missing SOP is said on its gap entry, as
    # bearing on J-2.4-1, not as a relation.
    assert outcome["relations_added"] == 0 and outcome["declined"] == 0
    assert outcome["one_side_only"] == []
    assert final["2.4"][0]["relations"] == [] and final["2.5"][0]["relations"] == []
    routed = json.loads((ledger_dir / "cross-module.json").read_text(encoding="utf-8"))["routed_relations"]
    assert [(r["rows"], r["route"]) for r in routed] == [(["J-2.4-1", "J-2.5-1"], "一端不能判定且为项目级")]
    (entry,) = json.loads((ledger_dir / "gap-entries.json").read_text(encoding="utf-8"))
    assert [a["row_id"] for a in entry["affects"]] == ["J-2.4-1"]
    # Each review starts in a fresh conversation with the rows and what they cite.
    reviews = [loop for loop in loops if tasks_of(loop) == ["review-judgments"]]
    assert len(reviews) == len(REPORT_MODULE_IDS)
    assert all(not loop.restored for loop in reviews)
    review_24 = next(
        loop.received[0].content for loop in reviews
        if _input_of(loop.received[0].content)["module_id"] == "2.4"
    )
    assert '<context name="facts">' in review_24 and "E-0004" in review_24
    assert _input_of(review_24)["rows"][0]["id"] == "J-2.4-1"
    def module_of(section_id: str) -> str:
        return next(m for m in REPORT_MODULE_IDS if section_id in REPORT_TAXONOMY[m].submodules)

    writers = [loop for loop in loops if tasks_of(loop)[:1] in (["write-section"], ["write-sections"])]
    from manyselves.capabilities.distribution_reporting.runtime.ledger_stage_tools import WRITING_GROUP_MAX_SECTIONS

    expected = {
        tuple(ids[i:i + WRITING_GROUP_MAX_SECTIONS])
        for module in REPORT_MODULE_IDS
        for ids in [list(REPORT_TAXONOMY[module].submodules)]
        for i in range(0, len(ids), WRITING_GROUP_MAX_SECTIONS)
    }
    briefs_by_module = {}
    for loop in writers:
        assert not loop.restored and len(loop.received) == 1
        content = loop.received[0].content
        assert content.count('<context name="pack">') == 1
        value = _input_of(content)
        briefs = value.get("sections", [value])
        module = module_of(briefs[0]["submodule_id"])
        expected.remove(tuple(b["submodule_id"] for b in briefs))
        assert all("pack" not in b for b in briefs)
        briefs_by_module.setdefault(module, []).extend(briefs)
    assert not expected
    revisers = [loop for loop in loops if tasks_of(loop)[:1] == ["revise-sections"]]
    rev_21 = [
        _input_of(loop.received[0].content) for loop in revisers
        if any(k.startswith("2.1.") for k in (_input_of(loop.received[0].content).get("findings") or {}))
    ]
    assert len(rev_21) == 1
    # 2.4 has no editor finding; it revises once, only for the fact-check row fix.
    fix_24 = [
        _input_of(loop.received[0].content) for loop in revisers
        if any(k.startswith("2.4.") for k in (_input_of(loop.received[0].content).get("findings") or {}))
    ]
    assert len(fix_24) == 1 and "温度偏高，待复测确认。" in json.dumps(fix_24[0], ensure_ascii=False)
    briefs = briefs_by_module["2.4"]
    # No relation is left, so no story line joins the two sections.
    assert [b for b in briefs if b.get("story_lines")] == []
    chief_3_loops = [loop for loop in loops if tasks_of(loop) == ["chief-chapter-3-overview"]]
    chief_1_loops = [loop for loop in loops if tasks_of(loop) == ["chief-chapter-1"]]
    assert len(chief_3_loops) == 1 and len(chief_1_loops) == 1
    assert not chief_3_loops[0].restored and not chief_1_loops[0].restored
    chief_3, chief_1 = chief_3_loops[0].received[0], chief_1_loops[0].received[0]
    assert '<context name="map">' in chief_3.content
    assert [row["id"] for row in _input_of(chief_3.content)["rows"]] == ["J-2.4-1", "J-2.5-1"]
    assert '<context name="map">' in chief_1.content and "action_groups" in _input_of(chief_1.content)

    checks = [loop for loop in loops if tasks_of(loop) == ["review-joint"]]
    assert checks and all(not loop.restored for loop in checks)
    packets = [_input_of(loop.received[0].content) for loop in checks]
    initial = [p for p in packets if not p["review_id"].endswith("-recheck")]
    units = [u["unit_id"] for p in initial for u in p.get("units") or []]
    assert {p["review_id"] for p in initial} == set(REPORT_MODULE_IDS)
    assert set(units) == {
        "1.1-段1", "1.2-段1", "1.3-段1", "1.2-重点风险-1",
        *(f"1.2-健康度-{mid}" for mid in REPORT_MODULE_IDS),
        "3.1-汇总-1", "3.1-详述-2.4-1", "3.2-导语", "3.2-G-01",
    }
    assert len(units) == len(set(units))
    # The fix runs in a conversation of its own, not in the chief's.
    assert "revise-chief-facts" not in tasks_of(chief_3_loops[0]) and "revise-chief-facts" not in tasks_of(chief_1_loops[0])
    fixes = [loop for loop in loops if tasks_of(loop) == ["revise-chief-facts"]]
    assert len(fixes) == 1 and not fixes[0].restored
    # Each review reads its own module only.
    assert "related_rows" not in _input_of(review_24)
    assert '<context name="dossiers">' not in review_24


@pytest.mark.asyncio
async def test_joint_review_edits_and_checks_in_one_pass_on_rows_and_records(
    tmp_path: Path,
) -> None:
    binding, accepted, loops = await run_ledger_report(tmp_path)
    run = binding.get_run(accepted["run_id"])
    assert run["run"]["status"] == "completed", run["state"].get("error")

    def tasks_of(loop: Any) -> list[str]:
        return [_task(message.content) for message in loop.received]

    assert not [loop for loop in loops if tasks_of(loop)[:1] in (["edit-sections"], ["check-chief-facts"])]
    reviews = [loop for loop in loops if tasks_of(loop) == ["review-joint"]]
    assert reviews and all(not loop.restored for loop in reviews)
    every = {_input_of(loop.received[0].content)["review_id"]: loop.received[0].content for loop in reviews}
    items = {rid: c for rid, c in every.items() if not rid.endswith("-recheck")}
    # Deterministic verification replaced 2nd-order recheck LLM calls.
    rechecks = {rid: _input_of(c) for rid, c in every.items() if rid.endswith("-recheck")}
    assert not rechecks
    writers = [loop for loop in loops if tasks_of(loop) == ["write-sections"]]
    assert writers
    # A review carries neither the writer's pack nor the map: it opens with
    # its task, then the records its rows and cited rows rest on.
    for review_id, content in items.items():
        assert '<context name="pack">' not in content and '<context name="map">' not in content
        assert content.startswith('<task id="review-joint"')
        input_data = _input_of(content)
        if not review_id.startswith("chief") and "sections" in input_data and input_data.get("rows"):
            assert '<context name="facts">' in content
    # Chapter 1's risk on J-2.4-1 is checked in the review of 2.4's writer.
    units = {
        u["unit_id"]: rid for rid, content in items.items() for u in _input_of(content).get("units") or []
    }
    assert not units["1.2-重点风险-1"].startswith("chief")
    reviewed_sections = [s for content in items.values() for s in _input_of(content).get("sections", {})]
    assert sorted(reviewed_sections) == sorted(s for m in REPORT_MODULE_IDS for s in REPORT_TAXONOMY[m].submodules)
    revisers = [loop for loop in loops if tasks_of(loop)[:1] == ["revise-sections"]]
    rev_21 = [_input_of(loop.received[0].content) for loop in revisers if any(k.startswith("2.1.") for k in (_input_of(loop.received[0].content).get("findings") or {}))]
    assert len(rev_21) == 1
    fix_24 = [_input_of(loop.received[0].content) for loop in revisers if any(k.startswith("2.4.") for k in (_input_of(loop.received[0].content).get("findings") or {}))]
    assert len(fix_24) == 1 and "温度偏高，待复测确认。" in json.dumps(fix_24[0], ensure_ascii=False)
    assert len([loop for loop in loops if tasks_of(loop) == ["revise-chief-facts"]]) == 1


def test_joint_review_fills_exactly_forty_units_before_overflow(tmp_path, monkeypatch):
    from manyselves.capabilities.distribution_reporting.runtime.ledger_tools import LedgerTools

    tools = LedgerTools(tmp_path)
    sections = {f"2.1.{i}": "正文" for i in range(12)}
    base = {"run_id": "r", "module_id": "2.1", "owner": "2.1", "sections": sections, "rows": []}
    monkeypatch.setattr(tools, "check_report", lambda _: {"edit_items": [base]})
    value = {"ledger": {"run_id": "r", "ledger": {}}, "written": {},
             "chapter1": {"overall_assessment": "\n".join(f"段落{i}" for i in range(28))}}
    (full,) = tools.plan_joint_review(value)["review_items"]
    assert len(full["sections"]) == 12 and len(full["units"]) == 28
    first, extra = tools.plan_joint_review({**value, "chapter3": {"action_lead": "导语"}})["review_items"]
    assert first == full
    assert [u["unit_id"] for u in extra["units"]] == ["3.2-导语"]


def test_a_joint_review_over_the_limit_passes_its_units_to_a_next_item(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from manyselves.capabilities.distribution_reporting.runtime import ledger_tools

    tools = ledger_tools.LedgerTools(tmp_path)
    edit_items = [{"run_id": "r", "owner": "2.4", "module_id": "2.4", "pack": "P" * 50,
                   "sections": {"2.4.1": "t"}, "rows": [], "program_findings": {}}]
    unit_packets = [
        {"module": "2.4", "units": [{"unit_id": f"3.1-汇总-{n}", "where": "w", "text": "x" * 40,
                                     "row_ids": ["J-2.4-1"], "counts": []}],
         "rows": [{"id": "J-2.4-1"}], "facts": {"E-1": "f"}, "values": {}, "counts": {}}
        for n in (1, 2, 3)
    ]
    row = {"id": "J-2.4-1", "submodule_id": "2.4.1", "object": "o", "checkpoint": "c",
           "disposition": "no_concern", "evidence_status": "现场确认", "evidence_ids": ["E-1"], "basis": "b"}
    monkeypatch.setattr(tools, "check_report", lambda value: {"edit_items": edit_items})
    monkeypatch.setattr(ledger_tools, "chief_fact_packets", lambda **kw: unit_packets)
    monkeypatch.setattr(tools, "_slots", lambda run_id: {})
    monkeypatch.setattr(tools, "_reference", lambda run_id: {})
    monkeypatch.setattr(tools.store, "write_json", lambda *a: None)
    one = len(json.dumps({**edit_items[0], "review_id": "2.4"}, ensure_ascii=False))
    monkeypatch.setattr(ledger_tools, "JOINT_MAX_CHARS", one + 400)
    items = tools.plan_joint_review(
        {"ledger": {"run_id": "r", "ledger": {"2.4": [row]}, "chief_input": {"map": "M"}},
         "written": {}, "chapter1": {}, "chapter3": {}}
    )["review_items"]
    # No unit is cut or lost; no item carries the pack or the map.
    assert [i["review_id"] for i in items] == ["2.4", "2.4#2"]
    assert sum(len(i["units"]) for i in items) == 3
    assert all("pack" not in i and "map" not in i for i in items) and "sections" not in items[1]
    items[1]["sections"] = {"2.4.1": "t"}
    items[1]["rows"] = [{"id": "J-2.4-1"}]
    results = {"2.4": {"findings": {}}, "2.4#2": {"findings": {"2.4.1": {
        "problem": "p", "severity": "blocking", "suggestion": "s", "grounds": ["J-2.4-1"],
        "rows_also": ["J-2.4-1"]}}}}
    seen = {}

    def chief_facts(value):
        seen.update(value)
        return {"check": {"findings": {}}, "blocking": False, "row_fix_items": [], "packets": value["packets"]}

    monkeypatch.setattr(tools, "apply_chief_facts", chief_facts)
    monkeypatch.setattr(tools, "_ledger_material", lambda run_id: {})
    applied = tools.apply_joint_review(
        {"items": items, "results": results, "ledger": {"run_id": "r"}, "chapter1": {}, "chapter3": {}}
    )
    finding = applied["writing"]["2.4"]["findings"]["2.4.1"]
    assert "rows_also" not in finding and set(applied["chief"]) >= {"fact_check", "row_fix_items", "unit_rows"}
    # A section's blocking finding the row shares goes to the row's author.
    assert set(seen["section_row_fixes"]) == {"J-2.4-1"}
    assert applied["chief"]["unit_rows"]["3.1-汇总-1"] == ["J-2.4-1"]



def test_full_report_uses_registered_agents_and_internal_tools():
    from manyselves.capabilities.distribution_reporting.pack import PACK
    from manyselves.capabilities.distribution_reporting.roles import PHOTO_READER, REPORT_CONSULTANT

    assert {PHOTO_READER.id, REPORT_CONSULTANT.id} <= {agent.id for agent in PACK.agents}
    assert not PACK.tools


def test_program_and_reviewer_findings_on_one_target_are_kept_together(tmp_path: Path) -> None:
    from manyselves.capabilities.distribution_reporting.runtime.ledger_tools import LedgerTools

    merged = LedgerTools(tmp_path).merge_findings(
        {
            "item": {
                "program_findings": {
                    "2.5.1": {"problem": "数量不符。", "severity": "minor", "suggestion": "改数量。"},
                    "2.5.2": {"problem": "缺依据。", "severity": "minor", "suggestion": "补依据。"},
                }
            },
            "review": {
                "findings": {
                    "2.5.1": {"problem": "结论过强。", "severity": "blocking", "suggestion": "改措辞。"}
                }
            },
        }
    )

    assert list(merged["findings"]) == ["2.5.1", "2.5.2"]
    both = merged["findings"]["2.5.1"]
    assert both["severity"] == "blocking"
    assert "数量不符" in both["problem"] and "结论过强" in both["problem"]
    assert both["suggestion"] == "改数量。；改措辞。"
    assert merged["blocking"]
    assert set(merged["revision_input"]["findings"]) == {"2.5.1"}
    assert set(merged["revision_input"]["minor"]) == {"2.5.2"}


def test_review_gets_the_original_images_only_for_doubtful_readings() -> None:
    from manyselves.capabilities.distribution_reporting.domain.judgment_ledger import JudgmentRow
    from manyselves.capabilities.distribution_reporting.runtime.ledger_tools import (
        photos_to_check,
    )
    from manyselves.capabilities.distribution_reporting.runtime.models.photo_reading import (
        PhotoReading,
    )

    rows = [
        JudgmentRow.model_validate(
            {"id": "J-2.4-1", "submodule_id": "2.4.1", "object": "14#柜", "checkpoint": "剩余电流",
             "disposition": "no_concern", "evidence_status": "现场确认", "evidence_ids": ["E-1"], "basis": "记录 11.3A。"}
        )
    ]
    reference = {
        "evidence_photos": {"E-1": ["P-1", "P-2"]},
        "photos": {
            "P-1": {"path": "Work/a/P-1.png", "media_type": "image/png"},
            "P-2": {"path": "Work/a/P-2.png", "media_type": "image/png"},
        },
    }

    def reading(photo_id: str, match: str) -> PhotoReading:
        return PhotoReading(photo_id=photo_id, visible="表计", record_match=match,
                            reason="r", needs_review=match == "conflicts")

    photos = photos_to_check(
        rows, reference, {"P-1": reading("P-1", "conflicts"), "P-2": reading("P-2", "matches")}
    )
    assert [(p["photo_id"], p["row_ids"], p["path"]) for p in photos] == [
        ("P-1", ["J-2.4-1"], "Work/a/P-1.png")
    ]


@pytest.mark.asyncio
async def test_cross_review_proposes_unlisted_relation_to_both_authors_and_writers(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    from manyselves.capabilities.distribution_reporting.runtime.ledger_tools import LedgerTools

    monkeypatch.setattr(LedgerTools, "_relation_method", lambda *_: "|关系|条件|\n|---|---|\n|其他关联|条件|")
    relation = {
        "relation": "负荷—发热", "reason": "负荷记录有助于核对温升原因。",
        "mechanism": "负荷电流影响发热", "condition": "同一设备同时段的负荷和温度记录",
    }

    evidence = _evidence()
    shared = REPORT_MODULE_IDS.index("2.4")
    evidence[REPORT_MODULE_IDS.index("2.2")] = evidence[REPORT_MODULE_IDS.index("2.2")].model_copy(
        update={"subject": evidence[shared].subject}
    )
    seen: dict[str, Any] = {}

    def answer(message):
        task = _task(message.content)
        value = _input_of(message.content)
        if task == "review-judgments":
            # The module lens reads its own module only.
            seen.setdefault("module_lens", {})[value["module_id"]] = (
                '<context name="dossiers">' in message.content or "related_rows" in value
            )
        if task == "review-cross-module":
            assert not value["relations"] and "J-2.2-1" in message.content
            proposal = {"row_id": "J-2.4-1", "other_row_id": "J-2.2-1", **relation}
            return ("submit", [{
                "proposals": [proposal, {**proposal, "other_row_id": "J-9.9-9"}],
                "findings": {"J-2.4-1": {"problem": "核对两端测量时段。", "severity": "minor"}},
            }])
        if task == "revise-judgments" and value.get("proposed"):
            (rid, offers), = value["proposed"].items()
            (offer,) = offers
            assert offer["mechanism"] == relation["mechanism"] and offer["condition"] == relation["condition"]
            seen.setdefault("authors", set()).add(rid)
            if rid == "J-2.4-1":
                assert "核对两端测量时段" in value["findings"][rid]["problem"]
            return ("submit", [{"relations": {rid: [{"row_id": offer["row_id"], **relation}]}}])
        if task in {"write-section", "write-sections"}:
            for brief in value.get("sections", [value]):
                if brief.get("related_rows"):
                    assert brief["story_lines"] and "E-0002" in message.content and "E-0004" in message.content
                    seen.setdefault("related_rows", {})[brief["submodule_id"]] = brief["related_rows"]
        if task in {"chief-chapter-3", "chief-chapter-3--fix", "chief-chapter-3-overview"}:
            seen["chains"] = value.get("object_chains")
        return _answer(message)

    binding, accepted, _loops = await run_ledger_report(tmp_path, answer, evidence)
    run = binding.get_run(accepted["run_id"])
    assert run["run"]["status"] == "completed", run["state"].get("error")
    assert not any(seen["module_lens"].values())
    assert seen["authors"] == {"J-2.2-1", "J-2.4-1"}
    root = tmp_path / f"Work/runs/{RUN_ID}/ledger"

    def artifact(name):
        return json.loads((root / f"{name}.json").read_bytes())

    assert artifact("cross-proposals")["dropped"][0]["other_row_id"] == "J-9.9-9"
    assert artifact("cross-proposals-outcome")["relations_added"] == 1
    assert [r["row_id"] for r in artifact("judgments")["2.2"][0]["relations"]] == ["J-2.4-1"]
    unlisted = artifact("knowledge-candidates")["unlisted_relations"]
    assert unlisted == artifact("cross-module")["unlisted_relations"]
    assert {r["from"]["row_id"] for r in unlisted} == seen["authors"]
    assert all(r["mechanism"] == relation["mechanism"] for r in unlisted)
    assert set(artifact("story-lines")["lines"][0]["row_ids"]) == seen["authors"]
    assert [
        [entry["row_id"] for entry in rows]
        for section_id, rows in seen["related_rows"].items() if section_id.startswith("2.2")
    ] == [["J-2.4-1"]]
    (chain,) = seen["chains"]
    assert {row["row_id"] for row in chain["rows"]} == {"J-2.2-1", "J-2.4-1"}


@pytest.mark.unbound_taxonomy
@pytest.mark.asyncio
async def test_every_step_reads_the_tree_of_the_run_and_writes_only_its_sections(
    tmp_path: Path,
) -> None:
    """Nothing is bound in the process: every tool binds the run's own tree.

    This run's table leaves out 2.4.3 and its subsections, so the report has
    no such heading and no placeholder for it.
    """

    tree = example_report_taxonomy()
    for module in tree["modules"]:
        module["sections"] = [
            s for s in module["sections"]
            if s["id"] != "2.4.3" and not s["id"].startswith("2.4.3.")
        ]

    def answer(message):
        # The scripted agents read the tree too; real agents read it from the prompt.
        with bound_report_taxonomy(tree):
            return _answer(message)

    with bound_report_taxonomy(tree):
        evidence = _evidence()
    # Preparation persists the run's tree beside its evidence.
    persisted = tmp_path / f"Work/runs/{RUN_ID}/preparation/report-taxonomy.json"
    persisted.parent.mkdir(parents=True)
    persisted.write_text(json.dumps(tree, ensure_ascii=False), encoding="utf-8")
    binding, accepted, _loops = await run_ledger_report(
        tmp_path, answer=answer, evidence=evidence, extra_state={"report_taxonomy": tree}
    )
    run = binding.get_run(accepted["run_id"])
    assert run["run"]["status"] == "completed", run["state"].get("error")
    markdown = (tmp_path / "Outputs/Reports/配电安全专家咨询报告.md").read_text(encoding="utf-8")
    assert "2.4.2" in markdown
    assert not re.search(r"^#+ 2\.4\.3", markdown, re.M)



@pytest.mark.asyncio
async def test_chief_carries_forward_each_unchanged_chapter(tmp_path: Path):
    from unittest.mock import AsyncMock, Mock

    from manyselves.capabilities.distribution_reporting.ledger_workflow import chief_draft

    ctx = Mock(ask=AsyncMock(return_value={"assessment_background": "updated"}), workspace=tmp_path, step=AsyncMock(return_value={}))
    kept = {"chapter1": {"assessment_background": "saved"}, "chapter3": {"actions": []}}
    assert await chief_draft({"kept": kept}, ctx) == kept
    ctx.ask.assert_not_awaited()
    result = await chief_draft({"kept": {**kept, "chapter1": None}, "chief_input": {}}, ctx)
    assert ctx.ask.await_args.args[0] == "chief-chapter-1"
    assert result["chapter3"] == kept["chapter3"]
    assert result["chapter1"]["assessment_background"] == "updated"


def test_a_revision_is_reconciled_and_checked_on_what_it_changed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from manyselves.capabilities.distribution_reporting.runtime import ledger_tools

    tools = ledger_tools.LedgerTools(tmp_path)
    monkeypatch.setattr(tools, "_slots", lambda run_id: {})
    monkeypatch.setattr(tools, "_copied", lambda run_id: None)
    monkeypatch.setattr(tools, "_record_hints", lambda *a: None)
    monkeypatch.setattr(tools, "_revision_check_item", lambda item, changed: {
        "review_id": "2.4-recheck", "run_id": "r", "owner": "2.4", "sections": dict(changed)} if changed else {})
    monkeypatch.setattr(tools, "_ledger_material", lambda run_id: {"J-2.4-1": "row", "E-1": "fact"})
    asked = {
        "2.4.1": {"problem": "a", "severity": "blocking", "suggestion": "s"},
        "2.4.2": {"problem": "b", "severity": "blocking", "suggestion": "s"},
        "2.4.3": {"problem": "c", "severity": "blocking", "suggestion": "s"},
    }
    item = {"owner": "2.4", "run_id": "r", "sections": {"2.4.1": "旧", "2.4.2": "旧", "2.4.3": "旧"},
            "revision_input": {"findings": asked}}
    revision = {"sections": {"2.4.1": "新"}, "declined": {"2.4.2": "材料不支持"}}
    recheck = tools.recheck_edit({"item": item, "merged": {"findings": asked}, "revision": revision})
    # Changed, declined, not handled; only the one not handled goes back.
    assert recheck["reconciled"] == {"2.4.1": "改了", "2.4.2": "拒了", "2.4.3": "没处理"}
    assert set(recheck["findings"]) == {"2.4.3"} and recheck["blocking"]
    assert recheck["has_check"] is False


def test_each_revision_round_opens_with_the_groups_materials_and_rows_and_marks_what_came_back_twice(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from manyselves.capabilities.distribution_reporting.runtime import ledger_tools

    def row(row_id: str, submodule_id: str, **fields: Any) -> dict[str, Any]:
        return {"id": row_id, "submodule_id": submodule_id, "object": f"设备{row_id[-1]}", "checkpoint": "外观",
                "disposition": "no_concern", "evidence_status": "现场确认", "evidence_ids": [f"E-{row_id[-1]}"],
                "basis": "记录完整。", **fields}

    relation = {"row_id": "J-2.5-1", "relation": "缺资料影响判断", "reason": "缺少SOP使处置无法核对。",
                "mechanism": "处置依据缺失", "condition": "两边都缺同一类资料"}
    own = row("J-2.4-1", "2.4.1.1", relations=[relation])
    ledger = tmp_path / "Work/runs/r/ledger"
    ledger.mkdir(parents=True)
    (ledger / "judge-materials-2.4.md").write_text("# 项目图谱\n设备1的记录。", encoding="utf-8")
    (ledger / "judgments-r1.json").write_text(
        json.dumps({"2.4": [own], "2.5": [row("J-2.5-1", "2.5.1")]}, ensure_ascii=False), encoding="utf-8"
    )
    tools = ledger_tools.LedgerTools(tmp_path)
    monkeypatch.setattr(tools, "_groups_file", lambda run_id: {})
    monkeypatch.setattr(tools, "_reference", lambda run_id: {"evidence_ids": ["E-1"], "photo_ids": [], "calculation_ids": []})
    monkeypatch.setattr(tools, "_copied", lambda run_id: None)
    item = {"run_id": "r", "module_id": "2.4", "rows": [own], "program_findings": {}}

    # The first round: the review's findings, the materials the group was judged from, its rows,
    # and the other modules' rows they relate to, one line each.
    merged = tools.merge_findings({"item": item, "review": {"findings": {
        "J-2.4-1": {"problem": "依据没有说明温度。", "severity": "blocking", "suggestion": "写明依据。"}}}})
    first = merged["revision_input"]
    assert first["materials"] == "# 项目图谱\n设备1的记录。"
    assert [r["id"] for r in first["rows"]] == ["J-2.4-1"]
    assert first["related_rows"] == {"J-2.5-1": "2.5.1｜设备1｜外观（正常）"}

    # A patch to a row that does not exist goes back with what it asked for, and the rows as they stand.
    wrong = {"patches": [{"row_id": "J-2.4-9", "fields": {"basis": "记录显示温度偏高。"}}]}
    recheck = tools.recheck_judgments({"item": item, "revision": wrong})["revision_input"]
    assert recheck["findings"]["J-2.4-9"]["submitted"] == {"basis": "记录显示温度偏高。"}
    assert "again" not in recheck["findings"]["J-2.4-9"]
    assert recheck["materials"] == first["materials"] and recheck["rows"] == first["rows"]

    # The same patch again: the last round is told it came back twice, so it is not the second
    # round's request again (which the turn record would answer without asking the model).
    again = tools.recheck_judgments({"item": item, "revision": wrong, "second_revision": wrong})["revision_input"]
    assert again["findings"]["J-2.4-9"]["again"] is True
    assert again != recheck

    # A round that fixes what came back sends nothing, and carries nothing.
    fixed = {"patches": [{"row_id": "J-2.4-1", "fields": {"basis": "记录显示温度偏高。"}}]}
    done = tools.recheck_judgments({"item": item, "revision": wrong, "second_revision": fixed})
    assert done == {"blocking": False, "revision_input": {"findings": {}, "minor": {}, "recheck": True}}
