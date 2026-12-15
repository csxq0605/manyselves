"""A whole diagnosis by business question: the steps on the generic Runtime with a scripted writer, and the program's checks."""

from __future__ import annotations

import asyncio
import json
import shutil
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from uuid import UUID

import openpyxl
import pytest

from manyselves.capabilities.energy_efficiency.domain.desk import (
    METER_TOOL,
    REGISTERED_TOOL,
    SOURCE_TOOL,
    MeterReading,
    SourceRecords,
)
from manyselves.capabilities.energy_efficiency.domain.diagnosis import (
    _dx_sections_issues,
    apply_patch,
    assemble_step,
    check_report,
    check_step,
    compact_receipt,
    fix_step,
    number_claims,
    settle_step,
    shown,
    still_open,
    synth_request_step,
    write_step,
    wrong_weekdays,
)
from manyselves.capabilities.energy_efficiency.domain.diagnosis_assume import (
    CHANGE,
    SHEET,
    check_register,
    knowledge,
    load_register,
    register_from_book,
)
from manyselves.capabilities.energy_efficiency.domain.diagnosis_base import (
    HandleError,
    Numbers,
    load_base,
    matches,
    numbers_in,
    reading,
)
from manyselves.capabilities.energy_efficiency.domain.diagnosis_choice import (
    CHOICE_BOOK,
    CONCLUSION_HEADER,
    LEVEL_HEADER,
    ROWS_SHEET,
    choice_model,
    load_row_rules,
    read_choices,
    select_rows,
)
from manyselves.capabilities.energy_efficiency.domain.diagnosis_first import (
    _stretch,
    dates_in,
    first_page_items,
    first_page_notes,
    periods_in,
    reread,
)
from manyselves.capabilities.energy_efficiency.domain.diagnosis_forms import (
    Action,
    Conclusion,
    DiagnosisReport,
    Finding,
)
from manyselves.capabilities.energy_efficiency.domain.diagnosis_ground import (
    Inputs,
    action_issues,
    ask_issues,
    cap_issues,
    carrier_issues,
    check_text,
    conclusion_issues,
    evidence_check,
    facts_asked,
    finding_issues,
    first_step,
    not_asked,
    row_short,
    sent_back,
    settle_asks,
    state_text,
    step_order,
    step_text,
    wait_issues,
)
from manyselves.capabilities.energy_efficiency.domain.diagnosis_page import (
    _first,
    _once_named,
    _says,
    _steps,
)
from manyselves.capabilities.energy_efficiency.domain.ledger import compose
from manyselves.capabilities.energy_efficiency.domain.selection import SelectionError
from manyselves.capabilities.energy_efficiency.domain.store import SiteData, read_json, write_json
from manyselves.capabilities.energy_efficiency.domain.workbook import (
    CHOICE_HEADER,
    ID_HEADER,
    NOTE_HEADER,
)
from manyselves.runtime.capability_binding import CapabilityRunInputError
from manyselves.runtime.loops.bus import MessageBus
from tests.capabilities.energy_efficiency.support import Conversation
from tests.capabilities.energy_efficiency.test_energy_workflow import (
    Analyst,
    _binding,
    _input_of,
    _site,
    _task,
    _values,
)

KB = knowledge()[0]
WRITER_TASKS = {
    "draft-diagnosis-assumptions",
    "plan-diagnosis",
    "plan-diagnosis-combined",
    "investigate-question",
    "investigate-question--fix",
    "write-diagnosis",
    "write-diagnosis-section",
    "write-diagnosis-section--fix",
    "synthesize-diagnosis",
    "review-diagnosis",
    "fix-diagnosis",
    "rewrite-diagnosis-section",
    "rewrite-diagnosis-section--fix",
}


def _conclusion(row: str, **change: Any) -> dict[str, Any]:
    value = {
        "text": f"按〔AS-1〕，停的时候多用的 {{{{{row}}}}} 最可能是该关没关，建议当一件事处理。",
        "mechanism": "机制未决：忘了关和有人要用都说得通。",
        "suggestion": "keep",
        "assumes": ["AS-1"],
        "cites": [row],
        "against": "也可能有人要用",
        "overturned_by": "值班记录写着停的时候要用",
        "confidence": "medium",
        "alternatives": [{"explanation": "停的时候本来就要用", "amount": "0", "suggestion": "drop", "told_apart_by": "值班记录"}],
    }
    return Conclusion.model_validate({**value, **change}).model_dump(mode="json")


def _left_open(request: dict[str, Any]) -> bool:
    """The fix request of the question that was left open (Q1): the other one only cites a receipt that is not there."""

    return any("没有首选结论" in problem["message"] for problem in request["problems"])


class Writer:
    """Answers the diagnosis requests; the first draft has the mistakes the program and the reader must find."""

    def __init__(self) -> None:
        self.seen: dict[str, list[dict[str, Any]]] = {}
        self.base: dict[str, Any] = {}
        self.texts: dict[str, list[str]] = {}
        self.sections: list[dict[str, Any]] = []

    def rows(self) -> list[str]:
        return [entry["id"] for entry in self.base["differences"]]

    def __call__(self, message: Any) -> tuple[Any, ...]:
        task = _task(message.content)
        if task is None:
            return ("say", "还在看")
        value = _input_of(message.content)
        self.seen.setdefault(task, []).append(value)
        self.texts.setdefault(task, []).append(message.content)
        if isinstance(value.get("base"), dict) and isinstance(value["base"].get("differences"), list):
            self.base = value["base"]
        if task in ("draft-diagnosis-assumptions", "plan-diagnosis-combined"):
            assumptions = [
                {"id": "AS-1", "topic": "停的时候的最低运行", "about": ["AC1"], "rule": "停的时候没有人要用就按可以关算", "other": "按必须一直开算", "basis": [{"id": KB["id"], "quote": KB["text"][6:20]}], "sensitivity": "换成必须开，停的时候的差额就不是一件事", "replaces_when": "拿到停产日保供清单"},
                {"id": "AS-2", "topic": "没有依据的", "rule": "随便定", "basis": [{"id": KB["id"], "quote": "知识库里没有的话"}], "replaces_when": "拿到记录"},
                {"id": "AS-3", "topic": "数不在依据里的", "rule": "换线按 7.25 小时算", "basis": [{"id": "AC1"}], "replaces_when": "拿到记录"},
            ]
            if task == "draft-diagnosis-assumptions":
                return ("submit", [{"key": value["key"], "assumptions": assumptions, "unregistered": [{"topic": "可错峰的范围", "why": "没有交期记录"}]}])
            # plan-diagnosis-combined: return assumptions + questions in one response
            rows = self.rows()
            questions = [
                {"id": "Q1", "question": "停的时候谁在用电？", "rows": rows[:2], "checks": ["取停时的逐时电量"]},
                {"id": "Q2", "question": "别的多用的是什么？", "rows": [*rows[1:], "没有这条"]},
            ]
            clues = [entry["id"] for entry in (self.base.get("search_grid") or {}).get("clues", [])]
            leftovers = [{"clues": clues, "why": "看过不值得：都比这两题的差额小"}] if clues else []
            return ("submit", [{"key": value["key"], "assumptions": assumptions, "unregistered": [{"topic": "可错峰的范围", "why": "没有交期记录"}], "questions": questions, "leftovers": leftovers}])
        if task == "plan-diagnosis":
            rows = self.rows()
            questions = [
                {"id": "Q1", "question": "停的时候谁在用电？", "rows": rows[:2], "checks": ["取停时的逐时电量"]},
                {"id": "Q2", "question": "别的多用的是什么？", "rows": [*rows[1:], "没有这条"]},
            ]
            clues = [entry["id"] for entry in (self.base.get("search_grid") or {}).get("clues", [])]
            leftovers = [{"clues": clues, "why": "看过不值得：都比这两题的差额小"}] if clues else []
            return ("submit", [{"key": value["key"], "questions": questions, "leftovers": leftovers}])
        if task == "investigate-question":
            own = value["question"]["rows"]
            finding = {"key": value["key"], "question": value["question"]["id"], "state": "observed", "answer": f"这些时段比参照多用 {{{{{own[0]}}}}}〔{own[0]}、R1〕。", "rows": [{"row": row, "use": "carrier"} for row in own]}
            if value["question"]["id"] == "Q1":  # leaves it open and asks instead
                finding["asks"] = [{"id": "A1", "question": "停的时候谁要用电？", "role": "equipment", "questions": ["Q1"]}]
                finding["actions"] = [{"id": "M1", "do": "把停的时候的逐时电量对一遍", "questions": ["Q1"]}]
            else:
                finding["conclusion"] = _conclusion(own[0], cites=[own[0], "R1"])
            return ("submit", [finding])
        if task == "investigate-question--fix" and not _left_open(value):
            return ("submit", [{"key": value["key"], "evidence": "没有别的。"}])
        if task == "investigate-question--fix":
            return ("submit", [{"key": value["key"], "conclusion": _conclusion(self.rows()[0]), "asks": [], "actions": [], "evidence": "逐时看过〔R1〕。"}])
        if task == "write-diagnosis":
            return ("submit", [self.report(value)])
        if task == "write-diagnosis-section":
            qid = value["question"]["id"]
            own = value["question"].get("rows") or []
            if qid == "Q1":
                rows = self.rows()
                quote = f"停的时候多用的 {{{{{rows[0]}}}}} 可以避免。"
                section_draft = {
                    "id": qid,
                    "title": "停的时候还在用电",
                    "state": "supported",
                    "body": f"{quote}另外还有 987654 kWh 没写出处。{{{{没有这行@零}}}}〔{rows[0]}、乱写的〕",
                    "conclusion": _conclusion(rows[0], assumes=["AS-9"]),
                    "rows": [{"row": row, "use": "carrier"} for row in own],
                    "claims": [{"quote": quote, "kind": "avoidable", "cites": [rows[0]]}],
                }
                self.sections.append(section_draft)
                return ("submit", [{"key": value["key"], "section": section_draft, "asks": [{"id": "A1", "question": "停的时候谁需要用电？", "role": "equipment", "questions": ["Q1"]}], "actions": [{"id": "M1", "questions": ["Q1"], "do": "加强管理"}], "leftovers": []}])
            else:
                section_draft = {
                    "id": qid,
                    "title": f"Q{qid[-1]}",
                    "state": "observed",
                    "body": "这些时段有别的用电。",
                    "conclusion": _conclusion(own[0], cites=[own[0]]) if own else None,
                    "rows": [{"row": row, "use": "carrier"} for row in own[:-1]] if own else [],
                    "claims": [],
                }
                self.sections.append(section_draft)
                return ("submit", [{"key": value["key"], "section": section_draft, "asks": [], "actions": [], "leftovers": []}])
        if task == "write-diagnosis-section--fix":
            return ("submit", [value["draft"]])
        if task == "synthesize-diagnosis":
            rows = self.rows()
            self.draft = {
                "key": value["key"],
                "headline": f"先看停的时候：比参照多用 {{{{{rows[0]}}}}}〔{rows[0]}〕。",
                "limits": "",
                "asks": value.get("candidate_asks", []),
                "actions": [{"id": "M1", "questions": ["Q1"], "do": "加强管理"}],
                "sections": self.sections,
                "leftovers": [],
            }
            return ("submit", [{"key": value["key"], "headline": self.draft["headline"], "limits": "", "asks": value.get("candidate_asks", []), "actions": self.draft["actions"]}])
        if task == "review-diagnosis":
            claim = next((entry for entry in value["claims"] if entry["kind"] == "avoidable"), None)
            if claim is None:
                return ("submit", [{"key": value["key"], "verdicts": []}])
            return ("submit", [{"key": value["key"], "verdicts": [{"id": claim["id"], "verdict": "too_strong", "why": "没有停机记录", "write_instead": "只能说和参照比多用"}]}])
        if task == "fix-diagnosis":
            rows = self.rows()
            target_sections = value.get("target_sections", [])
            if target_sections and "Q1" not in target_sections:
                return ("submit", [{"key": value["key"], "sections": []}])
            places = [entry["row"] for sec in self.draft["sections"] if sec["id"] == "Q1" for entry in sec["rows"]]
            q2_rows = {entry["row"] for sec in self.draft.get("sections", []) if sec["id"] != "Q1" for entry in sec.get("rows", [])}
            body = f"停的时候比参照多用 {{{{{rows[0]}}}}}，是不是需要还没有记录〔{rows[0]}〕。"
            fixed = {"id": "Q1", "body": body, "state": "observed", "conclusion": _conclusion(rows[0]), "claims": [], "rows": [{"row": row, "use": "support", "why": "补归"} for row in rows if row not in places and row not in q2_rows]}
            fixed["rows"] += [{"row": row, "use": "other_view"} for row in places[1:]]
            return ("submit", [{"key": value["key"], "sections": [fixed]}])
        if task == "rewrite-diagnosis-section":
            self.locked = value
            return ("submit", [{"key": value["key"], "title": "停的时候还在用电", "state": value["section"]["state"], "conclusion_text": "按人定的参照，这件事保留。", "body": value["section"]["body"]}])
        if task == "rewrite-diagnosis-section--fix":
            locked = next(row for row in self.locked["rows"] if "handle" in row)
            body = f"停的时候比人定的参照多用 {locked['handle']}〔{locked['row']}〕。"
            return ("submit", [{"key": value["key"], "title": "停的时候还在用电", "state": self.locked["section"]["state"], "conclusion_text": "按人定的参照，这件事保留。", "body": body}])
        raise AssertionError(f"no answer for {task}")

    def report(self, value: dict[str, Any]) -> dict[str, Any]:
        rows = self.rows()
        quote = f"停的时候多用的 {{{{{rows[0]}}}}} 可以避免。"
        section = {"id": "Q1", "title": "停的时候还在用电", "state": "supported", "body": f"{quote}另外还有 987654 kWh 没写出处。{{{{没有这行@零}}}}〔{rows[0]}、乱写的〕", "conclusion": _conclusion(rows[0], assumes=["AS-9"]), "rows": [{"row": row, "use": "carrier"} for row in rows[:-1]], "claims": [{"quote": quote, "kind": "avoidable", "cites": [rows[0]]}]}
        self.sections = [section]
        self.draft = {
            "key": value["key"],
            "headline": f"先看停的时候：比参照多用 {{{{{rows[0]}}}}}〔{rows[0]}〕。",
            "sections": self.sections,
            "asks": [{"id": "A1", "question": "停的时候谁需要用电？", "role": "equipment", "questions": ["Q1"]}],
            "actions": [{"id": "M1", "question": "Q1", "do": "加强管理"}],
        }
        return self.draft


class Both:
    def __init__(self) -> None:
        self.analyst, self.writer = Analyst(), Writer()

    def __call__(self, message: Any) -> tuple[Any, ...]:
        task = _task(message.content)
        return self.writer(message) if task in WRITER_TASKS else self.analyst(message)


