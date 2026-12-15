"""Values in the prose are slots the program fills; the check is structural."""

from pathlib import Path

from manyselves.capabilities.distribution_reporting.domain.calculations import statistics
from manyselves.capabilities.distribution_reporting.domain.judgment_ledger import action_content, slot_check
from manyselves.capabilities.distribution_reporting.domain.value_slots import (
    UNRESOLVED,
    empty_status_hints,
    fill_slots,
    mispaired_slots,
    quote_findings,
    slot_findings,
    slot_table,
    value_hints,
)
from manyselves.capabilities.distribution_reporting.runtime.models.reporting import (
    EvidenceItem,
    EvidenceMeasurement,
    SourceLocation,
)


def test_count_sums_and_status_echo() -> None:
    slots = {key: {"text": str(n), "value": n, "label": "ok_count", "unit": ""}
             for key, n in (("K-0097", 5), ("K-0050", 1), ("K-0128", 7))}
    slots["V-0001"] = {"text": "2A"}
    slots["K-0002"] = {"text": "5", "value": 5, "label": "ratio"}
    assert fill_slots("〔#:K-0097、K-0050〕", slots) == "6"
    for invalid in ("〔#:K-0097、V-0001〕", "〔#:K-0002〕"):
        assert slot_findings(invalid, slots)
        assert fill_slots(invalid, slots, unresolved=UNRESOLVED) == UNRESOLVED
    text = "对7个配电房的通道及杂物全部记为合格"
    assert fill_slots(text + "〔K-0128〕", slots) == text
    assert fill_slots("正常〔K-0128〕个", slots) == "正常7个"


def test_status_and_count_boundaries() -> None:
    slots = {
        "K-0001": {"text": "2", "value": 2.0, "label": "ok_count"},
        "K-0002": {"text": "3", "value": 3, "label": "ng_count"},
        "V-0001": {"subject": "A / 1", "text": "1A"},
        "V-0002": {"subject": "A/1", "text": "2A"},
    }
    assert fill_slots("异常〔#:K-0001， K-0002〕", slots) == "异常（5项）"
    assert fill_slots("合格〔K-0001〕组", slots) == "合格2组"
    assert fill_slots("12台正常〔K-0001〕", slots) == "12台正常（2项）"
    assert fill_slots("2台正常；NG〔K-0001〕", slots) == "2台正常；NG（2项）"
    assert fill_slots("STRING〔K-0001〕", slots) == "STRING 2"
    assert fill_slots("A1〔#:K-0001、K-0002〕项", slots) == "A1 5项"
    assert fill_slots("〔#:V-0001、V-0002〕个", slots) == "1个"
    assert fill_slots("A/1〔V-0001:对象〕", slots) == "A/1 1A"


def test_subject_and_value_are_separated_once() -> None:
    name = "老配电房（低压）/18#柜"
    slots = {"V-0025": {"subject": name, "text": "262A"}, "V-0022": {"text": "2.9A"}}
    for space in ("", " "):
        assert fill_slots(f"{name}{space}〔V-0025:{name}〕", slots) == f"{name} 262A"
    assert fill_slots("D201〔V-0022〕", slots) == "D201 2.9A"


def test_only_the_slots_own_subject_and_label_are_redundant():
    slots = {"V-0001": {"subject": "A1", "label": "电流", "text": "2A"}}
    assert fill_slots("A1电流〔V-0001:对象〕", slots) == "A1电流 2A"
    assert fill_slots("A10电流〔V-0001:对象〕", slots) == "A10电流A1 2A"
    assert fill_slots("A1与B2比较，基准为〔V-0001:对象〕", slots) == "A1与B2比较，基准为A1 2A"


def test_action_paths_collapse_only_adjacent_duplicate_titles():
    places = {"a": ("甲", "乙", "乙"), "b": ("甲", "乙", "甲"), "c": ("丙", "丙")}
    assert action_content(["a", "c"], places) == "甲＞乙；丙"
    assert action_content(["b"], places) == "甲＞乙＞甲"
    assert action_content(["a", "b"], places) == "甲＞乙"


