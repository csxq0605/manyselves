"""The program computes the differences, the large ones and the person's rules are rows, and the screening of the rows follows the preferences."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import yaml

from manyselves.capabilities.energy_efficiency.domain.analysis import lens_step
from manyselves.capabilities.energy_efficiency.domain.foundation import build_foundation
from manyselves.capabilities.energy_efficiency.domain.ledger import compose
from manyselves.capabilities.energy_efficiency.domain.prepare import parse_inputs, profile_meters
from manyselves.capabilities.energy_efficiency.domain.store import SiteData
from tests.capabilities.energy_efficiency.support import start_candidates
from tests.capabilities.energy_efficiency.synthetic import add_extra_light, write_site

RUN = "lens-1"


def _ready(workspace: Path, preferences: dict[str, Any] | None = None, *, extra_light: bool = False):
    """The made-up site with batch quantities (and, if asked, the extra workshop lights), parsed, with its foundation and the lenses run."""

    folder = write_site(workspace / "data/site", prechecks=False)
    if extra_light:
        add_extra_light(folder)
    manifest = yaml.safe_load((folder / "manifest.yaml").read_text(encoding="utf-8"))
    manifest["production"].update({"quantity_basis": "output", "quantity_unit": "件"})
    (folder / "manifest.yaml").write_text(yaml.safe_dump(manifest, allow_unicode=True, sort_keys=False), encoding="utf-8")
    if preferences:
        values = {key: {"value": value, "source": "测试里人填的"} for key, value in preferences.items()}
        (folder / "preferences.yaml").write_text(yaml.safe_dump({"values": values}, allow_unicode=True), encoding="utf-8")
    start_candidates(workspace, RUN, {"input_dir": "data/site"})
    for compute in (parse_inputs, profile_meters, build_foundation):
        compute(workspace, RUN)
    return lens_step(workspace, RUN)


def _ledger(workspace: Path):
    return compose(SiteData(workspace, RUN))


def _levels(candidate: Any) -> dict[str, float]:
    return {level["label"]: level["excess_kwh"] for level in candidate.levels}


def test_the_lenses_compute_differences_and_the_large_ones_are_rows_before_anyone_proposes(tmp_path: Path) -> None:
    _ready(tmp_path)
    ledger = _ledger(tmp_path)
    by_id = ledger.difference_by_id
    # The compressor is not off while the plant is stopped: 12 kW all night and 40 kW until 20:00.
    stop = by_id["L1-AC1-stop"]
    assert _levels(stop) == {"零": 3777.0, "底功率": 840.0} and stop.default == "底功率"
    # Two batches a day, 3.5 h and 4.5 h at 30 kW for 100 件 each: the long batch is over the quartile,
    # but half the batches are long, so nothing lies beyond the group's normal spread (median + 3 robust sigma).
    assert _levels(by_id["L2a-IM1"]) == {"组内最低": 300.0, "P25": 300.0, "P50": 150.0, "正常波动上沿": 0.0}
    # The lunch hour at 8 kW over the 1 kW floor: 70 kWh, under the 100 kWh floor (P36), so the analyst need not account for it.
    assert _levels(by_id["L1-IM1-between"])["底功率"] == 70.0
    assert ledger.must_answer == ["L1-AC1-stop", "L2a-IM1"]
    # No item yet: each large difference is a row of a program item of its own, pending at most (S12).
    assert {row.id: row.item for row in ledger.candidates} == {"L1-AC1-stop": "D-L1-AC1-stop", "L2a-IM1": "D-L2a-IM1"}
    assert ledger.unclaimed == ["L1-AC1-stop", "L2a-IM1"] and ledger.items["D-L1-AC1-stop"]["source"] == "program"
    # The long batches are within the group's normal spread: a favourable reference leaves nothing.  That says the
    # conclusion turns on the reference (a sensitivity fact, 知识库 1929), not that nothing is there: both are S12.
    assert {key: value["rule"] for key, value in ledger.screening.items()} == {"L1-AC1-stop": "S12", "L2a-IM1": "S12"}
    assert ledger.screening["L2a-IM1"]["measured"]["sensitivity"] == ["favourable_small"]
    assert any(fact["id"] == "favourable_small" and fact["crossed"] for fact in ledger.screening["L2a-IM1"]["facts"])
    assert all(row["not_examined_kwh"] == 0 for row in ledger.coverage)
    # Only the small difference stays in the residual.
    assert round(ledger.differences_total(), 1) == 1210.0 and round(ledger.residual_total(), 1) == 70.0
    assert {row["meter"]: row["unclaimed_kwh"] for row in ledger.coverage} == {"AC1": 840.0, "IM1": 300.0, "LT1": 0.0}


def test_the_locating_lines_follow_the_preferences_and_only_state_facts(tmp_path: Path) -> None:
    _ready(tmp_path, {"screen_min_kwh": 50, "screen_min_share": 0.2})
    ledger = _ledger(tmp_path)
    screening = ledger.screening
    # 70 kWh is now over the kWh line, so it is large and a row; large goes by absolute energy only.
    assert "L1-IM1-between" in ledger.must_answer
    # 2.6 % of the moulding meter and 11 % of the compressor's are under a 20 % share: a fact on each row, never invalid
    # (thresholds only locate and order: 知识库 961、1732; SOP 62、121).
    for row in ("L1-IM1-between", "L1-AC1-stop"):
        facts = {fact["id"]: fact for fact in screening[row]["facts"]}
        assert facts["P37"]["crossed"] and not facts["P36"]["crossed"] and screening[row]["result"] != "无效"


def test_a_confirmed_reference_rule_is_an_item_of_its_own(tmp_path: Path) -> None:
    reference = {"objects": ["AC1"], "when": {"plant": "STOP", "clock": "22:00-06:00"}, "reference": {"type": "fixed_kw", "value": 3}}
    residual = {"objects": ["AC1"], "when": {"plant": "STOP", "weekdays": [1, 2, 3, 4, 5], "clock": "17:00-20:00"}, "type": "necessary_service"}
    _ready(tmp_path, {"reference_rules": [reference], "residual_rules": [residual]})
    ledger = _ledger(tmp_path)
    # A person's reference is an item of its own, screened like any item.
    assert _levels(ledger.by_id["R-P39-1-AC1"]) == {"规格参照": 996.75}
    assert ledger.by_id["R-P39-1-AC1"].item == "P39-1" and ledger.items["P39-1"]["source"] == "rule"
    assert ledger.screening["R-P39-1-AC1"]["result"] == "有效"


@pytest.mark.parametrize("bad", [{"objects": ["AC1"]}, [{"objects": ["AC1"], "when": {"clock": "25:00-06:00"}, "reference": {"type": "zero"}}]])
def test_a_rule_that_does_not_read_is_listed_not_computed(tmp_path: Path, bad: Any) -> None:
    rules = bad if isinstance(bad, list) else [bad]
    _ready(tmp_path, {"reference_rules": rules})
    ledger = _ledger(tmp_path)
    assert not [candidate for candidate in ledger.candidates if candidate.lens == "R"]
    assert any("P39" in problem for problem in ledger.problems)
