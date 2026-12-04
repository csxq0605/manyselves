"""The references must carry information, the tests read enough data in a stated direction against a baseline, and a survey basis quotes the answer.

A row is pending when a reference favourable to the meter leaves too little
or when its reference days are no better than days picked at random (S6).
A test answers 是 only with enough full days or batches, in the direction
the analyst wrote, beyond what shuffling gives.  A survey basis quotes the
answer's own words; the analyst's reading is apart and, put on the axes,
laid beside the data.  A cause is kept only when something supports it.
"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from typing import Any

import numpy as np

from manyselves.capabilities.energy_efficiency.domain.analysis import check_judgment
from manyselves.capabilities.energy_efficiency.domain.probes import TestRequest as ProbeRequest
from manyselves.capabilities.energy_efficiency.domain.probes import decompose, run_test
from manyselves.capabilities.energy_efficiency.domain.store import SiteData, write_json
from tests.capabilities.energy_efficiency.test_energy_lenses import (
    NOT_A_LOSS,
    PLAIN,
    RUN,
    STOP_KEY,
    _apply,
    _event_of,
    _item,
    _judge,
    _ledger,
    _levels,
    _look,
    _ready,
)

SHIFTS = {"id": "Q1", "row": 2, "topic": "班次", "question": "每天几个班？", "answer": "各厂通常周日单休；（8-20，两班），旺季周日加班", "status": "已答复", "confirmed": True}
LIGHT = {"id": "Q2", "row": 3, "topic": "照明", "question": "照明怎么开？", "answer": "车间照明早 7 点开、晚 10 点关", "status": "已答复", "confirmed": True}


def _test(tmp_path: Path, candidate: Any, **request: Any) -> dict[str, Any]:
    ledger = _ledger(tmp_path)
    return run_test(ledger.grid, candidate, ProbeRequest(**request), ledger.params, {}, ledger.lens_run.batches)


def _with_daily(tmp_path: Path, candidate_id: str, per_day: list[float]) -> Any:
    """The row with its excess replaced: ``per_day`` kWh on one cell of each full day of its meter."""

    ledger = _ledger(tmp_path)
    grid = ledger.grid
    candidate = ledger.by_id[candidate_id]
    full = np.flatnonzero(grid.full_days(candidate.meter))
    cells = np.zeros(grid.cells)
    for day, amount in zip(full, per_day, strict=False):
        cells[np.flatnonzero(grid.day == day)[40]] = amount
    return replace(candidate, cells=cells)


def _lit_look(*extra: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """The moulding-shop look on the site with the extra lights: every large difference adopted, the residual trigger answered."""

    items = [_item("I1", ["L2c-LT1", "L4-LT1"], title="三天白天加灯"), _item("I2", ["L2a-IM1"], title="长批次单耗高"), *extra]
    triggers = [{"trigger": "T-RES-LT1", "disposition": "possible_waste", "items": ["I1"], "note": "三天白天加灯"}]
    return {"look-注塑车间": _look("look-注塑车间", items, triggers=triggers)}


def test_a_favourable_reference_that_leaves_too_little_is_a_fact_not_a_wait(tmp_path: Path) -> None:
    tools, _looks = _ready(tmp_path, {"screen_min_kwh": 10, "screen_min_share": 0.0})
    _apply(tmp_path, tools, PLAIN)
    ledger = _ledger(tmp_path)
    lunch = ledger.by_id["L1-IM1-between"]
    # The moulding machine sits at 8 kW (its LOW band) between batches: over the 1 kW floor that is 70 kWh,
    # over its own standby level nothing. Taking the standby as necessary leaves nothing: the conclusion turns on
    # the reference, which the person picks (知识库 1929), so the row says so and is not held as 待定 for it.
    assert _levels(lunch) == {"零": 80.0, "底功率": 70.0, "待机档": 0.0}
    assert next(level for level in lunch.levels if level["label"] == "待机档")["favourable"] is True
    screened = ledger.screening["L1-IM1-between"]
    assert screened["rule"] != "S6" and screened["measured"]["sensitivity"] == ["favourable_small"]
    assert screened["measured"]["favourable_kwh"] == 0.0


def test_reference_days_no_better_than_random_make_the_row_pending(tmp_path: Path) -> None:
    tools, _looks = _ready(tmp_path, extra_light=True)
    _apply(tmp_path, tools, _lit_look())
    ledger = _ledger(tmp_path)
    null = ledger.by_id["L2c-LT1"].details["null"]
    # Lighting does not follow production: reference days matched on production are as good as days at random.
    assert null["draws"] == 1000 and null["share_as_small"] > 0.05
    assert ledger.screening["L2c-LT1"]["rule"] == "S6"


def test_change_at_date_needs_enough_days_a_direction_and_more_than_chance(tmp_path: Path) -> None:
    _ready(tmp_path, {"probe_min_days": 5})
    grid = _ledger(tmp_path).grid
    full = [grid.day_keys[day] for day in np.flatnonzero(grid.full_days("AC1"))]
    step = _with_daily(tmp_path, "L1-AC1-stop", [10.0] * 6 + [40.0] * (len(full) - 6))
    date = full[6]
    assert _test(tmp_path, step, type="change_at_date", date=date, expect="higher")["result"] == "supports"
    # The same step, the other way: the excess did not fall.
    assert _test(tmp_path, step, type="change_at_date", date=date, expect="lower")["result"] == "contradicts"
    # No direction, or too few days after the date: nothing to say.
    assert _test(tmp_path, step, type="change_at_date", date=date)["result"] == "cannot_test"
    late = _test(tmp_path, step, type="change_at_date", date=full[-2], expect="higher")
    assert late["result"] == "cannot_test" and "P48" in late["why"]
    # Day-to-day noise with no step: a date picked anywhere is no better than in shuffled order.
    noise = _with_daily(tmp_path, "L1-AC1-stop", [10.0, 30.0, 12.0, 28.0, 11.0, 29.0, 13.0, 27.0, 10.0, 30.0, 12.0, 28.0, 11.0, 29.0])
    answer = _test(tmp_path, noise, type="change_at_date", date=date, expect="higher")
    assert answer["result"] == "contradicts" and answer["measured"]["share_as_large_shuffled"] > 0.05


def test_a_change_says_how_much_fell_on_each_side_and_over_how_many_hours(tmp_path: Path) -> None:
    # Two heavy days early, then a little on every day: the daily mean falls to a fifth, yet most of the energy is
    # after the date.  The means alone would read as "nearly gone".
    _ready(tmp_path, {"probe_min_days": 5})
    ledger = _ledger(tmp_path)
    full = [ledger.grid.day_keys[day] for day in np.flatnonzero(ledger.grid.full_days("AC1"))]
    row = _with_daily(tmp_path, "L1-AC1-stop", [0.0, 0.0, 0.0, 50.0, 50.0] + [12.0] * (len(full) - 5))
    measured = _test(tmp_path, row, type="change_at_date", date=full[5], expect="lower")["measured"]
    later = 12.0 * (len(full) - 5)
    assert (measured["before_kwh"], measured["after_kwh"]) == (100.0, later)
    assert (measured["before_days_with_it"], measured["after_days_with_it"]) == (2, len(full) - 5)
    step = ledger.grid.step_h
    assert (measured["before_hours"], measured["after_hours"]) == (round(2 * step, 1), round((len(full) - 5) * step, 1))
    assert abs(measured["before_mean_kw"] - 50.0 / step) < 0.01 and abs(measured["after_mean_kw"] - 12.0 / step) < 0.01
    # The program's own split of the row carries the same figures, for the day it picked.
    change = decompose(ledger.grid, _with_daily(tmp_path, "L1-AC1-stop", [50.0] * 7 + [1.0] * (len(full) - 7)))["change"]
    assert change["date"] == full[7] and change["before_kwh"] == 350.0 and change["after_days_with_it"] == len(full) - 7


def test_a_fitted_line_says_nothing_about_when(tmp_path: Path) -> None:
    _ready(tmp_path, {"probe_min_days": 5})
    ledger = _ledger(tmp_path)
    full = [ledger.grid.day_keys[day] for day in np.flatnonzero(ledger.grid.full_days("AC1"))]
    rising = _with_daily(tmp_path, "L1-AC1-stop", [float(day) for day in range(len(full))])
    # A straight line "changes" wherever it is split: the day is not told, and the answer says how many others there are.
    plain = _test(tmp_path, rising, type="change_at_date", date=full[6], expect="higher")
    assert plain["result"] == "supports" and plain["measured"]["also_held"]["dates"] >= 2 and plain["measured"]["also_held"]["of"] == len(full) - 9
    # On a row whose days are a fitted line the tests over time are not run, and no day, share or correlation is given.
    drift = replace(rising, details={**rising.details, "feature": "1.4.2"})
    for asked in ({"type": "change_at_date", "date": full[6], "expect": "higher"}, {"type": "concentrated"}, {"type": "independent_of_production"}, {"type": "in_selection", "when": {"dates": [f"{full[6]}..{full[-1]}"]}}):
        answer = _test(tmp_path, drift, **asked)
        assert answer["result"] == "cannot_test" and "拟合的一条直线" in answer["why"] and not answer["baseline"]
    assert _test(tmp_path, drift, type="base_load_when_stopped")["result"] != "cannot_test" or "直线" not in _test(tmp_path, drift, type="base_load_when_stopped")["why"]
    shape = decompose(ledger.grid, drift)
    assert all(shape[name] is None for name in ("change", "top_days_share", "production_correlation", "weekday_share")) and shape["hours"] == decompose(ledger.grid, rising)["hours"]
    # A window the program picked says so: before and after it there is nothing by definition.
    window = replace(rising, lens="L7")
    assert "按定义是 0" in _test(tmp_path, window, type="change_at_date", date=full[6], expect="higher")["why"]


def test_a_selection_is_compared_with_the_hours_it_holds(tmp_path: Path) -> None:
    _ready(tmp_path)
    ledger = _ledger(tmp_path)
    grid = ledger.grid
    candidate = ledger.by_id["L1-AC1-stop"]
    even = replace(candidate, cells=np.where(grid.ok_of("AC1"), 1.0, 0.0))
    # 20 hours of 24 hold 83 % of an even excess: more than half, but no denser than the rest.
    spread = _test(tmp_path, even, type="in_selection", when={"clock": "02:00-22:00"})
    assert spread["result"] == "contradicts" and spread["measured"]["share"] > 0.5 and spread["measured"]["lift"] == 1.0
    night = replace(candidate, cells=np.where(grid.ok_of("AC1") & (grid.minute >= 22 * 60), 1.0, 0.0) + np.where(grid.ok_of("AC1"), 0.01, 0.0))
    assert _test(tmp_path, night, type="in_selection", when={"clock": "22:00-00:00"})["result"] == "supports"


def test_batch_shape_tells_power_from_time(tmp_path: Path) -> None:
    _ready(tmp_path)
    long_batches = _ledger(tmp_path).by_id["L2a-IM1"]
    # The batches over the quartile ran 4.5 h for 100 件, the others 3.5 h, both at 30 kW: longer, not harder.
    assert _test(tmp_path, long_batches, type="batch_shape", time="longer")["result"] == "supports"
    hotter = _test(tmp_path, long_batches, type="batch_shape", power="higher", time="same")
    assert hotter["result"] == "contradicts"
    assert hotter["measured"]["power"]["observed"] == "same" and hotter["measured"]["time"]["observed"] == "longer"
    assert _test(tmp_path, long_batches, type="batch_shape")["result"] == "cannot_test"


def _judged(tmp_path: Path, causes: list[dict[str, Any]], proposed: list[dict[str, Any]] | None = None) -> list[str]:
    tools, _looks = _ready(tmp_path)
    write_json(SiteData(tmp_path, RUN).path("facts.json"), {"facts": [SHIFTS, LIGHT]})
    item = _item("I1", ["L1-AC1-stop"], **({"causes": proposed} if proposed else {}))
    _apply(tmp_path, tools, {"look-动力站": _look("look-动力站", [item])})
    brief = next(brief for brief in tools["judge-briefs"]({"run_id": RUN})["briefs"] if brief["key"] == STOP_KEY)
    card = _judge("L1-AC1-stop", _event_of(brief, "L1-AC1-stop"), causes=causes)
    check = check_judgment(tmp_path, RUN, STOP_KEY, {"key": STOP_KEY, "events": [card]})
    return [issue["problem"] for issue in check["issues"]]


def test_a_survey_basis_quotes_the_answer_and_a_kept_cause_needs_support(tmp_path: Path) -> None:
    shifts = {"source": "问卷", "ref": "Q1", "quote": "8-20，两班", "reading": "两班倒，昼夜生产"}
    # A loss kept on nothing but the analyst's word is sent back.
    problems = _judged(tmp_path / "a", [{"id": "C1", "cause": "停产后没人关", "kind": "loss", "status": "kept"}])
    assert any("写 kept 要有一条结果为“是”、而且和随机对照比过的检验" in problem for problem in problems)
    # A survey basis must quote the answer's own words; the reading is the analyst's.
    paraphrase = {**shifts, "quote": "白天 8 点到 20 点生产"}
    problems = _judged(tmp_path / "b", [{**NOT_A_LOSS, "status": "open", "basis": [paraphrase]}])
    assert any("不是问卷 Q1 答复里的原话" in problem for problem in problems)
    unquoted = {"source": "问卷", "ref": "Q1", "reading": "只白天生产", "claims_confirmed": True}
    assert any("照抄答复的原话" in problem for problem in _judged(tmp_path / "c", [{**NOT_A_LOSS, "status": "open", "basis": [unquoted]}]))
    # A necessity kept on a confirmed answer's own words passes (full- and half-width punctuation alike).
    halfwidth = {**shifts, "quote": "8-20,两班"}
    assert _judged(tmp_path / "d", [{**NOT_A_LOSS, "status": "kept", "basis": [halfwidth]}]) == []


def test_a_reading_the_data_does_not_bear_out_cannot_keep_the_cause(tmp_path: Path) -> None:
    # Reading the lighting answer as "the lights are off in the day" is put on the axes; the data has them on from 7 to 22.
    wrong = {
        "source": "问卷",
        "ref": "Q2",
        "quote": "车间照明早 7 点开、晚 10 点关",
        "reading": "白天不开灯",
        "reading_check": {"meters": ["LT1"], "when": {"clock": "07:00-22:00"}, "expect": "lower"},
    }
    problems = _judged(tmp_path / "a", [{**NOT_A_LOSS, "status": "kept", "basis": [wrong]}])
    assert any("reading_check" in problem and "对不上" in problem for problem in problems)
    right = {**wrong, "reading": "白天开灯", "reading_check": {**wrong["reading_check"], "expect": "higher"}}
    assert _judged(tmp_path / "b", [{**NOT_A_LOSS, "status": "kept", "basis": [right]}]) == []
    # A cause restated in the judgment without its basis keeps the basis it was proposed with.
    loss = {"id": "C1", "cause": "停产后没人关", "kind": "loss"}
    assert _judged(tmp_path / "d", [{**NOT_A_LOSS, "status": "kept"}], [loss, {**NOT_A_LOSS, "basis": [right]}]) == []
    problems = _judged(tmp_path / "e", [{**NOT_A_LOSS, "status": "kept"}], [loss, {**NOT_A_LOSS, "basis": [wrong]}])
    assert any("reading_check" in problem and "对不上" in problem for problem in problems)
    unknown = {**wrong, "reading_check": {**wrong["reading_check"], "meters": ["LT9"]}}
    assert any("LT9" in problem for problem in _judged(tmp_path / "c", [{**NOT_A_LOSS, "status": "open", "basis": [unknown]}]))


def test_judgments_are_split_by_the_preference(tmp_path: Path) -> None:
    tools, _looks = _ready(tmp_path, {"judge_chunk_rows": 1}, extra_light=True)
    _apply(tmp_path, tools, _lit_look(_item("I3", ["L1-IM1-between"], title="午休保温")))
    briefs = tools["judge-briefs"]({"run_id": RUN})["briefs"]
    # One row per conversation, cut within a family: the no-demand rows of the two meters are two segments.
    idle = [brief for brief in briefs if brief["family"]["id"] == "idle"]
    assert [brief["key"] for brief in idle] == [f"{STOP_KEY}-1", f"{STOP_KEY}-2"]
    assert [row for brief in idle for row in [entry["id"] for entry in brief["judge"]]] == ["L1-AC1-stop", "L1-IM1-between"]
    # Every segment of the family carries the whole family side by side.
    assert all([peer["row"] for peer in brief["family"]["peers"]] == ["L1-AC1-stop", "L1-IM1-between"] for brief in idle)
    assert [peer["segment"] for peer in idle[0]["family"]["peers"]] == [f"{STOP_KEY}-1", f"{STOP_KEY}-2"]
    # A meter's rows stay together: the lights' two rows are one segment although the preference says one row.
    day = [brief for brief in briefs if brief["family"]["id"] == "day"]
    assert [sorted(entry["id"] for entry in brief["judge"]) for brief in day] == [["L2c-LT1", "L4-LT1"]]


def test_the_data_check_of_a_survey_reading_is_cited_like_a_test(tmp_path: Path) -> None:
    # The brief lists the data check of a survey reading among the row's tests; the 2026-11-28 run cited it as
    # T:row:cause nine times and had it refused because the cause had no test of its own.
    tools, _looks = _ready(tmp_path)
    write_json(SiteData(tmp_path, RUN).path("facts.json"), {"facts": [SHIFTS, LIGHT]})
    right = {
        "source": "问卷",
        "ref": "Q2",
        "quote": "车间照明早 7 点开、晚 10 点关",
        "reading": "白天开灯",
        "reading_check": {"meters": ["LT1"], "when": {"clock": "07:00-22:00"}, "expect": "higher"},
    }
    loss = {"id": "C1", "cause": "停产后没人关", "kind": "loss"}
    item = _item("I1", ["L1-AC1-stop"], causes=[loss, {**NOT_A_LOSS, "basis": [right]}])
    _apply(tmp_path, tools, {"look-动力站": _look("look-动力站", [item])})
    brief = next(brief for brief in tools["judge-briefs"]({"run_id": RUN})["briefs"] if brief["key"] == STOP_KEY)
    shown = [entry for entry in brief["judge"][0]["tests"] if entry["cause"] == NOT_A_LOSS["id"]]
    assert shown, "the brief shows the reading's data check on the row"
    frame = next(frame for frame in brief["frames"] if "L1-AC1-stop" in frame["cite"]["rows"])
    assert f"T:L1-AC1-stop:{NOT_A_LOSS['id']}" in frame["cite"]["tests"], "the frame lists it among the ids the card may cite"
    card = _judge("L1-AC1-stop", _event_of(brief, "L1-AC1-stop"), causes=[{**NOT_A_LOSS, "status": "open"}])
    card["grade"]["cites"] = [*card["grade"].get("cites", []), f"T:L1-AC1-stop:{NOT_A_LOSS['id']}", f"T:{NOT_A_LOSS['id']}"]
    check = check_judgment(tmp_path, RUN, STOP_KEY, {"key": STOP_KEY, "events": [card]})
    assert not any("cites 里的" in issue["problem"] for issue in check["issues"]), check["issues"]
