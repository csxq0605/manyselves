"""Acceptance of the six decisions of 2026-11-28 on fixed data with a scripted analyst (no paid model).

- Q1: a single window of the feature lens (L8) that crosses P44 is not pending by it; P44 is a fact on the row and the
  analyst writes what the window shows and what it lacks beyond it.
- Q2: KB 1.3.1 (environment coupling) is unknown, with what is missing, on every object; an L8 row lists weather,
  service demand, control and metering among its competing explanations.
- Q3: the small rows are in the judging and graded; P36 and P37 are facts on them.
- Q4: before a person chooses there is only the choice table and the cards; the report is assembled once every card is chosen.
- Q5: read-only tools on by default (P54 = 3 calls per event): receipts with object, window and raw records; a failed
  call and the calls past the quota keep their state, are not evidence, and the run still ends.
- Q7: the cards are grouped by the model's state, in the stated order, and sorted by excess within each group, after
  the block the program puts first: the cards the model suggests to drop although they are over the floors (ISA-18.2).
- The unit is the event (KB 4.7.1): a card names its rows' relations and its carrier; an event may be split; a row of
  another event written on a card is left out of it, and said.
"""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any
from uuid import UUID

import numpy as np
import openpyxl
import pytest

from manyselves.capabilities.energy_efficiency.domain.cards import FIRST_LOOK, FIRST_LOOK_RULE, REST
from manyselves.capabilities.energy_efficiency.domain.choices import CHOICE_BOOK, CHOICE_SHEET
from manyselves.capabilities.energy_efficiency.domain.events import FAMILIES
from manyselves.capabilities.energy_efficiency.domain.grading import (
    STATE_ORDER,
    grade_issues,
    kb_items,
    scope_problem,
)
from manyselves.capabilities.energy_efficiency.domain.lenses import Candidate
from manyselves.capabilities.energy_efficiency.domain.preparation import ParameterSet
from manyselves.capabilities.energy_efficiency.domain.screen import ScreenContext, screen
from manyselves.capabilities.energy_efficiency.domain.submissions import (
    GRADE_STATES,
    OUTSIDE_KB,
    EventJudgment,
)
from manyselves.capabilities.energy_efficiency.domain.workbook import ORDER_NOTE, RECORD_BOOK
from manyselves.kernel.definitions import DefinitionKind
from manyselves.runtime.capability_binding import CapabilityRunInputError
from manyselves.runtime.loops.bus import MessageBus
from tests.capabilities.energy_efficiency.test_energy_workflow import (
    PACK,
    Analyst,
    _binding,
    _card,
    _input_of,
    _proposal,
    _sent_back,
    _site,
    _task,
    _values,
)

CONTEXT = ScreenContext(ParameterSet(None, None, None, None), {"A": 10000.0}, {"A": 1.0})


def _window(lens: str, feature: str | None, half_ratio: float) -> Candidate:
    """A 500 kWh row on meter A whose halves are 500 / (1 + r) and 500 r / (1 + r)."""

    first = 500.0 / (1 + half_ratio)
    stability = {"half_ratio": half_ratio, "split_day": "2026-04-01", "first_half_kwh": first, "second_half_kwh": 500.0 - first}
    details: dict[str, Any] = {"stability": stability, "identifiable_kwh": 100.0}
    if feature:
        details["feature"] = feature
    levels = [{"label": "段外中位", "reference": "段外日子的中位", "excess_kwh": 500.0}]
    return Candidate(f"{lens}-A-raw-1", lens, "A", "raw-1", "平台期", "s", levels, "段外中位", np.full(10, 50.0), details=details)


