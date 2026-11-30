"""A step in a meter's own hours (L7): the program's facts about it, and the one place a model's view enters the screening (S14).

- Schedule: a rise that keeps out of the hours the whole plant stands still
  (by power) is told apart from one that falls in them as often as they come;
  with no such hours, or stops on only a few days (repairs, not a routine),
  there is nothing to tell.
- Return: a step that comes back down later says so, with the date and how
  much of the rise went.
- Together: other meters stepping near the same date are listed.
- S14: a step the model calls seasonal or planned, citing the row's date and
  meter, is pending only when the schedule fact agrees; otherwise the row
  stays as screened and both views are written beside it.  Only L7 rows.
- S15: a valid row on the same meter sharing at least P13 of its own excess
  with that step row is the same change seen by another lens and follows it
  to pending; a row that only touches the step, or one on another meter, or
  one beside a step that stayed valid, keeps its result.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np

from manyselves.capabilities.energy_efficiency.domain.grid import Grid
from manyselves.capabilities.energy_efficiency.domain.ledger import (
    step_change_problems,
    step_followers,
)
from manyselves.capabilities.energy_efficiency.domain.lenses import Candidate, _Lenses
from manyselves.capabilities.energy_efficiency.domain.screen import ScreenContext, screen
from tests.capabilities.energy_efficiency.test_energy_audit_fixes import _Foundation, _grid, _params

ONSET = 21  # a Monday, three weeks in


def _axes(days: int) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    cells = days * 96
    hours = (np.arange(cells) % 96) / 4.0
    day = np.arange(cells) // 96
    weekday = day % 7  # 2026-03-02 is a Monday: 0 Monday … 6 Sunday
    working = (weekday < 6) & (hours >= 6) & (hours < 22)  # Monday to Saturday, two shifts
    office = (weekday < 5) & (hours >= 8) & (hours < 18)
    return hours, day, working, office


def _meter(rng: np.random.Generator, days: int, extra: np.ndarray | None = None) -> np.ndarray:
    """A day shift (30 kW 8-18 h Monday to Saturday, 4 kW otherwise)."""

    hours, day, _working, _office = _axes(days)
    power = np.where((day % 7 < 6) & (hours >= 8) & (hours < 18), 30.0, 4.0) * (1 + 0.03 * rng.standard_normal(days * 96))
    return power if extra is None else power + extra


def _steps(tmp_path: Path, days: int = 70, office_until: int | None = None) -> tuple[dict[str, Candidate], Grid]:
    """Meter A switched on in office hours from day 21 (until ``office_until``), meter B on every night from day 21, C unchanged."""

    rng = np.random.default_rng(21)
    hours, day, working, office = _axes(days)
    on = office & (day >= ONSET) & (day < (office_until or days))
    night = (hours < 6) & (day >= ONSET)
    grid = _grid(
        tmp_path,
        {"A": _meter(rng, days, np.where(on, 10.0, 0.0)), "B": _meter(rng, days, np.where(night, 6.0, 0.0)), "C": _meter(rng, days)},
        stop=~working,
    )
    lenses = _Lenses(grid, _Foundation(), _params(), [])
    lenses.driven()
    lenses.own_step()
    rows = {candidate.meter: candidate for candidate in lenses.candidates if candidate.lens == "L7"}
    for row in rows.values():
        row.details["stability"] = {}
    return rows, grid


def _cause(row: Candidate, cause: str = "seasonal") -> dict[str, object]:
    return {"cause": cause, "date": row.details["date"], "meter_basis": row.meter, "reason": "测试", "basis": []}


def test_the_schedule_tells_an_onset_in_working_hours_from_something_left_on_at_night(tmp_path: Path) -> None:
    rows, _grid_ = _steps(tmp_path)
    assert set(rows) == {"A", "B"}
    onset, night = rows["A"].details["schedule"], rows["B"].details["schedule"]
    assert onset["avoids_stop"] is True and onset["rise_in_stop_share"] == 0.0 and onset["ratio"] == 0.5
    assert 0.3 < onset["stop_time_share"] < 0.6
    assert night["avoids_stop"] is False and night["rise_in_stop_share"] > 0.95 > night["stop_time_share"]
    # Both stepped in the same days: each lists the other; C was looked at but had no step.
    assert [entry["meter"] for entry in rows["A"].details["together"]["meters"]] == ["B"]
    assert [entry["meter"] for entry in rows["B"].details["together"]["meters"]] == ["A"]
    # Seven weeks after the step and no return.
    revert = rows["A"].details["revert"]
    assert revert["found"] is False and revert["text"].endswith("天没回落") and revert["days_after"] >= 49


def test_a_step_that_comes_back_down_says_when_and_how_much(tmp_path: Path) -> None:
    # Twenty weeks: on from week 3 to week 17, as a cooling season would be; the night load stays.  (The step falls
    # on the weekend before the Monday it started: nothing changed on Saturday or Sunday.)
    rows, _grid_ = _steps(tmp_path, days=140, office_until=119)
    revert = rows["A"].details["revert"]
    assert "2026-03-21" <= rows["A"].details["date"] <= "2026-03-23"
    assert revert["found"] is True and "2026-06-27" <= revert["date"] <= "2026-06-29" and revert["share_of_rise"] > 0.85
    assert rows["B"].details["revert"]["found"] is False
    # What went is said in energy: the three levels per day and the share of the rise between them, not the share of
    # the hours' deviations the day was found by.
    low, high, now = (revert[key] for key in ("before_kwh_per_day", "raised_kwh_per_day", "after_back_kwh_per_day"))
    assert low < high and abs(now - low) < 0.25 * (high - low)  # weekends fall differently on each side
    assert abs(revert["share_of_rise_kwh"] - (high - now) / (high - low)) < 0.01
    assert "日均台阶前" in revert["text"] and f"这天以后 {now:.0f} kWh" in revert["text"] and ("还比台阶前高" in revert["text"]) == (now > low)


def test_without_plant_stops_the_schedule_cannot_tell(tmp_path: Path) -> None:
    rng = np.random.default_rng(22)
    _hours, day, _working, office = _axes(70)
    grid = _grid(tmp_path, {"A": _meter(rng, 70, np.where(office & (day >= ONSET), 10.0, 0.0))})
    lenses = _Lenses(grid, _Foundation(), _params(), [])
    lenses.driven()
    lenses.own_step()
    (row,) = [candidate for candidate in lenses.candidates if candidate.lens == "L7"]
    assert row.details["schedule"]["avoids_stop"] is None and row.details["schedule"]["text"].startswith("判断不了")


def test_a_plant_that_stops_only_for_repairs_has_no_routine_to_tell_by(tmp_path: Path) -> None:
    # Around the clock but for two twelve-hour repairs in the daytime: a heater left on every night keeps out of
    # those hours by chance, so the schedule cannot tell, rather than call it an onset.
    rng = np.random.default_rng(23)
    hours, day, _working, _office = _axes(70)
    repairs = ((day == 30) | (day == 50)) & (hours >= 8) & (hours < 20)
    grid = _grid(tmp_path, {"B": _meter(rng, 70, np.where((hours < 6) & (day >= ONSET), 6.0, 0.0))}, stop=repairs)
    lenses = _Lenses(grid, _Foundation(), _params(), [])
    lenses.driven()
    lenses.own_step()
    (row,) = [candidate for candidate in lenses.candidates if candidate.lens == "L7"]
    schedule = row.details["schedule"]
    assert schedule["avoids_stop"] is None and schedule["stop_days"] == 2 and "不是日常作息" in schedule["text"]


def test_the_model_and_the_program_both_have_to_agree_for_a_step_to_wait(tmp_path: Path) -> None:
    rows, grid = _steps(tmp_path)
    context = ScreenContext(_params(), {meter: grid.total(meter) for meter in grid.meters}, {meter: 1.0 for meter in grid.meters})
    onset, night = rows["A"], rows["B"]
    assert screen(onset, context, onset.excess)["rule"] == "S0"
    # Seasonal or planned, and the rise keeps out of the plant's stopped hours: pending, never invalid.
    for cause in ("seasonal", "planned"):
        outcome = screen(onset, context, onset.excess, step=_cause(onset, cause))
        assert (outcome["result"], outcome["rule"]) == ("待定", "S14") and outcome["measured"]["step_cause"] == cause
    # The model says seasonal but the rise falls in the stopped hours: still valid, both views written beside it.
    outcome = screen(night, context, night.excess, step=_cause(night))
    assert (outcome["result"], outcome["rule"]) == ("有效", "S0")
    assert "模型认为是季节性" in outcome["note"] and "落在全厂停的时段" in outcome["note"]
    # A step the model reads as waste, or cannot tell, is screened as before.
    for cause in ("waste_like", "cannot_tell"):
        outcome = screen(onset, context, onset.excess, step=_cause(onset, cause))
        assert outcome["rule"] == "S0" and "note" not in outcome
    # Only steps: the same view on a row of another lens is not read.
    other = Candidate(
        id="L1-A", lens="L1", meter="A", part=None, title="", selection="", levels=onset.levels, default=onset.default, cells=onset.cells, details=dict(onset.details)
    )
    assert screen(other, context, other.excess, step=_cause(onset))["rule"] == "S0"


def test_the_program_checks_only_that_the_view_cites_this_row_date_and_meter(tmp_path: Path) -> None:
    rows, grid = _steps(tmp_path)
    onset = rows["A"]
    good = _cause(onset)
    assert step_change_problems(grid, onset, good) == []
    assert "台阶日期" in step_change_problems(grid, onset, {**good, "date": "2026-07-17"})[0]
    assert "表名或分组" in step_change_problems(grid, onset, {**good, "meter_basis": "暖通"})[0]


def _row(name: str, lens: str, meter: str, like: Candidate, cells: np.ndarray) -> Candidate:
    return Candidate(id=f"{lens}-{name}", lens=lens, meter=meter, part=None, title="", selection="", levels=like.levels, default=like.default, cells=cells, details={"stability": {}})


def test_rows_made_of_the_same_step_follow_it_to_pending(tmp_path: Path) -> None:
    rows, grid = _steps(tmp_path)
    context = ScreenContext(_params(), {meter: grid.total(meter) for meter in grid.meters}, {meter: 1.0 for meter in grid.meters})
    onset, night = rows["A"], rows["B"]
    share = float(_params().value("overlap_group_share"))
    elsewhere = np.zeros_like(onset.cells)
    elsewhere[: grid.cells // 4] = onset.excess / (grid.cells // 4)  # the first weeks, before the step
    inside = _row("inside", "L2c", "A", onset, 0.6 * onset.cells)  # all of it in the step's raised hours
    touching = _row("touching", "L4", "A", onset, 0.5 * share * onset.cells + elsewhere)
    beside_night = _row("night", "L2c", "B", night, 0.6 * night.cells)
    rows_all = [onset, night, inside, touching, beside_night]
    screening = {row.id: screen(row, context, row.excess) for row in rows_all}
    assert all(entry["rule"] == "S0" for entry in screening.values())
    screening[onset.id] = screen(onset, context, onset.excess, step=_cause(onset))
    screening[night.id] = screen(night, context, night.excess, step=_cause(night))
    assert (screening[onset.id]["rule"], screening[night.id]["rule"]) == ("S14", "S0")
    step_followers(grid, rows_all, screening, share)
    follower = screening[inside.id]
    assert (follower["result"], follower["rule"]) == ("待定", "S15")
    assert follower["measured"]["step_row"] == onset.id and follower["measured"]["shared_share"] == 1.0
    assert onset.id in follower["note"] and onset.details["date"] in follower["note"]
    # Only touching the step (its share of its own excess under P13): kept; so is a row beside a step that stayed valid.
    assert screening[touching.id]["measured"].get("step_row") is None
    assert screening[touching.id]["rule"] == "S0" and screening[beside_night.id]["rule"] == "S0"
    # Never further than pending: an invalid or already pending row is left as it was.
    screening[inside.id] = {**screen(inside, context, inside.excess), "result": "无效", "rule": "S2"}
    step_followers(grid, rows_all, screening, share)
    assert screening[inside.id]["rule"] == "S2"
