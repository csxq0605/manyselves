"""The model's own computations: a chain of the knowledge base's generic operators, checked, then run on a made-up plant.

The plant is ``second_plant`` (sintering, invented): its answer key says
what was planted and how much.  Each chain below is one a person could
write from the questionnaire and the knowledge base without the key; the
test only checks that the operators reach the planted amount.
"""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

import pytest

from manyselves.capabilities.energy_efficiency.domain.analysis import lens_step
from manyselves.capabilities.energy_efficiency.domain.compute import (
    FREE_REJECTIONS,
    ChainRequest,
    check_chain,
)
from manyselves.capabilities.energy_efficiency.domain.compute_examples import (
    EXAMPLES,
    EXCLUDED_GROUPS,
    PACK,
    chain_instructions,
)
from manyselves.capabilities.energy_efficiency.domain.desk import CHAIN_TOOL
from manyselves.capabilities.energy_efficiency.domain.diagnosis_base import build_base, save_base
from manyselves.capabilities.energy_efficiency.domain.foundation import build_foundation
from manyselves.capabilities.energy_efficiency.domain.ledger import compose
from manyselves.capabilities.energy_efficiency.domain.prepare import parse_inputs, profile_meters
from manyselves.capabilities.energy_efficiency.domain.store import SiteData
from tests.capabilities.energy_efficiency.second_plant import answer_key, write_plant
from tests.capabilities.energy_efficiency.support import Conversation, start_candidates

RUN = "plant2-1"
HOURS = [-4, -3, -2, -1, 1, 2, 3, 4]  # the questionnaire's 生产·02: within 4 hours either way


def _request(chain: dict[str, Any]) -> ChainRequest:
    return ChainRequest.model_validate(chain)


# The check, without data ---------------------------------------------------------------------------------


def test_the_check_names_the_step_the_field_and_what_it_wants() -> None:
    chain = {
        "purpose": "试",
        "steps": [
            {"id": "s1", "op": "meter", "params": {"meters": ["F1"]}},
            {"id": "s2", "op": "OP099", "use": {"series": "s1"}},
            {"id": "s3", "op": "OP007", "use": {"series": "s1"}, "params": {"by": ["date"]}},
            {"id": "s4", "op": "OP004", "use": {"left": "s1", "right": "s1"}, "params": {"operation": "intersect"}},
            {"id": "s5", "op": "OP012", "use": {"values": "s3"}, "params": {"column": "kwh"}},
            {"id": "s6", "op": "OP007", "use": {"series": "s9"}, "params": {"by": ["date"]}},
        ],
        "show": ["s7"],
    }
    _kinds, _params, problems = check_chain(_request(chain))
    found = {(item["step"], item["field"]) for item in problems}
    assert ("s2", "op") in found  # no such operator
    assert ("s6", "use.series") in found  # a step that is not before it
    assert ("s4", "use.left") in found  # a series where windows go
    assert any(step == "s5" and field.startswith("params") for step, field in found)  # a parameter it needs (q)
    assert any(item["field"] == "show" for item in problems)
    assert all(item["problem"] and item["hint"] for item in problems)


def test_the_examples_pass_the_check_and_come_from_other_plants() -> None:
    for source, chain in EXAMPLES:
        _kinds, _params, problems = check_chain(_request(chain))
        assert problems == [], (source, problems)
        assert not any(group in source for group in EXCLUDED_GROUPS)
        assert "另一家厂" in source


def test_the_chain_tool_names_the_tools_there_are() -> None:
    import re

    from manyselves.capabilities.energy_efficiency.tools import compute_chain

    text = compute_chain.instructions
    assert text == chain_instructions()
    assert "run_id" not in text and "energy-meter-reading" in text and "energy-source-records" in text and "energy-registered-test" in text
    assert not re.search(r"energy-(read-data|run-test|read-records|compute)(?![-\w])", text)
    assert "BS-" not in text and "BS_WORD" not in text


def test_no_chain_of_the_expert_report_reaches_a_model() -> None:
    """Appendix C's BS chains come from the Hangji expert report the evaluation is drawn from: no prompt, tool or agent may carry them."""

    for path in [*(PACK / "agents").glob("*.md"), *(PACK / "prompts").glob("*.md"), PACK / "tools.py"]:
        text = path.read_text(encoding="utf-8")
        assert "BS-" not in text, path
        assert "BS_WORD" not in text, path


# The chains on the made-up plant ---------------------------------------------------------------------------