def _judged(candidate: Candidate, competing: list[str], scope: bool) -> EventJudgment:
    grade = {
        "state": "suspected",
        "anchor": OUTSIDE_KB,
        "necessary_evidence": [{"item": "这段时间的运行记录", "status": "missing", "note": "问设备科要这段时间的运行记录"}],
        "competing": [
            {"explanation": kind, "kind": kind, "status": "retained", "how": "数据里没有可以排除的记录", "minimal_evidence": "同期的记录"} for kind in competing
        ],
        "confidence": "只有电表，最弱的是没有同期记录",
    }
    role: dict[str, Any] = {"row": candidate.id, "relation": "carrier", "reference_choice": "段外中位", "reference_reason": "同一块表段外的日子"}
    if scope:
        role["scope"] = {"supports": "这块表在这段时间高出这么多", "extrapolation_missing": "别的季节和别的工况没有观测"}
    return EventJudgment.model_validate(
        {
            "event": "EV01",
            "title": "一段平台期",
            "rows": [role],
            "sentence": "在这块表的这段时间内，平台期成立；机制看不出；没有同期记录限制外推",
            "thinking": "看了段内外的日电量",
            "grade": grade,
            "suggestion": "needs_data",
            "suggestion_reason": "最强的是平台期清楚，最弱的是没有同期记录",
            "attention": "这段时间做了什么",
            "priority": "low",
            "priority_reason": "只有一段",
        }
    )


def test_a_single_window_over_p44_is_reviewable_and_p44_is_only_a_fact() -> None:
    for feature in ("1.2.2", "1.2.3"):  # a step and a plateau
        result = screen(_window("L8", feature, 0.02), CONTEXT, 500.0)
        assert result["rule"] == "S0" and result["measured"]["time_concentrated"] is True
        fact = next(entry for entry in result["facts"] if entry["id"] == "P44")
        assert fact["crossed"] and "只作提示，不据此待定" in fact["text"]
    # Not over P44: still shown, as not crossed.
    calm = next(entry for entry in screen(_window("L8", "1.2.3", 0.5), CONTEXT, 500.0)["facts"] if entry["id"] == "P44")
    assert not calm["crossed"] and "没越线" in calm["text"]
    # Since 2026-11-30 the same halves elsewhere are the same fact, not a reason to wait (S10 retired, 知识库 993、1025):
    # the anomaly-day lens and the drift say so and are screened like any other row.
    for window in (_window("L4", None, 0.02), _window("L8", "1.4.2", 0.02)):
        result = screen(window, CONTEXT, 500.0)
        assert result["rule"] != "S10" and result["result"] != "待定"
        assert next(entry for entry in result["facts"] if entry["id"] == "P44")["crossed"]
    # The analyst writes what the window shows and what it lacks beyond it, on that row's line of the card, and only there.
    plateau = _window("L8", "1.2.3", 0.02)
    kinds = ["weather", "service_demand", "control", "metering"]
    assert "scope" in (scope_problem(plateau, _judged(plateau, kinds, scope=False).rows[0]) or "")
    assert scope_problem(plateau, _judged(plateau, kinds, scope=True).rows[0]) is None
    assert grade_issues([plateau], _judged(plateau, kinds, scope=True), {plateau.id}, {}) == ([], [])
    drift = _window("L8", "1.4.2", 0.02)
    assert "scope 只给" in (scope_problem(drift, _judged(drift, kinds, scope=True).rows[0]) or "")


def test_a_feature_row_weighs_weather_demand_control_and_metering() -> None:
    plateau = _window("L8", "1.2.3", 0.5)
    problems, _hints = grade_issues([plateau], _judged(plateau, ["production"], scope=True), {plateau.id}, {})
    lacking = next(problem for problem in problems if "1.3.1 环境耦合是未知" in problem)
    for name in ("天气", "实际服务需求", "控制", "计量"):
        assert name in lacking
    # An event with an L8 row among others is asked for them too; one without is not.
    other = _window("L4", None, 0.5)
    assert any("1.3.1" in problem for problem in grade_issues([other, plateau], _judged(other, ["production"], scope=False), {other.id}, {})[0])
    assert grade_issues([other], _judged(other, ["production"], scope=False), {other.id}, {}) == ([], [])


# The analyst's grading of each event (by its carrier) in the scripted run, and the choice it suggests.  The night
# compressor is suggested to drop although it is over the floors: the program puts it first.  The lunch hour is
# suggested to drop too and is under the locating line: since 2026-11-30 the size does not decide the block, so it
# is in the first look as well, after the night compressor (by energy).
STATES = {
    "L1-AC1-stop": ("supported", "keep"),
    "M-night-AC1": ("suspected", "drop"),
    "L2c-LT1": ("missing_conditions", "needs_data"),
    "L4-LT1": ("missing_conditions", "needs_data"),
    "L1-IM1-between": ("not_applicable", "drop"),
}