async def _run(tmp_path: Path, mode: str, extra_column: bool = False, after: Any = None, *, knowledge_root: Path | None = None) -> tuple[Both, dict[str, Any], Path]:
    _site(tmp_path / "data/site")
    if extra_column:  # a column of the production report the manifest does not name
        path = tmp_path / "data/site/production.csv"
        header, *lines = path.read_text(encoding="utf-8-sig").strip().splitlines()
        path.write_text("\n".join([header + ",工单状态", *(line + (",已结案" if number % 3 else ",试制") for number, line in enumerate(lines))]) + "\n", encoding="utf-8")
    bus = MessageBus()
    script = Both()
    binding = _binding(tmp_path, bus, script, knowledge_root=knowledge_root)
    bus_task = asyncio.create_task(bus.process_queue())
    try:
        source = (await binding.start(UUID("60000000-0000-4000-8000-000000000001"), "energy-candidates", {"input_dir": "data/site"}))["run_id"]
        assert binding.get_run(source)["run"]["status"] == "completed"
        run_id = (await binding.start(UUID("60000000-0000-4000-8000-000000000002"), "energy-diagnosis", {"source_run_id": source, "mode": mode}))["run_id"]
        run = binding.get_run(run_id)
        assert run["run"]["status"] == "completed", run["run"]
        if after is not None:
            await after(binding, script, run_id)
        return script, _values(binding, run_id)["diagnosis"], tmp_path / "Work/runs" / run_id
    finally:
        bus_task.cancel()


@pytest.mark.asyncio
async def test_questions_then_one_writer(tmp_path: Path) -> None:
    script, summary, run_dir = await _run(tmp_path, "questions")
    writer = script.writer
    rows = writer.rows()
    # The base is sent once in plan-diagnosis-combined: no item, card or suggestion of the first run is in it.
    assert "read-diagnosis-base" not in writer.seen
    assert len(writer.seen["plan-diagnosis-combined"]) == 1
    assert '"differences":[{' in writer.texts["plan-diagnosis-combined"][0]
    assert "draft-diagnosis-assumptions" not in writer.seen and "plan-diagnosis" not in writer.seen
    for payload in writer.seen.get("investigate-question", []):
        assert payload["context"]["allowed_assumption_ids"] == ["AS-1"]
        assert [entry["topic"] for entry in payload["context"]["register"]["unregistered"]] == [
            "可错峰的范围", "没有依据的", "数不在依据里的"]
        if payload["context"].get("differences"):
            assert len(payload["context"]["differences"]) <= len(writer.base.get("differences", []))
    text = json.dumps(writer.base, ensure_ascii=False)
    assert "adopted_by" not in text and "suggestion" not in text
    # Each difference in the first question that names it; an unknown one is listed, not kept.
    plan = json.loads((run_dir / "energy/analysis/diagnosis-plan.json").read_text(encoding="utf-8"))
    assert [entry["question"]["rows"] for entry in plan["questions"]] == [rows[:2], rows[2:]]
    assert any("没有这条" in problem for problem in plan["problems"])
    # The register is built from the combined call: what has no basis is not registered and never filled in.
    register = json.loads((run_dir / "energy/analysis/diagnosis-assumptions.json").read_text(encoding="utf-8"))
    assert [entry["id"] for entry in register["assumptions"]] == ["AS-1"] and [entry["id"] for entry in register["refused"]] == ["AS-2", "AS-3"]
    assert "原话对不上" in register["refused"][0]["problems"][0] and "7.25 小时" in register["refused"][1]["problems"][0]
    # A question left open, a site question nothing was looked up for and desk work given to people go back once, with a few more calls.
    back = sorted(writer.seen["investigate-question--fix"], key=lambda entry: not _left_open(entry))
    assert [entry["key"] for entry in back] == ["fix-1", "fix-1"] and back[0]["tool_budget"] == 10
    text = " ".join(problem["message"] for problem in back[0]["problems"])
    assert all(part in text for part in ("没有首选结论", "没写问之前查过哪些资料", "至少两种可能的答复", "没写现场要动手的"))
    assert {problem["rule"] for problem in back[0]["problems"]} == {"DX-FINDING"} and [rule["id"] for rule in back[0]["rules"]] == ["DX-FINDING"]
    # In questions mode: write-diagnosis-section and synthesize-diagnosis are called instead of monolithic write-diagnosis
    assert len(writer.seen.get("write-diagnosis-section", [])) == 2
    assert len(writer.seen.get("synthesize-diagnosis", [])) == 1
    assert len(writer.seen.get("write-diagnosis-section--fix", [])) >= 1
    # The reader sees the numbers filled in and not the findings; both lists reach the writer in one round.
    review = writer.seen["review-diagnosis"][0]
    assert "kWh" in review["text"][0]["text"] and "findings" not in review
    assert [entry["kind"] for entry in review["claims"]].count("conclusion") == 2 and review["conclusions"][0]["suggestion"] == "保留" and "kWh" in review["conclusions"][0]["text"]
    # Both halves of a conclusion and each item of the first page are read; the first page is fetched again, with the calls it takes.
    assert [entry["kind"] for entry in review["claims"]].count("mechanism") == 2 and review["claims"][-1]["id"] == "H1" and review["tool_calls"] == 11
    assert review["claims"][-1]["kind"] in review["kinds"] and "{{" not in review["claims"][-1]["quote"]
    all_program = [item for req in writer.seen["fix-diagnosis"] for item in req["program"]]
    all_reader = [item for req in writer.seen["fix-diagnosis"] for item in req["reader"]]
    assert all_reader[0]["verdict"] == "too_strong"
    problems = " ".join(item["problem"] for item in all_program)
    assert all(part in problems for part in ("987654", "没有这行", "乱写的", "没有归到", "加强管理", "可以避免", "没有登记的假设 AS-9", '证据状态写了“机制获范围内支持”', "没写问之前查过哪些资料", "没写现场要动手的"))
    final = json.loads((run_dir / "energy/analysis/diagnosis-final.json").read_text(encoding="utf-8"))
    left = " ".join(item["problem"] for item in final["check"]["issues"])
    assert "没有归到" not in left and "987654" not in left and "加强管理" in left
    assert final["open_objections"] == []
    assert summary["counts"]["sections"] == 2 and summary["counts"]["objections"] == 1
    # A site question that never showed what was looked up is not asked: it stands beside the assumptions as what would replace them.
    assert final["report"]["asks"] == [] and [entry["id"] for entry in final["merged_asks"]] == ["A1"] and summary["counts"]["merged_asks"] == 1
    assert summary["counts"]["concluded"] == 2 and summary["counts"]["assumptions"] == 1
    page = (run_dir / "energy-diagnosis/能效诊断待选稿.html").read_text(encoding="utf-8")
    assert "停的时候还在用电" in page and "附录 A" in page and "{{" not in page
    assert "附录 B 每块表 × 七类比法" in page and "附录 C 出处" in page
    assert "首选结论·什么机制" in page and "处置随机制变" in page and "复核同意；没有重取" in page and summary["counts"]["first_page_not_reread"] == 1
    assert all(part in page for part in ("首选结论", "另一种解释", "看到这个就推翻它", "人工核实清单", "拿到停产日保供清单", "没有登记的：可错峰的范围", "模型建议，留不留由人定"))
    assert not (run_dir / "energy-diagnosis/能效诊断报告.html").exists()


@pytest.mark.asyncio
async def test_direct_has_no_questions(tmp_path: Path) -> None:
    script, summary, _run_dir = await _run(tmp_path, "direct")
    assert "plan-diagnosis" not in script.writer.seen and "investigate-question" not in script.writer.seen
    asked = dict(script.writer.seen["write-diagnosis"][0])
    asked_base = asked.pop("base", {})
    assert "differences" in asked_base
    assert [entry["id"] for entry in asked.pop("register")["assumptions"]] == ["AS-1"]
    assert asked == {"key": "WRITE", "kind": "direct", "max_asks": 6} and summary["run_id"]


@pytest.mark.asyncio
async def test_numbers_are_read_back(tmp_path: Path) -> None:
    script, _summary, run_dir = await _run(tmp_path, "direct")
    site = SiteData(tmp_path, run_dir.name)
    numbers = Numbers(load_base(site), compose(site))
    base = load_base(site)
    assert base["peak_demand"]["months"] and "PEAK_DEMAND" in numbers.entries
    # The writer read the same rows, sent with what repeats said once.
    assert script.writer.rows() == [entry["id"] for entry in base["differences"]] and script.writer.base == reading(base)
    row = next(entry for entry in base["differences"] if len(entry["levels"]) > 1)
    level = row["levels"][-1]
    assert numbers.read(f"{row['id']}@{level['label']}")["value"] == level["kwh"]
    assert row["default"] in numbers.read(row["id"])["text"]
    with pytest.raises(HandleError, match="有 "):
        numbers.read(f"{row['id']}@没有这档")
    # Two meters are never added; rows that share energy are counted once.
    other = next(entry for entry in base["differences"] if entry["meter"] != row["meter"])
    with pytest.raises(HandleError, match="不同表"):
        numbers.read(f"{row['id']}+{other['id']}")
    pair = next((entry, entry["shares_energy_with"][0]["id"]) for entry in base["differences"] if entry.get("shares_energy_with") and entry["energy_total"] and numbers.rows[entry["shares_energy_with"][0]["id"]]["energy_total"])
    both = numbers.read(f"{pair[0]['id']}+{pair[1]}")["value"]
    shared = numbers.read(f"{pair[0]['id']}&{pair[1]}")["value"]
    single = [numbers.ledger.difference_by_id[name].excess for name in (pair[0]["id"], pair[1])]
    assert both == pytest.approx(sum(single) - shared, abs=1)
    assert shown("共 {{没有}}", numbers) == "共 {{没有}}"
    # The handle prints its unit; the same unit written again after it is dropped, another one stays.
    hours = numbers.read(f"{row['id']}.hours")["text"]
    assert shown(f"共 {{{{{row['id']}.hours}}}} 小时，{{{{{row['id']}.days}}}}天。", numbers) == f"共 {hours}，{numbers.read(row['id'] + '.days')['text']}。"
    assert shown(f"每天 {{{{{row['id']}.hours}}}}，3 天", numbers) == f"每天 {hours}，3 天"

    def problems(body: str, **section: Any) -> str:
        report = DiagnosisReport.model_validate({"key": "WRITE", "headline": "一页", "sections": [{"id": "Q1", "title": "事", "state": "observed", "body": body, **section}]}).model_dump(mode="json")
        return " ".join(item["problem"] for item in check_report(report, numbers)[0])

    name = row["id"]
    assert "过程话" in problems(f"取数工具没有给〔{name}〕。") and "过程话" not in problems(f"没有给〔{name}〕。")
    assert "是周一" in problems(f"2026-03-02（周日）多用 {{{{{name}}}}}〔{name}〕。") and "是周一" not in problems(f"3-02 周一多用 {{{{{name}}}}}〔{name}〕。")
    assert "产量" in problems(f"两段产量平稳，多用 {{{{{name}}}}}〔{name}〕。")
    assert "不年化" in problems(f"按这个速度全年多用 {{{{{name}}}}}〔{name}〕。")
    assert "能省" in problems(f"这 {{{{{name}}}}} 可以节约〔{name}〕。")
    assert "能省" not in problems(f"这 {{{{{name}}}}} 多少可避免还没有验证〔{name}〕。")
    assert "找不到" not in problems(f"多用 {level['kwh']:,.1f} kWh〔{name}〕。")
    assert "找不到" in problems(f"多用 {level['kwh']:,.1f} kWh〔{other['id']}〕。") or level["kwh"] in numbers.pool(other["id"])
    assert "都写了 carrier" in problems("事", rows=[{"row": pair[0]["id"], "use": "carrier"}, {"row": pair[1], "use": "carrier"}]) or shared < 0.1 * min(single)
    assert "写了两处" in problems("事", rows=[{"row": name, "use": "support"}, {"row": name, "use": "carrier"}])
    # The amount argued in the text and the main amount are the same row.
    assert "正文里却没有用它的句柄" in problems("事", rows=[{"row": name, "use": "carrier"}])
    assert "正文里却没有用它的句柄" not in problems(f"多用 {{{{{name}}}}}〔{name}〕。", rows=[{"row": name, "use": "carrier"}])
    # A reference favourable to the meter is a hint, not a bar: which reference counts is a person's choice.
    soft = next(entry for entry in base["differences"] if any(item.get("favourable") for item in entry["levels"]) and entry["energy_total"])
    easy = next(item["label"] for item in soft["levels"] if item.get("favourable"))
    taken = {"key": "WRITE", "headline": "一页", "sections": [{"id": "Q1", "title": "事", "state": "observed", "body": f"多用 {{{{{soft['id']}}}}}〔{soft['id']}〕。", "rows": [{"row": soft["id"], "use": "carrier", "level": easy}]}]}
    issues, hints = check_report(DiagnosisReport.model_validate(taken).model_dump(mode="json"), numbers)
    assert not any("有利的参照" in item["problem"] for item in issues) and any("有利的参照" in item["problem"] for item in hints)
    named = next(entry for entry in base["differences"] if "档" not in entry["default"])
    assert shown(f"多用 {{{{{named['id']}}}}}（{named['default']}档）。", numbers) == f"多用 {numbers.read(named['id'])['text']}。"
    # An objection is open while its sentence stands in a paragraph the fix left alone.
    draft = DiagnosisReport.model_validate({"key": "W", "headline": "一页", "sections": [{"id": "Q1", "title": "事", "state": "observed", "body": "第一段，说过头了。\n\n第二段，漏了出处。"}]}).model_dump(mode="json")
    mended = apply_patch(draft, {"key": "FIX", "sections": [{"id": "Q1", "body": f"第一段，说过头了。\n\n第二段，漏了出处〔{name}〕。"}]})
    said = [{"id": "C1", "quote": "说过头了"}, {"id": "C2", "quote": "漏了出处"}]
    assert [entry["id"] for entry in still_open(said, draft, mended, numbers)] == ["C1"]
    # What the reader fetched is evidence of its own: named V-R1, handed to the writer, citable in the text.
    asked = {"key": "ask-review", "verdicts": [{"id": "N1", "section": "Q1", "quote": "原句说 R1", "verdict": "wrong", "why": "和 R1 相反，Q1-R1 没说过"}], "missing": ["R1 和 R7"]}
    fix = fix_step(site, {}, read_json(site.path("analysis/diagnosis-draft.json")), {"ask-review": asked}, {}, [{"receipt": "R1", "tool": "energy-registered-test", "request": {"row": name}, "state": "executed", "state_label": "已执行", "total_kwh": 12345.5, "quota": {}}])
    sent = fix["requests"][0]
    assert sent["reader"][0]["why"] == "和 V-R1 相反，Q1-R1 没说过" and sent["reader"][0]["quote"] == "原句说 R1" and sent["missing"] == ["V-R1 和 R7"]
    assert sent["receipts"]["V-R1"]["request"] == {"row": name}
    numbers = Numbers(load_base(site), compose(site), read_json(site.path("analysis/diagnosis-findings.json"))["receipts"])
    assert "编号没有" not in problems("取到 12,345.5 kWh〔V-R1〕。") and "找不到" not in problems("取到 12,345.5 kWh〔V-R1〕。")


