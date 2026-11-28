"""Acceptance of the six decisions of 2026-11-28 on fixed data with a scripted analyst (no paid model).

- Q1: a single window of the feature lens (L8) that crosses P44 is not pending by it; P44 is a fact on the row and the
  analyst writes what the window shows and what it lacks beyond it.
- Q2: KB 1.3.1 (environment coupling) is unknown, with what is missing, on every object; an L8 row lists weather,
  service demand, control and metering among its competing explanations.
- Q3: the small rows are in the judging and graded; P36 and P37 are facts on them.
- Q4: before a person chooses there is only the ledger; the report is assembled from it once every row is chosen.
- Q5: read-only tools with a quota (P54, a test value here): receipts with object, window and raw records; a failed
  call and the calls past the quota keep their state, are not evidence, and the run still ends.
- Q7: the ledger is grouped by the model's state, in the stated order, and sorted by excess within each group.
"""

from __future__ import annotations

import asyncio
import csv
import json
from pathlib import Path
from typing import Any
from uuid import UUID

import numpy as np
import openpyxl
import pytest
import yaml

from manyselves.capabilities.energy_efficiency import CAPABILITY_FILE
from manyselves.capabilities.energy_efficiency.domain.grading import (
    STATE_ORDER,
    grade_issues,
    kb_items,
)
from manyselves.capabilities.energy_efficiency.domain.lenses import Candidate
from manyselves.capabilities.energy_efficiency.domain.preparation import ParameterSet
from manyselves.capabilities.energy_efficiency.domain.screen import ScreenContext, screen
from manyselves.capabilities.energy_efficiency.domain.submissions import (
    GRADE_STATES,
    OUTSIDE_KB,
    Judgment,
)
from manyselves.capabilities.energy_efficiency.domain.workbook import LEDGER_SHEET, ORDER_NOTE
from manyselves.runtime.capability_binding import CapabilityRunInputError
from manyselves.runtime.loops.bus import MessageBus
from tests.capabilities.energy_efficiency.test_energy_workflow import (
    Analyst,
    _binding,
    _input_of,
    _judgment,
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


def _judged(candidate: Candidate, competing: list[str], scope: bool) -> Judgment:
    grade = {
        "state": "suspected",
        "anchor": OUTSIDE_KB,
        "necessary_evidence": [{"item": "这段时间的运行记录", "status": "missing", "note": "问设备科要这段时间的运行记录"}],
        "competing": [
            {"explanation": kind, "kind": kind, "status": "retained", "how": "数据里没有可以排除的记录", "minimal_evidence": "同期的记录"} for kind in competing
        ],
        "confidence": "只有电表，最弱的是没有同期记录",
    }
    value: dict[str, Any] = {
        "candidate": candidate.id,
        "opinion": "unclear",
        "reference_choice": "段外中位",
        "reference_reason": "同一块表段外的日子",
        "grade": grade,
    }
    if scope:
        value["scope"] = {"supports": "这块表在这段时间高出这么多", "extrapolation_missing": "别的季节和别的工况没有观测"}
    return Judgment.model_validate(value)


def test_a_single_window_over_p44_is_reviewable_and_p44_is_only_a_fact() -> None:
    for feature in ("1.2.2", "1.2.3"):  # a step and a plateau
        result = screen(_window("L8", feature, 0.02), CONTEXT, 500.0)
        assert result["rule"] == "S0" and result["measured"]["time_concentrated"] is True
        fact = next(entry for entry in result["facts"] if entry["id"] == "P44")
        assert fact["crossed"] and "只作提示，不据此待定" in fact["text"]
    # Not over P44: still shown, as not crossed.
    calm = next(entry for entry in screen(_window("L8", "1.2.3", 0.5), CONTEXT, 500.0)["facts"] if entry["id"] == "P44")
    assert not calm["crossed"] and "没越线" in calm["text"]
    # The same halves elsewhere stay as before: the anomaly-day lens and the drift (not a single window) are pending by S10.
    assert screen(_window("L4", None, 0.02), CONTEXT, 500.0)["rule"] == "S10"
    assert screen(_window("L8", "1.4.2", 0.02), CONTEXT, 500.0)["rule"] == "S10"
    # The analyst writes what the window shows and what it lacks beyond it; the check asks for it once, and only on such rows.
    plateau = _window("L8", "1.2.3", 0.02)
    kinds = ["weather", "service_demand", "control", "metering"]
    problems, _hints = grade_issues(plateau, _judged(plateau, kinds, scope=False), {plateau.id}, {})
    assert any("scope" in problem for problem in problems)
    assert grade_issues(plateau, _judged(plateau, kinds, scope=True), {plateau.id}, {}) == ([], [])
    drift = _window("L8", "1.4.2", 0.02)
    assert any("scope 只给" in problem for problem in grade_issues(drift, _judged(drift, kinds, scope=True), {drift.id}, {})[0])


def test_a_feature_row_weighs_weather_demand_control_and_metering() -> None:
    plateau = _window("L8", "1.2.3", 0.5)
    problems, _hints = grade_issues(plateau, _judged(plateau, ["production"], scope=True), {plateau.id}, {})
    lacking = next(problem for problem in problems if "1.3.1 环境耦合是未知" in problem)
    for name in ("天气", "实际服务需求", "控制", "计量"):
        assert name in lacking
    # Other lenses are not asked for them.
    other = _window("L4", None, 0.5)
    assert grade_issues(other, _judged(other, ["production"], scope=False), {other.id}, {}) == ([], [])


# The analyst's grading of each row in the scripted run; two rows share 缺条件 to see the order inside a group, and the
# 144 kWh row graded 不适用 comes after the 70 kWh one: the group decides first.
STATES = {
    "L1-AC1-stop": "supported",
    "M-night-AC1": "suspected",
    "L2c-LT1": "missing_conditions",
    "L1-IM1-between": "missing_conditions",
    "L4-LT1": "not_applicable",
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
        "state": STATES.get(row, "missing_conditions"),
        "anchor": OUTSIDE_KB,
        "necessary_evidence": [{"item": "开关记录", "status": "missing", "note": "问设备科要开关记录"}],
        "competing": [{"explanation": "作息变化", "kind": "schedule", "status": "retained", "how": "数据里没有作息记录", "minimal_evidence": "这几天的排班表"}],
        "confidence": "只有电表数据，最弱的是没有开关记录",
        "cites": [row, *(receipt["receipt"] for receipt in receipts if receipt["state"] == "ran")],
    }


class ToolAnalyst(Analyst):
    """Calls the read-only tools while judging, cites the receipts, and calls once more in the correction round."""

    def __init__(self) -> None:
        super().__init__()
        self.results: dict[str, list[dict[str, Any]]] = {}

    def __call__(self, message: Any) -> tuple[Any, ...]:
        task = _task(message.content)
        if task not in ("judge-system-tools", "fix-judgment-tools"):
            return super().__call__(message)
        value = _input_of(message.content)
        self.seen.setdefault(task, []).append(value)
        key = value["key"]
        base = {"run_id": value["run_id"], "key": key}
        if task == "fix-judgment-tools":
            fixed = json.loads(json.dumps(value["submission"]))
            for judgment in fixed["judgments"]:
                for cause in judgment["causes"]:
                    if any(cause["id"] in issue["key"] and judgment["candidate"] in issue["key"] for issue in value["check"]["issues"]):
                        cause["status"] = "open"
            meter = "AC1" if "动力站" in key else "IM1"
            calls = [("energy-read-data", {**base, "meter": meter, "start": "2026-03-09", "end": "2026-03-09", "step": "hour"})]

            def again(results: list[dict[str, Any]]) -> list[dict[str, Any]]:
                self.results.setdefault(key, []).extend(results)
                return [fixed]

            return ("tools_then_submit", calls, again)
        if "动力站" in key:
            calls = [
                ("energy-read-data", {**base, "meter": "AC1", "start": "2026-03-02", "end": "2026-03-08", "step": "day"}),
                ("energy-run-test", {**base, "row": "L9-没有这一行", "test": {"type": "concentrated"}}),
                ("energy-run-test", {**base, "row": "L1-AC1-stop", "test": {"type": "base_load_when_stopped"}}),
                ("energy-read-data", {**base, "meter": "AC1", "start": "2026-03-07", "end": "2026-03-07", "step": "hour"}),
            ]
        else:
            calls = [("energy-read-data", {**base, "meter": "LT1", "start": "2026-03-09", "end": "2026-03-13", "step": "day", "when": {"clock": "09:00-17:00"}})]

        def judged(results: list[dict[str, Any]]) -> list[dict[str, Any]]:
            self.results[key] = list(results)
            return [{"key": key, "judgments": [{**_judgment(entry), "grade": _grade(entry["id"], results)} for entry in value["judge"]]}]

        return ("tools_then_submit", calls, judged)


def _ledger_rows(path: Path) -> list[dict[str, Any]]:
    sheet = openpyxl.load_workbook(path, read_only=True)[LEDGER_SHEET]
    rows = list(sheet.iter_rows(values_only=True))
    header_row = next(number for number, row in enumerate(rows) if "编号" in row)
    header = rows[header_row]
    return [dict(zip(header, row, strict=False)) for row in rows[header_row + 1 :] if row[header.index("编号")]]


@pytest.mark.asyncio
async def test_judging_with_tools_grades_every_row_and_the_ledger_stands_until_a_person_chooses(tmp_path: Path) -> None:
    folder = _site(tmp_path / "data/site")
    # The test quota (the production one is still to be decided; the default 0 leaves the tools off).
    preferences = {"values": {"judge_tool_calls": {"value": 3, "source": "验收用的测试配置"}}}
    (folder / "preferences.yaml").write_text(yaml.safe_dump(preferences, allow_unicode=True), encoding="utf-8")
    bus = MessageBus()
    analyst = ToolAnalyst()
    binding = _binding(tmp_path, bus, analyst)
    bus_task = asyncio.create_task(bus.process_queue())
    try:
        accepted = await binding.start(UUID("60000000-0000-4000-8000-000000000101"), "energy-candidates", {"input_dir": "data/site"})
        run_id = accepted["run_id"]
        run = binding.get_run(run_id)
        register = _values(binding, run_id)["register"]
        data = json.loads((tmp_path / "Work/runs" / run_id / "energy/register.json").read_text(encoding="utf-8"))
        items = {item["id"]: item for item in data["items"]}

        # Q5: the run ends although the power station's quota ran out in the first turn.
        assert run["run"]["status"] == "completed", run["run"]
        assert "judge-system" not in analyst.seen and "fix-judgment" not in analyst.seen
        power = analyst.results["judge-动力站"]
        assert [entry["state"] for entry in power] == ["ran", "failed", "ran", "not_run", "not_run"]
        assert [entry["receipt"] for entry in power] == ["R1", "R2", "R3", "R4", "R5"]
        assert [entry["quota"]["left"] for entry in power] == [2, 1, 0, 0, 0]
        read, failed, tested, past = power[0], power[1], power[2], power[3]
        assert read["trace"]["object"]["meter"] == "AC1" and read["trace"]["window"]["from"] == "2026-03-02" and len(read["rows"]) == 7
        record = read["trace"]["records"][0]
        assert record["file"] and record["sha256"] and record["time_column"] and record["readings"] > 0
        assert "台账里没有这一行" in failed["why"] and failed["state_label"] == "失败"
        assert tested["trace"]["object"]["row"] == "L1-AC1-stop" and tested["result"] in ("supports", "contradicts", "cannot_test")
        assert "额度" in past["why"] and "rows" not in past
        # Each segment has its own quota, the correction round included.
        assert [entry["state"] for entry in analyst.results["judge-注塑车间"]] == ["ran", "ran"]
        assert data["judges"]["judge-动力站"]["receipts"] == [{key: value for key, value in entry.items() if key != "quota"} for entry in power]

        # Q3: the small row is in the judging and graded; the floors are facts on it.
        moulding = next(value for value in analyst.seen["judge-system-tools"] if value["key"] == "judge-注塑车间")
        small = next(entry for entry in moulding["judge"] if entry["id"] == "L1-IM1-between")
        assert "S2" in small["screen"] and any("P36" in text and "低于下限" in text for text in small["check_facts"])
        assert items["L1-IM1-between"]["grade_check"]["model"] == "missing_conditions"
        assert register["counts"]["graded"] == len([item for item in data["items"] if item["excess_kwh"] > 0])

        # Q2: environment coupling unknown, with what is missing, on every judged row and in the feature sheet.
        for brief in analyst.seen["judge-system-tools"]:
            for entry in brief["judge"]:
                assert entry["environment"]["status"] == "未知" and any("天气" in text for text in entry["environment"]["missing"])
        features = openpyxl.load_workbook(tmp_path / "Work/runs" / run_id / "energy/register.xlsx", read_only=True)["特征档案"]
        cells = {row[0]: " ".join(str(value) for value in row if value is not None) for row in features.iter_rows(values_only=True) if "1.3.1" in row}
        assert set(cells) == {"AC1", "IM1", "LT1"} and all("未知" in line and "缺：" in line and "天气" in line for line in cells.values())

        # The 支持 on receipts that did not run, a descriptive test and no survey quote: shown as 疑似 with what is missing.
        check = items["L1-AC1-stop"]["grade_check"]
        assert check["model"] == "supported" and check["checked"] == "suspected"
        assert any(reason.startswith("必要证据没齐") for reason in check["short"])
        assert any("随机对照" in reason for reason in check["short"]) and any("问卷原话" in reason for reason in check["short"])
        assert {entry["receipt"]: entry["state"] for entry in items["L1-AC1-stop"]["receipts"]} == {"R1": "ran", "R3": "ran", "R4": "not_run"}

        # Q7: grouped by the model's state in the stated order, then in-totals rows by excess, largest first.
        ordered = sorted(data["items"], key=lambda item: item["display_order"])
        rank = {GRADE_STATES[state]: number for number, state in enumerate(STATE_ORDER)}
        keys = [(rank[item["state_group"]], not item["in_totals"], -item["excess_kwh"]) for item in ordered]
        assert keys == sorted(keys)
        assert [item["id"] for item in ordered if item["id"] in STATES] == ["L1-AC1-stop", "M-night-AC1", "L2c-LT1", "L1-IM1-between", "L4-LT1"]
        assert data["display_order"]["text"] == ORDER_NOTE and data["display_order"]["states"] == [GRADE_STATES[state] for state in STATE_ORDER]
        sheet = _ledger_rows(tmp_path / "Work/runs" / run_id / "energy/register.xlsx")
        assert [row["编号"] for row in sheet] == [item["id"] for item in ordered]
        first = sheet[0]
        assert first["显示顺序"] == 1 and first["状态组"] == "支持" and first["机制状态（模型）"] == "支持"
        assert "必要证据没齐" in first["程序核对"] and "R4（未执行（额度用完）：不是已验证的证据）" in first["必要证据"]
        # The display order and the person's business priority are separate columns; the priority is the person's to fill.
        assert all(row["业务优先级"] in (None, "") and row["事件关系与唯一归属"] in (None, "") for row in sheet)
        assert "排序与分级" in openpyxl.load_workbook(tmp_path / "Work/runs" / run_id / "energy/register.xlsx", read_only=True).sheetnames

        # Q4: the candidates run writes the ledger only; no report until every row with an excess is chosen.
        written = [entry["path"] for entry in register["output_artifacts"]]
        assert not any("report" in path for path in written)
        with pytest.raises(CapabilityRunInputError, match="没有人选"):
            await binding.start(UUID("60000000-0000-4000-8000-000000000102"), "energy-report", {"source_run_id": run_id})
        with (tmp_path / "marks.csv").open("w", encoding="utf-8", newline="") as handle:
            writer = csv.writer(handle)
            writer.writerow(["编号", "核对码", "取舍", "理由", "选定参照", "业务优先级", "事件关系与唯一归属"])
            for item in ordered:
                if item["excess_kwh"] > 0:
                    choice = "保留" if item["id"] == "L1-AC1-stop" else "需补资料"
                    writer.writerow([item["id"], item["check_code"], choice, "人看过", "", "一" if item["id"] == "L1-AC1-stop" else "", ""])
        report_run = await binding.start(UUID("60000000-0000-4000-8000-000000000103"), "energy-report", {"source_run_id": run_id, "marks_file": "marks.csv"})
    finally:
        await binding.close()
        bus.shutdown()
        await bus_task

    assert binding.get_run(report_run["run_id"])["run"]["status"] == "completed"
    text = (tmp_path / "Work/runs" / report_run["run_id"] / "energy-report/report.md").read_text(encoding="utf-8")
    kept = text.split("## 保留的损耗项")[1].split("## 需补资料或待定的项")[0]
    assert "### L1-AC1-stop" in kept and "业务优先级（人填）：一" in kept and "分级（模型建议，未核实）：支持" in kept


@pytest.mark.parametrize("plain", ["judge-system", "fix-judgment"])
def test_the_tool_variant_of_a_judging_task_differs_only_by_the_tools(plain: str) -> None:
    # Turns with tools are not replayed on resume, so the tools have a task of their own (used only when P54 > 0); the two
    # must ask the same thing, or turning the quota on would change the judging itself.
    folder = Path(CAPABILITY_FILE).parent / "tasks"
    without = yaml.safe_load((folder / f"{plain}.yaml").read_text(encoding="utf-8"))
    with_tools = yaml.safe_load((folder / f"{plain}-tools.yaml").read_text(encoding="utf-8"))
    assert with_tools.pop("tools") == ["energy-read-data", "energy-run-test"] and "tools" not in without
    added = [line for line in with_tools["constraints"] if line not in without["constraints"]]
    assert len(added) == 1 and "energy-read-data" in added[0]
    assert [line for line in with_tools["constraints"] if line not in added] == without["constraints"]
    for key in set(without) - {"id", "description", "constraints"}:
        assert with_tools[key] == without[key], key