@pytest.fixture(scope="module")
def plant(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, dict[str, dict[str, Any]]]:
    work = tmp_path_factory.mktemp("plant2")
    write_plant(work / "data/site")
    start_candidates(work, RUN, {"input_dir": "data/site"})
    for compute in (parse_inputs, profile_meters, build_foundation, lens_step):
        compute(work, RUN)
    site = SiteData(work, RUN)
    save_base(site, build_base(site, compose(site)))
    key = {item["id"]: item for item in answer_key()["planted"]}
    yield work, key
    shutil.rmtree(work, ignore_errors=True)


def _call(work: Path, chain: dict[str, Any], conversation: Conversation | None = None) -> dict[str, Any]:
    """One call of energy-compute-chain in a conversation of its own, or in ``conversation``, as the runtime serves it."""

    return (conversation or Conversation(work, RUN, limit=40))(CHAIN_TOOL, _request(chain))


def _run(work: Path, chain: dict[str, Any], conversation: Conversation | None = None) -> dict[str, Any]:
    out = _call(work, chain, conversation)
    assert out["state"] == "ran", out
    return out


def test_whole_batches_moved_inside_the_rules_save_what_was_planted(plant: tuple[Path, dict[str, Any]]) -> None:
    work, key = plant
    chain = {
        "purpose": "每炉整炉平移（±4 小时整点，不撞邻炉、不进休息日、不出数据期）最多省多少电度电费",
        "steps": [
            {"id": "s1", "op": "batches", "params": {"machines": ["F1", "F2", "F3"]}},
            {"id": "s2", "op": "meter", "params": {"meters": ["F1", "F2", "F3"]}},
            {"id": "s3", "op": "cut", "use": {"series": "s2", "windows": "s1"}, "params": {"same_meter": True}},
            {"id": "s4", "op": "OP024", "use": {"energy": "s3"}, "params": {"by": ["entity"]}},
            {"id": "s5", "op": "OP006", "use": {"series": "s3"}, "params": {"hours": HOURS}},
            {"id": "s6", "op": "OP024", "use": {"energy": "s5"}, "params": {"by": ["entity", "offset_h"]}},
            {"id": "s7", "op": "OP014", "use": {"left": "s6", "right": "s4"}, "params": {"on": ["entity"], "left_column": "cost", "right_column": "cost", "name": "cost_change"}},
            {"id": "s8", "op": "OP006", "use": {"windows": "s1"}, "params": {"hours": HOURS}},
            {"id": "s9", "op": "OP004", "use": {"left": "s8", "right": "s1"}, "params": {"operation": "intersect", "match": ["machine"], "skip_same_entity": True}},
            {"id": "s10", "op": "days", "params": {}},
            {"id": "s11", "op": "filter", "use": {"values": "s10"}, "params": {"where": [{"column": "calendar_labels", "op": "contains", "value": "休息"}]}},
            {"id": "s12", "op": "OP004", "use": {"left": "s8", "right": "s11"}, "params": {"operation": "intersect"}},
            {"id": "s13", "op": "join", "use": {"left": "s7", "right": "s9"}, "params": {"on": ["entity", "offset_h"], "flag": "hits_neighbour"}},
            {"id": "s14", "op": "join", "use": {"left": "s13", "right": "s12"}, "params": {"on": ["entity", "offset_h"], "flag": "hits_rest_day"}},
            {"id": "s15", "op": "filter", "use": {"values": "s14"}, "params": {"where": [
                {"column": "hits_neighbour", "op": "eq", "value": False},
                {"column": "hits_rest_day", "op": "eq", "value": False},
                {"column": "cost_change", "op": "lt", "value": 0},
            ]}},
            {"id": "s16", "op": "OP010", "use": {"values": "s15"}, "params": {"column": "cost_change", "k": 1, "descending": False, "by": ["entity"]}},
        ],
    }
    best = _run(work, chain)["results"]["s16"]
    assert best["row_count"] == key["S1"]["amount"]["with_saving"]
    assert -best["total"]["cost_change"] == pytest.approx(key["S1"]["amount"]["yuan"], rel=0.01)
    assert "mean_price" in best["not_totalled"]


