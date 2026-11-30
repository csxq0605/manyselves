"""The program checks the states that close an event as it checks 支持, ``related`` takes what ``cites`` takes, and a line whose meter fails the coverage floor is nobody's reference (2026-11-29).

Found auditing the 2026-11-29 Hangji run: 24 of 76 cards closed an event
(未见异常 or 不适用, suggested to drop) with the anchor's necessary evidence
missing and competing explanations retained, mostly on a reference favourable
to the meter; the program only checked 支持.  EveryMe 0.5's reviewer holds
every conclusion to the loss card's necessary evidence (``challenger.md:7``:
缺项不得 PASS), and the knowledge base holds the necessary side to its own
(4.6.1: 必要服务量不能直接等于整条现状曲线).  Twenty-three of the run's forty
returns came from ``related`` refusing ids ``cites`` accepts; and a line whose
meter covered 46% of the period was the best peer of two others (L3).
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import numpy as np

from manyselves.capabilities.energy_efficiency.domain.analysis import citable_ids
from manyselves.capabilities.energy_efficiency.domain.choices import state_text
from manyselves.capabilities.energy_efficiency.domain.grading import checked_state, kb_items
from manyselves.capabilities.energy_efficiency.domain.lenses import Candidate, _Lenses
from manyselves.capabilities.energy_efficiency.domain.preparation import ParameterSet
from manyselves.capabilities.energy_efficiency.domain.store import SiteData
from tests.capabilities.energy_efficiency.test_energy_judgment_checks import _lit_look
from tests.capabilities.energy_efficiency.test_energy_lenses import (
    STOP_KEY,
    NOT_A_LOSS,
    PLAIN,
    RUN,
    _apply,
    _event_of,
    _item,
    _judge,
    _ledger,
    _look,
    _ready,
)


def _row(lens: str = "L1", **details: Any) -> Candidate:
    levels = [{"label": "底功率", "reference": "底功率", "excess_kwh": 5000.0}, {"label": "待机档", "reference": "待机档", "excess_kwh": 100.0, "favourable": True}]
    return Candidate(f"{lens}-A-between", lens, "A", "between", "批间", "s", levels, "底功率", np.full(10, 500.0), details=details)


def _card(state: str, anchor: str, present: set[str], retained: bool) -> dict[str, Any]:
    items = kb_items()[anchor]["evidence_items"]
    evidence = [
        {"item": item, "status": "present" if item in present else "missing", "cites": ["Q1"] if item in present else [], "note": "问工艺"} for item in items
    ]
    competing = [{"explanation": "长间隙没降功率空转", "kind": "control", "status": "retained" if retained else "excluded", "how": "批间活动没有记录", "minimal_evidence": "批间活动记录"}]
    return {
        "event": "EV01",
        "title": "批间用电",
        "rows": [{"row": "L1-A-between", "relation": "carrier", "reference_choice": "待机档", "reference_reason": "同一台设备的低档"}],
        "sentence": "在批间时段内，用电成立；必要维持有问卷依据；最低标准没有书面值仍限制可消除性",
        "thinking": "看了批间功率",
        "grade": {"state": state, "anchor": anchor, "necessary_evidence": evidence, "competing": competing, "confidence": "最弱的是没有最低标准"},
        "suggestion": "drop",
        "suggestion_reason": "最强的是问卷说要保温，最弱的是没有最低标准",
        "attention": "按必要维持不保留，同意吗",
        "priority": "low",
        "priority_reason": "大部分有依据",
    }


def _screen(*branches: str) -> dict[str, Any]:
    return {"result": "待定", "rule": "S6", "reason": "", "measured": {"s6": list(branches)} if branches else {}}


def test_a_closing_grade_needs_the_anchor_evidence_and_no_retained_explanation() -> None:
    row = _row()
    necessary = kb_items()["NECESSARY"]["evidence_items"]
    # 不适用 on a necessary service whose minimum standard and service amount nobody confirmed: shown as 缺条件, with why.
    partial = _card("not_applicable", "NECESSARY", set(necessary) - {"最低标准", "实际服务量和负责人确认"}, retained=True)
    checked = checked_state(row, partial, _screen("favourable_small"), [], {}, {})
    assert checked["model"] == "not_applicable" and checked["checked"] == "missing_conditions" and checked["checked_label"] == "缺条件"
    assert "最低标准" in checked["short"][0] and "实际服务量和负责人确认" in checked["short"][0]
    assert any("长间隙没降功率空转" in text for text in checked["short"])
    # The choice table and the cards say so beside the model's word.
    shown = state_text({"card": partial, "grade_check": checked, "segment_receipts": [], "receipts": []})
    assert shown.startswith("不适用（按 0.5 的规则不能结案") and "程序列为缺条件" in shown and "最低标准" in shown
    # Every item present and nothing retained: the model's 不适用 stands.
    whole = _card("not_applicable", "NECESSARY", set(necessary), retained=False)
    assert checked_state(row, whole, _screen(), [], {}, {})["checked"] == "not_applicable"
    # An item cited only on a receipt that did not run is not present.
    unrun = _card("not_applicable", "NECESSARY", set(necessary), retained=False)
    unrun["grade"]["necessary_evidence"][0]["cites"] = ["R1"]
    assert checked_state(row, unrun, _screen(), [], {"R1": {"receipt": "R1", "state": "not_run"}}, {})["checked"] == "missing_conditions"
    # 未见异常 the same way, on a loss card's evidence.
    idle = _card("no_anomaly", "LOSS-IDLE", set(), retained=True)
    assert checked_state(row, idle, _screen("favourable_small"), [], {}, {})["checked"] == "missing_conditions"
    # The other states are left as they are.
    for state in ("suspected", "missing_conditions"):
        assert checked_state(row, _card(state, "LOSS-IDLE", set(), retained=True), _screen(), [], {}, {})["checked"] == state


def test_a_difference_the_program_cannot_tell_from_nothing_lets_a_closing_grade_stand() -> None:
    row = _row()
    idle = _card("no_anomaly", "LOSS-IDLE", set(), retained=True)
    for branch in ("below_error", "random_as_strong"):
        checked = checked_state(row, idle, _screen(branch), [], {}, {})
        assert checked["checked"] == "no_anomaly" and checked["short"] == []
    # A favourable or conservative reference leaving little says the conclusion turns on the reference, not that
    # nothing is there (知识库 993、1924、1929): since 2026-11-30 both are sensitivity facts, and a closing grade
    # still needs its evidence.
    for branch in ("favourable_small", "conservative_zero"):
        assert checked_state(row, idle, _screen(branch), [], {}, {})["checked"] == "missing_conditions"
    # A cross-line row whose own higher_than_peers test against shuffled batches came out 否.
    peer = Candidate("L3-A-G", "L3", "A", "G", "可比组 G", "s", [{"label": "P25", "reference": "别线", "excess_kwh": 900.0}], "P25", np.full(10, 90.0), details={"group": "G"})
    card = _card("no_anomaly", "LOSS-PROCESS", set(), retained=True)
    card["rows"][0]["row"] = peer.id
    test = {"candidate": peer.id, "cause": "C1", "type": "higher_than_peers", "result": "contradicts", "baseline": True, "basis": None, "measured": {"G": {"share_as_large_shuffled": 0.2}}}
    assert checked_state(peer, card, {"rule": "S7", "measured": {}}, [test], {}, {})["checked"] == "no_anomaly"
    # The same test on another group, or a 是, does not.
    other = {**test, "measured": {"H": {"share_as_large_shuffled": 0.2}}}
    assert checked_state(peer, card, {"rule": "S7", "measured": {}}, [other], {}, {})["checked"] == "missing_conditions"
    assert checked_state(peer, card, {"rule": "S7", "measured": {}}, [{**test, "result": "supports"}], {}, {})["checked"] == "missing_conditions"


def test_the_screening_records_every_s6_branch_that_holds(tmp_path: Path) -> None:
    plain = tmp_path / "plain"
    tools, _looks = _ready(plain, {"screen_min_kwh": 10, "screen_min_share": 0.0})
    _apply(tools, PLAIN)
    ledger = _ledger(plain)
    # The moulding machine between batches: only the favourable standby level leaves nothing. Since 2026-11-30 that
    # is a fact on the row (知识库 1929 要列出敏感性), not a reason to hold it as 待定.
    lunch = ledger.screening["L1-IM1-between"]
    assert lunch["rule"] != "S6" and "s6" not in lunch["measured"]
    assert lunch["measured"]["sensitivity"] == ["favourable_small"]
    fact = next(fact for fact in lunch["facts"] if fact["id"] == "favourable_small")
    assert "结论随参照变" in fact["text"] and "不等于没有多用" in fact["text"]
    # The favourable level says it is an assumption without basis.
    standby = next(level for level in ledger.by_id["L1-IM1-between"].levels if level.get("favourable"))
    assert "没有依据" in standby["reference"]
    # The lights: reference days no better than random ones, a difference the program cannot tell from nothing.
    lit = tmp_path / "lit"
    tools, _looks = _ready(lit, extra_light=True)
    _apply(tools, _lit_look())
    lights = _ledger(lit).screening["L2c-LT1"]
    assert lights["rule"] == "S6" and "random_as_strong" in lights["measured"]["s6"]
    assert "（分不出）" in lights["note"]


def test_related_takes_the_ids_cites_takes(tmp_path: Path) -> None:
    tools, _looks = _ready(tmp_path)
    tested = _item("I1", ["L1-AC1-stop"], causes=[{"id": "C1", "cause": "停产后没人关空压机", "kind": "loss", "test": {"type": "base_load_when_stopped"}}, NOT_A_LOSS])
    _apply(tools, {"look-动力站": _look("look-动力站", [tested])})
    brief = next(brief for brief in tools["judge-briefs"]({"run_id": RUN})["briefs"] if brief["key"] == STOP_KEY)
    site = SiteData(tmp_path, RUN)
    ledger = _ledger(tmp_path)
    beyond_rows = sorted(citable_ids(site, ledger, []) - set(ledger.by_id) - set(ledger.items))
    assert beyond_rows, "the made-up site has survey rows, facts or triggers to cite"
    card = _judge("L1-AC1-stop", _event_of(brief, "L1-AC1-stop"), related=["S1-I1", beyond_rows[0], "T:C1"])
    card["causes"][0]["status"] = "dropped"
    check = tools["check-judgment"]({"run_id": RUN, "key": STOP_KEY, "submission": {"key": STOP_KEY, "events": [card]}})
    assert not any("related" in issue["problem"] for issue in check["issues"]), check["issues"]
    card["related"] = ["没有这个编号"]
    issues = tools["check-judgment"]({"run_id": RUN, "key": STOP_KEY, "submission": {"key": STOP_KEY, "events": [card]}})["issues"]
    assert any("related 里的 ['没有这个编号'] 不是这次运行里的编号" in issue["problem"] for issue in issues)


def test_a_line_under_the_coverage_floor_is_no_other_lines_reference() -> None:
    cells = 20
    coverage = {"A": 1.0, "B": 0.95, "C": 0.46}
    grid = SimpleNamespace(cells=cells, meters=["A", "B", "C"], coverage=lambda meter: coverage[meter], row=lambda meter: "ABC".index(meter), energy_of=lambda meter: np.full(cells, 10.0))
    lenses = _Lenses.__new__(_Lenses)
    lenses.grid, lenses.params = grid, ParameterSet(None, None, None, None)
    lenses.candidates, lenses.examined, lenses.notes = [], {}, {}
    lenses.group_status = {"G": "CONFIRMED"}
    run = np.zeros(cells, dtype=bool)
    run[:10] = True
    lenses.batch_rows = [{"meter": meter, "group": "G", "usable": True, "run_kwh": 100.0, "quantity": 1000.0, "run_cells": run} for meter in "ABC"]
    per_unit = {"A": 0.30, "B": 0.25, "C": 0.05}  # C's meter misses half the period and most of its line: it looks best
    references = {(meter, "G"): {0.0: value, 0.25: value, 0.5: value} for meter, value in per_unit.items()}
    lenses.peers(references)
    rows = {candidate.meter: candidate for candidate in lenses.candidates}
    assert rows["A"].details["best_other"] == "B" and rows["A"].level("P25")["excess_kwh"] == 50.0
    assert rows["C"].details["best_other"] == "B"  # its own row stays, compared with the lines that pass; S5 screens it
    assert lenses.notes["L3"]["not_a_reference"]["meters"] == {"C": 0.46}
    assert "P38" in lenses.notes["L3"]["not_a_reference"]["why"]
