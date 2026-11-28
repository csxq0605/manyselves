"""The feature records (KB steps 1 and 2): steps, plateaus and drift on each object's series, told from its own noise."""

from __future__ import annotations

from pathlib import Path
from statistics import NormalDist
from typing import Any

import numpy as np

from manyselves.capabilities.energy_efficiency.domain import features as feature_records
from manyselves.capabilities.energy_efficiency.domain.lenses import Candidate, distinguish_k
from manyselves.capabilities.energy_efficiency.domain.preparation import Parameters, ParameterSet
from manyselves.capabilities.energy_efficiency.domain.screen import ScreenContext, screen
from tests.capabilities.energy_efficiency.test_energy_lenses import _ledger, _ready

DAYS = 70


def _series(values: np.ndarray, minimum: int = 7) -> feature_records.Series:
    n = len(values)
    return feature_records.Series("A", "raw", values, np.arange(n) // 7, [f"d{day}" for day in range(n)], np.ones(n), np.arange(n, dtype=float), minimum, list(range(n)))


def _noise(seed: int) -> np.ndarray:
    rng = np.random.default_rng(seed)
    return 100.0 + rng.normal(0.0, 5.0, DAYS)


def test_a_plateau_made_of_whole_weeks_stands_out_against_the_series_own_noise() -> None:
    # Two whole weeks 10 kWh a day higher (twice the day-to-day spread): shuffling the weeks would carry the
    # plateau into every draw; measured against the noise left once it is taken out, it stands out.
    values = _noise(1)
    values[21:35] += 10.0
    found, _down = feature_records.segments(_series(values), 400, 0.05, 11)
    first = found[0]
    assert first["stands_out"] and abs(first["start"] - 21) <= 1 and abs(first["end"] - 35) <= 1
    record = feature_records.window_record(_series(values), first, 0.05, 1)
    assert record["feature"] == "1.2.3" and record["kind"].startswith("平台期")
    # The excess against the median outside comes close to the 140 kWh planted; the identifiable error is well below it.
    assert 110 <= record["excess_kwh"] <= 175 and record["identifiable_kwh"] < record["excess_kwh"]


def test_noise_alone_does_not_stand_out_and_the_strongest_window_is_still_recorded() -> None:
    found, down = feature_records.segments(_series(_noise(2)), 400, 0.05, 12)
    assert len(found) == 1 and not found[0]["stands_out"]
    assert down is not None


def test_a_longer_window_has_a_smaller_identifiable_error_per_day() -> None:
    # KB 8.6: an effect of the order of the noise needs a longer measurement.
    values = _noise(3)
    a, b = feature_records._pairs(DAYS, 7)
    short = feature_records.scan(values, np.arange(DAYS) // 7, 7, 400, 1)
    assert short is not None
    index, indicator, counts = feature_records._weeks(np.arange(DAYS) // 7)
    residual = feature_records._window_fit(values[None, :], np.array([short["start"]]), np.array([short["end"]]))
    _week, shared, deviations = feature_records._noise_model(values, residual[0], index, indicator, counts)
    noise = feature_records._draw_noise(np.random.default_rng(5), 400, index, shared, deviations)
    shift, _stat = feature_records._window_stats(noise, a, b)
    q7 = np.quantile(shift[:, (b - a) == 7].max(axis=1), 0.95)
    q28 = np.quantile(shift[:, (b - a) == 28].max(axis=1), 0.95)
    assert q28 < q7


def test_a_ramp_is_a_drift_and_a_step_is_not() -> None:
    ramp = _noise(4) + np.linspace(0.0, 20.0, DAYS)
    result = feature_records.drift(_series(ramp), 400, 21)
    assert result is not None and result["share_as_large"] <= 0.05 and result["step_sse"] >= result["line_sse"]
    record = feature_records.drift_record(_series(ramp), result, 0.05)
    assert record["stands_out"] and not record["step_fits_better"] and record["excess_beyond_kwh"] < record["excess_kwh"]
    step = _noise(4)
    step[35:] += 20.0
    stepped = feature_records.drift(_series(step), 400, 22)
    assert stepped is not None and stepped["step_sse"] < stepped["line_sse"]


def test_weekday_differences_do_not_make_a_step() -> None:
    # Sundays at half: a window holding fewer Sundays than the rest is not higher once each weekday's usual difference is out.
    values = np.where(np.arange(DAYS) % 7 == 6, 50.0, 100.0) + np.random.default_rng(6).normal(0.0, 0.5, DAYS)
    adjusted, offsets = feature_records.weekday_adjusted(values, np.arange(DAYS) % 7 + 1)
    assert round(offsets[7]) == -50
    found, _down = feature_records.segments(_series(adjusted), 400, 0.05, 13)
    assert not found[0]["stands_out"]


def test_one_sample_fences_follow_the_significance_level_and_the_samples_looked_at() -> None:
    k, text = distinguish_k(ParameterSet(None, None, None, None), 60)
    assert abs(k - NormalDist().inv_cdf(1 - 0.05 / 60)) < 1e-9 and "P53" in text
    off = ParameterSet(Parameters.model_validate({"values": {"distinguish_by_error": {"value": False, "source": "测试"}}}), None, None, None)
    assert distinguish_k(off, 60) == (3.0, "P29（3）")


def _row(identifiable: float) -> Candidate:
    cells = np.zeros(10)
    cells[0] = 500.0
    levels = [{"label": "段外中位", "reference": "x", "excess_kwh": 500.0}, {"label": "段外上四分位", "reference": "x", "excess_kwh": 400.0, "favourable": True}]
    return Candidate("L8-A-raw-1", "L8", "A", "raw-1", "t", "s", levels, "段外中位", cells, details={"identifiable_kwh": identifiable})


def test_a_row_below_its_identifiable_error_is_pending_and_the_switch_turns_that_off() -> None:
    context = ScreenContext(ParameterSet(None, None, None, None), {"A": 10000.0}, {"A": 1.0})
    assert screen(_row(200.0), context, 500.0)["rule"] == "S0"
    below = screen(_row(800.0), context, 500.0)
    assert below["rule"] == "S6" and below["measured"]["identifiable_kwh"] == 800.0
    off = ParameterSet(Parameters.model_validate({"values": {"distinguish_by_error": {"value": False, "source": "测试"}}}), None, None, None)
    assert screen(_row(800.0), ScreenContext(off, {"A": 10000.0}, {"A": 1.0}), 500.0)["rule"] == "S0"


def test_every_object_has_its_feature_cells_and_the_brief_carries_them(tmp_path: Path) -> None:
    _tools, looks = _ready(tmp_path)
    ledger = _ledger(tmp_path)
    features: dict[str, Any] = ledger.lens_run.notes["features"]
    objects = {entry["meter"]: entry for entry in features["objects"]}
    # The compressor follows production (its condition residual), the line has batches, the lights follow nothing known.
    assert {meter: entry["series"] for meter, entry in objects.items()} == {"AC1": "residual", "LT1": "raw", "IM1": "batch"}
    for entry in objects.values():
        assert set(entry["cells"]) == set(feature_records.FEATURES)
        for record in entry.get("records", []):
            assert record.get("row") or record.get("why_no_row")
    assert set(features["elsewhere"]) == set(feature_records.ELSEWHERE)
    briefs = {brief["key"]: brief for brief in looks["briefs"]}
    assert [entry["meter"] for entry in briefs["look-动力站"]["features"]["objects"]] == ["AC1"]
