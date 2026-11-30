"""A whole diagnosis by business question: the steps on the generic Runtime with a scripted writer, and the program's checks."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest

from manyselves.capabilities.energy_efficiency.domain.desk import ProbeDesk
from manyselves.capabilities.energy_efficiency.domain.diagnosis import apply_patch, check_report, compact_receipt, fix_step, shown, still_open, wrong_weekdays
from manyselves.capabilities.energy_efficiency.domain.diagnosis_base import HandleError, Numbers, load_base, matches, reading
from manyselves.capabilities.energy_efficiency.domain.diagnosis_forms import Action, DiagnosisReport, Finding
from manyselves.capabilities.energy_efficiency.domain.diagnosis_page import _once_named
from manyselves.capabilities.energy_efficiency.domain.ledger import compose
from manyselves.capabilities.energy_efficiency.domain.store import SiteData, read_json
from manyselves.runtime.loops.bus import MessageBus
from tests.capabilities.energy_efficiency.test_energy_workflow import Analyst, _binding, _input_of, _site, _task, _values


class Writer:
    """Answers the diagnosis requests; the first draft has the mistakes the program and the reader must find."""

    def __init__(self) -> None:
        self.seen: dict[str, list[dict[str, Any]]] = {}
        self.base: dict[str, Any] = {}
        self.texts: dict[str, list[str]] = {}

    def rows(self) -> list[str]:
        return [entry["id"] for entry in self.base["differences"]]

    def __call__(self, message: Any) -> tuple[Any, ...]:
        task = _task(message.content)
        if task is None:
            return ("say", "还在看")
        value = _input_of(message.content)
        self.seen.setdefault(task, []).append(value)
        self.texts.setdefault(task, []).append(message.content)
        if task == "read-diagnosis-base":
            self.base = value["base"]
            return ("submit", [{"key": value["key"], "rows": len(self.rows()), "notes": "读完", "stray>": []}])
        if task == "plan-diagnosis":
            rows = self.rows()
            questions = [
                {"id": "Q1", "question": "停的时候谁在用电？", "rows": rows[:2], "checks": ["取停时的逐时电量"]},
                {"id": "Q2", "question": "别的多用的是什么？", "rows": [*rows[1:], "没有这条"]},
            ]
            return ("submit", [{"key": value["key"], "questions": questions, "leftovers": []}])
        if task == "investigate-question":
            own = value["question"]["rows"]
            return ("submit", [{"key": value["key"], "question": value["question"]["id"], "state": "observed", "answer": f"这些时段比参照多用 {{{{{own[0]}}}}}〔{own[0]}、R1〕。", "rows": [{"row": row, "use": "carrier"} for row in own]}])
        if task == "write-diagnosis":
            return ("submit", [self.report(value)])
        if task == "review-diagnosis":
            claim = value["claims"][0]
            return ("submit", [{"key": value["key"], "verdicts": [{"id": claim["id"], "verdict": "too_strong", "why": "没有停机记录", "write_instead": "只能说和参照比多用"}]}])
        if task == "fix-diagnosis":
            rows = self.rows()
            places = [entry["row"] for entry in self.draft["sections"][0]["rows"]]
            body = f"停的时候比参照多用 {{{{{rows[0]}}}}}，是不是需要还没有记录〔{rows[0]}〕。"
            fixed = {"id": "Q1", "body": body, "claims": [], "rows": [{"row": row, "use": "support", "why": "补归"} for row in rows if row not in places]}
            fixed["rows"] += [{"row": row, "use": "other_view"} for row in places[1:]]
            return ("submit", [{"key": "FIX", "sections": [fixed]}])
        raise AssertionError(f"no answer for {task}")

    def report(self, value: dict[str, Any]) -> dict[str, Any]:
        rows = self.rows()
        quote = f"停的时候多用的 {{{{{rows[0]}}}}} 可以避免。"
        self.draft = {
            "key": value["key"],
            "headline": f"先看停的时候：比参照多用 {{{{{rows[0]}}}}}〔{rows[0]}〕。",
            "sections": [{"id": "Q1", "title": "停的时候还在用电", "state": "supported", "body": f"{quote}另外还有 987654 kWh 没写出处。{{{{没有这行@零}}}}〔{rows[0]}、乱写的〕", "rows": [{"row": row, "use": "carrier"} for row in rows[:-1]], "claims": [{"quote": quote, "kind": "avoidable", "cites": [rows[0]]}]}],
            "asks": [{"id": "A1", "question": "停的时候谁需要用电？", "role": "equipment", "questions": ["Q1"]}],
            "actions": [{"id": "M1", "question": "Q1", "do": "加强管理"}],
        }
        return self.draft


class Both:
    def __init__(self) -> None:
        self.analyst, self.writer = Analyst(), Writer()

    def __call__(self, message: Any) -> tuple[Any, ...]:
        task = _task(message.content)
        return self.writer(message) if task and task.split("-")[-1] in ("diagnosis", "base", "question") and task != "fix-judgment" else self.analyst(message)


async def _run(tmp_path: Path, mode: str, extra_column: bool = False) -> tuple[Both, dict[str, Any], Path]:
    _site(tmp_path / "data/site")
    if extra_column:  # a column of the production report the manifest does not name
        path = tmp_path / "data/site/production.csv"
        header, *lines = path.read_text(encoding="utf-8-sig").strip().splitlines()
        path.write_text("\n".join([header + ",工单状态", *(line + (",已结案" if number % 3 else ",试制") for number, line in enumerate(lines))]) + "\n", encoding="utf-8")
    bus = MessageBus()
    script = Both()
    binding = _binding(tmp_path, bus, script)
    bus_task = asyncio.create_task(bus.process_queue())
    try:
        source = (await binding.start(UUID("60000000-0000-4000-8000-000000000001"), "energy-candidates", {"input_dir": "data/site"}))["run_id"]
        assert binding.get_run(source)["run"]["status"] == "completed"
        run_id = (await binding.start(UUID("60000000-0000-4000-8000-000000000002"), "energy-diagnosis", {"source_run_id": source, "mode": mode}))["run_id"]
        run = binding.get_run(run_id)
        assert run["run"]["status"] == "completed", run["run"]
        return script, _values(binding, run_id)["diagnosis"], tmp_path / "Work/runs" / run_id
    finally:
        bus_task.cancel()


@pytest.mark.asyncio
async def test_questions_then_one_writer(tmp_path: Path) -> None:
    script, summary, run_dir = await _run(tmp_path, "questions")
    writer = script.writer
    rows = writer.rows()
    # The base is sent once, before any model's proposal: no item, card or suggestion of the first run is in it.
    assert len(writer.seen["read-diagnosis-base"]) == 1
    assert '"differences":[{' in writer.texts["read-diagnosis-base"][0]
    for task in ("plan-diagnosis", "investigate-question", "write-diagnosis", "review-diagnosis"):
        assert all('"differences":[{' not in text for text in writer.texts[task])
    text = json.dumps(writer.base, ensure_ascii=False)
    assert "adopted_by" not in text and "suggestion" not in text
    # Each difference in the first question that names it; an unknown one is listed, not kept.
    plan = json.loads((run_dir / "energy/analysis/diagnosis-plan.json").read_text(encoding="utf-8"))
    assert [entry["question"]["rows"] for entry in plan["questions"]] == [rows[:2], rows[2:]]
    assert any("没有这条" in problem for problem in plan["problems"])
    # The findings reach the writer under the question's numbers.
    asked = writer.seen["write-diagnosis"][0]
    assert asked["kind"] == "questions" and [entry["question"] for entry in asked["findings"]] == ["Q1", "Q2"]
    assert "Q1-R1" in asked["findings"][0]["answer"]
    # The reader sees the numbers filled in and not the findings; both lists reach the writer in one round.
    review = writer.seen["review-diagnosis"][0]
    assert "kWh" in review["text"][0]["text"] and "findings" not in review
    fix = writer.seen["fix-diagnosis"][0]
    assert len(writer.seen["fix-diagnosis"]) == 1 and fix["reader"][0]["verdict"] == "too_strong"
    problems = " ".join(item["problem"] for item in fix["program"])
    assert all(part in problems for part in ("987654", "没有这行", "乱写的", "没有归到", "加强管理", "可以避免"))
    final = json.loads((run_dir / "energy/analysis/diagnosis-final.json").read_text(encoding="utf-8"))
    left = " ".join(item["problem"] for item in final["check"]["issues"])
    assert "没有归到" not in left and "987654" not in left and "加强管理" in left
    assert final["open_objections"] == []
    assert summary["counts"]["sections"] == 1 and summary["counts"]["objections"] == 1
    page = (run_dir / "energy-diagnosis/能效诊断报告.html").read_text(encoding="utf-8")
    assert "停的时候还在用电" in page and "附录 A" in page and "{{" not in page


@pytest.mark.asyncio
async def test_direct_has_no_questions(tmp_path: Path) -> None:
    script, summary, _run_dir = await _run(tmp_path, "direct")
    assert "plan-diagnosis" not in script.writer.seen and "investigate-question" not in script.writer.seen
    assert script.writer.seen["write-diagnosis"][0] == {"key": "WRITE", "run_id": summary["run_id"], "kind": "direct"}


@pytest.mark.asyncio
async def test_numbers_are_read_back(tmp_path: Path) -> None:
    script, _summary, run_dir = await _run(tmp_path, "direct")
    site = SiteData(tmp_path, run_dir.name)
    numbers = Numbers(load_base(site), compose(site))
    base = load_base(site)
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
    # A reference favourable to the meter shows whether the conclusion turns on it; it is no main amount.
    soft = next(entry for entry in base["differences"] if any(item.get("favourable") for item in entry["levels"]) and entry["energy_total"])
    easy = next(item["label"] for item in soft["levels"] if item.get("favourable"))
    assert "有利的参照" in problems(f"多用 {{{{{soft['id']}}}}}〔{soft['id']}〕。", rows=[{"row": soft["id"], "use": "carrier", "level": easy}])
    assert "有利的参照" not in problems(f"多用 {{{{{soft['id']}}}}}〔{soft['id']}〕。", rows=[{"row": soft["id"], "use": "carrier", "level": soft["default"]}])
    named = next(entry for entry in base["differences"] if "档" not in entry["default"])
    assert shown(f"多用 {{{{{named['id']}}}}}（{named['default']}档）。", numbers) == f"多用 {numbers.read(named['id'])['text']}。"
    # An objection is open while its sentence stands in a paragraph the fix left alone.
    draft = DiagnosisReport.model_validate({"key": "W", "headline": "一页", "sections": [{"id": "Q1", "title": "事", "state": "observed", "body": "第一段，说过头了。\n\n第二段，漏了出处。"}]}).model_dump(mode="json")
    mended = apply_patch(draft, {"key": "FIX", "sections": [{"id": "Q1", "body": f"第一段，说过头了。\n\n第二段，漏了出处〔{name}〕。"}]})
    said = [{"id": "C1", "quote": "说过头了"}, {"id": "C2", "quote": "漏了出处"}]
    assert [entry["id"] for entry in still_open(said, draft, mended, numbers)] == ["C1"]
    # What the reader fetched is evidence of its own: named V-R1, handed to the writer, citable in the text.
    asked = {"key": "ask-review", "verdicts": [{"id": "N1", "section": "Q1", "quote": "原句说 R1", "verdict": "wrong", "why": "和 R1 相反，Q1-R1 没说过"}], "missing": ["R1 和 R7"]}
    fix = fix_step(tmp_path, run_dir.name, {}, {"ask-review": asked}, {}, [{"receipt": "R1", "tool": "energy-run-test", "request": {"run_id": "x", "key": "y", "row": name}, "state": "executed", "state_label": "已执行", "total_kwh": 12345.5, "quota": {}}])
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
    desk = ProbeDesk(tmp_path)
    asked = {"run_id": run_dir.name, "key": "ask-Q1", "table": table["id"]}
    plain = desk.records({**asked, "columns": [column]})
    assert plain["state"] == "ran" and plain["rows"][0].keys() == {column} and plain["measured"]["table_rows"] == table["rows"]
    grouped = desk.records({**asked, "group_by": [column]})
    assert sum(line["行数"] for line in grouped["rows"]) == table["rows"]
    value = grouped["rows"][0][column]
    some = desk.records({**asked, "columns": [column], "where": [{"column": column, "op": "eq", "value": value}]})
    assert some["measured"]["rows_matched"] == grouped["rows"][0]["行数"]
    assert desk.records({**asked, "columns": ["没有这列"]})["state"] == "failed" and desk.records({**asked, "table": "COL-99", "columns": [column]})["state"] == "failed"
    assert [entry["receipt"] for entry in desk.receipts(run_dir.name, "ask-Q1")] == ["R1", "R2", "R3", "R4", "R5"]
    # What the writer reads of it is a table; readings by day or hour carry their weekday.
    assert set(compact_receipt(plain)["rows"]) == {"columns", "rows"} or len(plain["rows"]) < 3
    read = desk.read({"run_id": run_dir.name, "key": "ask-Q1", "meter": base["meters"][0]["meter"], "start": "2026-03-02", "end": "2026-03-02"})
    assert compact_receipt(read)["rows"][0][0] == "2026-03-02(一)"
    # The fixes are made in the conversation that just read the text: the writer's own text is sent along.
    fix = script.writer.seen["fix-diagnosis"][0]
    assert fix["draft"]["sections"][0]["body"] == script.writer.draft["sections"][0]["body"]


def test_small_pieces() -> None:
    assert wrong_weekdays("8-30 周六；8月30日（周日）；周六（8-30）；8-24 周二到周五；周一到周六 8-30；8-29、8-30 周六、周日", "2026-07-01", "2026-09-15") == ["“8-30 周六”：2026-08-30 是周日", "“周六（8-30”：2026-08-30 是周日"]
    assert Action.model_validate({"id": "M1", "question": "Q2", "do": "看"}).questions == ["Q2"]
    assert _once_named("比底功率多 5 kWh（底功率参照）、6 kWh（底功率参照）和 7 kWh（P25参照）。") == "比底功率多 5 kWh、6 kWh（底功率参照）和 7 kWh（P25参照）。"
    assert matches("12.3", {12.34}) and matches("12", {0.1204}) and not matches("12.3", {12.4})
    # A stray key is dropped, not refused (EV11 of the 2026-11-30 run).
    assert Finding.model_validate({"key": "ask-Q1", "question": "Q1", "state": "observed", "answer": "有", "site_questions>": []}).state == "observed"
    report = {"headline": "旧", "limits": "", "sections": [{"id": "Q1", "title": "一", "state": "observed", "body": "a", "rows": [{"row": "r1", "use": "carrier", "level": "", "why": ""}], "claims": []}, {"id": "Q2", "title": "二", "state": "observed", "body": "b", "rows": [{"row": "r2", "use": "carrier", "level": "", "why": ""}], "claims": []}], "asks": [], "actions": [], "leftovers": [{"rows": ["r3"], "why": "小"}]}
    patched = apply_patch(report, {"key": "FIX", "sections": [{"id": "Q1", "body": "新", "rows": [{"row": "r2", "use": "other_view"}, {"row": "r3", "use": "support"}]}, {"id": "headline", "body": "新一页"}]})
    assert patched["headline"] == "新一页" and patched["sections"][0]["body"] == "新"
    assert [entry["row"] for entry in patched["sections"][0]["rows"]] == ["r1", "r2", "r3"] and patched["sections"][1]["rows"] == [] and patched["leftovers"] == []
    assert report["sections"][0]["body"] == "a"
