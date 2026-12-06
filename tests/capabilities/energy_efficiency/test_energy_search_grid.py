"""Where to look: every meter against seven families of comparison, the clues the program finds there, and what the plan and the checks do with them.

The plant is ``second_plant`` (sintering, invented).  The program never reads
its answer key; the tests below read it after the fact, to see that a clue
stands where something was planted and that the comparison that tells a
planted loss from a planted necessity (N3: the night before a working day
stores cold for it) falls on the right side.
"""

from __future__ import annotations

import shutil
from typing import Any

import numpy as np
import pandas as pd
import pytest

from manyselves.capabilities.energy_efficiency.domain.analysis import lens_step
from manyselves.capabilities.energy_efficiency.domain.diagnosis import (
    PLAN_FILE,
    check_report,
    plan_step,
    question_clues,
)
from manyselves.capabilities.energy_efficiency.domain.diagnosis_assume import numbers_of
from manyselves.capabilities.energy_efficiency.domain.diagnosis_base import (
    build_base,
    load_base,
    reading,
    save_base,
)
from manyselves.capabilities.energy_efficiency.domain.diagnosis_forms import Finding
from manyselves.capabilities.energy_efficiency.domain.diagnosis_ground import (
    amount_value,
    clue_issues,
    is_evidence,
)
from manyselves.capabilities.energy_efficiency.domain.foundation import build_foundation
from manyselves.capabilities.energy_efficiency.domain.grid import load_grid
from manyselves.capabilities.energy_efficiency.domain.ledger import compose
from manyselves.capabilities.energy_efficiency.domain.prepare import parse_inputs, profile_meters
from manyselves.capabilities.energy_efficiency.domain.search_grid import (
    FAMILIES,
    clue_place,
    idle_by_lead,
    master_of,
    plant_active,
    rest_days,
)
from manyselves.capabilities.energy_efficiency.domain.store import SiteData, read_json
from tests.capabilities.energy_efficiency.second_plant import answer_key, write_plant
from tests.capabilities.energy_efficiency.support import start_candidates

RUN = "plant2-grid"


@pytest.fixture(scope="module")
def site(tmp_path_factory: pytest.TempPathFactory) -> SiteData:
    work = tmp_path_factory.mktemp("plant2grid")
    write_plant(work / "data/site")
    start_candidates(work, RUN, {"input_dir": "data/site"})
    for compute in (parse_inputs, profile_meters, build_foundation, lens_step):
        compute(work, RUN)
    found = SiteData(work, RUN)
    save_base(found, build_base(found, compose(found)))
    yield found
    shutil.rmtree(work, ignore_errors=True)


def _grid(site: SiteData) -> dict[str, Any]:
    return load_base(site)["search_grid"]


def _clues(site: SiteData, meter: str, family: str, kind: str | None = None) -> list[dict[str, Any]]:
    return [entry for entry in _grid(site)["clues"] if entry["meter"] == meter and entry["family"] == family and (kind is None or entry["kind"] == kind)]


# The cells -------------------------------------------------------------------------------


def test_every_meter_has_seven_cells_and_every_clue_a_number_an_amount_and_its_knowledge(site: SiteData) -> None:
    grid = _grid(site)
    base = load_base(site)
    assert [row["meter"] for row in grid["cells"]] == [entry["meter"] for entry in base["meters"]]
    assert all(len(row["cells"]) == len(FAMILIES) for row in grid["cells"])
    assert [entry["id"] for entry in grid["clues"]] == [f"G{number}" for number in range(1, len(grid["clues"]) + 1)]
    p36 = float(base["parameters"]["P36"])
    known = {entry["id"] for entry in base["knowledge"]}
    for entry in grid["clues"]:
        assert entry["kwh"] is not None and entry["kwh"] >= p36, entry
        assert entry["kb"] and set(entry["kb"]) <= known, entry
        assert entry["decisive"] == bool(entry["told_apart"])
    placed = {name for row in grid["cells"] for cell in row["cells"] for name in cell["clues"]}
    assert placed == {entry["id"] for entry in grid["clues"]}
    lines_without = [row for row in grid["cells"] if row["meter"] in ("AC", "CH", "OF")]
    assert all(row["cells"][2].get("na") and row["cells"][3].get("na") for row in lines_without)  # no batches: same task and preparation do not apply
    assert grid["counts"]["empty"] > 0  # a cell nobody saw anything in is counted, not hidden