def _grade(row: str, receipts: list[dict[str, Any]]) -> dict[str, Any]:
    by_state = {entry["state"]: entry["receipt"] for entry in reversed(receipts)}
    if row == "L1-AC1-stop":
        # 支持 on a read that ran, a descriptive test and a call past the quota: the program shows it as 疑似 and why.
        evidence = [
            {"item": item, "status": "present", "cites": [by_state["not_run"]], "note": "本想取数核对"} for item in kb_items()["LOSS-IDLE"]["evidence_items"]
        ]
        return {
            "state": "supported",
            "anchor": "LOSS-IDLE",
            "necessary_evidence": evidence,
            "competing": [
                {"explanation": "保压或值班用气", "kind": "service_demand", "status": "excluded", "how": "停产时管网没人用气", "cites": [receipts[2]["receipt"]]}
            ],
            "confidence": "停产时功率没降到底，最弱的是没有开关记录",
            "cites": [by_state["ran"], receipts[2]["receipt"]],
        }
    return {
        "state": STATES.get(row, ("missing_conditions", ""))[0],
        "anchor": OUTSIDE_KB,
        "necessary_evidence": [{"item": "开关记录", "status": "missing", "note": "问设备科要开关记录"}],
        "competing": [{"explanation": "作息变化", "kind": "schedule", "status": "retained", "how": "数据里没有作息记录", "minimal_evidence": "这几天的排班表"}],
        "confidence": "只有电表数据，最弱的是没有开关记录",
        # The assumption and the trigger ids are citable (the 2026-11-28 run sent six segments back for citing them).
        "cites": [row, "D1", "T-RES-LT1", *(receipt["receipt"] for receipt in receipts if receipt["state"] == "ran")],
    }


def _cards_of(value: dict[str, Any], results: list[dict[str, Any]]) -> dict[str, Any]:
    """One card per event; the lights' event is split in two, and the lunch hour's card also names a row of the lights."""

    cards = []
    for event in value["events"]:
        if event["rows"] == ["L2c-LT1", "L4-LT1"]:
            parts = [{**event, "rows": [row]} for row in event["rows"]]
        else:
            parts = [event]
        for part in parts:
            card = _card(part, value["judge"], _grade(part["rows"][0], results), STATES[part["rows"][0]][1])
            if part["rows"] == ["L1-IM1-between"]:
                card["rows"].append({"row": "L2c-LT1", "relation": "evidence", "reference_choice": "other", "reference_reason": "同一车间"})
            cards.append(card)
    return {"key": value["key"], "events": cards}


def _has_stop(rows: Any) -> bool:
    """Whether the segment (or the events sent back) holds the power station's stopped-plant row."""

    return any("L1-AC1-stop" in listed for listed in rows)


STOP_KEY = f"judge-{FAMILIES['idle'][0]}"  # the no-demand family: the power station's and the moulding shop's rows