@pytest.mark.asyncio
async def test_the_base_is_sent_once_said_and_the_columns_nobody_read_can_be_read(tmp_path: Path) -> None:
    script, _summary, run_dir = await _run(tmp_path, "questions", extra_column=True)
    site = SiteData(tmp_path, run_dir.name)
    base = load_base(site)
    sent = script.writer.base
    size = {name: len(json.dumps(value, ensure_ascii=False, separators=(",", ":"))) for name, value in (("stored", base), ("sent", sent))}
    assert size["sent"] < size["stored"]
    # Nothing but form is different: the references put back, the tables opened, every amount and every id is there.
    full = {entry["id"]: entry for entry in base["differences"]}
    listed = sent["references"]
    listed = [dict(zip(listed["columns"], row, strict=True)) for row in listed["rows"]] if isinstance(listed, dict) else listed
    texts = {entry["id"]: entry["reference"] for entry in listed}
    assert [entry["id"] for entry in sent["differences"]] == list(full)
    for entry in sent["differences"]:
        levels = entry["levels"]
        rows = [dict(zip(levels["columns"], row, strict=True)) for row in levels["rows"]] if isinstance(levels, dict) else levels
        assert [(row["label"], row["kwh"], texts.get(row["reference"], row["reference"])) for row in rows] == [(row["label"], row["kwh"], row["reference"]) for row in full[entry["id"]]["levels"]]
        change = full[entry["id"]]["shape"].get("change")
        if change:
            assert {key for key in full[entry["id"]]["details"] if key not in entry["details"]} <= set(sent["details_same_in_all"])
            assert entry["shape"]["change"]["after"][0] == change["after_kwh"] and entry["shape"]["change"]["after"][2] == change["after_hours"] and "note" not in change
    # The columns the run did not read, what is in them, and reading them with a receipt.
    table = next(entry for entry in base["unread_columns"] if entry["not_read"] == ["工单状态"])
    column = "工单状态"
    assert "2 种" in table["examples"][column] and "已结案×" in table["examples"][column]
    call = Conversation(tmp_path, run_dir.name)
    asked = {"table": table["id"]}
    plain = call(SOURCE_TOOL, SourceRecords(**asked, columns=[column]))
    assert plain["state"] == "ran" and plain["rows"][0].keys() == {column} and plain["measured"]["table_rows"] == table["rows"]
    grouped = call(SOURCE_TOOL, SourceRecords(**asked, group_by=[column]))
    assert sum(line["行数"] for line in grouped["rows"]) == table["rows"]
    value = grouped["rows"][0][column]
    some = call(SOURCE_TOOL, SourceRecords(**asked, columns=[column], where=[{"column": column, "op": "eq", "value": value}]))
    assert some["measured"]["rows_matched"] == grouped["rows"][0]["行数"]
    assert call(SOURCE_TOOL, SourceRecords(**asked, columns=["没有这列"]))["state"] == "failed" and call(SOURCE_TOOL, SourceRecords(table="COL-99", columns=[column]))["state"] == "failed"
    assert [entry.receipt for entry in call.entries] == ["R1", "R2", "R3", "R4", "R5"] and call.entries[-1].result["quota"] == {"limit": 8, "used": 5, "left": 3}
    # What the writer reads of it is a table; readings by day or hour carry their weekday.
    assert set(compact_receipt(plain)["rows"]) == {"columns", "rows"} or len(plain["rows"]) < 3
    read = call(METER_TOOL, MeterReading(meter=base["meters"][0]["meter"], start="2026-03-02", end="2026-03-02"))
    assert compact_receipt(read)["rows"][0][0] == "2026-03-02(一)"
    # The fixes are made in the conversation that just read the text: the writer's own text is sent along.
    fix = script.writer.seen["fix-diagnosis"][0]
    assert fix["draft"]["sections"][0]["body"] == script.writer.draft["sections"][0]["body"]


def test_small_pieces() -> None:
    assert wrong_weekdays("8-30 周六；8月30日（周日）；周六（8-30）；8-24 周二到周五；周一到周六 8-30；8-29、8-30 周六、周日", "2026-07-01", "2026-09-15") == ["“8-30 周六”：2026-08-30 是周日", "“周六（8-30”：2026-08-30 是周日"]
    assert Action.model_validate({"id": "M1", "question": "Q2", "do": "看"}).questions == ["Q2"]
    assert _once_named("比底功率多 5 kWh（底功率参照）、6 kWh（底功率参照）和 7 kWh（P25参照）。") == "比底功率多 5 kWh、6 kWh（底功率参照）和 7 kWh（P25参照）。"
    assert matches("12.3", {12.34}) and matches("12", {0.1204}) and not matches("12.3", {12.4})
    # A number right after a Chinese character is one; the digits of an id are none.
    assert numbers_in("A级7小时、B级5小时，约1,234.5 kWh；E05、M1307539、P48") == [7, 5, 1234.5]
    # A stray key is dropped, not refused (EV11 of the 2026-11-30 run).
    assert Finding.model_validate({"key": "ask-Q1", "question": "Q1", "state": "observed", "answer": "有", "site_questions>": []}).state == "observed"
    report = {"headline": "旧", "limits": "", "sections": [{"id": "Q1", "title": "一", "state": "observed", "body": "a", "rows": [{"row": "r1", "use": "carrier", "level": "", "why": ""}], "claims": []}, {"id": "Q2", "title": "二", "state": "observed", "body": "b", "rows": [{"row": "r2", "use": "carrier", "level": "", "why": ""}], "claims": []}], "asks": [], "actions": [], "leftovers": [{"rows": ["r3"], "why": "小"}]}
    patched = apply_patch(report, {"key": "FIX", "sections": [{"id": "Q1", "body": "新", "rows": [{"row": "r2", "use": "other_view"}, {"row": "r3", "use": "support"}]}, {"id": "headline", "body": "新一页"}]})
    assert patched["headline"] == "新一页" and patched["sections"][0]["body"] == "新"
    assert [entry["row"] for entry in patched["sections"][0]["rows"]] == ["r1", "r2", "r3"] and patched["sections"][1]["rows"] == [] and patched["leftovers"] == []
    assert report["sections"][0]["body"] == "a"


# The register, the conclusions, the questions to the site --------------------------------


def _numbers(receipts: dict[str, Any] | None = None, register: dict[str, Any] | None = None) -> Numbers:
    """A base of two meters, three answers, one assumption and one table with columns nobody read."""

    levels = [{"label": "底功率", "kwh": 120.0, "reference": "x"}, {"label": "零", "kwh": 300.0, "reference": "y"}]
    row = {"meter": "AC1", "what": "停的时候还在用", "when": "停产日", "lens": "L1 停机", "levels": levels, "default": "底功率", "energy_total": True, "shape": {"hours": 40, "days": 3}}
    base = {
        "site": "样例",
        "period": {"first_day": "2026-03-01", "last_day": "2026-04-30"},
        "differences": [{**row, "id": "L1-AC1-stop"}, {**row, "id": "L1-LT1-stop", "meter": "LT1"}],
        "meters": [{"meter": "AC1", "name": "空压机", "energy_kwh": 1000.0, "system": "动力站"}, {"meter": "LT1", "name": "照明", "energy_kwh": 500.0, "system": "车间"}],
        "facts": [
            {"id": "生产·03", "topic": "停产日谁要用压缩空气", "answer": "停产日只有实验室要用压缩空气，保压到 4 公斤", "confirmed": True},
            {"id": "生产·04", "topic": "照明作息", "answer": "车间照明按班次开，没有人专门关", "confirmed": True},
            {"id": "生产·05", "topic": "换线清机", "answer": "大清要 6 小时", "confirmed": False},
        ],
        "assumptions": [{"id": "AC1-COVER", "topic": "AC1 量什么", "inference": "AC1 可能只量空压机"}],
        "unread_columns": [{"id": "COL-1", "file": "production.csv", "rows": 80, "read": ["机台"], "not_read": ["清机小时", "工单状态"], "examples": {"清机小时": "2、6、8"}}],
        "knowledge": knowledge(),
    }
    return Numbers(base, None, receipts, register)


REGISTER = {"assumptions": [{"id": "AS-1", "topic": "停产日的最低运行", "about": ["AC1"], "rule": "停产日按只有实验室要用算", "other": "", "basis": [], "sensitivity": "", "replaces_when": "保供清单"}], "unregistered": [], "refused": []}
READ = {"Q1-R1": {"receipt": "Q1-R1", "tool": "energy-source-records", "request": {"table": "COL-1", "columns": ["清机小时"]}, "state": "ran"}}


def test_an_assumption_needs_its_basis() -> None:
    numbers = _numbers()
    entry = {"topic": "停产日的最低运行", "replaces_when": "保供清单"}
    quoted = {"id": "生产·03", "quote": "停产日只有实验室要用压缩空气"}
    draft = {
        "key": "DIAG-AS",
        "assumptions": [
            {**entry, "id": "AS-1", "rule": "停产日按只有实验室要用算，保压 4 公斤", "basis": [quoted]},
            {**entry, "id": "AS-2", "rule": "停产日按只有实验室要用算", "basis": [{"id": "生产·03", "quote": "停产日只有办公楼要用"}]},
            {**entry, "id": "AS-3", "rule": "清机按答复算", "basis": [{"id": "生产·05", "quote": "大清要 6 小时"}]},
            {**entry, "id": "AS-4", "rule": "按 35 kW 算", "basis": [quoted]},
            {**entry, "id": "AS-5", "rule": "按空压机算", "basis": [{"id": "没有这个编号"}]},
            {**entry, "id": "AS-6", "rule": "按经验算"},
            {**entry, "id": "AS-7", "rule": "数据期内停产 40 小时都按可以停算", "basis": [{"id": "L1-AC1-stop"}]},
        ],
        "unregistered": [{"topic": "可错峰范围", "why": "没有交期"}],
    }
    register = check_register(draft, numbers)
    assert [entry["id"] for entry in register["assumptions"]] == ["AS-1", "AS-7"] and register["unregistered"][0]["topic"] == "可错峰范围"
    told = {entry["id"]: " ".join(entry["problems"]) for entry in register["refused"]}
    assert "原话对不上" in told["AS-2"] and "还没核实" in told["AS-3"] and "35 kW" in told["AS-4"] and "没有这个编号" in told["AS-5"] and "没有写依据" in told["AS-6"]


def test_every_question_is_concluded() -> None:
    numbers = _numbers(register=REGISTER)
    assert "没有首选结论" in conclusion_issues({"state": "observed", "conclusion": None}, numbers, False)[0]
    good = _conclusion("L1-AC1-stop")
    assert conclusion_issues({"state": "observed", "conclusion": good}, numbers, False) == []

    def said(state: str = "observed", asked: bool = False, **change: Any) -> str:
        return " ".join(conclusion_issues({"state": state, "conclusion": {**good, **change}}, numbers, asked))

    assert "没有登记的假设 AS-9" in said(assumes=["AS-9"]) and "编号没有" in said(cites=["Q9-R1"])
    assert "站在什么上" in said(assumes=[]) and "站在什么上" not in said(assumes=[], cites=["生产·03"])
    # Standing on a premise nobody registered is allowed, with low confidence; high wants a receipt or a confirmed answer.
    assert "只能写 low" in said(unregistered=["可错峰范围"]) and said(unregistered=["可错峰范围"], confidence="low") == ""
    assert "信度写了 high" in said(confidence="high") and said(confidence="high", cites=["生产·03"]) == ""
    # The wording stays with the evidence: a verdict under an assumption is not written as confirmed.
    assert "“已确认”" in said(text="已确认是该关没关") and said(text="还没确认是谁在用") == "" and "“已确认”" in said(state="supported", text="已确认是该关没关")
    # Negated in its own clause it says the opposite (run G's Q1); "not only" negates nothing, and a clause break ends the cue.
    assert said(text="此处置靠登记假设，不是已确认事实") == "" and said(text="并非已经证实是阀没关") == "" and said(text="现在还不能说已确认是谁") == ""
    assert "“已确认”" in said(text="不仅已确认是该关没关") and "“已确认”" in said(text="不是空档，已确认是该关没关")
    # Another explanation is always written, also where the state says it is settled: leaving it out earns nothing.
    assert "alternatives" in said(alternatives=[]) and "alternatives" in said(state="supported", alternatives=[])
    assert "最强的反证" in said(against="") and "推翻" in said(overturned_by=" ")
    other = good["alternatives"][0]
    assert "写那时的量" in said(alternatives=[{**other, "amount": "少一些"}]) and "读不出来" in said(alternatives=[{**other, "amount": "{{L1-AC1-stop@没有这档}}"}])
    assert said(alternatives=[{**other, "amount": "{{L1-AC1-stop@零}}"}]) == ""
    assert "需补资料" in said(suggestion="needs_data") and said(suggestion="needs_data", asked=True) == ""


TESTED = {"Q1-R1": {"receipt": "Q1-R1", "tool": "energy-registered-test", "request": {"row": "L1-AC1-stop", "test": {"type": "in_selection", "when": {"clock": "00:00-06:00"}}}, "state": "ran", "result": "supports", "baseline": True, "measured": {"share": 0.8, "lift": 3.0}}}


def test_a_state_goes_as_far_as_its_evidence() -> None:
    numbers = _numbers(TESTED, REGISTER)
    other = _conclusion("L1-AC1-stop")["alternatives"][0]

    def check(state: str = "supported", body: str = "", **change: Any) -> dict[str, Any]:
        return evidence_check({"state": state, "conclusion": _conclusion("L1-AC1-stop", **change), "rows": [], "body": body}, numbers)

    excluded = [{**other, "excluded_by": ["生产·03"]}]
    # Supported: a test against shuffled data, a confirmed answer, and nothing else left standing.
    assert check(cites=["Q1-R1", "生产·03"], alternatives=excluded)["state"] == "supported"
    assert check(cites=["Q1-R1"], alternatives=excluded, body="按答复〔生产·03〕。")["state"] == "supported"
    for lacking, change in (("没排除", {"cites": ["Q1-R1", "生产·03"]}), ("没有和随机对照", {"cites": ["生产·03"], "alternatives": excluded}), ("没有已核实", {"cites": ["Q1-R1"], "alternatives": excluded})):
        found = check(**change)
        assert found["state"] == "conditional" and lacking in found["state_short"][0] and lacking in check_text(found) and "模型写“机制获范围内支持”" in state_text(found)
    # Standing on no assumption, what is left is the observation; a state that claims nothing settled stays as it is.
    assert check(assumes=[])["state"] == "observed" and check(state="conditional")["state"] == "conditional" and check_text(check(state="conditional")) == ""
    assert check(state="closed")["state"] == "conditional" and check(state="closed", cites=["生产·03"], alternatives=excluded)["state"] == "closed"
    # An unconfirmed answer, a test that only describes and one that restates its row exclude and support nothing.
    assert check(cites=["Q1-R1", "生产·03"], alternatives=[{**other, "excluded_by": ["生产·05"]}])["state"] == "conditional"
    weak = _numbers({"Q1-R1": {**TESTED["Q1-R1"], "baseline": False}}, REGISTER)
    same = _numbers({"Q1-R1": {**TESTED["Q1-R1"], "measured": {"share": 1.0, "lift": None}}}, REGISTER)
    part = {"state": "supported", "conclusion": _conclusion("L1-AC1-stop", cites=["Q1-R1", "生产·03"], alternatives=excluded), "rows": []}
    assert all(evidence_check(part, entry)["state"] == "conditional" for entry in (weak, same)) and "只是重复" in evidence_check(part, same)["state_short"][0]
    assert "不是执行过的回执" in " ".join(conclusion_issues({**part, "conclusion": _conclusion("L1-AC1-stop", alternatives=[{**other, "excluded_by": ["生产·05"]}])}, numbers, False))
    # Not kept: an assumption is no fact and an open explanation is not excluded; the wording stays, the confidence goes.
    keep = [{**other, "suggestion": "keep"}]
    short = check(state="observed", suggestion="drop", alternatives=keep)
    assert len(short["drop_short"]) == 3 and "缺条件" in check_text(short) and short["state"] == "observed"
    assert check(state="observed", suggestion="drop", assumes=[], cites=["生产·03"], alternatives=excluded)["drop_short"] == []
    dropped = {"state": "observed", "conclusion": _conclusion("L1-AC1-stop", suggestion="drop", alternatives=keep)}
    assert "只能写 low" in " ".join(conclusion_issues(dropped, numbers, False))
    dropped["conclusion"]["confidence"] = "low"
    assert conclusion_issues(dropped, numbers, False) == []
    # One difference: what cannot be told apart is not thereby not kept; a reason that names its evidence is one.
    row = {"row": "L1-AC1-stop", "use": "cannot_tell", "suggest": "drop", "why": "跨机型"}
    section = {"state": "observed", "conclusion": _conclusion("L1-AC1-stop")}
    assert "分不出不等于不保留" in row_short(row, section, numbers) and row_short({**row, "why": "停产日只有实验室要用〔生产·03〕"}, section, numbers) == ""
    assert "没引" in row_short({**row, "use": "support", "why": "生产·035"}, section, numbers) and row_short({**row, "suggest": "keep"}, section, numbers) == ""
    assert "同这一题" in row_short({**row, "use": "carrier", "suggest": None}, dropped, numbers)