def test_the_planted_losses_have_a_clue_where_the_lenses_drew_no_row(site: SiteData) -> None:
    """S5 idle compressors, S6 cold stored before a rest day, S7 pumps with the chiller off, S8 the office on rest days, S4 a furnace holding over long gaps."""

    key = {entry["id"] for entry in answer_key()["planted"]}
    assert {"S4", "S5", "S6", "S7", "S8"} <= key
    assert _clues(site, "AC", "停时/空档", "idle")  # S5
    lead = _clues(site, "CH", "跟随需求", "lead")  # S6
    assert lead and lead[0]["decisive"] and lead[0]["numbers"]["far_kw"] >= 0.7 * lead[0]["numbers"]["near_kw"]
    pair = _clues(site, "CP", "跟随需求", "pair")  # S7, by the rule that pumps serve the chiller
    assert pair and pair[0]["decisive"] and pair[0]["numbers"]["main"] == "CH"
    rest = _clues(site, "OF", "跟随需求", "rest")  # S8
    assert rest and rest[0]["decisive"]
    assert _clues(site, "F2", "跟随需求", "lead")  # S4
    assert _clues(site, "F2", "同任务", "task")  # S2: the same products on F1 and F3 take less


def test_the_necessary_ones_get_no_decisive_clue(site: SiteData) -> None:
    """N1 the nitrogen plant runs all day, N4 the waste water plant runs all day: their idle energy is a clue, but nothing tells them apart as not following."""

    for meter in ("N2", "WW"):
        assert not [entry for entry in _grid(site)["clues"] if entry["meter"] == meter and entry["decisive"]]
    assert not _clues(site, "F1", "跟随需求", "lead") and not _clues(site, "F3", "跟随需求", "lead")  # N5: short gaps held, long ones not


def test_cold_stored_before_a_working_day_is_not_in_the_far_cells(site: SiteData) -> None:
    """N3: the night before a working day (Sunday night too) stores cold for it; the night before a rest day does not need to (S6)."""

    g = load_grid(site)
    active, _ = master_of(g, "CH", plant_active(g))
    far = idle_by_lead(g, "CH", active)["far_mask"]
    rest = rest_days(g)
    stamps = pd.DatetimeIndex(g.time)
    night = (g.minute >= 23 * 60) | (g.minute < 7 * 60)
    morning = (stamps + pd.Timedelta(hours=1)).normalize()
    before_rest, before_work = [], []
    for day in sorted(set(morning[night])):
        name = day.date().isoformat()
        if name not in g.day_keys:
            continue
        share = float(far[night & (morning == day)].mean())
        (before_rest if rest[g.day_keys.index(name)] else before_work).append(share)
    assert before_rest and before_work
    assert np.mean(before_work) < 0.05
    assert np.mean(before_rest) > 0.5


def test_the_model_reads_the_clues_and_the_profiles_not_the_cells(site: SiteData) -> None:
    sent = reading(load_base(site))["search_grid"]
    assert sent["clues"] and "numbers" not in sent["clues"][0] and "cells" not in sent
    assert sent["profiles"] and sent["method"]


# The plan ---------------------------------------------------------------------------------


def test_the_plan_places_each_clue_once_and_lists_the_ones_nobody_placed(site: SiteData) -> None:
    clues = [entry["id"] for entry in _grid(site)["clues"]]
    rows = [entry["id"] for entry in load_base(site)["differences"]]
    plan = {
        "key": "PLAN",
        "questions": [
            {"id": "Q1", "question": "冷站该停的时候为什么还开？", "rows": rows[:1], "clues": clues[:2]},
            {"id": "Q2", "question": "只有线索的题", "clues": [clues[2], clues[1], "G999"]},
            {"id": "Q3", "question": "搜索题一", "rows": []},
        ],
        "leftovers": [{"clues": [clues[3]], "why": "看过不值得：量被差额包含"}, {"clues": [clues[4]], "why": ""}],
    }
    kept = plan_step(site, plan)
    assert kept["questions"][0]["question"]["clues"] == clues[:2]
    assert kept["questions"][1]["question"]["clues"] == [clues[2]]
    assert any("已经归到 Q1" in problem for problem in kept["problems"]) and any("没有这条线索 G999" in problem for problem in kept["problems"])
    assert any("没写为什么" in problem for problem in kept["problems"])
    assert kept["unplaced_clues"] == clues[5:]
    assert not any("搜索题最多" in problem for problem in kept["problems"])  # a question with clues is no search
    places = clue_place(read_json(site.path(PLAN_FILE)))
    assert places[clues[0]] == ("question", "Q1") and places[clues[3]][0] == "leftover"