class ToolAnalyst(Analyst):
    """Calls the read-only tools while judging, cites the receipts, and calls once more in the correction round."""

    def __init__(self) -> None:
        super().__init__()
        self.results: dict[str, list[dict[str, Any]]] = {}

    def __call__(self, message: Any) -> tuple[Any, ...]:
        task = _task(message.content)
        if task == "look-system" and _input_of(message.content)["key"] == "look-注塑车间":
            # Takes the lunch hour up as an item although it is under the locating line: a small row, judged like any other.
            answer = super().__call__(message)
            key = _input_of(message.content)["key"]
            look = self.looks[key]
            look["items"].append(_proposal("I2", "午休时注塑机没停", differences=["L1-IM1-between"]))
            look["mechanisms"][0] = {"mechanism": "午休批次间隙", "objects": ["IM1"], "outcome": "item", "items": ["I2"], "note": "午休时机台没停"}
            plan = answer[1][0]
            plan["items"].append({"id": "I2", "title": "午休时注塑机没停", "differences": ["L1-IM1-between"], "about": "午休时机台没停"})
            plan["mechanisms"] = look["mechanisms"]
            plan["set_aside"] = [entry for entry in plan["set_aside"] if entry["difference"] != "L1-IM1-between"]
            return answer
        if task not in ("judge-system-tools", "write-card-tools", "write-card-tools--fix"):
            return super().__call__(message)
        value = _input_of(message.content)
        self.seen.setdefault(task, []).append(value)
        if task == "write-card-tools":
            # Each event's cards in a request of their own, from the answer drafted while reading the segment.
            key = value["key"]
            return ("submit", [{"key": key, "events": [card for card in self.answers[key]["events"] if card["event"] == value["event"]]}])
        if task == "write-card-tools--fix":
            # The cards of the event sent back, from the first answer, with the causes the check named left open; the request
            # names the problems, each where it is, so the segment is the one whose answer holds that event.
            events = _sent_back(value)
            key = next(key for key, answer in self.answers.items() if any(card["event"] in events for card in answer["events"]))
            cards = [card for card in self.answers[key]["events"] if card["event"] in events]
            fixed = {"key": key, "events": json.loads(json.dumps(cards))}
            for card in fixed["events"]:
                for cause in card["causes"]:
                    if any(f"event {card['event']}" in problem["where"] and f":{cause['id']}" in problem["where"] for problem in value["problems"]):
                        cause["status"] = "open"
            meter = "AC1" if _has_stop([role["row"] for role in card["rows"]] for card in cards) else "IM1"
            calls = [("energy-meter-reading", {"meter": meter, "start": "2026-03-09", "end": "2026-03-09", "step": "hour"})]
            return ("tools_then_submit", calls, [fixed])
        key = value["key"]
        if _has_stop(event["rows"] for event in value["events"]):
            hour = lambda day: ("energy-meter-reading", {"meter": "AC1", "start": day, "end": day, "step": "hour"})  # noqa: E731
            calls = [
                ("energy-meter-reading", {"meter": "AC1", "start": "2026-03-02", "end": "2026-03-08", "step": "day"}),
                ("energy-registered-test", {"row": "L9-没有这一行", "test": {"type": "concentrated"}}),
                ("energy-registered-test", {"row": "L1-AC1-stop", "test": {"type": "base_load_when_stopped"}}),
                hour("2026-03-03"),
                hour("2026-03-04"),
                hour("2026-03-05"),
                hour("2026-03-07"),
            ]
        else:
            calls = [("energy-meter-reading", {"meter": "LT1", "start": "2026-03-09", "end": "2026-03-13", "step": "day", "when": {"clock": "09:00-17:00"}})]

        def judged(results: list[Any]) -> list[dict[str, Any]]:
            # A call not run answers only why (the runtime did not run it): its receipt is the next number in the reading.
            receipts = [_receipt_view(result, number) for number, result in enumerate(results, 1)]
            self.results[key] = receipts
            self.answers[key] = _cards_of(value, receipts)
            return [{"key": key, "plan": [{"event": event["id"], "cards": [{"carrier": event["rows"][0], "about": "一张卡"}], "reading": "看了回执"} for event in value["events"]]}]

        return ("tools_then_submit", calls, judged)


def _receipt_view(result: Any, number: int) -> dict[str, Any]:
    """What a call answered the model, as a receipt: the Tool's view, or the runtime's word that it did not run."""

    view = result
    if isinstance(result, str):
        try:
            view = json.loads(result)
        except ValueError:
            view = None
    if isinstance(view, dict) and "receipt" in view:
        return view
    return {"receipt": f"R{number}", "state": "not_run", "why": str(result)}


def _sheet_rows(path: Path, name: str) -> list[dict[str, Any]]:
    sheet = openpyxl.load_workbook(path, read_only=True)[name]
    rows = list(sheet.iter_rows(values_only=True))
    header_row = next(number for number, row in enumerate(rows) if "编号" in row)
    header = rows[header_row]
    return [dict(zip(header, row, strict=False)) for row in rows[header_row + 1 :] if row[header.index("编号")]]


