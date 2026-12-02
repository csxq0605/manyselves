"""The 2026-11-25 audit fixes: nothing in them is read off one site.

- Band lines come from the meter's own readings (P51), not from another
  site's fractions; they fall back to the fractions when the readings do not
  split.
- A precedent row (batches, days) is judged against the upper edge of its
  own normal spread; a floor row against the step its readings move in.
- The day lens needs production that varies; it always keeps the day itself
  among its reference days, as its random draws do.
- No-demand hours are counted only where production records say there was
  no batch; a plant stop by power counts anywhere.
- A day with a few missing records is still a day, read scaled to the whole.
- A meter that moves with the sum of all the others is flagged as a possible
  main meter while nobody confirmed how the meters nest.
- A selection or a group is compared with shifted or relabelled ones; the
  tests with nothing to compare (descriptive) cannot carry a kept cause.
- Without production to match on, the day lens takes the nearest days, and a
  step in the meter's own weekday-and-hour profile (L7) is listed only when
  shuffling whole weeks rarely gives as large a step; a drift is not a step.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import numpy as np

from manyselves.capabilities.energy_efficiency.domain.foundation import own_split
from manyselves.capabilities.energy_efficiency.domain.grid import Grid
from manyselves.capabilities.energy_efficiency.domain.lenses import Candidate, _Lenses, normal_edge
from manyselves.capabilities.energy_efficiency.domain.preparation import Parameters, ParameterSet
from manyselves.capabilities.energy_efficiency.domain.probes import (
    _relabelled_chance,
    _shifted_chance,
    result_label,
)
from manyselves.capabilities.energy_efficiency.domain.screen import ScreenContext, screen

STEP_H = 0.25
DAYS = 28
CELLS = int(DAYS * 24 / STEP_H)


class _Foundation:
    tables: dict[str, Any] = {}

    def rows(self, table: str, **_filters: Any) -> list[dict[str, Any]]:
        return []


def _grid(tmp_path: Path, power: dict[str, np.ndarray], lines: dict[str, dict[str, np.ndarray]] | None = None, stop: np.ndarray | None = None) -> Grid:
    """A grid written the way the foundation writes it: ``power`` in kW per meter (NaN for no data)."""

    lines = lines or {}
    meters = list(power)
    cells = len(power[meters[0]])
    time = np.datetime64("2026-03-02T00:00") + np.arange(cells) * np.timedelta64(15, "m")
    kwh = np.vstack([power[meter] * STEP_H for meter in meters])
    line_ids = list(lines)
    band = np.vstack([lines[line]["band"] for line in line_ids]).astype(np.int8) if line_ids else np.zeros((0, cells), dtype=np.int8)
    phase = np.vstack([lines[line]["phase"] for line in line_ids]).astype(np.int8) if line_ids else np.zeros((0, cells), dtype=np.int8)
    np.savez_compressed(
        tmp_path / "grid.npz",
        time=time.astype("datetime64[ns]"),
        kwh=kwh,
        band=band,
        phase=phase,
        batch=np.full((len(line_ids), cells), -1, dtype=np.int32),
        plant=np.full(cells, 2, dtype=np.int8),
        stop=(np.zeros(cells, dtype=bool) if stop is None else stop).astype(np.int8),
        running=np.zeros(cells, dtype=np.int16),
        line_known=np.ones(cells, dtype=np.int8),
        tariff=np.full(cells, -1, dtype=np.int16),
        price=np.full(cells, np.nan),
        reference_price=np.full(cells, np.nan),
    )
    meta = {
        "step_hours": STEP_H,
        "meters": meters,
        "lines": line_ids,
        "task_ids": [],
        "plant_states": ["NO_RECORD", "UNKNOWN", "ALL_IDLE", "TRANSITION_ONLY", "PARTIAL", "FULL"],
        "tariff_names": [],
        "names": {meter: meter for meter in meters},
        "groups": {meter: None for meter in meters},
        "day_min_coverage": 0.8,
    }
    (tmp_path / "grid.json").write_text(json.dumps(meta), encoding="utf-8")
    return Grid(tmp_path)


def _params() -> ParameterSet:
    return ParameterSet(None, None, None, None)


def _hours() -> np.ndarray:
    return (np.arange(CELLS) % 96) / 4.0


def test_band_lines_split_the_meter_own_readings() -> None:
    rng = np.random.default_rng(1)
    readings = np.concatenate([rng.normal(1.0, 0.05, 300), rng.normal(50, 2, 300), rng.normal(200, 5, 400)])
    off, run = own_split(readings)
    assert (readings[:300] < off).mean() > 0.99 and ((readings[300:600] >= off) & (readings[300:600] < run)).mean() > 0.99
    assert (readings[600:] >= run).mean() > 0.99
    # Standby at half the run power (above any fixed 40 % line) still falls in LOW.
    held = np.concatenate([rng.normal(1.0, 0.05, 300), rng.normal(100, 3, 300), rng.normal(200, 5, 400)])
    assert 110 < own_split(held)[1] < 190
    # Too few readings or no variation: no split, the fractions are used.
    assert own_split(np.full(500, 30.0)) is None and own_split(readings[:20]) is None


def test_the_normal_edge_is_the_median_plus_robust_sigmas() -> None:
    values = np.array([10.0, 10.5, 9.5, 10.0, 30.0])
    assert normal_edge(values, 3.0) == 10.0 + 3.0 * 1.4826 * 0.5
    # Half the values high: they are the group's normal spread, not beyond it.
    assert normal_edge(np.array([3.5, 4.5] * 10), 3.0) > 4.5


def test_a_day_with_a_few_missing_records_is_a_day_read_scaled(tmp_path: Path) -> None:
    power = np.full(CELLS, 10.0)
    gaps = np.zeros(CELLS, dtype=bool)
    gaps[np.arange(5, CELLS, 50)] = True  # 2 % of the records, scattered over every day
    power[gaps] = np.nan
    grid = _grid(tmp_path, {"A": power, "B": np.full(CELLS, 5.0)})
    assert grid.full_days("A").sum() == DAYS
    assert np.allclose(grid.meter_daily("A"), 240.0)
    assert np.allclose(grid.daily(grid.energy_of("A"))[grid.full_days("A")].mean(), 240.0, rtol=0.05)


def test_the_power_step_of_rounded_readings(tmp_path: Path) -> None:
    rng = np.random.default_rng(2)
    rounded = np.round(rng.normal(0.6, 0.03, CELLS) * STEP_H, 1) / STEP_H  # 0.1 kWh a quarter hour: 0.4 kW a step
    grid = _grid(tmp_path, {"A": rounded, "B": rng.normal(10, 1, CELLS)})
    assert abs(grid.power_step("A") - 0.4) < 1e-6 and grid.power_step("B") == 0.0


def test_without_production_the_day_lens_matches_days_by_time(tmp_path: Path) -> None:
    rng = np.random.default_rng(3)
    grid = _grid(tmp_path, {"A": rng.normal(20, 2, CELLS), "B": rng.normal(5, 0.5, CELLS)})
    lenses = _Lenses(grid, _Foundation(), _params(), [])
    lenses.driven()
    lenses.day_precedent()
    rows = {candidate.meter: candidate for candidate in lenses.candidates if candidate.lens == "L2c"}
    assert set(rows) == {"A", "B"}
    assert all(row.details["matched_on"] == "时间" and "时间最近" in row.levels[0]["reference"] for row in rows.values())
    assert lenses.notes["L2c"]["matched_by_time"] == ["A", "B"]


def test_no_demand_hours_need_production_records(tmp_path: Path) -> None:
    # The line sits at 20 kW (LOW) all the time; records cover only the second half of the period.
    half = CELLS // 2
    phase = np.where(np.arange(CELLS) < half, 0, 1)  # NO_RECORD, then BETWEEN batches
    band = np.ones(CELLS)
    grid = _grid(tmp_path, {"L": np.full(CELLS, 20.0), "A": np.full(CELLS, 3.0)}, {"L": {"band": band, "phase": phase}})
    lenses = _Lenses(grid, _Foundation(), _params(), [])
    lenses.driven()
    lenses.no_demand()
    between = next(candidate for candidate in lenses.candidates if candidate.id == "L1-L-between")
    assert between.details["hours"] == half * STEP_H


def test_a_meter_that_is_the_sum_of_the_others_is_flagged(tmp_path: Path) -> None:
    rng = np.random.default_rng(4)
    hours = _hours()
    a = 50 + 30 * (hours > 8) + rng.normal(0, 2, CELLS)
    b = 20 + 10 * (hours > 12) + rng.normal(0, 1, CELLS)
    grid = _grid(tmp_path, {"A": a, "B": b, "T": a + b + 5})
    lenses = _Lenses(grid, _Foundation(), _params(), [])
    lenses.add(Candidate("L4-T", "L4", "T", None, "t", "s", [{"label": "x", "reference": "x", "excess_kwh": 1.0}], "x", np.zeros(CELLS)))
    lenses.add(Candidate("L4-A", "L4", "A", None, "t", "s", [{"label": "x", "reference": "x", "excess_kwh": 1.0}], "x", np.zeros(CELLS)))
    lenses.suspected_totals()
    by_id = {candidate.id: candidate for candidate in lenses.candidates}
    assert "suspected_total" in by_id["L4-T"].details and any("疑似总表" in note for note in by_id["L4-T"].notes)
    assert "suspected_total" not in by_id["L4-A"].details


def test_a_selection_is_compared_with_the_same_selection_shifted() -> None:
    rng = np.random.default_rng(5)
    hours = _hours()
    ok = np.ones(CELLS, dtype=bool)
    window = (hours >= 1) & (hours < 9)
    noise = rng.exponential(1.0, CELLS)
    observed = (noise[window].sum() / window.sum()) / (noise[~window].sum() / (~window).sum())
    assert _shifted_chance(noise, ok, window, observed, 96) > 0.05
    dense = noise + np.where(window, 2.0, 0.0)
    lift = (dense[window].sum() / window.sum()) / (dense[~window].sum() / (~window).sum())
    assert _shifted_chance(dense, ok, window, lift, 96) <= 0.05


def test_a_group_is_compared_with_relabelled_batches() -> None:
    rng = np.random.default_rng(6)
    rows = [(float(rng.exponential(10)), 1.0) for _ in range(40)]
    inside = rows[:10]
    lift = (sum(e for e, _ in inside) / 10) / (sum(e for e, _ in rows[10:]) / 30)
    assert _relabelled_chance(rows, 10, lift, 1000, np.random.default_rng(0)) > 0.05 or lift > 2
    heavy = [(e + 30.0, w) for e, w in rows[:10]] + rows[10:]
    heavy_lift = (sum(e for e, _ in heavy[:10]) / 10) / (sum(e for e, _ in heavy[10:]) / 30)
    assert _relabelled_chance(heavy, 10, heavy_lift, 1000, np.random.default_rng(0)) <= 0.05


def test_a_descriptive_yes_says_it_cannot_carry_kept() -> None:
    assert result_label({"result": "supports", "baseline": False}).startswith("是（只描述")
    assert result_label({"result": "supports", "baseline": True}) == "是"
    assert result_label({"result": "contradicts", "baseline": False}) == "否"


def _row(levels: list[dict[str, Any]], excess: float, details: dict[str, Any]) -> Candidate:
    cells = np.zeros(CELLS)
    cells[0] = excess
    return Candidate("L1-A-stop", "L1", "A", "stop", "t", "s", levels, levels[0]["label"], cells, details=details)


def test_a_floor_row_within_the_reading_step_is_pending() -> None:
    context = ScreenContext(_params(), {"A": 10000.0}, {"A": 1.0})
    levels = [{"label": "底功率", "reference": "x", "excess_kwh": 147.0}, {"label": "停时中位", "reference": "x", "excess_kwh": 147.0, "favourable": True}]
    assert screen(_row(levels, 147.0, {}), context, 147.0)["rule"] == "S0"
    quantised = screen(_row(levels, 147.0, {"resolution_kwh": 295.0}), context, 147.0)
    assert quantised["rule"] == "S6" and quantised["measured"]["resolution_kwh"] == 295.0


def test_a_reference_test_near_the_line_is_marked_borderline() -> None:
    context = ScreenContext(_params(), {"A": 10000.0}, {"A": 1.0})
    levels = [{"label": "P25", "reference": "x", "excess_kwh": 500.0}]
    near = screen(_row(levels, 500.0, {"null": {"share_as_small": 0.057, "draws": 1000}}), context, 500.0)
    assert near["rule"] == "S6" and "边界" in near["measured"]["null_borderline"]
    far = screen(_row(levels, 500.0, {"null": {"share_as_small": 0.0, "draws": 1000}}), context, 500.0)
    assert far["rule"] == "S0" and "null_borderline" not in far["measured"]


def test_a_retired_preference_in_an_old_file_is_read_without_it() -> None:
    parameters = Parameters.model_validate({"values": {"reference_quantiles": {"value": [0.1], "source": "旧文件"}}})
    assert "reference_quantiles" not in parameters.values


def _ten_weeks(rng: np.random.Generator, extra: np.ndarray | None = None) -> np.ndarray:
    """A meter with a day shift (30 kW 8-18 h Monday to Saturday, 4 kW otherwise) over ten weeks."""

    cells = 70 * 96
    hours = (np.arange(cells) % 96) / 4.0
    weekday = (np.arange(cells) // 96) % 7  # 2026-03-02 is a Monday
    power = np.where((weekday < 6) & (hours >= 8) & (hours < 18), 30.0, 4.0) * (1 + 0.03 * rng.standard_normal(cells))
    return power if extra is None else power + extra


def test_a_step_in_the_meter_own_hours_is_found_without_production(tmp_path: Path) -> None:
    rng = np.random.default_rng(11)
    cells = 70 * 96
    hours = (np.arange(cells) % 96) / 4.0
    night = (hours < 6) & (np.arange(cells) >= 21 * 96)  # 6 kW more every night from day 21 on
    grid = _grid(tmp_path, {"A": _ten_weeks(rng, np.where(night, 6.0, 0.0)), "B": _ten_weeks(rng)})
    lenses = _Lenses(grid, _Foundation(), _params(), [])
    lenses.driven()
    lenses.own_step()
    rows = {candidate.meter: candidate for candidate in lenses.candidates if candidate.lens == "L7"}
    assert set(rows) == {"A"}  # B has no step: not listed
    step = rows["A"]
    assert step.details["date"] == "2026-03-23" and not step.details["drift"]["line_fits_as_well"]
    planted = 6.0 * 6 * 49  # kW × hours a night × nights
    assert 0.8 * planted < step.excess <= 1.05 * planted
    assert step.details["null"]["share_as_small"] <= 0.05
    assert set(lenses.notes["L7"]["looked_at"]) == {"A", "B"}


def test_a_drift_is_not_a_step(tmp_path: Path) -> None:
    rng = np.random.default_rng(12)
    cells = 70 * 96
    ramp = 8.0 * np.arange(cells) / cells  # the load grows by 8 kW over the period, every hour
    grid = _grid(tmp_path, {"A": _ten_weeks(rng, ramp)})
    lenses = _Lenses(grid, _Foundation(), _params(), [])
    lenses.driven()
    lenses.own_step()
    (row,) = [candidate for candidate in lenses.candidates if candidate.lens == "L7"]
    assert row.details["drift"]["line_fits_as_well"]
    row.details["stability"] = {}
    context = ScreenContext(_params(), {"A": grid.total("A")}, {"A": 1.0})
    assert screen(row, context, row.excess)["rule"] == "S13"


def test_with_production_the_step_lens_reads_only_meters_that_do_not_follow_it(tmp_path: Path) -> None:
    rng = np.random.default_rng(13)
    cells = 70 * 96
    hours = (np.arange(cells) % 96) / 4.0
    output = rng.uniform(0.3, 1.0, 70)[np.arange(cells) // 96]  # production differs from day to day
    line = np.where((hours >= 8) & (hours < 18), 100.0 * output, 2.0)
    follows = 5.0 + 0.2 * line * (1 + 0.03 * rng.standard_normal(cells))
    night = (hours < 6) & (np.arange(cells) >= 21 * 96)
    phase = np.ones(cells)
    grid = _grid(
        tmp_path,
        {"L": line, "A": _ten_weeks(rng, np.where(night, 6.0, 0.0)), "D": follows + np.where(night, 6.0, 0.0)},
        {"L": {"band": np.where(line > 50, 2, 0), "phase": phase}},
    )
    lenses = _Lenses(grid, _Foundation(), _params(), [])
    lenses.driven()
    assert "D" in lenses.driven_meters and "A" not in lenses.driven_meters
    lenses.own_step()
    assert [candidate.meter for candidate in lenses.candidates if candidate.lens == "L7"] == ["A"]
    assert lenses.notes["L7"]["looked_at"]["A"]["why"] == "不随生产（P21）" and "D" not in lenses.notes["L7"]["looked_at"]


def test_a_band_filter_says_what_it_dropped_and_whether_it_cut_a_steady_load(tmp_path: Path) -> None:
    """A load near a band edge, read through a rounding meter, reads one step off now and then; the receipt says so (runs G and P, 2026-12-01)."""

    from manyselves.capabilities.energy_efficiency.domain.grid import BAND_CODES, When

    cell = np.arange(CELLS)
    steady = np.where(cell % 16 == 0, 19.2, 12.8)  # 12.8 kW all along; one quarter in sixteen reads a step higher
    standby = np.where(cell % 4 == 0, 19.2, 12.8)  # a 12.8 kW standby read a step high one quarter in four
    switched = np.where((cell // 16) % 2 == 0, 38.4, standby)  # a heater really on four hours in eight
    band_steady = np.where(steady > 16, BAND_CODES["LOW"], BAND_CODES["OFF"])
    band_switched = np.where(switched > 30, BAND_CODES["LOW"], BAND_CODES["OFF"])
    phase = np.zeros(CELLS)
    grid = _grid(tmp_path, {"E8": steady, "E2": switched}, {"E8": {"band": band_steady, "phase": phase}, "E2": {"band": band_switched, "phase": phase}})
    assert grid.reading_quantum("E8") == 6.4 and grid.reading_quantum("E2") == 6.4
    note = grid.band_note(When(band=["LOW"]), "E8")
    assert note is not None and note["readings_kept"] == CELLS // 16 and note["reading_step_kw"] == 6.4
    assert note["stretches_one_step_from_dropped"] == note["kept_stretches"] and "读数取整" in note["说明"]
    other = grid.band_note(When(band=["LOW"]), "E2")
    assert other is not None and other["readings_dropped"] == CELLS // 2 and other["kept_stretch_median_h"] == 4.0
    assert other["stretches_one_step_from_dropped"] == 0 and "说明" not in other  # the heater's stretches sit several steps above the standby
    assert grid.band_note(When(clock="00:00-06:00"), "E8") is None and grid.band_note(None, "E8") is None