# The checks -------------------------------------------------------------------------------


def _finding(**change: Any) -> dict[str, Any]:
    value = {
        "key": "ask-Q1",
        "question": "Q1",
        "state": "observed",
        "answer": "冷站在不生产的夜里照样开。",
        "conclusion": {"text": "按〔AS-1〕定为正常蓄冷，不当一件事。", "mechanism": "机制未决", "suggestion": "drop", "assumes": ["AS-1"], "cites": [], "alternatives": [{"explanation": "不随第二天要不要用", "amount": "0", "suggestion": "keep"}]},
        "rows": [],
    }
    value.update(change)
    return Finding.model_validate(value).model_dump(mode="json")


def test_a_decisive_clue_overruled_by_an_assumption_goes_back(site: SiteData) -> None:
    lead = _clues(site, "CH", "跟随需求", "lead")[0]["id"]
    receipts = {"R1": {"receipt": "R1", "state": "ran", "tool": "energy-meter-reading", "request": {"meter": "CH"}}}
    numbers = numbers_of(site, receipts, {"assumptions": [{"id": "AS-1", "topic": "蓄冷", "rule": "夜里蓄冷都算正常"}]})
    assert is_evidence(lead, numbers)  # the program's comparison may exclude an explanation, like a receipt that ran
    silent = clue_issues(_finding(), [lead], [], numbers)
    assert len(silent) == 1 and "没有回应" in silent[0]
    by_assumption = clue_issues(_finding(evidence=f"线索显示夜里一样开〔{lead}〕。"), [lead], [], numbers)
    assert len(by_assumption) == 1 and "已经把几种解释分开了" in by_assumption[0] and "按假设" in by_assumption[0]
    waiting = _finding(evidence=f"线索显示夜里一样开〔{lead}〕。")
    waiting["conclusion"]["suggestion"] = "needs_data"
    assert "等记录" in clue_issues(waiting, [lead], [], numbers)[0]
    refuted = _finding(against=f"取数显示一天以上的那些夜里在给检测室供冷〔{lead}、R1〕。")
    assert clue_issues(refuted, [lead], [], numbers) == []
    kept = _finding(evidence=f"线索显示夜里一样开〔{lead}〕。")
    kept["conclusion"]["suggestion"] = "keep"
    assert clue_issues(kept, [lead], [], numbers) == []
    near = clue_issues(_finding(), [], [lead], numbers)  # a decisive clue nobody placed, on the meter of the question's rows
    assert len(near) == 1 and "已经把几种解释分开了" in near[0]
    assert amount_value(f"{_clues(site, 'CH', '跟随需求', 'lead')[0]['kwh']:,.0f} kWh〔{lead}〕", numbers) is not None  # an amount may be copied from a clue


def test_the_question_s_clues_come_from_the_plan(site: SiteData) -> None:
    clues = [entry["id"] for entry in _grid(site)["clues"]]
    plan_step(site, {"key": "PLAN", "questions": [{"id": "Q1", "question": "一", "rows": [], "clues": clues[:1]}], "leftovers": []})
    numbers = numbers_of(site, {}, {"assumptions": []})
    own, near = question_clues(site, "ask-Q1", numbers)
    assert own == clues[:1] and near == []


def test_a_clue_nobody_placed_or_cited_is_an_issue_of_the_text(site: SiteData) -> None:
    clues = [entry["id"] for entry in _grid(site)["clues"]]
    numbers = numbers_of(site, {}, {"assumptions": []})
    report = {"key": "WRITE", "headline": "一页", "limits": "", "asks": [], "actions": [], "sections": [{"id": "Q1", "title": "冷站", "state": "observed", "body": f"夜里照样开〔{clues[0]}〕。", "rows": [], "claims": []}], "leftovers": [{"rows": [], "clues": [clues[1]], "why": "要现场确认检测室夜里要不要冷"}]}
    issues, _hints = check_report(report, numbers, 6, {clues[2]: ("question", "Q1")})
    missing = [item["problem"] for item in issues if item["key"] == "clues"]
    assert len(missing) == 1 and set(missing[0].split("：")[1].split("、")) == set(clues[3:])
    report["leftovers"][0]["why"] = ""
    issues, _hints = check_report(report, numbers, 6, {name: ("question", "Q1") for name in clues[2:]})
    assert [item["key"] for item in issues if clues[1] in item["problem"]] == ["leftovers"]