@pytest.mark.asyncio
async def test_judging_by_event_with_tools_on_by_default_and_the_choice_table_stands_until_a_person_chooses(tmp_path: Path) -> None:
    _site(tmp_path / "data/site")
    bus = MessageBus()
    analyst = ToolAnalyst()
    binding = _binding(tmp_path, bus, analyst)
    bus_task = asyncio.create_task(bus.process_queue())
    try:
        accepted = await binding.start(UUID("60000000-0000-4000-8000-000000000101"), "energy-candidates", {"input_dir": "data/site"})
        run_id = accepted["run_id"]
        run = binding.get_run(run_id)
        register = _values(binding, run_id)["register"]
        folder = tmp_path / "Work/runs" / run_id / "energy"
        data = json.loads((folder / "register.json").read_text(encoding="utf-8"))
        by_row = {row: entry for entry in data["events"] for row in entry["row_ids"]}

        # Q5: the tools are on by default, 3 calls per event; the run ends although the power station's calls ran out.
        assert run["run"]["status"] == "completed", run["run"]
        assert "judge-system" not in analyst.seen and "write-card--fix" not in analyst.seen
        assert data["parameters"]["judge_tool_calls"]["value"] == 3
        segment = next(value for value in analyst.seen["judge-system-tools"] if value["key"] == STOP_KEY)
        events = [event["id"] for event in segment["events"]]
        assert segment["tool_calls"] == 3 * len(events) == 6
        # Seven calls while reading the segment: six ran on its calls (P54 times its two events), the seventh did not.
        # None was left to share out over the events, so each event's one call in its correction round (in its own fork,
        # numbered on from the reading's there) did not run either.
        assert [request["tool_calls"] for request in analyst.seen["write-card-tools"] if request["key"] == STOP_KEY] == [0, 0]
        assert sorted(request["tool_budget"] for request in analyst.seen["write-card-tools--fix"] if _sent_back(request) & set(events)) == [0, 0]
        power = data["judges"][STOP_KEY]["receipts"]
        reading = [entry for entry in power if entry.get("event") is None]
        assert [(entry["receipt"], entry["state"]) for entry in reading] == list(zip([f"R{number}" for number in range(1, 8)], ["ran", "failed", "ran", "ran", "ran", "ran", "not_run"], strict=True))
        assert sorted((entry["event"], entry["receipt"], entry["state"]) for entry in power if entry.get("event")) == [(event, "R8", "not_run") for event in sorted(events)]
        read, failed, tested, past = power[0], power[1], power[2], power[6]
        assert read["trace"]["object"]["meter"] == "AC1" and read["trace"]["window"]["from"] == "2026-03-02" and len(read["rows"]) == 7
        record = read["trace"]["records"][0]
        assert record["file"] and record["sha256"] and record["time_column"] and record["readings"] > 0
        assert "台账里没有这一行" in failed["why"] and failed["state_label"] == "失败"
        assert tested["trace"]["object"]["row"] == "L1-AC1-stop" and tested["result"] in ("supports", "contradicts", "cannot_test")
        assert "额度" in past["why"] and "rows" not in past
        # Each segment has its own calls: the lights' reading used one of its three, its event had the two left and its
        # correction round's call ran on them.
        day = data["judges"][f"judge-{FAMILIES['day'][0]}"]["receipts"]
        assert [(entry.get("event") is None, entry["receipt"], entry["state"]) for entry in day] == [(True, "R1", "ran"), (False, "R2", "ran")]
        # The receipt kept is what the call answered, with the request the model sent: a meter and a window, no run or segment.
        assert all("run_id" not in entry["request"] and "key" not in entry["request"] for entry in power)

        # The unit is the event: the split gets a letter per card; the stray row is left out of the card that named it.
        lights = [entry for entry in data["events"] if entry["event"] == by_row["L2c-LT1"]["event"]]
        assert sorted(entry["id"] for entry in lights) == [f"{lights[0]['event']}a", f"{lights[0]['event']}b"]
        assert {entry["carrier"] for entry in lights} == {"L2c-LT1", "L4-LT1"} and register["counts"]["split"] == 1
        lunch = by_row["L1-IM1-between"]
        assert lunch["row_ids"] == ["L1-IM1-between"] and any("不属于这一件的行 L2c-LT1" in note for note in lunch["notes"])
        assert register["counts"]["cards"] == 5 and register["counts"]["events"] == 4

        # Every id the brief shows may be cited: the drafted assumptions (D…) and the triggers (T-…) too.
        assert "D1" in {entry["id"] for entry in data["assumptions"]}
        assert not [problem for request in analyst.seen["write-card-tools--fix"] for problem in request["problems"] if "cites 里的" in problem["message"]]
        # Q3: the small row is in the judging and graded; the locating lines are facts on it, not its screening.
        moulding = next(value for value in analyst.seen["judge-system-tools"] if value["key"] == STOP_KEY)
        small = next(entry for entry in moulding["judge"] if entry["id"] == "L1-IM1-between")
        assert "S2" not in small["screen"] and any("P36" in text and "低于定位线" in text for text in small["check_facts"])
        assert lunch["grade_check"]["model"] == "not_applicable"
        assert register["counts"]["graded"] == register["counts"]["cards"]

        # Q2: environment coupling unknown, with what is missing, on every judged row and in the feature sheet.
        for brief in analyst.seen["judge-system-tools"]:
            for entry in brief["judge"]:
                assert entry["environment"]["status"] == "未知" and any("天气" in text for text in entry["environment"]["missing"])
        features = openpyxl.load_workbook(folder / RECORD_BOOK, read_only=True)["特征档案"]
        cells = {row[0]: " ".join(str(value) for value in row if value is not None) for row in features.iter_rows(values_only=True) if "1.3.1" in row}
        assert set(cells) == {"AC1", "IM1", "LT1"} and all("未知" in line and "缺：" in line and "天气" in line for line in cells.values())

        # The 支持 on receipts that did not run, a descriptive test and no survey quote: shown as 疑似 with what is missing.
        stop = by_row["L1-AC1-stop"]
        check = stop["grade_check"]
        assert check["model"] == "supported" and check["checked"] == "suspected"
        assert any(reason.startswith("必要证据没齐") for reason in check["short"])
        assert any("随机对照" in reason for reason in check["short"]) and any("问卷原话" in reason for reason in check["short"])
        assert {entry["receipt"]: entry["state"] for entry in stop["receipts"]} == {"R1": "ran", "R3": "ran", "R7": "not_run"}

        # Q7 and the block first: every card suggested to drop is in the first look, by energy (2026-11-30: the locating
        # lines do not decide the block): the night compressor, then the lunch hour under the line; the rest by state
        # group, in-totals, excess.
        ordered = sorted(data["events"], key=lambda entry: entry["display_order"])
        assert [entry["block"] for entry in ordered] == [FIRST_LOOK, FIRST_LOOK, REST, REST, REST]
        assert [entry["carrier"] for entry in ordered[:2]] == ["M-night-AC1", "L1-IM1-between"]
        assert lunch["block"] == FIRST_LOOK and lunch["suggestion"] == "drop"
        rank = {GRADE_STATES[state]: number for number, state in enumerate(STATE_ORDER)}
        keys = [(rank[entry["state_group"]], not entry["in_totals"], -entry["excess_kwh"]) for entry in ordered[2:]]
        assert keys == sorted(keys)
        assert ordered[2]["carrier"] == "L1-AC1-stop"
        assert data["display_order"]["text"] == ORDER_NOTE and data["display_order"]["first_look"] == FIRST_LOOK_RULE
        # The choice table: one line per card in that order, the model's suggestion beside every column the person fills,
        # and the person's columns empty (FDA CDS criterion 4: the person does not rely primarily on the suggestion).
        table = _sheet_rows(folder / CHOICE_BOOK, CHOICE_SHEET)
        assert [row["编号"] for row in table] == [entry["id"] for entry in ordered]
        first = table[0]
        assert first["块"] == FIRST_LOOK and first["模型建议"] == "不保留" and first["证据卡"] == f"证据卡.html#{ordered[0]['id']}"
        assert next(row for row in table if row["编号"] == stop["id"])["机制状态（模型；程序核对）"].startswith("支持（按 0.5 的规则只到疑似")
        assert all(row[column] in (None, "") for row in table for column in ("取舍", "理由", "选定参照或载体", "业务优先级"))
        cards = (folder / "证据卡.html").read_text(encoding="utf-8")
        assert all(f"id='{entry['id']}'" in cards or f'id="{entry["id"]}"' in cards for entry in ordered)

        # Q4: the candidates run writes the choice table only; no report until every card is chosen.
        written = [entry["path"] for entry in register["output_artifacts"]]
        assert not any("report" in path for path in written)
        with pytest.raises(CapabilityRunInputError, match="没有人选"):
            await binding.start(UUID("60000000-0000-4000-8000-000000000102"), "energy-report", {"source_run_id": run_id})
        # The person marks the choice table itself (the .xlsx), with their name and date on the first sheet.
        book = openpyxl.load_workbook(folder / CHOICE_BOOK)
        guide = book.worksheets[0]
        for row in guide.iter_rows():
            if row[0].value in ("核实人", "核实日期"):
                row[1].value = "王工" if row[0].value == "核实人" else "2026-12-01"
        sheet = book[CHOICE_SHEET]
        header = [cell.value for cell in sheet[1]]
        for row in sheet.iter_rows(min_row=2):
            card_id = row[header.index("编号")].value
            if not card_id:
                continue
            choice = "保留" if card_id in (stop["id"], *(entry["id"] for entry in lights)) else "需补资料"
            row[header.index("取舍")].value = choice
            row[header.index("理由")].value = "人看过"
            if card_id == stop["id"]:
                row[header.index("业务优先级")].value = "一"
        book.save(tmp_path / "marked.xlsx")
        report_run = await binding.start(UUID("60000000-0000-4000-8000-000000000103"), "energy-report", {"source_run_id": run_id, "marks_file": "marked.xlsx"})
    finally:
        await binding.close()
        bus.shutdown()
        await bus_task

    assert binding.get_run(report_run["run_id"])["run"]["status"] == "completed"
    text = (tmp_path / "Work/runs" / report_run["run_id"] / "energy-report/report.md").read_text(encoding="utf-8")
    assert "谁选的：王工；日期：2026-12-01" in text
    kept = text.split("## 3 保留的损耗项")[1].split("## 4 需补资料的")[0]
    assert "### 3.1" in kept and "业务优先级：一" in kept and "（模型建议：保留）" in kept and "分级（模型建议）" in kept
    # The two kept cards of the lights share their energy on one meter: the total takes it off once; the range is shown.
    overview = text.split("## 2 总览")[1].split("## 3 保留的损耗项")[0]
    assert "扣掉同一块表上载体共用" in overview and f"{lights[0]['id']} 和 {lights[1]['id']} 共用" in overview
    assert "各件从最保守到最宽的参照合计" in overview and "不年化" in text
    # The model suggested to drop the night compressor; the person asked for data: the report shows both.
    waiting = text.split("## 4 需补资料的")[1].split("## 5 不保留的")[0]
    assert "不保留" in waiting and "人看过（人）" in waiting