def _item(n, subject, value, *, cell=None, submodule="2.1.1", label="负荷率"):
    return EvidenceItem(
        id=f"E-{n}", subject=subject, fact=f"运行电流=100A；原表负荷率={value}%",
        value=value, unit="%", checkpoint_field=label,
        measurements=[
            EvidenceMeasurement(quantity="running_current", value=100, unit="A",
                                label="运行电流", source_cell="C3"),
            EvidenceMeasurement(quantity="load_rate", value=value, unit="%",
                                label=label, source_cell="E3"),
        ],
        source=SourceLocation(file_id="f", path=Path("Inputs/S4-4.xlsx"), sheet="低配",
                              cell=cell or f"C{n + 10}:E{n + 10}", row=n, column="C"),
    )


def test_a_cell_routed_to_two_sections_is_counted_once_under_its_declared_column() -> None:
    items = [
        _item(1, "A房/1#", 80.0, cell="C3:E3"),
        _item(2, "A房/1#", 80.0, cell="C3:E3", submodule="2.4.4"),  # same cell, other section
        _item(3, "B房/2#", 40.0, cell="C4:E4"),
    ]
    calculations, lines, lists = statistics(items)
    counts = [c for c in calculations if c.quantity == "object_count"]
    assert [c.value for c in counts] == [2]
    # The group is named by the header of the column the value comes from.
    assert lines[0].startswith("负荷率（低配 E列）")
    (spec,) = lists.values()
    assert [entry["subject"] for entry in spec["entries"]] == ["A房/1#", "B房/2#"]
    # Every copy stays traceable.
    assert set(counts[0].evidence_ids) == {"E-1", "E-2", "E-3"}


def test_slots_fill_values_with_units_and_lists() -> None:
    items = [_item(1, "A房/1#", 80.0), _item(2, "B房/2#", 40.0)]
    calculations, _lines, lists = statistics(items)
    slots = slot_table(items, calculations, lists)
    value_slot = next(k for k, v in slots.items() if v.get("subject") == "A房/1#" and v["label"] == "负荷率")
    list_slot = next(iter(lists))
    text = f"A房/1#负荷率〔{value_slot}〕；各柜〔{list_slot}〕。"
    assert fill_slots(text, slots) == "A房/1#负荷率80%；各柜A房/1# 80%、B房/2# 40%。"
    assert slot_findings(text, slots) == []
    # The object and its value written together, and a column's distinct values.
    assert fill_slots(f"〔{value_slot}:对象〕；取值〔{list_slot}:取值〕", slots) == "A房/1# 80%；取值40%、80%"


def test_only_unfillable_slots_send_text_back_and_other_numbers_are_free() -> None:
    slots = {"V-0001": {"text": "80%", "subject": "A房/1#", "label": "负荷率", "value": 80.0,
                        "unit": "%", "evidence_ids": ["E-1"]}}
    found = slot_findings("A房/1#负荷率 85%，见〔V-0009〕、〔V-0001:取值〕。", slots)
    assert any("V-0009" in p for p in found) and any("取值" in p for p in found)
    assert not any("85%" in p for p in found)
    # Limits, voltages, dates and reasoning figures are not checked at all.
    free = "A房/1#负荷率〔V-0001〕，高于 75% 的参考限值，0.4kV 侧，2026 年 5 月 15 日复测，约 1.1 倍。"
    assert slot_check(free, slots) == ([], [])
    # A slot left unfilled never reaches the report as written.
    assert fill_slots("见〔V-0009〕。", slots, unresolved=UNRESOLVED) == f"见{UNRESOLVED}。"


def test_a_count_of_picked_objects_is_its_own_slot() -> None:
    slots = {
        "V-0001": {"text": "0.8A", "subject": "1#", "label": "剩余电流", "evidence_ids": ["E-1"]},
        "V-0002": {"text": "1.0A", "subject": "2#", "label": "剩余电流", "evidence_ids": ["E-2"]},
    }
    text = "所列〔#:V-0001、V-0002〕个回路低于 1.1A 的筛选口径。"
    assert fill_slots(text, slots).startswith("所列2个回路")
    # The threshold 1.1A is the writer's own number: free.
    assert slot_findings(text, slots) == []