def test_what_to_do_is_decided_and_the_mechanism_may_stay_open() -> None:
    numbers = _numbers(register=REGISTER)

    def said(**change: Any) -> str:
        return " ".join(conclusion_issues({"state": "observed", "conclusion": _conclusion("L1-AC1-stop", **change)}, numbers, False))

    assert said() == "" and "什么机制" in said(mechanism=" ") and "“已确认”" in said(mechanism="已确认是阀没关")
    # What a cited answer confirms may be called confirmed; what is concluded from it may not.
    assert said(mechanism="已确认的保压要求之外", cites=["生产·03"]) == "" and "“已确认”" in said(mechanism="已确认的是阀没关") and "“已确认”" in said(mechanism="已确认是阀没关", cites=["生产·03"])
    # A state beyond its evidence is capped by the program and goes to the writer; it takes no model round of its own.
    finding = {"question": "Q1", "state": "supported", "conclusion": _conclusion("L1-AC1-stop"), "rows": [], "asks": [], "actions": []}
    issues = finding_issues(finding, numbers)
    assert len(issues) == 1 and sent_back(issues, set(cap_issues(finding, numbers))) == []
    finding["conclusion"]["against"] = ""
    assert sent_back(finding_issues(finding, numbers), set(cap_issues(finding, numbers)))
    # Where an open explanation would be handled otherwise, what to do rests on one of them: which premise is named.
    other = [{**_conclusion("L1-AC1-stop")["alternatives"][0], "suggestion": "drop"}]
    assert said(alternatives=other) == "" and "按哪条假设定" in said(alternatives=other, assumes=[], cites=["生产·03"])
    assert said(alternatives=[{**other[0], "excluded_by": ["生产·03"]}], assumes=[], cites=["生产·03"]) == ""
    # Both halves are read by the second reader, and a record written before there were two halves is still read.
    section = {"id": "Q1", "conclusion": Conclusion.model_validate(_conclusion("L1-AC1-stop")).model_dump(mode="json"), "claims": []}
    assert [entry["kind"] for entry in number_claims({"sections": [section]})] == ["conclusion", "mechanism"]
    old = {key: value for key, value in _conclusion("L1-AC1-stop").items() if key != "mechanism"}
    assert Conclusion.model_validate(old).mechanism == ""


def test_a_question_to_the_site_asks_one_fact() -> None:
    assert facts_asked("停的时候谁要用电？") == 1 and facts_asked("7 月 16 日（改没改过、是哪天）前后改过定时没有") == 1
    assert facts_asked("剩下的是什么：泄漏、再生，还是最低用气？") == 1 and facts_asked("现在是自动还是手动？") == 1
    assert facts_asked("两块表下挂哪些设备？没挂表的那台是否接在上面？") == 2
    assert facts_asked("保温要求是多少、能不能停，8 月做过什么检修？请提供工单。") == 3
    numbers = _numbers(register=REGISTER)
    inputs = Inputs(numbers)
    conclusions = {"Q1": _conclusion("L1-AC1-stop")}
    packed = _ask(question="停的时候谁要用电？阀门是谁关的？")
    assert "一条问了 2 件" in " ".join(ask_issues(packed, numbers, inputs, conclusions)) and "一条问了" not in " ".join(ask_issues(_ask(), numbers, inputs, conclusions))
    # The limit counts facts; what is left out is listed, not lost.
    report = {"sections": [{"id": "Q1", "conclusion": conclusions["Q1"]}], "asks": [_ask(id="A1"), {**packed, "id": "A2"}, _ask(id="A3")]}
    kept, merged = settle_asks(report, numbers, 2)
    assert [entry["id"] for entry in kept] == ["A1", "A3"] and "（2 件）排在后面" in merged[0]["merged_because"]
    findings = [{"question": "Q1", "asks": [_ask(id="A1")], "open": []}, {"question": "Q2", "asks": [_ask(id="A1"), _ask(id="A2")], "open": ["A1：一条问了 2 件：拆开写", "A2：没写问之前查过哪些资料（searched）"]}]
    later = not_asked(findings, [_ask(id="A1", questions=["Q1"])], 2)
    assert [entry["id"] for entry in later] == ["Q2-A1"] and "想问 1 件，整篇没有问" in later[0]["merged_because"]


def test_the_first_page_is_read_back() -> None:
    # Days of the period only: no clock, no range of sizes, no id.
    assert dates_in("3月5日起，3-09、2026-04-01 又回落；8-11 点、5-7 kW、Q3-04、7-20〔Q3-5〕", "2026-03-01", "2026-04-30") == ["2026-03-05", "2026-03-09", "2026-04-01"]
    # A month or part of one without a day, clipped to the period; a count of months, a day and an id are not taken.
    said = "两表九月仍高于台阶前；8月中下旬回落，七月初又起；3个月；9月1日起；7-17起；第3月；Q9月"
    assert periods_in(said, "2026-07-05", "2026-09-15") == [("九月", "2026-09-01", "2026-09-15"), ("8月中下旬", "2026-08-11", "2026-08-31"), ("七月初", "2026-07-05", "2026-07-10")]
    assert periods_in("2月底", "2026-01-01", "2026-03-31") == [("2月底", "2026-02-21", "2026-02-28")] and periods_in("十二月", "2026-01-01", "2026-03-31") == []
    # Beside the stretch: as many days just before it, and the start of the data when those do not reach back to it.
    month = [(f"2026-03-{day:02d}", 10.0) for day in range(1, 21)] + [(f"2026-04-{day:02d}", 30.0) for day in range(1, 6)]
    assert _stretch(month, "四月", "2026-04-01", "2026-04-30") == "四月（04-01 至 04-30，5 天）日均 30.0，之前 5 天日均 10.0，数据期开头 5 天日均 10.0"
    assert _stretch(month, "三月初", "2026-03-01", "2026-03-10") == "三月初（03-01 至 03-10，10 天）日均 10.0" and _stretch(month, "五月", "2026-05-01", "2026-05-31") == ""
    days = [{"t": f"2026-03-{day:02d}", "kwh": 10.0 if day < 5 else 30.0, "hours_with_data": 6.0, "hours_selected": 6.0} for day in range(1, 9)]
    read = {"receipt": "Q1-R2", "tool": "energy-meter-reading", "request": {"meter": "AC1", "start": "2026-03-01", "end": "2026-03-08", "step": "day", "when": {"clock": "00:00-06:00"}}, "state": "ran", "rows": days}
    again = {**read, "receipt": "V-R1"}
    numbers = _numbers({**TESTED, "Q1-R2": read, "V-R1": again}, REGISTER)
    headline = "**先看这些**\n\n1. 夜里 3月5日起变多〔Q1-R2〕，集中在夜里〔Q1-R1〕。\n2. 照明 {{L1-LT1-stop}}。\n\n不能说的：没有。"
    items = first_page_items(headline, numbers)
    assert [(entry["id"], entry["line"]) for entry in items] == [("H1", 2), ("H2", 3)] and items[1]["cites"] == ["L1-LT1-stop"]
    # Beside it: that day, the days before it and the days from it on, over the hours that were read; what a test came to.
    assert "03-05 当天 30.0，前 4 天平均 10.0（10.0–10.0），这天起 4 天平均 30.0" in items[0]["program"][0] and "钟点 00:00-06:00" in items[0]["program"][0]
    assert "占 80%，每小时是别的时段的 3.0 倍" in items[0]["program"][1]
    assert "AC1（V-R1）" in reread(items[0], numbers) and reread(items[1], numbers) == "没有重取 LT1"
    # What the reader did stands there too, for the items as they were read; without a review only the numbers.
    final = {"first_page": [{"id": "H1", "quote": items[0]["text"], "verdict": "holds"}]}
    notes = first_page_notes(headline, final, numbers)
    assert "复核同意" in notes[2][-1] and "复核以后改过" in notes[3][-1]
    assert all(line.startswith("程序取的数") for lines in first_page_notes(headline, {}, numbers).values() for line in lines)
    assert 3 not in first_page_notes(headline, final, numbers, draft=False)
    # A test that only says its row's definition again, or could not be run, says that and no numbers.
    same = _numbers({"Q1-R1": {**TESTED["Q1-R1"], "measured": {"share": 1.0, "lift": None}}}, REGISTER)
    assert "只是重复这一行的定义" in first_page_items("1. 集中在夜里〔Q1-R1〕。", same)[0]["program"][0]
    # Days of unlike length are laid beside each other as mean power.
    uneven = _numbers({"Q1-R2": {**read, "rows": [{**entry, "hours_selected": 3.0, "hours_with_data": 3.0} if index % 2 else entry for index, entry in enumerate(days)]}}, REGISTER)
    assert "每天 kW：" in first_page_items(headline, uneven)[0]["program"][0]


def test_a_main_row_says_what_its_section_says() -> None:
    conclusion = _conclusion("L1-AC1-stop")
    row = {"row": "L1-AC1-stop", "use": "carrier", "suggest": "drop"}
    assert "不是这一节的主数" in carrier_issues([row], conclusion)[0]
    assert carrier_issues([{**row, "suggest": None}, {**row, "suggest": "keep"}, {**row, "use": "support"}], conclusion) == [] and carrier_issues([row], None) == []


def _ask(**change: Any) -> dict[str, Any]:
    ask = {
        "id": "A1",
        "question": "停产日谁还要用压缩空气？",
        "role": "equipment",
        "record": "保供清单",
        "effect": "",
        "questions": ["Q1"],
        "searched": [{"id": "生产·03", "columns": [], "found": "只写了实验室，没写几点"}],
        "answers": [
            {"answer": "全天要用", "then": "不是一件事", "suggestion": "drop", "amount": "0"},
            {"answer": "只有白天要用", "then": "夜里可以停", "suggestion": "keep", "amount": "{{L1-AC1-stop}}"},
        ],
        "meanwhile": ["AS-1"],
    }
    return {**ask, **change}


def test_a_site_question_shows_what_was_looked_up() -> None:
    numbers = _numbers(READ, REGISTER)
    inputs = Inputs(numbers)
    conclusions: dict[str, Any] = {"Q1": _conclusion("L1-AC1-stop")}
    # What is nearest to a question is looked up by the words they share, the same for every site.
    assert inputs.nearest("停产日谁还要用压缩空气？")[0]["id"] == "生产·03" and inputs.nearest("清机要几小时")[0] == {"id": "COL-1", "column": "清机小时", "text": "production.csv 的“清机小时”列：2、6、8"}

    def said(ask: dict[str, Any]) -> str:
        return " ".join(ask_issues(ask, numbers, inputs, conclusions))

    assert said(_ask()) == ""
    assert "searched" in said(_ask(searched=[])) and "生产·03" in said(_ask(searched=[{"id": "生产·04", "columns": [], "found": ""}]))
    assert "没有这些编号" in said(_ask(searched=[{"id": "生产·99", "columns": [], "found": ""}]))
    # A column nobody read is not "looked at", whatever is written; one that was read is.
    asked = {"question": "换线清机小时怎么填的？", "record": "", "searched": [{"id": "COL-1", "columns": ["清机小时"], "found": "只有整数"}, {"id": "生产·05", "columns": [], "found": "没核实"}]}
    assert said(_ask(**asked)) == ""
    assert "没有读它的回执" in " ".join(ask_issues(_ask(**asked), _numbers(None, REGISTER), inputs, conclusions))
    assert "没写是哪几列" in said(_ask(**{**asked, "searched": [{"id": "COL-1", "columns": [], "found": ""}]}))
    # Two answers that change neither the suggestion nor the amount are no question.
    same = [{"answer": "要", "then": "", "suggestion": "keep", "amount": ""}, {"answer": "不要", "then": "", "suggestion": "keep", "amount": ""}]
    assert "至少两种" in said(_ask(answers=same)) and "至少两种" in said(_ask(answers=same[:1]))
    # Something is decided meanwhile: under an assumption, or named as a premise nobody registered.
    assert "meanwhile" in said(_ask(meanwhile=[])) and "AS-9" in said(_ask(meanwhile=["AS-9"]))
    conclusions["Q1"] = _conclusion("L1-AC1-stop", unregistered=["保供清单"], confidence="low")
    assert said(_ask(meanwhile=[])) == ""


def test_an_action_is_done_by_hand_and_the_asks_are_capped() -> None:
    numbers = _numbers(register=REGISTER)
    action = {"do": "停产夜里逐台关空压机", "hands": "空压机 1–3 号"}
    assert action_issues(action, numbers) == []
    assert "hands" in action_issues({**action, "hands": " "}, numbers)[0]
    assert "清机小时" in action_issues({"do": "把清机小时拉出来排序", "hands": "看表"}, numbers)[0]
    assert action_issues({"do": "把清机小时拉出来排序", "hands": "看表"}, _numbers(READ, REGISTER)) == []
    section = {"id": "Q1", "conclusion": _conclusion("L1-AC1-stop")}
    report = {"sections": [section], "asks": [_ask(id=f"A{number}") for number in range(1, 5)] + [_ask(id="A5", answers=[])]}
    kept, merged = settle_asks(report, numbers, 3)
    assert [ask["id"] for ask in kept] == ["A1", "A2", "A3"]
    assert [ask["id"] for ask in merged] == ["A4", "A5"] and "最多 3 件" in merged[0]["merged_because"] and "没过程序核对" in merged[1]["merged_because"]