TOOL_VARIANTS = {"judge-system": "judge-system-tools", "write-card": "write-card-tools", "write-card--fix": "write-card-tools--fix"}


@pytest.mark.parametrize("plain", sorted(TOOL_VARIANTS))
def test_the_tool_variant_of_a_judging_turn_differs_only_by_the_tools(plain: str) -> None:
    # P54 = 0 shows the model no Tools, so the tools have a turn of their own (used only when P54 > 0); the two must ask
    # the same thing, or turning the quota on would change the judging itself.
    registry = PACK.load()[1]
    without = registry.get(DefinitionKind.TASK, plain).model_dump(mode="json")
    with_tools = registry.get(DefinitionKind.TASK, TOOL_VARIANTS[plain]).model_dump(mode="json")
    assert with_tools.pop("tools") == ["energy-meter-reading", "energy-registered-test"] and without.pop("tools") == []
    assert with_tools.pop("tool_budget") in ("tool_calls", "tool_budget") and without.pop("tool_budget") is None
    added = [line for line in with_tools["constraints"] if line not in without["constraints"]]
    assert len(added) == 1 and "energy-meter-reading" in added[0]
    assert [line for line in with_tools["constraints"] if line not in added] == without["constraints"]
    for key in set(without) - {"id", "description", "constraints"}:
        assert with_tools[key] == without[key], key