def test_a_column_nobody_read_splits_the_yield_out_of_the_unit_energy(plant: tuple[Path, dict[str, Any]]) -> None:
    work, key = plant
    chain = {
        "purpose": "每炉按合格量算的单耗比同产品中位数高的部分，每公斤装炉电量和合格率各占多少",
        "steps": [
            {"id": "s1", "op": "batches", "params": {"machines": ["F1", "F2", "F3"]}},
            {"id": "s2", "op": "records", "params": {"table": "COL-1", "columns": ["文件行号", "装炉量(kg)", "合格率(%)"]}},
            {"id": "s3", "op": "join", "use": {"left": "s1", "right": "s2"}, "params": {"on": ["文件行号"], "columns": ["装炉量(kg)", "合格率(%)"]}},
            {"id": "s4", "op": "OP015", "use": {"numerator": "s3", "denominator": "s3"}, "params": {"left_column": "kwh", "right_column": "装炉量(kg)", "name": "kwh_per_load"}},
            {"id": "s5", "op": "OP036", "use": {"values": "s4"}, "params": {"column": "合格率(%)", "multiply": 0.01, "name": "yield", "unit": "比例"}},
            {"id": "s6", "op": "OP012", "use": {"values": "s5"}, "params": {"column": "yield", "q": 0.5, "by": ["group_key"]}},
            {"id": "s7", "op": "OP012", "use": {"values": "s5"}, "params": {"column": "kwh_per_load", "q": 0.5, "by": ["group_key"]}},
            {"id": "s8", "op": "join", "use": {"left": "s5", "right": "s6"}, "params": {"on": ["group_key"], "columns": ["q0.5"]}},
            {"id": "s9", "op": "join", "use": {"left": "s8", "right": "s7"}, "params": {"on": ["group_key"], "columns": ["q0.5"]}},
            {"id": "s10", "op": "OP017", "use": {"factors": "s9"}, "params": {"factors": [
                {"name": "每公斤装炉电量", "base": "q0.5_right", "current": "kwh_per_load"},
                {"name": "合格率", "base": "q0.5", "current": "yield", "inverse": True},
            ], "scale": "quantity"}},
            {"id": "s11", "op": "filter", "use": {"values": "s10"}, "params": {"where": [{"column": "yield", "op": "lt", "value": 0.95}]}},
        ],
    }
    low = _run(work, chain)["results"]["s11"]
    assert low["row_count"] == key["S3"]["amount"]["batches"]
    assert {row["machine"] for row in low["rows"]} == {"F3"}
    # the reference here is the median yield (0.976), the key's is the card's 0.98: a few per cent apart
    assert low["total"]["part_合格率"] == pytest.approx(key["S3"]["amount"]["kwh"], rel=0.05)
    assert "合格率(%)" in low["not_totalled"] and "yield" in low["not_totalled"]


def test_nights_charged_for_days_off(plant: tuple[Path, dict[str, Any]]) -> None:
    work, key = plant
    chain = {
        "purpose": "蓄冷充冷的夜里，第二天不生产的有多少电",
        "steps": [
            {"id": "s1", "op": "meter", "params": {"meters": ["CH"]}},
            {"id": "s2", "op": "OP026", "params": {"clock": "23:00-07:00"}},
            {"id": "s3", "op": "days", "params": {}},
            {"id": "s4", "op": "filter", "use": {"values": "s3"}, "params": {"where": [{"column": "calendar_labels", "op": "contains", "value": "休息"}]}},
            {"id": "s5", "op": "OP006", "use": {"windows": "s4"}, "params": {"hours": [-1]}},
            {"id": "s6", "op": "OP004", "use": {"left": "s2", "right": "s5"}, "params": {"operation": "intersect"}},
            {"id": "s7", "op": "OP007", "use": {"series": "s1", "windows": "s6"}, "params": {"by": []}},
        ],
    }
    out = _run(work, chain)["results"]["s7"]
    nights = key["S6"]["amount"]["nights"]
    assert out["total"]["hours"] == pytest.approx(nights * 8)
    assert out["total"]["kwh"] == pytest.approx(nights * 8 * 180, rel=0.02)  # the chiller's share of S6 (the pump is S7's)


def test_pump_on_while_the_chiller_is_off(plant: tuple[Path, dict[str, Any]]) -> None:
    work, key = plant
    chain = {
        "purpose": "冷却塔水泵在冷水机组停着时开着的时段和电量",
        "steps": [
            {"id": "s1", "op": "meter", "params": {"meters": ["CP", "CH"]}},
            {"id": "s2", "op": "OP005", "use": {"series": "s1"}, "params": {"meter": "CP", "above_kw": 10, "min_hours": 0.5}},
            {"id": "s3", "op": "OP005", "use": {"series": "s1"}, "params": {"meter": "CH", "above_kw": 20, "min_hours": 0.5}},
            {"id": "s4", "op": "OP004", "use": {"left": "s2", "right": "s3"}, "params": {"operation": "difference"}},
            {"id": "s5", "op": "OP007", "use": {"series": "s1", "windows": "s4"}, "params": {"by": ["meter"]}},
        ],
    }
    out = _run(work, chain)["results"]["s5"]
    assert out["total"]["kwh"] == pytest.approx(key["S7"]["amount"]["kwh"], rel=0.02)