def test_what_is_kept_is_taken_up_by_whether_its_first_step_waits() -> None:
    numbers = _numbers(register=REGISTER)

    def section(name: str, suggestion: str, rows: list[dict[str, Any]] | None = None) -> dict[str, Any]:
        return {"id": name, "title": f"事{name}", "rows": rows or [], "conclusion": _conclusion("L1-AC1-stop", suggestion=suggestion)}

    def action(name: str, question: str, waits: Any = None) -> dict[str, Any]:
        return Action.model_validate({"id": name, "questions": [question], "do": f"{question} 做一次一夜能退回的试验", "hands": "阀", "waits": waits or []}).model_dump(mode="json")

    carrier = {"row": "L1-AC1-stop", "use": "carrier", "level": "", "why": ""}
    sections = [section("Q1", "keep", [carrier]), section("Q2", "keep", [{**carrier, "row": "L1-LT1-stop", "level": "零"}]), section("Q3", "keep"), section("Q4", "drop"), section("Q5", "needs_data"), section("Q6", "keep"), section("Q7", "keep")]
    report = {"sections": sections, "asks": [_ask(id="A1", questions=["Q1", "Q6"])], "actions": [action("M1", "Q1", "A1"), action("M2", "Q2"), action("M3", "Q3"), action("M4", "Q7", ["A9"])]}
    report["actions"][3]["questions"] = []  # an action for no section holds none of them up
    # An action no answer holds up starts now; else what its actions wait for, or without actions what is asked for it.
    assert first_step("Q2", report) == {"step": "now", "actions": ["M2"], "waits": []}
    assert first_step("Q1", report)["waits"] == ["A1"] and first_step("Q6", report) == {"step": "wait", "actions": [], "waits": ["A1"]} and first_step("Q7", report)["step"] == "none"
    assert Action.model_validate({"id": "M1", "do": "试", "waits": "A1、A2"}).waits == ["A1", "A2"]
    assert wait_issues(report["actions"][3], {"A1"})[0].startswith("waits 写的 A9 不是现场问题里的编号") and wait_issues(report["actions"][0], {"A1"}) == []
    assert step_text("Q1", report) == "等确认一个事实再动手（等 A1）" and step_text("Q2", report) == "现在就动手（M2）"
    assert step_text("Q1", {**report, "asks": []}) == "等确认一个事实再动手（等 A1 没进现场问题）"
    # Kept ones that start now, then those that wait, then nothing to do, need data, not kept; the larger amount first in each.
    assert [entry["id"] for entry in step_order(sections, report, numbers)] == ["Q2", "Q3", "Q1", "Q6", "Q7", "Q5", "Q4"]
    # The person's word and reference where there is one: Q2 not kept, Q6 kept with a larger amount than Q1 at the reference chosen.
    sections[5]["rows"] = [{**carrier, "row": "L1-LT1-stop"}]
    decisions = {entry["id"]: {"decision": "drop" if entry["id"] == "Q2" else entry["conclusion"]["suggestion"]} for entry in sections}
    chosen = {"L1-AC1-stop": {"decision": "keep", "level": ""}, "L1-LT1-stop": {"decision": "keep", "level": "零"}}
    assert [entry["id"] for entry in step_order(sections, report, numbers, decisions, chosen)] == ["Q3", "Q6", "Q1", "Q7", "Q5", "Q2", "Q4"]
    sections[5]["rows"] = []
    # On the page: what the overview says and does first, and the first page's list numbered as the overview.
    assert _says("keep", "Q1", report) == "保留，等确认一个事实再动手（等 A1）" and _says("drop", "Q4", report) == "不保留"
    assert _first(report, "Q2").startswith("M2 Q2 做一次") and _first(report, "Q1") == "先问 A1（停产日谁还要用压缩空气？），再做 M1" and _first(report, "Q7") == "—"
    words = {entry["id"]: entry["conclusion"]["suggestion"] for entry in sections}
    lines = _steps(step_order(sections, report, numbers), report, words)
    assert lines[0].startswith("现在就动手：1 事Q2（M2") and lines[1].startswith("等确认一个事实再动手：3 事Q1（先问 A1") and len(lines) == 2


# The choice book and the formal report ----------------------------------------------------


def _fill(book: Path, target: Path, marks: dict[str, dict[str, str]]) -> str:
    """Write a person's marks into a copy of the choice book: id -> header -> value, on whichever sheet has the id."""

    workbook = openpyxl.load_workbook(book)
    for name in ("选择表", ROWS_SHEET, SHEET):
        sheet = workbook[name]
        head = [cell.value for cell in sheet[1]]
        for row in sheet.iter_rows(min_row=2):
            for header, value in marks.get(str(row[head.index(ID_HEADER)].value), {}).items():
                if header in head:
                    row[head.index(header)].value = value
    target.parent.mkdir(parents=True, exist_ok=True)
    workbook.save(target)
    return f"{target.parent.name}/{target.name}"


@pytest.mark.asyncio
async def test_a_person_chooses_before_the_formal_report(tmp_path: Path) -> None:
    seen: dict[str, Any] = {}

    async def choose(binding: Any, script: Both, source: str) -> None:
        site = SiteData(tmp_path, source)
        final = read_json(site.path("analysis/diagnosis-final.json"))
        base = load_base(site)
        numbers = Numbers(base, compose(site), read_json(site.path("analysis/diagnosis-findings.json"))["receipts"], load_register(site))
        model = choice_model(final, numbers)
        # Every difference once, with a suggestion; nothing in a person's column.
        assert sorted(row["id"] for row in model["rows"]) == sorted(numbers.rows) and all(row["suggestion"] for row in model["rows"])
        book = tmp_path / "Work/runs" / source / "energy-diagnosis" / CHOICE_BOOK
        sheets = openpyxl.load_workbook(book)
        assert sheets.sheetnames == ["怎么用", "选择表", ROWS_SHEET, SHEET, "现场核实", "人定规则"]
        for name in ("选择表", ROWS_SHEET):
            head, *lines = sheets[name].iter_rows(values_only=True)
            own = [head.index(header) for header in (CHOICE_HEADER, NOTE_HEADER, CONCLUSION_HEADER, LEVEL_HEADER) if header in head]
            assert all(line[place] in (None, "") for line in lines for place in own)
        assert sheets[ROWS_SHEET].max_row == len(model["rows"]) + 1
        assert "A1" in [line[0] for line in sheets["现场核实"].iter_rows(values_only=True)]
        register = [line[0] for line in sheets[SHEET].iter_rows(values_only=True)]
        assert register[1] == "AS-1" and register[2:] == ["未登记-1", "未登记-2", "未登记-3"]
        empty = _fill(book, tmp_path / "filled/empty.xlsx", {})
        calls = len(script.writer.seen)

        async def report(number: int, **files: str) -> tuple[str, dict[str, Any]]:
            run_id = (await binding.start(UUID(f"60000000-0000-4000-8000-0000000001{number:02d}"), "energy-diagnosis-report", {"source_run_id": source, **files}))["run_id"]
            run = binding.get_run(run_id)
            assert run["run"]["status"] == "completed", run["run"]
            return run_id, _values(binding, run_id)["report"]

        # Nothing chosen, or a part only: refused before anything is kept, saying where.
        rows = [row for row in model["rows"] if row["question"] == "Q1"]
        for number, marks in enumerate(({}, {rows[0]["id"]: {CHOICE_HEADER: "保留"}})):
            with pytest.raises(CapabilityRunInputError, match="没有人定过"):
                await report(10 + number, marks_file=_fill(book, tmp_path / f"filled/part{number}.xlsx", marks))
        assert read_choices(tmp_path / empty, model)["marks"] == {}
        with pytest.raises(SelectionError, match="核对码"):
            edited = openpyxl.load_workbook(book)
            edited["选择表"]["C2"].value = "abcdef"
            edited["选择表"]["Q2"].value = "保留"
            edited.save(tmp_path / "filled/edited.xlsx")
            read_choices(tmp_path / "filled/edited.xlsx", model)
        # What the program could not read back in the draft, as the draft's last check left it.
        said = {key: f"程序核对没过：{key} 这里的数在引用的编号里找不到" for key in ("Q1", "headline", "limits")}
        write_json(site.path("analysis/diagnosis-final.json"), {**final, "check": {**final["check"], "issues": [*final["check"]["issues"], *({"key": key, "problem": text.removeprefix("程序核对没过：")} for key, text in said.items())]}})
        # All as suggested: the draft's text as it is, and no model call; what the draft said beside it is said again.
        keep = {"Q1": {CHOICE_HEADER: "保留", NOTE_HEADER: "同意"}, "Q2": {CHOICE_HEADER: "保留", NOTE_HEADER: "同意"}}
        run_id, summary = await report(1, marks_file=_fill(book, tmp_path / "filled/keep.xlsx", keep))
        assert len(script.writer.seen) == calls and summary["counts"]["rewritten"] == 0 and summary["counts"]["as_drafted"] == 2
        page = (tmp_path / "Work/runs" / run_id / "energy-diagnosis/能效诊断报告.html").read_text(encoding="utf-8")
        body = final["report"]["sections"][0]["body"]
        assert "人定：保留" in page and "同意" in page and "{{" not in page and shown(body, numbers).split("〔")[0] in page
        assert all(text in page for text in said.values())
        # A rule a person wrote may decide instead of marks; its taking over a suggestion is named as the person's rule.
        (tmp_path / "filled/rules.yaml").write_text("rules:\n- when:\n  - {field: use, op: in, value: [carrier, other_view, support]}\n  decision: follow_suggestion\n", encoding="utf-8")
        _run_id, summary = await report(2, rules_file="filled/rules.yaml")
        assert summary["counts"]["unselected"] == 0 and len(script.writer.seen) == calls
        with pytest.raises(SelectionError, match="rules may only read program fields"):
            (tmp_path / "filled/bad.yaml").write_text("rules:\n- when:\n  - {field: title, op: eq, value: 灯}\n  decision: drop\n", encoding="utf-8")
            load_row_rules(tmp_path / "filled/bad.yaml")
        # Another reference for a kept main amount: that section is written again, once corrected, under the locked numbers.
        main = next(row for row in rows if row["use"] == "carrier")
        other = next(label for label in main["labels"] if label != main["level"])
        marks = {**keep, main["id"]: {LEVEL_HEADER: other}}
        run_id, summary = await report(3, marks_file=_fill(book, tmp_path / "filled/level.xlsx", marks))
        assert [request["key"] for request in script.writer.seen["rewrite-diagnosis-section"]] == ["rewrite-Q1"]
        asked = script.writer.seen["rewrite-diagnosis-section"][0]
        assert any(f"改为“{other}”" in reason for reason in asked["reasons"]) and asked["rows"][0]["handle"] == f"{{{{{main['id']}@{other}}}}}"
        back = script.writer.seen["rewrite-diagnosis-section--fix"][0]
        assert "没用人定的参照" in " ".join(problem["message"] for problem in back["problems"]) and [rule["id"] for rule in back["rules"]] == ["DR-REWRITE"]
        assert summary["counts"]["rewritten"] == 1 and summary["counts"]["rewrite_failed"] == 0
        formal = read_json(tmp_path / "Work/runs" / run_id / "energy/analysis/diagnosis-formal.json")
        assert formal["report"]["sections"][0]["rows"][0]["level"] == other and formal["report"]["sections"][0]["conclusion"]["text"] == "按人定的参照，这件事保留。"
        # The section written again was read back on its own and the first page is the program's: only what is printed as drafted keeps its note.
        page = (tmp_path / "Work/runs" / run_id / "energy-diagnosis/能效诊断报告.html").read_text(encoding="utf-8")
        assert [text in page for text in said.values()] == [False, False, True]
        # Not kept: the section goes, the differences and the reason stay in the list.
        run_id, summary = await report(4, marks_file=_fill(book, tmp_path / "filled/drop.xlsx", {"Q1": {CHOICE_HEADER: "不保留", NOTE_HEADER: "现场说要保压"}, "Q2": {CHOICE_HEADER: "不保留", NOTE_HEADER: "忽略"}}))
        page = (tmp_path / "Work/runs" / run_id / "energy-diagnosis/能效诊断报告.html").read_text(encoding="utf-8")
        assert "现场说要保压" in page and summary["counts"]["keep"] == 0 and summary["counts"]["rewritten"] == 0
        seen["final"], seen["model"] = final, model
        # A changed assumption: the section that stands on it is written again; the words are the person's.
        changed = {**keep, "AS-1": {CHANGE: "停的时候保压，按 3 kW 算"}}
        run_id, summary = await report(5, marks_file=_fill(book, tmp_path / "filled/assumption.xlsx", changed))
        asked = script.writer.seen["rewrite-diagnosis-section"][-1]
        assert any("AS-1 人改为" in reason for reason in asked["reasons"]) and asked["assumptions"][0]["rule"] == "停的时候保压，按 3 kW 算"
        # The changed register can be taken by a new run as it is: nothing is drafted then.
        register = register_from_book(tmp_path / "filled/assumption.xlsx")
        assert register["assumptions"][0]["by"] == "person" and register["assumptions"][0]["rule"] == "停的时候保压，按 3 kW 算" and len(register["unregistered"]) == 3
        drafted = len(script.writer.seen["plan-diagnosis-combined"])
        again = (await binding.start(UUID("60000000-0000-4000-8000-000000000200"), "energy-diagnosis", {"source_run_id": source_of(source), "mode": "questions", "max_asks": 0, "assumptions_file": "filled/assumption.xlsx"}))["run_id"]
        assert binding.get_run(again)["run"]["status"] == "completed", binding.get_run(again)["run"]
        assert len(script.writer.seen["plan-diagnosis-combined"]) == drafted
        assert script.writer.seen["plan-diagnosis"][-1]["register"]["assumptions"][0]["rule"] == "停的时候保压，按 3 kW 算"
        assert script.writer.seen["investigate-question"][-1]["context"]["register"]["assumptions"][0]["rule"] == "停的时候保压，按 3 kW 算"

    def source_of(run_id: str) -> str:
        del run_id
        return next(path.name for path in sorted((tmp_path / "Work/runs").iterdir()) if path.name.startswith("energy-candidates-"))

    await _run(tmp_path, "questions", after=choose)
    # A line of one difference goes before its group, a group before its question, all of them before a rule.
    model = seen["model"]
    rows = [row for row in model["rows"] if row["question"] == "Q1"]
    mark = {"note": "", "level": "", "conclusion": ""}
    marks = {"Q1": {**mark, "decision": "keep"}, rows[-1]["group"]: {**mark, "decision": "needs_data"}, rows[-1]["id"]: {**mark, "decision": "drop"}}
    chosen = {entry["row"]: entry for entry in select_rows(model, {"marks": marks}, None)["rows"]}
    assert chosen[rows[-1]["id"]]["decision"] == "drop" and chosen[rows[-1]["id"]]["by"] == "person" and chosen[rows[0]["id"]]["decision"] == "keep"
    # A question kept keeps its main line only: what the text set apart as necessary or as a metering matter wants its own mark.
    apart = {**model, "rows": [{**row, "use": "explained"} if row["id"] == rows[-1]["id"] else row for row in model["rows"]]}
    assert select_rows(apart, {"marks": {"Q1": {**mark, "decision": "keep"}, "Q2": {**mark, "decision": "keep"}}}, None)["unchosen"] == [rows[-1]["id"]]
    shutil.rmtree(tmp_path / "Work", ignore_errors=True)