def test_a_written_value_that_is_another_objects_is_a_hint() -> None:
    slots = {
        "V-0001": {"text": "11.3A", "subject": "A房/2#", "value": 11.3, "unit": "A", "evidence_ids": ["E-1"]},
        "V-0002": {"text": "3.1A", "subject": "B房/3#", "value": 3.1, "unit": "A", "evidence_ids": ["E-2"]},
    }
    (hint,) = value_hints("B房 3# 柜剩余电流 11.3A。", slots)
    assert "A房/2#" in hint and "3.1A" in hint
    assert value_hints("B房3#柜剩余电流 3.1A，低于 30A。", slots) == []
    # Several objects in one sentence: nothing to pin down, nothing said.
    assert value_hints("A房 2#、B房 3# 分别为 3.1A、11.3A。", slots) == []
    problems, hints = slot_check("B房 3# 柜剩余电流 11.3A。", slots)
    assert problems == [] and hints


def test_an_empty_status_list_reads_none_and_is_pointed_out() -> None:
    slots = {"S-0001": {"text": "OK 1#", "label": "SPD", "OK": "1#", "NG": "无", "evidence_ids": []}}
    assert fill_slots("NG 对象：〔S-0001:NG〕", slots) == "NG 对象：无"
    assert empty_status_hints("NG 对象：〔S-0001:NG〕", slots)


def test_a_value_slot_next_to_another_object_is_mispaired() -> None:
    slots = {
        "V-0001": {"text": "11.3A", "subject": "A房/2#", "evidence_ids": ["E-1"]},
        "V-0002": {"text": "3.1A", "subject": "B房/3#", "evidence_ids": ["E-2"]},
    }
    assert mispaired_slots("B房 3# 柜剩余电流〔V-0001〕。", slots)
    # A cabinet number alone names no one object: rooms share it.
    assert mispaired_slots("3# 柜剩余电流〔V-0001〕。", slots) == []
    assert mispaired_slots("A房 2# 柜〔V-0001〕，约为 B房 3# 柜〔V-0002〕的几倍。", slots) == []
    # Written with its own object's name, the value cannot be mispaired.
    assert mispaired_slots("B房 3# 柜与〔V-0001:对象〕相比。", slots) == []


def test_quoted_words_must_be_the_recorded_words() -> None:
    sources = ["运维制度=不完善；评语：SOP 未覆盖倒闸操作"]
    assert quote_findings("原表评语为「SOP 未覆盖倒闸操作」。", sources) == []
    assert quote_findings("原表写明「未成文」。", sources) == ["「未成文」"]


def test_a_columns_unit_and_name_come_from_its_own_header() -> None:
    from openpyxl import Workbook

    from manyselves.capabilities.distribution_reporting.runtime.mappers.common import (
        header_label,
        header_unit,
    )

    sheet = Workbook().active
    sheet.cell(2, 3, "运行电流(A)")
    sheet.cell(2, 5, "负荷率")
    assert (header_label(sheet, 2, 3, "x"), header_unit(sheet, 2, 3, "mA")) == ("运行电流", "A")
    # A header that declares no unit keeps the mapper's.
    assert (header_label(sheet, 2, 5, "x"), header_unit(sheet, 2, 5, "%")) == ("负荷率", "%")


def test_a_status_list_reads_without_raw_labels() -> None:
    slots = {
        "S-0012": {"text": "OK a、b；NG c、d", "OK": "a、b", "NG": "c、d"},
        "S-0013": {"text": "NG e", "OK": "无", "NG": "e"},
    }
    # Written after one of its statuses: that status's objects only.
    assert fill_slots("2个记为已投用、2个记为NG：〔S-0012〕。", slots) == (
        "2个记为已投用、2个记为NG：c、d。"
    )
    assert fill_slots("记为OK（〔S-0012〕）", slots) == "记为OK（a、b）"
    # Elsewhere each status is labelled, and a list of one status is bare.
    assert fill_slots("各柜〔S-0012〕", slots) == "各柜OK：a、b；NG：c、d"
    assert fill_slots("不合格的是〔S-0013〕", slots) == "不合格的是e"