def test_office_air_outside_its_service_hours(plant: tuple[Path, dict[str, Any]]) -> None:
    work, key = plant
    chain = {
        "purpose": "办公楼空调在服务时段（周一到周五 08:00–18:00，放假不上班）以外开着的时段和电量",
        "steps": [
            {"id": "s1", "op": "meter", "params": {"meters": ["OF"]}},
            {"id": "s2", "op": "OP005", "use": {"series": "s1"}, "params": {"above_kw": 10, "min_hours": 0.5}},
            {"id": "s3", "op": "OP026", "params": {"clock": "08:00-18:00", "weekdays": [1, 2, 3, 4, 5]}},
            {"id": "s4", "op": "days", "params": {}},
            {"id": "s5", "op": "filter", "use": {"values": "s4"}, "params": {"where": [{"column": "calendar_labels", "op": "contains", "value": "休息"}]}},
            {"id": "s6", "op": "OP004", "use": {"left": "s3", "right": "s5"}, "params": {"operation": "difference"}},
            {"id": "s7", "op": "OP004", "use": {"left": "s2", "right": "s6"}, "params": {"operation": "difference"}},
            {"id": "s8", "op": "OP007", "use": {"series": "s1", "windows": "s7"}, "params": {"by": ["weekday"]}},
        ],
    }
    out = _run(work, chain)["results"]["s8"]
    standby = 2.0 * out["total"]["hours"]  # the key counts 50 − 2 kW: the office's standby stays
    assert out["total"]["kwh"] - standby == pytest.approx(key["S8"]["amount"]["kwh"], rel=0.02)
    assert "mean_kw" in out["not_totalled"]


def test_a_chain_the_check_sends_back_is_free_a_few_times(plant: tuple[Path, dict[str, Any]]) -> None:
    work, _key = plant
    call = Conversation(work, RUN, limit=5)

    def wrong(k: int) -> dict[str, Any]:
        return {"purpose": "错的链", "steps": [{"id": "s1", "op": "meter", "params": {"meters": ["F1"]}}, {"id": "s2", "op": "OP010", "use": {"values": "s1"}, "params": {"column": "kwh", "k": k}}]}

    answers = [call(CHAIN_TOOL, _request(wrong(k))) for k in range(1, FREE_REJECTIONS + 2)]
    assert all(answer["state"] == "failed" and answer["diagnostics"] for answer in answers)
    assert [answer["quota"]["used"] for answer in answers] == [0] * FREE_REJECTIONS + [1]
    assert answers[0]["diagnostics"][0]["step"] == "s2"
    assert [f"免费改 {left} 次" in answer["why"] for left, answer in zip(range(FREE_REJECTIONS - 1, -1, -1), answers, strict=False)] == [True] * FREE_REJECTIONS
    again = call(CHAIN_TOOL, _request({**wrong(1), "purpose": "换个说法"}))  # the same chain sent back: not a repair
    assert again["quota"]["used"] == 2 and answers[0]["receipt"] in again["why"]


def test_what_the_model_reads_fits_and_starts_with_the_totals(plant: tuple[Path, dict[str, Any]]) -> None:
    """The second plant's run: a 30,000-character receipt the agent loop cut at 6,000, totals and all; the model never saw the sum it asked for."""

    import json

    from manyselves.capabilities.energy_efficiency.domain.desk import RECEIPT_CHARS

    work, _key = plant
    machines = ["F1", "F2", "F3", "P1"]
    chain = {
        "purpose": "四条线每批整炉平移 ±4 小时的净省电费",
        "steps": [
            {"id": "s1", "op": "batches", "params": {"machines": machines, "usable_only": True}},
            {"id": "s2", "op": "meter", "params": {"meters": machines}},
            {"id": "s3", "op": "cut", "use": {"series": "s2", "windows": "s1"}},
            {"id": "s4", "op": "OP024", "use": {"energy": "s3"}, "params": {"by": ["entity"]}},
            {"id": "s5", "op": "OP006", "use": {"series": "s3"}, "params": {"hours": HOURS}},
            {"id": "s6", "op": "OP024", "use": {"energy": "s5"}, "params": {"by": ["entity", "offset_h"]}},
            {"id": "s7", "op": "OP014", "use": {"left": "s6", "right": "s4"}, "params": {"on": ["entity"], "left_column": "cost", "right_column": "cost", "name": "cost_change"}},
            {"id": "s8", "op": "OP010", "use": {"values": "s7"}, "params": {"column": "cost_change", "k": 1, "descending": False, "by": ["entity"]}},
            {"id": "s9", "op": "OP009", "use": {"values": "s8"}, "params": {"column": "cost_change"}},
        ],
        "show": ["s8", "s9", "s1"],
    }
    call = Conversation(work, RUN, limit=40)
    out = _run(work, chain, call)
    assert len(json.dumps(out, ensure_ascii=False, default=str)) <= RECEIPT_CHARS and "request" not in out
    assert out["results"]["s9"]["total"]["sum"] < 0 and list(out["results"]["s8"])[:3] == ["kind", "row_count", "total"]
    cut = [result for result in out["results"].values() if "rows_given" in result]
    assert cut and all(result["rows_given"] < result["row_count"] and "合计按全部行" in result["rows_note"] for result in cut)
    kept = call.kept()[-1]
    assert kept["request"]["purpose"] == chain["purpose"] and len(kept["results"]["s8"]["rows"]) == 60  # the receipt kept is whole