def test_a_filter_that_finds_nothing_says_where_the_value_is() -> None:
    import pandas as pd

    from manyselves.capabilities.energy_efficiency.domain.desk import RecordFilter, _no_match

    frame = pd.DataFrame({"机台": ["M1", "M2", "M2"], "状态": ["停机", "运行", "停机"], "备注": ["", "M3 换模", None]})
    lines = _no_match(frame, [RecordFilter(column="状态", op="eq", value="M2"), RecordFilter(column="机台", op="eq", value="M1")])
    assert lines[0]["单独满足的行"] == 0 and lines[0]["这个值出现在别的列"] == [{"列": "机台", "行数": 2}]
    assert [entry["值"] for entry in lines[0]["本列常见的值"]] == ["停机", "运行"] and "出现在 机台（2 行）" in lines[0]["说明"]
    assert lines[1]["单独满足的行"] == 1 and "本列常见的值" not in lines[1]
    missing = _no_match(frame, [RecordFilter(column="状态", op="contains", value="检修")])
    assert missing[0]["这个值出现在别的列"] == [] and "别的列里也没有这个值" in missing[0]["说明"]


# --- Phase 3 unit tests: compact_receipt helpers and uncited-receipt stubs ---

def test_compact_receipt_prunes_empty_step_keys() -> None:
    from manyselves.capabilities.energy_efficiency.domain.diagnosis import compact_receipt

    receipt = {
        "tool": "energy-compute-chain",
        "request": {
            "steps": [
                {"id": "s1", "op": "meter", "why": "", "use": {}, "params": {}},
                {"id": "s2", "op": "OP007", "why": "baseline", "use": {"series": "s1"}, "params": {}},
            ]
        },
    }
    result = compact_receipt(receipt)
    s1 = result["request"]["steps"][0]
    assert "why" not in s1
    assert "use" not in s1
    assert "params" not in s1
    s2 = result["request"]["steps"][1]
    assert s2["why"] == "baseline"
    assert "use" in s2
    assert "params" not in s2


def test_compact_receipt_preserves_not_totalled_in_results() -> None:
    from manyselves.capabilities.energy_efficiency.domain.diagnosis import compact_receipt

    receipt = {
        "tool": "energy-compute-chain",
        "request": {},
        "results": {
            "s1": {"rows": [{"机台": "A", "kWh": 100}], "not_totalled": ["A"], "unit": "kWh"},
        },
    }
    original_not_totalled = receipt["results"]["s1"]["not_totalled"]
    result = compact_receipt(receipt)
    assert result["results"]["s1"]["not_totalled"] == ["A"]
    assert result["results"]["s1"]["unit"] == "kWh"
    # Input must not be mutated.
    assert receipt["results"]["s1"]["not_totalled"] is original_not_totalled


def test_compact_receipt_preserves_not_totalled_in_chain_results() -> None:
    from manyselves.capabilities.energy_efficiency.domain.diagnosis import compact_receipt

    receipt = {
        "tool": "energy-compute-chain",
        "request": {"chains": [{"steps": [{"id": "s1", "op": "meter"}]}]},
        "chains": [
            {
                "purpose": "test",
                "results": {"s1": {"rows": [{"x": 1}], "not_totalled": ["x"]}},
            }
        ],
    }
    result = compact_receipt(receipt)
    assert result["chains"][0]["results"]["s1"]["not_totalled"] == ["x"]


def test_uncited_receipt_stub_marks_uncited_and_counts_rows() -> None:
    from manyselves.capabilities.energy_efficiency.domain.diagnosis import _uncited_receipt_stub

    item = {
        "tool": "energy-meter-reading",
        "state_label": "运行",
        "purpose": "baseline",
        "why": "check baseline",
        "rows": [{"t": "2026-01-01", "kwh": 100, "hours_with_data": 24}] * 5,
    }
    stub = _uncited_receipt_stub(item)
    assert stub["uncited"] is True
    assert stub["rows_count"] == 5
    assert "rows" not in stub
    assert stub["tool"] == "energy-meter-reading"
    assert stub["why"] == "check baseline"


def test_cited_in_finding_extracts_qn_rn_names() -> None:
    from manyselves.capabilities.energy_efficiency.domain.diagnosis import _cited_in_finding

    finding = {"evidence": "see Q1-R2 and Q3-R1 for details", "other": "Q2-R5"}
    names = _cited_in_finding(finding)
    assert names == {"Q1-R2", "Q3-R1", "Q2-R5"}


def test_cited_in_finding_returns_empty_for_no_citations() -> None:
    from manyselves.capabilities.energy_efficiency.domain.diagnosis import _cited_in_finding

    assert _cited_in_finding({"evidence": "no receipts here"}) == set()


def test_trim_receipt_for_writer_returns_unchanged_when_small() -> None:
    from manyselves.capabilities.energy_efficiency.domain.diagnosis import trim_receipt_for_writer

    small = {"tool": "meter", "total_kwh": 100.0, "rows": list(range(5))}
    assert trim_receipt_for_writer(small) is small


def test_trim_receipt_for_writer_truncates_long_rows() -> None:
    from manyselves.capabilities.energy_efficiency.domain.diagnosis import trim_receipt_for_writer

    rows = [{"t": f"2026-01-{i:02d}", "kwh": float(i)} for i in range(1, 61)]
    receipt = {"tool": "meter", "purpose": "日度用电", "total_kwh": 1830.0, "rows": rows, "rows_are": ["时间", "kWh"]}
    result = trim_receipt_for_writer(receipt, max_rows=12, max_chars=1000)
    assert len(result["rows"]) == 12
    assert result["rows_omitted"] == 48
    assert result["rows"][0] == rows[0]
    assert result["rows"][-1] == rows[-1]
    assert result["total_kwh"] == 1830.0


def test_trim_receipt_for_writer_does_not_mutate_input() -> None:
    from manyselves.capabilities.energy_efficiency.domain.diagnosis import trim_receipt_for_writer

    rows = [{"kwh": float(i)} for i in range(50)]
    receipt = {"tool": "meter", "rows": rows}
    trim_receipt_for_writer(receipt, max_rows=4, max_chars=1)
    assert len(receipt["rows"]) == 50


def test_trim_receipt_for_writer_truncates_results_rows() -> None:
    from manyselves.capabilities.energy_efficiency.domain.diagnosis import trim_receipt_for_writer

    rows = [{"kwh": float(i)} for i in range(30)]
    receipt = {"tool": "chain", "results": {"step1": {"rows": rows, "total": 99.0}}}
    result = trim_receipt_for_writer(receipt, max_rows=4, max_chars=200)
    assert len(result["results"]["step1"]["rows"]) == 4
    assert result["results"]["step1"]["rows_omitted"] == 26
    assert result["results"]["step1"]["total"] == 99.0


def test_dx_sections_check_flags_missing_question() -> None:
    from manyselves.capabilities.energy_efficiency.domain.diagnosis import _dx_sections_issues

    class _FakeSection:
        def __init__(self, id_: str):
            self.id = id_

    class _FakeReport:
        sections = [_FakeSection("Q1")]

    request = {"kind": "questions", "questions": [{"id": "Q1"}, {"id": "Q2"}], "leftovers": []}
    issues = _dx_sections_issues(_FakeReport(), request)  # type: ignore[arg-type]
    assert len(issues) == 1
    assert issues[0]["key"] == "DX-SECTIONS"
    assert "Q2" in issues[0]["problem"]


def test_dx_sections_check_passes_when_all_covered() -> None:
    from manyselves.capabilities.energy_efficiency.domain.diagnosis import _dx_sections_issues

    class _FakeSection:
        def __init__(self, id_: str):
            self.id = id_

    class _FakeReport:
        sections = [_FakeSection("Q1"), _FakeSection("Q2")]

    request = {"kind": "questions", "questions": [{"id": "Q1"}, {"id": "Q2"}], "leftovers": []}
    assert _dx_sections_issues(_FakeReport(), request) == []  # type: ignore[arg-type]


def test_dx_sections_check_accepts_leftover_questions() -> None:
    from manyselves.capabilities.energy_efficiency.domain.diagnosis import _dx_sections_issues

    class _FakeSection:
        def __init__(self, id_: str):
            self.id = id_

    class _FakeReport:
        sections = [_FakeSection("Q1")]

    request = {"kind": "questions", "questions": [{"id": "Q1"}, {"id": "Q2"}], "leftovers": ["Q2"]}
    assert _dx_sections_issues(_FakeReport(), request) == []  # type: ignore[arg-type]


def test_dx_sections_issues_with_dict_leftovers_no_typeerror() -> None:
    """Structured dict leftovers must not crash with TypeError and missing questions must still be flagged."""
    from manyselves.capabilities.energy_efficiency.domain.diagnosis import _dx_sections_issues

    class _FakeSection:
        def __init__(self, id_: str):
            self.id = id_

    class _FakeReport:
        sections = [_FakeSection("Q1")]

    request = {
        "kind": "questions",
        "questions": [{"id": "Q1"}, {"id": "Q2"}],
        "leftovers": [{"row": "R1", "reason": "minor"}],
    }
    issues = _dx_sections_issues(_FakeReport(), request)  # type: ignore[arg-type]
    assert len(issues) == 1
    assert issues[0]["key"] == "DX-SECTIONS"
    assert "Q2" in issues[0]["problem"]


def test_dx_sections_accepts_merged_question_when_rows_covered() -> None:
    """Q2 merged into Q1 section: not flagged when all Q2 rows appear in Q1 section rows."""
    from manyselves.capabilities.energy_efficiency.domain.diagnosis import _dx_sections_issues

    draft = {
        "sections": [
            {
                "id": "Q1",
                "rows": [
                    {"row": "R1", "use": "explained", "why": ""},
                    {"row": "R2", "use": "explained", "why": ""},
                ],
            }
        ],
        "leftovers": [],
    }
    request = {
        "kind": "questions",
        "questions": [
            {"id": "Q1", "rows": ["R1"], "clues": []},
            {"id": "Q2", "rows": ["R2"], "clues": []},
        ],
        "leftovers": [],
    }
    assert _dx_sections_issues(draft, request) == []


def test_dx_sections_flags_question_with_uncovered_rows() -> None:
    """Q2 with rows absent from every section and leftover IS flagged with DX-SECTIONS."""
    from manyselves.capabilities.energy_efficiency.domain.diagnosis import _dx_sections_issues

    draft = {
        "sections": [{"id": "Q1", "rows": [{"row": "R1", "use": "explained", "why": ""}]}],
        "leftovers": [],
    }
    request = {
        "kind": "questions",
        "questions": [
            {"id": "Q1", "rows": ["R1"], "clues": []},
            {"id": "Q2", "rows": ["R3"], "clues": []},
        ],
        "leftovers": [],
    }
    issues = _dx_sections_issues(draft, request)
    assert len(issues) == 1
    assert issues[0]["key"] == "DX-SECTIONS"
    assert "Q2" in issues[0]["problem"]


def test_diagnosis_check_handles_unwrapped_write_request() -> None:
    """When written IS the request dict directly (no nested 'request' key), extraction yields it and DX-SECTIONS fires."""
    from manyselves.capabilities.energy_efficiency.domain.diagnosis import _dx_sections_issues

    written = {
        "key": "WRITE",
        "kind": "questions",
        "questions": [
            {"id": "Q1", "rows": ["R1"], "clues": []},
            {"id": "Q2", "rows": ["R2"], "clues": []},
        ],
        "leftovers": [],
    }
    request = written.get("request") if isinstance(written, dict) and isinstance(written.get("request"), dict) else (written if isinstance(written, dict) else {})
    draft = {
        "sections": [{"id": "Q1", "rows": [{"row": "R1", "use": "explained", "why": ""}]}],
        "leftovers": [],
    }
    issues = _dx_sections_issues(draft, request)
    assert len(issues) == 1
    assert issues[0]["key"] == "DX-SECTIONS"
    assert "Q2" in issues[0]["problem"]


def test_trim_receipt_enforces_max_chars_with_truncated_flag() -> None:
    """trim_receipt_for_writer must return a result whose JSON length <= max_chars with truncated=True on fallback."""
    import json

    from manyselves.capabilities.energy_efficiency.domain.diagnosis import trim_receipt_for_writer

    max_chars = 400
    receipt = {
        "tool": "energy_meter",
        "purpose": "monthly audit",
        "state_label": "done",
        "rows": [{"id": f"row_{i}", "value": "x" * 150, "extra": "y" * 150} for i in range(12)],
        "diagnostics": {"detail": "d" * 500},
        "request": {"payload": "p" * 500},
    }
    result = trim_receipt_for_writer(receipt, max_chars=max_chars)
    serialized = json.dumps(result, ensure_ascii=False)
    assert len(serialized) <= max_chars, f"Expected <= {max_chars} chars, got {len(serialized)}"
    assert result.get("truncated") is True


class _DiagnosisFakeSite:
    run_id = "test-run"

    def __init__(self, notes: dict[str, Any] | None = None) -> None:
        self.notes = notes or {}
        self.saved: dict[str, Any] = {}

    def note(self, name: str) -> Any:
        return self.notes.get(name)

    def save_json(self, name: str, value: Any) -> None:
        self.saved[name] = value


def _minimal_section(qid: str, body: str | None = None) -> dict[str, Any]:
    return {
        "id": qid,
        "title": f"现象 {qid}",
        "state": "undecided",
        "conclusion": None,
        "body": body or f"正文 {qid}。",
        "rows": [],
        "claims": [],
    }


def test_section_ids_follow_reworded_synthesis_and_drop_excess_asks() -> None:
    asks = [{"id": "A1", "question": "周末谁值班？", "role": ""},
            {"id": "A2", "question": "夜间空调是否蓄冷？", "record": "运行日志", "role": ""}]
    actions = [{"id": "M1", "do": "安排夜间蓄冷试验", "hands": "空调冷机"},
               {"id": "M2", "do": "检查水阀"}, {"id": "M3", "do": "核实记录"}]
    section = _minimal_section("Q1", "先做 M1/M2，等 A1 答复。核对（A1）(A1)后看 A1/A2（后续措施）〔A1〕。")
    section["conclusion"] = _conclusion("L1-AC1-stop", text="再做 M3（A2）。")
    draft = {"key": "write-Q1", "section": section, "asks": asks, "actions": actions}
    synth = {"key": "SYNTH", "headline": "先试验。",
             "asks": [dict(asks[0], id="A7", questions=["Q2"]),
                      dict(asks[1], id="A8", question="晚上蓄冷吗", questions=["Q1"])],
             "actions": [{"id": "M9", "do": actions[0]["do"], "questions": ["Q2"]},
                         {"id": "M13", "do": "检查 水阀。", "questions": ["Q1"]},
                         {"id": "M11", "do": "查看台账", "questions": ["Q1"]},
                         {"id": "M12", "do": "安排蓄冷测试", "hands": "空调冷机", "questions": ["Q1"]}]}
    report = assemble_step(_DiagnosisFakeSite(), {"questions": [{"id": "Q1"}]}, {"write-Q1": draft}, {}, synth)
    result = report["sections"][0]
    assert result["body"] == "先做 M12/M13，等待后续补问结果。核对后看 A8（后续措施）〔A1〕。"
    assert result["conclusion"]["text"] == "再做 M11（A8）。"
    result["body"] += "改 M9，电表 M123。"
    result["conclusion"]["against"] = "问 A7 或 A5。"
    numbers = _numbers(register=REGISTER)
    numbers.base["parameters"] = {"P13": 0.5}
    numbers.ledger = SimpleNamespace(difference_by_id={})
    _, hints = check_report(report, numbers)
    messages = [h["problem"] for h in hints if h["key"] == "Q1" and "核对编号" in h["problem"]]
    assert len(messages) == 3 and all(any(key in msg for msg in messages) for key in ("M9", "A7", "A5"))


