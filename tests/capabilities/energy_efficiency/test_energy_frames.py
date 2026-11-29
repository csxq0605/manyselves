"""The card frame lays out, per event, what the structure decides of its card, with the predicates the check uses.

- Every row of the event, with the labels its reference choice is one of.
- A step row (L7) carries the date and the meter name to copy, and the copy passes the check.
- A single window of the feature lens (L8) is marked to write scope; a card with a feature row lists weather,
  service demand, control and metering among the competing explanations.
- The ids of its own a card may cite: its rows, their items, the differences adopted beyond the rows, and the tests
  on its rows, the data check of a survey reading included.
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import numpy as np

from manyselves.capabilities.energy_efficiency.domain.frames import card_frame, shared_citable
from manyselves.capabilities.energy_efficiency.domain.grading import scope_problem
from manyselves.capabilities.energy_efficiency.domain.ledger import step_change_problems
from manyselves.capabilities.energy_efficiency.domain.lenses import Candidate
from manyselves.capabilities.energy_efficiency.domain.submissions import RowRole
from tests.capabilities.energy_efficiency.test_energy_step_cause import _steps

LEVELS = [{"label": "段外中位", "reference": "x", "excess_kwh": 500.0}, {"label": "段外上四分位", "reference": "x", "excess_kwh": 400.0}]


def _feature(meter: str) -> Candidate:
    cells = np.zeros(10)
    cells[0] = 500.0
    return Candidate(f"L8-{meter}-raw-1", "L8", meter, "raw-1", "t", "s", LEVELS, "段外中位", cells, details={"feature": "1.2.2"}, item="S3-I1")


def test_a_frame_lays_out_what_the_check_asks_of_the_card(tmp_path: Path) -> None:
    rows, grid = _steps(tmp_path)
    step = rows["A"]
    step.item = "S3-I1"
    feature = _feature("A")
    items = {
        "S3-I1": {
            "proposal": {
                "differences": [step.id, feature.id, "L2c-A"],
                "causes": [{"id": "C1", "test": {"type": "change_at_date"}}, {"id": "C2", "basis": [{"reading_check": {}}]}],
            }
        }
    }
    ledger = SimpleNamespace(by_id={step.id: step, feature.id: feature}, items=items, grid=grid, triggers=[{"id": "T-RES-A"}], slices=[])
    reading = [{"candidate": feature.id, "cause": "C2", "basis": 0, "type": "reading", "result": "supports"}]
    frame = card_frame(ledger, {"id": "EV01", "rows": [step.id, feature.id]}, reading)

    assert [entry["row"] for entry in frame["rows"]] == [step.id, feature.id]
    by_row = {entry["row"]: entry for entry in frame["rows"]}
    assert by_row[step.id]["reference_choice"] == [level["label"] for level in step.levels] + ["other"]
    copied = {"cause": "cannot_tell", "reason": "测试", "basis": [], **by_row[step.id]["step_change"]}
    assert step_change_problems(grid, step, copied) == []
    assert "scope" not in by_row[step.id] and by_row[feature.id]["scope"] is True
    assert scope_problem(feature, RowRole(row=feature.id, relation="carrier", reference_choice="段外中位", reference_reason="同一块表")) is not None
    assert [entry["kind"] for entry in frame["competing"]] == ["weather", "service_demand", "control", "metering"]

    cite = frame["cite"]
    assert cite["items"] == ["S3-I1"] and cite["differences"] == ["L2c-A"]
    # The proposal's test on each row, and the data check of the survey reading on the feature row.
    assert {f"T:{step.id}:C1", f"T:{feature.id}:C1", f"T:{feature.id}:C2"} <= set(cite["tests"])
    assert f"T:{step.id}:C2" not in cite["tests"]

    shared = shared_citable(ledger, [{"id": "EV01"}, {"id": "EV02"}], ["Q1"], ["A1", "D1"])
    assert shared == {"events": ["EV01", "EV02"], "survey": ["Q1"], "assumptions": ["A1", "D1"], "triggers": ["T-RES-A"], "slices": []}


def test_a_frame_without_a_feature_row_lists_no_competing_kinds(tmp_path: Path) -> None:
    rows, grid = _steps(tmp_path)
    step = rows["B"]
    ledger = SimpleNamespace(by_id={step.id: step}, items={}, grid=grid, triggers=[], slices=[])
    frame = card_frame(ledger, {"id": "EV02", "rows": [step.id]}, [])
    assert "competing" not in frame
    assert frame["cite"] == {"rows": [step.id]}