def test_what_would_mislead_is_said_or_not_added(plant: tuple[Path, dict[str, Any]]) -> None:
    work, _key = plant
    across = {"purpose": "主机停时水泵的电", "steps": [
        {"id": "s1", "op": "meter", "params": {"meters": ["CH"]}},
        {"id": "s2", "op": "OP005", "use": {"series": "s1"}, "params": {"meter": "CH", "below_kw": 5, "min_hours": 1}},
        {"id": "s3", "op": "meter", "params": {"meters": ["CP"]}},
        {"id": "s4", "op": "OP007", "use": {"series": "s3", "windows": "s2"}, "params": {"by": ["meter"]}},
    ]}
    emptied = _call(work, across)
    assert emptied["state"] == "failed" and emptied["diagnostics"][0]["field"] == "params.same_meter"
    across["steps"][3]["params"]["same_meter"] = False
    assert _run(work, across)["results"]["s4"]["total"]["kwh"] > 0
    banded = _run(work, {"purpose": "F1 每批出炉前低功率的片段；6 月 15 日以后的批的单耗", "steps": [
        {"id": "s1", "op": "batches", "params": {"machines": ["F1"]}},
        {"id": "s2", "op": "OP026", "params": {"band": ["LOW", "OFF"], "line": "F1", "meter": "F1"}},
        {"id": "s3", "op": "OP004", "use": {"left": "s1", "right": "s2"}, "params": {"operation": "intersect"}},
        {"id": "s4", "op": "filter", "use": {"values": "s1"}, "params": {"where": [{"column": "start", "op": "ge", "value": "2026-06-15"}]}},
        {"id": "s5", "op": "OP009", "use": {"values": "s4"}, "params": {"column": "kwh_per_unit", "by": ["group_key"]}},
    ], "show": ["s3", "s5"]})
    shaped = banded["results"]
    # The band says what it dropped, whether its step is shown or not.
    assert set(banded["filters"]) == {"s2"} and banded["filters"]["s2"]["band"] == "LOW/OFF" and banded["filters"]["s2"]["readings_dropped"] > 0
    assert set(shaped["s3"]["total"]) == {"hours"} and "kwh" in shaped["s3"]["not_totalled"] and shaped["s3"]["pieces_note"]
    assert "sum" not in shaped["s5"]["total"] and 0 < shaped["s5"]["rows"][0]["count"] < 43


def test_show_names_the_steps_there_are_and_the_cap() -> None:
    from manyselves.capabilities.energy_efficiency.domain.compute import MAX_STEPS
    steps = [{"id": f"s{number}", "op": "meter", "params": {"meters": ["F1"]}} for number in range(1, MAX_STEPS + 1)]
    last_id = f"s{MAX_STEPS}"
    _kinds, _params, problems = check_chain(_request({"purpose": "到上限的链", "steps": steps, "show": [f"s{MAX_STEPS + 2}"]}))
    assert problems[0]["field"] == "show" and f"s1…{last_id}" in problems[0]["hint"] and f"{MAX_STEPS} 步" in problems[0]["hint"]


# What the model found by itself reaches the person ---------------------------------------------------------


