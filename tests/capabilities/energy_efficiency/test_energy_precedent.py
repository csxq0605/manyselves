"""The plant's own shutdown precedent on a line's L1 rows, the days by how long the plant stood still, the objects with
no meter or a doubtful one, and report headings that carry no verdict the person did not take (2026-11-29).

Found auditing the 2026-11-29 Hangji run: the knowledge base asks LOSS-IDLE for 历史真实停机先例及其条件, and the
program gave none, so the model fell back on the line's own standby level; two lines settled at 7–8 kW between batches
where the others settled at 1–2.5 kW, and nothing put the two side by side.  A gap's first half is clean-out, holding
and cooling down (the knowledge base's pitfall: 长间隙整段都是待机), so a line counts from the second half of each
stretch.  Report headings were the model's titles, also where the person decided against the model.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import numpy as np
import pandas as pd

from manyselves.capabilities.energy_efficiency.domain.lenses import PRECEDENT, Candidate, _Lenses
from manyselves.capabilities.energy_efficiency.domain.preparation import ParameterSet
from manyselves.capabilities.energy_efficiency.domain.report import _heading
from manyselves.capabilities.energy_efficiency.domain.screen import ScreenContext, screen
from manyselves.capabilities.energy_efficiency.domain.workbook import day_type_rows, metering_doubts
from tests.capabilities.energy_efficiency.test_energy_lenses import PLAIN, RUN, _apply, _ledger, _ready

CELLS = 24
SETTLED = {"A": 8.0, "B": 2.0, "C": 3.0, "D": 0.1}


def _lenses() -> _Lenses:
    """Four lines idle for the first ten hours: 20 kW for the first five (clean-out), then each its settled power."""

    coverage = {"A": 1.0, "B": 0.95, "C": 1.0, "D": 0.46}
    power = {}
    for meter, settled in SETTLED.items():
        values = np.full(CELLS, 30.0)
        values[:5] = 20.0
        values[5:10] = settled
        power[meter] = values
    grid = SimpleNamespace(
        cells=CELLS,
        time=pd.date_range("2026-03-02 00:00", periods=CELLS, freq="h").to_numpy(),
        stop=np.zeros(CELLS, dtype=bool),
        coverage=lambda meter: coverage[meter],
        energy_of=lambda meter: power[meter] * 1.0,
        power_of=lambda meter: power[meter],
    )
    lenses = _Lenses.__new__(_Lenses)
    lenses.grid, lenses.params, lenses.h = grid, ParameterSet(None, None, None, None), 1.0
    lenses.notes = {}
    idle = np.zeros(CELLS, dtype=bool)
    idle[:10] = True
    lenses.idle = {meter: idle.copy() for meter in SETTLED}
    # A, B and D made group G; C made only H.
    lenses.batch_rows = [{"meter": meter, "group": group} for meter, group in (("A", "G"), ("B", "G"), ("D", "G"), ("C", "H"))]
    levels = [
        {"label": "底功率", "reference": "底功率", "excess_kwh": 500.0},
        {"label": "待机档", "reference": "待机档", "excess_kwh": 10.0, "favourable": True},
    ]
    lenses.candidates = [Candidate(f"L1-{meter}-between", "L1", meter, "between", "批间", "s", [dict(level) for level in levels], "底功率", np.full(CELLS, 1.0)) for meter in "AC"]
    return lenses


def test_a_line_row_gets_the_level_the_comparable_lines_kept_once_stopped() -> None:
    lenses = _lenses()
    lenses.stop_precedent()
    rows = {candidate.meter: candidate for candidate in lenses.candidates}
    notes = lenses.notes["L1"]["precedent"]
    # Each stretch counts from its second half: the 20 kW of clean-out does not enter the settled power.
    assert notes["lines"]["A"]["settled_kw"] == 8.0 and notes["lines"]["A"]["second_half_hours"] == 5.0
    assert notes["lines"]["A"]["longest"][0]["from"] == "2026-03-02 00:00" and notes["lines"]["A"]["longest"][0]["to"] == "2026-03-02 10:00"
    # A's comparable lines made group G; D is under the coverage floor (P38) and is no one's reference.
    assert notes["references"]["A"] == {"reference_kw": 2.0, "basis": "做过同组产品的别的线", "peers": ["B"]}
    # C made only H: the reference is the median of the other lines that pass the floor.
    assert notes["references"]["C"]["peers"] == ["A", "B"] and notes["references"]["C"]["reference_kw"] == 5.0
    assert notes["references"]["C"]["basis"].startswith("别的线")
    precedent = rows["A"].level(PRECEDENT)
    # Compared on the second halves only: 5 h × (8 − 2) kW, not the clean-out hours at 20 kW.
    assert precedent["excess_kwh"] == 30.0 and precedent["precedent"] is True
    assert "不是工艺批准" in precedent["reference"] and "LOSS-IDLE" in precedent["reference"] and "B 2 kW" in precedent["reference"]
    assert rows["A"].default == "底功率" and rows["A"].details["precedent"]["row_second_half_hours"] == 5.0
    assert rows["C"].level(PRECEDENT)["excess_kwh"] == 0.0


def test_the_precedent_takes_no_part_in_telling_a_row_from_nothing() -> None:
    lenses = _lenses()
    lenses.stop_precedent()
    row = next(candidate for candidate in lenses.candidates if candidate.meter == "C")
    assert row.level(PRECEDENT)["excess_kwh"] == 0.0  # the smallest level of the row
    context = ScreenContext(params=ParameterSet(None, None, None, None), meter_kwh={"C": 10_000.0}, meter_coverage={"C": 1.0})
    result = screen(row, context, row.excess)
    s6 = result["measured"].get("s6", [])
    assert "conservative_zero" not in s6
    # The program's own most conservative reference is still the favourable standby level.
    assert result["measured"]["conservative_kwh"] == 10.0


def test_the_made_up_site_gives_day_types_and_the_brief_carries_them(tmp_path: Path) -> None:
    tools, _looks = _ready(tmp_path, {"screen_min_kwh": 10, "screen_min_share": 0.0})
    _apply(tmp_path, tools, PLAIN)
    ledger = _ledger(tmp_path)
    notes = ledger.lens_run.notes
    # One moulding line: its settled power is there, and with no other line there is no precedent to give.
    assert "IM1" in notes["L1"]["precedent"]["lines"] and notes["L1"]["precedent"]["references"] == {}
    assert all(level["label"] != PRECEDENT for candidate in ledger.lens_run.candidates for level in candidate.levels)
    days = notes["day_types"]
    assert set(days["counts"]) == {"all", "part", "none"} and sum(days["counts"].values()) > 0
    assert days["counts"]["all"] > 0, "the made-up site stands still at weekends"
    compressor = days["meters"]["AC1"]
    assert compressor["all"]["stopped_kw"] is not None and compressor["all"]["producing_kw"] is None
    brief = tools["judge-briefs"]({"run_id": RUN})["briefs"][0]
    assert brief["day_types"]["labels"] == {"all": "全天停", "part": "部分时段停", "none": "没停"}
    assert set(brief["day_types"]["meters"]) <= {event["meter"] for event in brief["events"]}


def _register() -> dict[str, Any]:
    return {
        "meters": [
            {"meter_id": "E09", "name": "9 号线", "energy_kwh": 100_000.0, "data_coverage": 0.46, "quality_notes": ["8 月才有读数"]},
            {"meter_id": "E10", "name": "10 号线", "energy_kwh": 0.0, "data_coverage": 0.0, "quality_notes": []},
            {"meter_id": "E01", "name": "1 号线", "energy_kwh": 200_000.0, "data_coverage": 1.0, "quality_notes": []},
        ],
        "parameters": {"screen_min_coverage": {"value": 0.8}, "screen_min_kwh": {"value": 100.0}, "screen_min_share": {"value": 0.01}},
        "company_model": {"gaps": [{"kind": "unmetered_machine", "what": "14 号机", "question": "接在哪块表上", "ask_label": "设备"}, {"kind": "other", "what": "x", "question": "y"}]},
        "differences": [
            {"lens": "D1", "meter": "E09", "name": "9 号线", "excess_kwh": 16_770.0},
            {"lens": "D1", "meter": "E01", "name": "1 号线", "excess_kwh": 150.0},  # under 1 % of the meter
            {"lens": "L2c", "meter": "E01", "name": "1 号线", "excess_kwh": 9_000.0},
        ],
        "lens_notes": {
            "suspected_total": {"M0": {"correlation": 0.97}},
            "day_types": {
                "rule": "按全厂停的时长分",
                "labels": {"all": "全天停", "part": "部分时段停", "none": "没停"},
                "counts": {"all": 2, "part": 3, "none": 20},
                "days": {},
                "meters": {"E01": {"all": {"median_kwh": 40.0, "stopped_kw": 1.7, "producing_kw": None}, "none": {"median_kwh": 900.0, "stopped_kw": None, "producing_kw": 38.0}}},
            },
        },
    }


def test_the_objects_with_no_meter_or_a_doubtful_one_come_from_the_run_data() -> None:
    doubts = metering_doubts(_register())
    assert doubts[0] == "14 号机：接在哪块表上（问设备）"
    assert any(line.startswith("表 E10（10 号线）整期没有可用读数") for line in doubts)
    assert any(line.startswith("表 E09（9 号线）数据覆盖率 46%，不到 P38（0.8）（8 月才有读数）") for line in doubts)
    assert any("没登记批次却在运行档 16,770 kWh，占本表 17%" in line for line in doubts)
    assert not any("1 号线）没登记批次" in line for line in doubts)
    assert any(line.startswith("表 M0 疑似总表") for line in doubts)
    assert len(doubts) == 5
    head, rows = day_type_rows(_register())
    assert head[2] == "全天停（2 天）日电量中位 kWh"
    assert head[-3:] == ["全天停日平均 kW", "部分时段停日：停着 / 在产 kW", "没停日平均 kW"]
    assert rows == [["E01", "1 号线", "40", "—", "900", "1.7", "— / —", "38.0"]]


def test_a_heading_carries_the_model_title_only_where_the_person_took_the_suggestion() -> None:
    rows = {"L1-E05-between": {"title": "E05 批间：不在运行档的电量（程序）"}, "L2a-E05": {"title": "E05 批次运行电耗"}}
    entry = {"id": "EV07", "carrier": "L1-E05-between", "suggestion": "drop", "card": {"title": "批间待机属必要保温"}}
    assert _heading(entry, {"decision": "drop"}, rows) == "批间待机属必要保温"
    assert _heading(entry, {"decision": "keep"}, rows) == "E05 批间：不在运行档的电量（程序）"
    assert _heading(entry, {"decision": "keep", "carrier": "L2a-E05"}, rows) == "E05 批次运行电耗"
    assert _heading({**entry, "card": None, "suggestion": None}, {"decision": "keep"}, rows) == "E05 批间：不在运行档的电量（程序）"