def test_unregistered_premise_requires_low_confidence(monkeypatch: pytest.MonkeyPatch) -> None:
    from manyselves.capabilities.energy_efficiency.domain import diagnosis

    monkeypatch.setattr(diagnosis, "numbers_of", lambda *_: _numbers(register=REGISTER))
    conclusion = _conclusion("L1-AC1-stop", unregistered=["最低开机时间"])
    draft = {"section": {**_minimal_section("Q1"), "conclusion": conclusion}}
    assert any("unregistered" in s for s in diagnosis.section_draft_issues(_DiagnosisFakeSite(), draft, {}))
    conclusion["confidence"] = "low"
    assert not diagnosis.section_draft_issues(_DiagnosisFakeSite(), draft, {})


@pytest.mark.parametrize("registered", [False, True])
def test_first_page_pairs_each_meter_with_its_change_date(registered: bool) -> None:
    text = "E05/E02单耗8-17、9-08台阶过随机对照"
    assert dates_in(text, "2026-07-01", "2026-09-15") == ["2026-08-17", "2026-09-08"]
    assert not dates_in("8-17台设备", "2026-07-01", "2026-09-15")
    grid = SimpleNamespace(day_keys=["2026-08-16", "2026-08-17", "2026-09-07", "2026-09-08"],
                           index={"E05": 0, "E02": 1}, full_days=lambda _: [True] * 4,
                           meter_daily=lambda _: [10, 20, 30, 40])
    base = {"period": {"first_day": "2026-07-01", "last_day": "2026-09-15"},
            "meters": [{"meter": m} for m in grid.index],
            "differences": [{"id": "L-" + m, "meter": m} for m in grid.index]}
    receipts = {name: {"tool": REGISTERED_TOOL, "request": {"row": "L-" + meter, "test": {"type": "change_at_date", "date": day}}}
                for name, meter, day in (("Q4-R6", "E05", "2026-08-17"), ("Q4-R7", "E02", "2026-09-08"))}
    numbers = Numbers(base, SimpleNamespace(grid=grid, params=SimpleNamespace(value=lambda _: 7)), receipts)
    headline = "两次台阶〔Q4-R7〕〔Q4-R6〕" if registered else text + "〔E05、E02〕"
    lines = first_page_notes(headline, {}, numbers)[0]
    assert {line for line in lines if "整块表" in line} == {
        "程序取的数：E05，整块表每天 kWh（没除以产量）：08-17 当天 20.0，前 1 天平均 10.0（10.0–10.0），这天起 3 天平均 30.0（20.0–40.0）",
        "程序取的数：E02，整块表每天 kWh（没除以产量）：09-08 当天 40.0，前 3 天平均 20.0（10.0–30.0），这天起 1 天平均 40.0（40.0–40.0）",
    }


def test_day_regex_zero_padded_台阶_vs_equipment_count() -> None:
    # Zero-padded day: "9-08台阶" is unambiguously a date even though 台 follows
    assert dates_in("9-08台阶", "2026-07-01", "2026-09-15") == ["2026-09-08"]
    assert dates_in("10-05台", "2026-10-01", "2026-10-31") == ["2026-10-05"]
    # Non-padded day: "3-5台设备" is equipment count, not a date
    assert dates_in("3-5台设备", "2026-07-01", "2026-09-15") == []
    assert dates_in("8-17台设备", "2026-07-01", "2026-09-15") == []


def test_tariff_demand_sheet_field(tmp_path: Path) -> None:
    from manyselves.capabilities.energy_efficiency.domain.diagnosis_base import _tariff
    import openpyxl as _xl

    file = tmp_path / "tariff.xlsx"
    book = _xl.Workbook()
    sheet = book.create_sheet("需量计费")
    sheet.append(["计费方式", "需量单价"])
    sheet.append(["最大需量", 32])
    book.save(file)
    # Without demand_sheet: "基本电费" sheet missing → no demand_charge
    site = SimpleNamespace(inputs=tmp_path, path=tmp_path.joinpath,
                           manifest=SimpleNamespace(tariff=SimpleNamespace(file=file.name, plan="T1", demand_sheet=None)))
    assert _tariff(site) is None or not _tariff(site).get("demand_charge")
    # With demand_sheet pointing to the correct sheet
    site2 = SimpleNamespace(inputs=tmp_path, path=tmp_path.joinpath,
                            manifest=SimpleNamespace(tariff=SimpleNamespace(file=file.name, plan="T1", demand_sheet="需量计费")))
    tariff2 = _tariff(site2)
    assert tariff2 is not None and tariff2["demand_charge"] == [{"计费方式": "最大需量", "需量单价": 32}]


def test_knowledge_md_project_and_global(tmp_path: Path) -> None:
    from manyselves.capabilities.energy_efficiency.domain.knowledge_md import NOTE
    from manyselves.capabilities.energy_efficiency.tools import _kb_probe
    from manyselves.runtime.durable import ToolContext

    project = tmp_path / "Knowledge" / "sub"
    shared = tmp_path / "shared" / "nested"
    project.mkdir(parents=True)
    shared.mkdir(parents=True)
    (project / "project.md").write_text("# 供需\n本项目\n## 长节\n" + "甲" * 360_000, encoding="utf-8-sig")
    (shared / "common.md").write_text("# 供需\n全局\n## 调节\n负荷变化", encoding="utf-8")
    tool = _kb_probe()
    ctx = ToolContext(tmp_path, tmp_path, "run", "", knowledge_root=shared.parent)
    toc = tool.fn({"mode": "toc"}, ctx)
    assert [item["heading"] for item in toc["entries"]] == ["供需", "长节", "供需", "调节"]
    section = tool.fn({"mode": "section", "query": "供需"}, ctx)
    assert section["body"] == "本项目"
    long = tool.fn({"mode": "section", "query": "长节"}, ctx)
    assert len(long["body"]) <= 6000 and "截断" in long["body"]
    other = SimpleNamespace(workspace=tmp_path, global_knowledge_root=shared.parent)
    search = tool.fn({"mode": "search", "query": "负荷"}, other)
    assert search["results"] == [{"file": "common.md", "heading": "调节", "excerpt": "负荷变化"}]
    miss = tool.fn({"mode": "section", "query": "KB-5"}, ctx)
    assert "error" in miss and all(value["note"] == NOTE for value in (toc, section, long, search, miss))


def test_knowledge_md_lookup_yaml_fallback() -> None:
    from manyselves.capabilities.energy_efficiency.domain.knowledge_md import KnowledgeLookup, lookup_knowledge

    result = lookup_knowledge(KnowledgeLookup(mode="toc"))
    assert result["mode"] == "toc"
    assert result["entries"]
    assert result["entries"][0]["topic"] == KB["topic"]

    result2 = lookup_knowledge(KnowledgeLookup(mode="search", query="需量"))
    assert result2["mode"] == "search"
    assert "results" in result2

    result3 = lookup_knowledge(KnowledgeLookup(mode="section", query="KB-5"))
    assert result3["mode"] == "section" and result3["entries"]
    assert all("仅为参考底线" in value["note"] for value in (result, result2, result3))


def test_demand_charge_and_monthly_peak_sources(tmp_path: Path) -> None:
    from manyselves.capabilities.energy_efficiency.domain.diagnosis_base import _peak_demand, _tariff, scoped_base_context
    from manyselves.capabilities.energy_efficiency.domain.diagnosis_page import source_text
    from manyselves.capabilities.energy_efficiency.domain.handles import Foundation

    file = tmp_path / "tariff.xlsx"
    site = SimpleNamespace(inputs=tmp_path, path=tmp_path.joinpath,
                           manifest=SimpleNamespace(tariff=SimpleNamespace(file=file.name, plan="T1")))
    assert _tariff(site) is None
    file.write_bytes(b"broken")
    assert _tariff(site) is None
    book = openpyxl.Workbook()
    sheet = book.create_sheet("基本电费")
    sheet.append(["计费方式", "需量单价", "备注"])
    sheet.append([None, None, None])
    sheet.append([" 实际最大需量 ", 28, None])
    book.save(file)
    tariff = _tariff(site)
    assert tariff["demand_charge"] == [{"计费方式": "实际最大需量", "需量单价": 28}]
    row = {"id": "PK1", "month": "2026-08", "max_kw": 123.4, "at": "2026-08-17 06:00", "top_meters": [["E05", 74, 0.6]]}
    foundation = Foundation({"PK": {"key_columns": ["month"], "rows": [row]}})
    peak = _peak_demand(foundation, tariff["demand_charge"])
    assert "15 分钟" in peak["note"] and "关口" in peak["limits"] and "户号" in peak["limits"]
    assert _peak_demand(Foundation({}), None) is None
    base = {**_numbers().base, "tariff": tariff, "peak_demand": peak}
    numbers = Numbers(base, None)
    assert {123.4, 74} <= numbers.pool("PEAK_DEMAND") and 28 in numbers.pool("TARIFF")
    assert "123.4 kW" in source_text("PEAK_DEMAND", numbers)
    for options in ({}, {"for_review": True}, {"for_writer": True}):
        assert scoped_base_context(base, set(), set(), {}, **options)["peak_demand"] == peak


def test_sharded_write_synth_and_assemble() -> None:
    from manyselves.capabilities.energy_efficiency.domain.diagnosis import OPTIONS_FILE

    site = _DiagnosisFakeSite({OPTIONS_FILE: {"max_asks": 4}})
    plan = {"questions": [{"key": f"ask-Q{i}", "question": {"id": f"Q{i}", "question": f"问题 {i}", "rows": [f"D{i}"], "clues": []}} for i in range(1, 5)], "unplaced": [], "unplaced_clues": [], "leftovers": []}
    findings = {f"ask-Q{i}": {"finding": {"question": f"Q{i}", "state": "undecided", "answer": f"Q{i} 调查结论。", "rows": [{"row": f"D{i}", "use": "carrier"}]}, "receipts": {}} for i in range(1, 5)}
    written = write_step(site, plan, findings, {})
    assert written["sharded"] is True
    assert [item["key"] for item in written["section_requests"]] == [f"write-Q{i}" for i in range(1, 5)]
    sections = {f"write-Q{i}": {"key": f"write-Q{i}", "section": {**_minimal_section("Q99" if i == 1 else f"Q{i}"), "rows": [{"row": f"D{i}", "use": "carrier"}]}} for i in (1, 3, 4)}
    synth_request = synth_request_step(site, written, sections, {"write-Q2": "writer failed"})
    assert [item["id"] for item in synth_request["request"]["sections"]] == ["Q1", "Q2", "Q3", "Q4"]
    assert synth_request["request"]["sections"][1].get("fallback") is True
    assert "write-Q2" in synth_request["request"]["failed_sections"]
    synthesis = {"key": "SYNTH", "headline": "先处理已确认的问题。", "limits": "本次不能判断 Q2。", "asks": [], "actions": [], "leftovers": []}
    report = assemble_step(site, written, sections, {"write-Q2": "writer failed"}, synthesis)
    assert [section["id"] for section in report["sections"]] == ["Q1", "Q2", "Q3", "Q4"]
    assert "Q2 调查结论" in report["sections"][1]["body"]
    assert not _dx_sections_issues(report, written["request"])


def test_plan_references_do_not_move_rows(monkeypatch: pytest.MonkeyPatch) -> None:
    from manyselves.capabilities.energy_efficiency.domain import diagnosis

    base = {"differences": [{"id": f"D{i}", "meter": f"M{i}"} for i in range(1, 4)],
            "meter_relations": "未核实上下级关系",
            "objects": [{"id": "O3", "meter": "M3"}], "facts": [{"id": "F3", "meter": "M3"}],
            "triggers": [{"id": "T3", "meters": ["M3"]}]}
    monkeypatch.setattr(diagnosis, "load_base", lambda _: base)
    plan = diagnosis.plan_step(_DiagnosisFakeSite(), {"key": "PLAN", "questions": [
        {"id": "Q1", "question": "能否比较？", "rows": ["D1"], "context": ["D2", "O3", "F3", "T3"]},
        {"id": "Q2", "question": "其余差额如何解释？", "rows": ["D2", "D3"]}]})
    first, second = plan["questions"]
    assert first["question"]["rows"] == ["D1"] and second["question"]["rows"] == ["D2", "D3"]
    assert [entry["id"] for entry in first["context"]["differences"]] == ["D1", "D2"]
    for field in ("objects", "facts", "triggers", "meter_relations"):
        assert first["context"][field] == base[field]


def test_writer_shares_one_snapshot_but_keeps_question_contexts_independent(monkeypatch: pytest.MonkeyPatch) -> None:
    import manyselves.capabilities.energy_efficiency.domain.diagnosis as diagnosis

    site = _DiagnosisFakeSite()
    reads = []

    def load_base(_site):
        reads.append(len(reads) + 1)
        return {"site": {"version": reads[-1]}, "differences": [{"id": f"D{i}", "meter": f"M{i}"} for i in range(1, 5)]}

    monkeypatch.setattr(diagnosis, "load_base", load_base)
    plan = {
        "questions": [{"question": {"id": f"Q{i}", "question": f"问题{i}", "rows": [f"D{i}"]}} for i in range(1, 5)],
        "unplaced": [],
        "leftovers": [],
    }
    for version in (1, 2):
        parts = write_step(site, plan, {}, {})["section_requests"]
        assert len(parts) == 4
        assert len(reads) == version
        assert [[row["id"] for row in item["context"]["differences"]] for item in parts] == [[f"D{i}"] for i in range(1, 5)]
        parts[0]["context"]["site"]["version"] = -1
        assert parts[1]["context"]["site"]["version"] == version