def test_an_amount_may_be_a_number_copied_from_its_own_receipt(plant: tuple[Path, dict[str, Any]]) -> None:
    from manyselves.capabilities.energy_efficiency.domain.diagnosis import compact_receipt
    from manyselves.capabilities.energy_efficiency.domain.diagnosis_assume import numbers_of
    from manyselves.capabilities.energy_efficiency.domain.diagnosis_ground import amount_value

    work, _key = plant
    chain = {"purpose": "冷却塔水泵全期电量", "steps": [{"id": "s1", "op": "meter", "params": {"meters": ["CP"]}}, {"id": "s2", "op": "OP007", "use": {"series": "s1"}, "params": {"by": ["meter"]}}]}
    receipt = _call(work, chain)
    kwh = receipt["results"]["s2"]["total"]["kwh"]
    numbers = numbers_of(SiteData(work, RUN), {receipt["receipt"]: receipt})
    name = receipt["receipt"]
    assert amount_value(f"{kwh:,.1f} kWh〔{name}〕", numbers) == pytest.approx(kwh, abs=0.1)
    assert amount_value(f"{kwh + 500:,.1f} kWh〔{name}〕", numbers) is None  # a number the receipt does not have
    assert amount_value(f"{kwh:,.1f} kWh", numbers) is None  # no receipt cited
    shown = compact_receipt(receipt)
    assert shown["purpose"] == chain["purpose"] and shown["results"]["s2"]["total"]["kwh"] == kwh


def test_a_question_without_differences_is_kept_or_dropped_only_by_the_person() -> None:
    from manyselves.capabilities.energy_efficiency.domain.diagnosis_choice import (
        require_rows_chosen,
        select_rows,
    )
    from manyselves.capabilities.energy_efficiency.domain.selection import SelectionError

    model = {
        "run_id": "r",
        "questions": [{"id": "Q1", "rows": ["D1"]}, {"id": "Q2", "rows": []}],
        "groups": [{"id": "Q1·carrier", "question": "Q1", "use": "carrier", "rows": ["D1"]}],
        "rows": [{"id": "D1", "question": "Q1", "group": "Q1·carrier", "use": "carrier", "suggestion": "keep", "level": "x", "scalars": {}}],
    }
    mark = {"decision": "keep", "note": "", "level": "", "conclusion": ""}
    alone = select_rows(model, {"marks": {"D1": mark}}, None)
    assert alone["unchosen"] == ["Q2"]
    with pytest.raises(SelectionError, match="Q2") as refused:
        require_rows_chosen(alone, model)
    # The refusal says how it can be decided: by the person on the choice sheet, not by a rule file.
    assert "（Q2）只能人在" in str(refused.value) and "规则文件定不了" in str(refused.value)
    assert "写规则文件定" not in str(refused.value)
    both = select_rows(model, {"marks": {}}, None)
    with pytest.raises(SelectionError, match="写规则文件定") as refused:
        require_rows_chosen(both, model)
    assert "（Q2）只能人在" in str(refused.value)
    chosen = select_rows(model, {"marks": {"D1": mark, "Q2": {**mark, "decision": "drop"}}}, None)
    assert chosen["unchosen"] == []
    assert {entry["id"]: entry["decision"] for entry in chosen["questions"]} == {"Q1": "keep", "Q2": "drop"}


def test_at_most_three_search_questions_are_investigated(plant: tuple[Path, dict[str, Any]]) -> None:
    from manyselves.capabilities.energy_efficiency.domain.diagnosis import MAX_SEARCHES, plan_step
    from manyselves.capabilities.energy_efficiency.domain.diagnosis_base import load_base

    work, _key = plant
    rows = [entry["id"] for entry in load_base(SiteData(work, RUN))["differences"]]
    searches = [{"id": f"Q{number}", "question": f"要找的第 {number} 件事？", "rows": []} for number in range(11, 12 + MAX_SEARCHES)]
    plan = {"key": "PLAN", "questions": [{"id": "Q10", "question": "这些差额怎么定？", "rows": rows}, *searches]}
    result = plan_step(SiteData(work, RUN), plan)
    assert [entry["question"]["id"] for entry in result["questions"]] == ["Q10", *(entry["id"] for entry in searches[:MAX_SEARCHES])]
    assert any(f"Q{11 + MAX_SEARCHES}" in problem for problem in result["problems"])


def test_a_parameter_list_sent_as_its_json_text_is_read_back() -> None:
    chain = {"purpose": "试", "steps": [{"id": "s1", "op": "meter", "params": {"meters": "[\"F1\", \"F2\"]"}}, {"id": "s2", "op": "OP007", "use": {"series": "s1"}, "params": {"by": "[\"meter\"]"}}]}
    _kinds, params, problems = check_chain(_request(chain))
    assert problems == []
    assert params["s1"].meters == ["F1", "F2"] and params["s2"].by == ["meter"]


# ── Batch chain support ────────────────────────────────────────────────────


def test_chain_request_mutual_exclusivity_both_steps_and_chains_rejected() -> None:
    """Cannot provide both steps and chains at the same time."""
    import pytest
    from pydantic import ValidationError as PydanticValidationError
    with pytest.raises(PydanticValidationError, match="steps 和 chains 只写一个"):
        ChainRequest.model_validate({
            "purpose": "test",
            "steps": [{"id": "s1", "op": "meter", "params": {"meters": ["F1"]}}],
            "chains": [{"purpose": "batch", "steps": [{"id": "s1", "op": "meter", "params": {"meters": ["F1"]}}]}],
        })


def test_chain_request_mutual_exclusivity_neither_rejected() -> None:
    """Must provide either steps or chains."""
    import pytest
    from pydantic import ValidationError as PydanticValidationError
    with pytest.raises(PydanticValidationError, match="写 steps（单条链）或 chains（批量），写一个"):
        ChainRequest.model_validate({"purpose": "test"})


def test_single_chain_mode_still_works_identically() -> None:
    """Existing single-chain usage is 100% unchanged."""
    chain = {
        "purpose": "每块表每天电量",
        "steps": [
            {"id": "s1", "op": "meter", "params": {"meters": ["F1"]}},
            {"id": "s2", "op": "OP007", "use": {"series": "s1"}, "params": {"by": ["date"]}},
        ],
    }
    request = _request(chain)
    assert request.chains is None
    assert request.steps is not None
    assert len(request.steps) == 2
    _kinds, _params, problems = check_chain(request)
    assert problems == []


def test_batch_chain_validation_identifies_invalid_chain_by_index(plant: tuple[Path, dict[str, Any]]) -> None:
    """An invalid chain in a batch triggers free rejection with per-chain diagnostic."""
    work, _key = plant
    request = {
        "chains": [
            {"purpose": "有效链", "steps": [{"id": "s1", "op": "meter", "params": {"meters": ["F1"]}}, {"id": "s2", "op": "OP007", "use": {"series": "s1"}, "params": {"by": ["date"]}}]},
            {"purpose": "坏链", "steps": [{"id": "s1", "op": "不存在算子"}]},
        ]
    }
    result = _call(work, request)
    assert result["state"] == "failed"
    diags = result.get("diagnostics", [])
    assert any(d.get("chain_index") == "1" for d in diags)
    assert any("坏链" in d.get("chain_purpose", "") for d in diags)


def test_batch_of_two_chains_returns_all_results_and_merged_trace(plant: tuple[Path, dict[str, Any]]) -> None:
    """A batch of 2 chains executes in one call and returns all results (trace is in the receipt, stripped from view)."""
    work, _key = plant
    request = {
        "chains": [
            {
                "purpose": "全部批次电量",
                "steps": [
                    {"id": "s1", "op": "batches", "params": {"machines": ["F1"]}},
                    {"id": "s2", "op": "meter", "params": {"meters": ["F1"]}},
                    {"id": "s3", "op": "OP007", "use": {"series": "s2"}, "params": {"by": ["date"]}},
                ],
            },
            {
                "purpose": "每天电量",
                "steps": [
                    {"id": "s1", "op": "meter", "params": {"meters": ["F2"]}},
                    {"id": "s2", "op": "OP007", "use": {"series": "s1"}, "params": {"by": ["date"]}},
                ],
            },
        ]
    }
    result = _run(work, request)
    assert "chains" in result
    assert len(result["chains"]) == 2
    # Both chains returned results.
    chain0 = result["chains"][0]
    chain1 = result["chains"][1]
    assert chain0["purpose"] == "全部批次电量"
    assert chain1["purpose"] == "每天电量"
    assert isinstance(chain0.get("results"), dict) and len(chain0["results"]) > 0
    assert isinstance(chain1.get("results"), dict) and len(chain1["results"]) > 0
    # Each chain's results has actual rows.
    rows_c0 = list(chain0["results"].values())[0].get("rows", [])
    rows_c1 = list(chain1["results"].values())[0].get("rows", [])
    assert len(rows_c0) > 0
    assert len(rows_c1) > 0