def test_sharded_review_remaps_receipts_and_renumbers_n_claims(monkeypatch: pytest.MonkeyPatch) -> None:
    import manyselves.capabilities.energy_efficiency.domain.diagnosis as diagnosis

    site = _DiagnosisFakeSite()
    report = {"key": "WRITE", "headline": "首页依据〔R1〕。", "limits": "限制〔R2〕。", "sections": [_minimal_section(f"Q{i}", f"正文 Q{i}〔R{i}〕。") for i in range(1, 5)], "asks": [], "actions": [], "leftovers": []}
    monkeypatch.setattr(diagnosis, "_receipts", lambda _site: {f"R{i}": {"receipt": f"R{i}"} for i in range(1, 5)})
    monkeypatch.setattr(diagnosis, "numbers_of", lambda _site, _receipts: object())
    monkeypatch.setattr(diagnosis, "check_report", lambda *_args: ([], [{"key": "Q1", "problem": "local"}, {"key": "global", "problem": "global"}]))
    monkeypatch.setattr(diagnosis, "first_page_claims", lambda *_args: [{"id": "F1", "section": "headline", "quote": "首页依据〔R1〕。", "kind": "first_page", "cites": ["R1"]}])
    monkeypatch.setattr(diagnosis, "number_claims", lambda _report: [{"id": "C1", "section": "Q4", "quote": "正文 Q4〔R4〕。", "kind": "cause", "cites": ["R4"]}])
    monkeypatch.setattr(diagnosis, "evidence_check", lambda *_args: {"state": "undecided"})
    monkeypatch.setattr(diagnosis, "state_text", lambda *_args: "undecided")
    monkeypatch.setattr(diagnosis, "cites_of", lambda text: [f"R{i}" for i in range(1, 5) if f"R{i}" in text])
    assert len(check_step(site, report)["review_requests"]) == 1
    report["sections"].append(_minimal_section("Q5"))
    checked = check_step(site, report)
    assert checked["sharded"] is False
    assert len(checked["review_requests"]) == 1
    (global_review,) = checked["review_requests"]
    assert global_review["key"] == "ask-review-global"
    assert [item["section"] for item in global_review["text"]] == ["headline", "limits", "Q1", "Q2", "Q3", "Q4", "Q5"]
    assert {claim["id"] for claim in global_review["claims"]} == {"F1", "C1"}
    assert {hint["key"] for hint in global_review["hints"]} == {"Q1", "global"}
    reviews = {
        "ask-review-global": {"key": "ask-review-global", "verdicts": [{"id": "N1", "section": "headline", "quote": "keep R1", "verdict": "wrong", "why": "R1"}]},
        "ask-review-10": {"key": "ask-review-10", "verdicts": [{"id": "N1", "section": "Q4", "quote": "keep R1", "verdict": "wrong", "why": "R1"}], "missing": []},
        "ask-review-2": {"key": "ask-review-2", "verdicts": [{"id": "N1", "section": "Q1", "quote": "keep R1", "verdict": "wrong", "why": "R1"}], "missing": []},
    }
    read = {key: [{"receipt": "R1", "quote": "verbatim R1", "id": "R1", "quota": {}}] for key in reviews}
    fixed = fix_step(site, {"issues": [], "claims": checked["claims"]}, report, reviews, {}, read)
    assert list(fixed["reader_receipts"]) == ["V-R1", "V-R2", "V-R3"]
    assert [(v["section"], v["why"]) for v in fixed["review"]["verdicts"]] == [("headline", "V-R1"), ("Q1", "V-R2"), ("Q4", "V-R3")]
    assert [item["id"] for item in fixed["review"]["verdicts"]] == ["N1", "N2", "N3"]
    assert all(item["quote"] == "keep R1" for item in fixed["review"]["verdicts"])
    assert all(fixed["reader_receipts"][key]["quote"] == "verbatim R1" and fixed["reader_receipts"][key]["id"] == "R1" for key in ("V-R1", "V-R2"))


def test_sharded_fix_and_settle_merges_multiple_patches(monkeypatch: pytest.MonkeyPatch) -> None:
    import manyselves.capabilities.energy_efficiency.domain.diagnosis as diagnosis
    import manyselves.capabilities.energy_efficiency.domain.diagnosis_choice as diagnosis_choice
    import manyselves.capabilities.energy_efficiency.domain.diagnosis_page as diagnosis_page

    site = _DiagnosisFakeSite({diagnosis.OPTIONS_FILE: {"max_asks": 4}, diagnosis.FINDINGS_FILE: {"findings": [], "receipts": {}, "errors": {}}})
    draft = {"key": "WRITE", "headline": "旧首页。", "limits": "", "sections": [_minimal_section(f"Q{i}") for i in range(1, 4)], "asks": [], "actions": [], "leftovers": []}
    check = {"issues": [{"key": f"Q{i}", "problem": f"Q{i} broken"} for i in range(1, 4)] + [{"key": "headline", "problem": "headline broken"}], "claims": []}
    assert diagnosis.FIX_SHARD_SIZE == 3
    monkeypatch.setattr(diagnosis, "FIX_SHARD_SIZE", 2)
    fixed = fix_step(site, check, draft, {}, {}, {})
    assert [request["key"] for request in fixed["requests"]] == ["FIX-S1", "FIX-S2", "FIX-G"]
    assert all(request["key"] != "FIX-S3" for request in fixed["requests"])
    assert fixed["requests"][-1]["draft"]["leftovers"] == []
    captured: dict[str, Any] = {}
    numbers = _numbers()
    numbers.meters.update({"A2": {}, "M1": {}})
    monkeypatch.setattr(diagnosis, "numbers_of", lambda *_args: numbers)
    monkeypatch.setattr(diagnosis, "_receipts", lambda _site: {})
    draft["asks"] = [{"id": "A1", "question": "需补问吗", "role": ""}]
    monkeypatch.setattr(diagnosis, "settle_asks", lambda report, _numbers, _limit: ([], report["asks"]))
    monkeypatch.setattr(diagnosis, "not_asked", lambda *_args: [])
    monkeypatch.setattr(diagnosis, "check_report", lambda *_args: ([], []))
    monkeypatch.setattr(diagnosis, "_placed", lambda _site: {})
    monkeypatch.setattr(diagnosis, "_dx_sections_issues", lambda *_args: [])
    monkeypatch.setattr(diagnosis, "load_register", lambda _site: {"assumptions": []})
    monkeypatch.setattr(diagnosis, "evidence_check", lambda *_args: {"state": "undecided", "model": "undecided", "drop_short": False})
    monkeypatch.setattr(diagnosis, "first_page_items", lambda *_args: [])
    monkeypatch.setattr(diagnosis_page, "write_pages", lambda _site, final, _numbers: captured.setdefault("final", final) or [])
    monkeypatch.setattr(diagnosis_choice, "write_choice_book", lambda *_args: "choice.json")
    patches = {key: {"key": key, "sections": ([{"id": "Q1", "body": "Q1 fixed（A1）"}] if key == "FIX-S1" else [{"id": "Q2", "body": "Q2 fixed"}] if key == "FIX-S2" else [{"id": "Q3", "body": "Q3 fixed"}] if key == "FIX-S10" else [{"id": "headline", "body": "new headline"}]), "kept": [key], "asks": [], "actions": [], "drop": [], "leftovers": []} for key in ("FIX-S10", "FIX-S2", "FIX-S1", "FIX-G")}
    requests = [{"key": key, "target_sections": [qid]} for key, qid in
                (("FIX-S1", "Q1"), ("FIX-S2", "Q2"), ("FIX-S10", "Q3"))]
    draft["actions"] = [{"id": "M2", "questions": ["Q2"], "do": "核对仪表"}]
    patches["FIX-S1"]["sections"][0]["body"] += "（M2） A2 M1 〔A3〕{{M3}}"
    patches["FIX-S2"]["sections"][0]["body"] += "（M2）"
    result = settle_step(site, draft, {"issues": []}, {"requests": requests, "objections": [], "review": {}}, patches, {}, {"request": {"kind": "direct"}})
    assert result["counts"]["issues_after"] == 0
    assert captured["final"]["report"]["headline"] == "new headline"
    assert [s["body"] for s in captured["final"]["report"]["sections"]] == ["Q1 fixed A2 M1 〔A3〕{{M3}}", "Q2 fixed（M2）", "Q3 fixed"]
    assert captured["final"]["not_followed"] == ["FIX-G", "FIX-S1", "FIX-S2", "FIX-S10"]


@pytest.mark.asyncio
async def test_investigator_writes_and_corrects_prose_with_local_receipts(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from manyselves.capabilities.energy_efficiency.domain.diagnosis import patched_finding
    from manyselves.runtime.tool_journal import ToolJournal

    original = Writer.__call__

    def write(self, message):
        reply = original(self, message)
        task = _task(message.content)
        if task == "investigate-question":
            finding = reply[1][0]
            row = finding["rows"][0]["row"]
            finding.update(title="初稿", body="提示词说 2026-03-02（周二）每年可节约 {{无效}}〔R1、R9〕。")
            calls = [("energy-meter-reading", {"meter": self.base["differences"][0]["meter"],
                                              "start": "2026-03-02", "end": "2026-03-02"}),
                     ("energy-knowledge-lookup", {"mode": "toc"})]
            finding["claims"] = [{"quote": finding["body"], "kind": "avoidable", "cites": [row, "R2"]}]
            return ("tools_then_submit", calls, [finding])
        if task == "investigate-question--fix":
            draft = _input_of(message.content)["draft"]
            row = draft["rows"][0]["row"]
            body = f"本期比参照多用 {{{{{row}}}}}，服务边界仍待核实〔R1〕。"
            reply[1][0].update(title="服务边界待核实", body=body,
                               claims=[{"quote": body, "kind": "boundary", "cites": ["R1"]}])
        return reply

    monkeypatch.setattr(Writer, "__call__", write)
    shared = tmp_path / "shared"
    shared.mkdir()
    (shared / "reference.md").write_text("# 全局章节\n参考资料", encoding="utf-8")
    script, _, run = await _run(tmp_path, "questions", knowledge_root=shared)
    seen = script.writer.seen
    assert len(seen["investigate-question--fix"]) == 2
    for request in seen["investigate-question--fix"]:
        assert request["tool_budget"] == 8  # eight initial calls plus two for correction, minus two used
        issues = " ".join(item["message"] for item in request["problems"])
        assert all(part in issues for part in ("读不出来", "R9", "R2", "周一", "过程话", "不年化", "能省的量"))
        assert "引用的编号没有：R1" not in issues
    assert "write-diagnosis-section" not in seen
    assert len(seen["review-diagnosis"]) == 1
    review = seen["review-diagnosis"][0]
    assert set(review["receipts"]) == {"Q1-R1", "Q2-R1"}
    assert all(not section.get("fallback") for section in seen["synthesize-diagnosis"][0]["sections"])
    for entry in read_json(run / "energy/analysis/diagnosis-findings.json")["findings"]:
        receipt = f"{entry['question']}-R1"
        assert entry["title"] == "服务边界待核实" and f"〔{receipt}〕" in entry["body"]
        assert entry["claims"] == [{"quote": entry["body"], "kind": "boundary", "cites": [receipt]}]
        assert patched_finding(entry, {"key": "fix"})["claims"] == entry["claims"]
        assert patched_finding(entry, {"key": "fix", "claims": []})["claims"] == []
    kb_calls = [c for c in ToolJournal(run, run.name).entries() if c["tool"] == "energy-knowledge-lookup"]
    assert len(kb_calls) == 2 and all(c["state"] == "ok" and c["result"]["note"] for c in kb_calls)
    assert all(c["result"]["entries"][0]["heading"] == "全局章节" for c in kb_calls)


def test_fix_s_row_ownership_guard() -> None:
    from manyselves.capabilities.energy_efficiency.domain.diagnosis import apply_patch

    report = {
        "headline": "旧首页。",
        "limits": "",
        "sections": [{"id": f"Q{i}", "title": f"Q{i}", "state": "undecided", "conclusion": None, "body": f"旧Q{i}", "rows": [], "claims": []} for i in range(1, 4)],
        "asks": [],
        "actions": [],
        "leftovers": [],
    }
    patch = {"key": "FIX-S1", "sections": [{"id": "Q1", "body": "新Q1"}, {"id": "Q2", "body": "新Q2"}, {"id": "headline", "body": "新首页"}], "kept": [], "asks": [], "actions": [], "drop": [], "leftovers": []}

    report["sections"][0]["rows"] = [{"row": "one", "use": "support"}]
    report["sections"][1]["rows"] = [{"row": "two", "use": "carrier"}]
    report["asks"] = [{"id": "A1", "question": "谁负责记录？", "role": "equipment"}]
    report["actions"] = [{"id": "M1", "do": "核对仪表"}]
    report["leftovers"] = [{"rows": ["rest"], "why": "待查"}]
    patch["sections"][0]["rows"] = [{"row": row, "use": "support"} for row in ("two", "rest", "new")]
    patch["sections"][1]["rows"] = [{"row": "one", "use": "carrier"}]
    patch.update(drop=["A1"], asks=[{"id": "A2", "question": "交接时间？", "role": "equipment"}],
                 actions=[{"id": "M1", "do": "修改动作"}], leftovers=[{"rows": ["one"]}])

    # With target_sections={"Q1"}: only Q1 changes; Q2 and headline stay
    guarded = apply_patch(report, patch, target_sections={"Q1"})
    assert guarded["sections"][0]["body"] == "新Q1"
    assert guarded["sections"][1]["body"] == "旧Q2"
    assert guarded["headline"] == "旧首页。"
    assert [entry["row"] for entry in guarded["sections"][0]["rows"]] == ["one", "new"]
    assert guarded["sections"][1] == report["sections"][1]
    assert all(guarded[key] == report[key] for key in ("asks", "actions", "leftovers"))

    # With target_sections=None: all changes apply
    full = apply_patch(report, patch, target_sections=None)
    assert full["sections"][0]["body"] == "新Q1"
    assert full["sections"][1]["body"] == "新Q2"
    assert full["headline"] == "新首页"
    assert [ask["id"] for ask in full["asks"]] == ["A2"]
    assert full["actions"][0]["do"] == "修改动作"


def test_first_page_verdict_defaults_holds_when_review_ok(monkeypatch: pytest.MonkeyPatch) -> None:
    import manyselves.capabilities.energy_efficiency.domain.diagnosis as diagnosis
    import manyselves.capabilities.energy_efficiency.domain.diagnosis_choice as diagnosis_choice
    import manyselves.capabilities.energy_efficiency.domain.diagnosis_page as diagnosis_page

    site = _DiagnosisFakeSite({diagnosis.OPTIONS_FILE: {"max_asks": 4}, diagnosis.FINDINGS_FILE: {"findings": [], "receipts": {}, "errors": {}}})
    draft = {"key": "WRITE", "headline": "首页依据。", "limits": "", "sections": [_minimal_section("Q1")], "asks": [], "actions": [], "leftovers": []}
    check_claims = [{"id": "H1", "section": "headline", "quote": "首页依据。", "kind": "first_page", "cites": []}]
    monkeypatch.setattr(diagnosis, "numbers_of", lambda *_args: type("NS", (), {"rows": set(), "meters": {}})())
    monkeypatch.setattr(diagnosis, "_receipts", lambda _site: {})
    monkeypatch.setattr(diagnosis, "settle_asks", lambda report, _numbers, _limit: ([], []))
    monkeypatch.setattr(diagnosis, "not_asked", lambda *_args: [])
    monkeypatch.setattr(diagnosis, "check_report", lambda *_args: ([], []))
    monkeypatch.setattr(diagnosis, "_placed", lambda _site: {})
    monkeypatch.setattr(diagnosis, "_dx_sections_issues", lambda *_args: [])
    monkeypatch.setattr(diagnosis, "load_register", lambda _site: {"assumptions": []})
    monkeypatch.setattr(diagnosis, "evidence_check", lambda *_args: {"state": "undecided", "model": "undecided", "drop_short": False})
    monkeypatch.setattr(diagnosis, "first_page_items", lambda *_args: [])
    captured: dict = {}
    monkeypatch.setattr(diagnosis_page, "write_pages", lambda _site, final, _numbers: captured.setdefault("final", final) or [])
    monkeypatch.setattr(diagnosis_choice, "write_choice_book", lambda *_args: "choice.json")

    fix_ok = {"objections": [], "review": {"verdicts": []}}
    settle_step(site, draft, {"issues": [], "claims": check_claims}, fix_ok, {}, {}, {"request": {"kind": "direct"}})
    first_page = captured["final"]["first_page"]
    assert len(first_page) == 1 and first_page[0]["id"] == "H1"
    assert first_page[0]["verdict"] == "holds"

    captured.clear()
    fix_error = {"objections": [], "review": {}, "review_error": {"error": "timeout"}}
    settle_step(site, draft, {"issues": [], "claims": check_claims}, fix_error, {}, {}, {"request": {"kind": "direct"}})
    assert captured["final"]["first_page"][0]["verdict"] == ""