def test_batch_view_strips_per_chain_trace_but_journal_keeps_it(plant: tuple[Path, dict[str, Any]]) -> None:
    """_view() strips 'trace' from each chain in the returned view; the full journal receipt keeps it."""
    work, _key = plant
    request = {
        "chains": [
            {
                "purpose": "全部批次电量",
                "steps": [
                    {"id": "s1", "op": "batches", "params": {"machines": ["F1"]}},
                    {"id": "s2", "op": "meter", "params": {"meters": ["F1"]}},
                    {"id": "s3", "op": "OP007", "use": {"series": "s2"}, "params": {"by": ["date"]}},
                ],
            },
            {
                "purpose": "每天电量",
                "steps": [
                    {"id": "s1", "op": "meter", "params": {"meters": ["F2"]}},
                    {"id": "s2", "op": "OP007", "use": {"series": "s1"}, "params": {"by": ["date"]}},
                ],
            },
        ]
    }
    call = Conversation(work, RUN, limit=40)
    result = _run(work, request, call)
    # The view returned to the model has no "trace" inside any chain.
    for chain in result["chains"]:
        assert "trace" not in chain
    # The full receipt kept in the journal still has "trace" in every chain.
    kept = call.kept()[-1]
    for chain in kept["chains"]:
        assert "trace" in chain, chain.keys()


def test_batch_preserves_filters_and_production_record_in_trace(plant: tuple[Path, dict[str, Any]]) -> None:
    """run_chains preserves 'filters' from run_chain; batch chains using 'batches' get 生产记录 in their trace."""
    work, _key = plant
    request = {
        "chains": [
            {
                "purpose": "规则时间窗",
                "steps": [
                    {"id": "s1", "op": "meter", "params": {"meters": ["F1"]}},
                    {"id": "s2", "op": "OP026", "params": {"band": ["LOW", "OFF"], "line": "F1", "meter": "F1"}},
                    {"id": "s3", "op": "OP007", "use": {"series": "s1", "windows": "s2"}, "params": {"by": ["meter"]}},
                ],
            },
            {
                "purpose": "批次电量",
                "steps": [
                    {"id": "s1", "op": "batches", "params": {"machines": ["F1"]}},
                    {"id": "s2", "op": "meter", "params": {"meters": ["F1"]}},
                    {"id": "s3", "op": "OP007", "use": {"series": "s2"}, "params": {"by": ["date"]}},
                ],
            },
        ]
    }
    call = Conversation(work, RUN, limit=40)
    result = _run(work, request, call)
    # First chain (OP026 with band) produces filters; they must survive run_chains and appear in the view.
    assert "filters" in result["chains"][0], result["chains"][0].keys()
    # The journal receipt also has filters on the first chain.
    kept = call.kept()[-1]
    assert "filters" in kept["chains"][0]
    # Second chain (batches) gets 生产记录 appended to its per-chain trace records if the site has production.
    site = SiteData(work, RUN)
    if site.manifest.production is not None:
        chain_record_tables = [r.get("table") for r in kept["chains"][1]["trace"]["records"]]
        assert "生产记录" in chain_record_tables
        merged_record_tables = [r.get("table") for r in kept["trace"]["records"]]
        assert "生产记录" in merged_record_tables


def test_compact_receipt_preserves_chains_without_trace_with_as_table(plant: tuple[Path, dict[str, Any]]) -> None:
    """compact_receipt() keeps 'chains', strips per-chain 'trace', and applies as_table to each chain's result rows."""
    from manyselves.capabilities.energy_efficiency.domain.diagnosis import compact_receipt

    work, _key = plant
    request = {
        "chains": [
            {
                "purpose": "每天电量",
                "steps": [
                    {"id": "s1", "op": "meter", "params": {"meters": ["F1"]}},
                    {"id": "s2", "op": "OP007", "use": {"series": "s1"}, "params": {"by": ["date"]}},
                ],
            },
        ]
    }
    call = Conversation(work, RUN, limit=40)
    _run(work, request, call)
    journal_receipt = call.kept()[-1]
    # The journal receipt has trace on each chain.
    assert "trace" in journal_receipt["chains"][0]
    compact = compact_receipt(journal_receipt)
    # compact_receipt includes "chains".
    assert "chains" in compact
    # Per-chain "trace" is stripped.
    assert "trace" not in compact["chains"][0]
    # Result rows are compacted with as_table: for 3+ plain rows as_table produces
    # {"columns": [...], "rows": [[...], ...]} instead of a list of dicts.
    for _name, step_result in compact["chains"][0].get("results", {}).items():
        rows = step_result.get("rows")
        if rows:
            assert isinstance(rows, dict) and "columns" in rows, "as_table was not applied to chain result rows"
            break
