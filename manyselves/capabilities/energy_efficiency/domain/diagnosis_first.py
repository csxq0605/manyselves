"""The first page read back: beside each thing it says first, the numbers of what it cites.

A reader acts on the first page before reading anything else, and a sentence
there names a day and a size in one breath.  So the program prints, under each
item, what the cited receipts and meters say around the days the item names
(that day, the days before it, the days from it on), and the second reader
fetches them again (EveryMe 0.6 ``foundation_review``, rule 1: can the key
numbers be made again from the base).  Nothing here judges; it stands beside.

A sentence may name a stretch without a day ("九月仍高于台阶前", "8月中下旬变差":
run G, 2026-12-01, where September was in fact back at early July's level).
For a month or a part of one the program prints that stretch, the same number
of days just before it and the same number at the start of the data.
"""

from __future__ import annotations

import re
from collections import defaultdict
from datetime import date
from typing import Any

import numpy as np

from .desk import METER_TOOL, REGISTERED_TOOL
from .diagnosis_base import CITE, HANDLE, Numbers
from .diagnosis_ground import restates_the_row
from .grid import When

MAX_LINES = 8  # per item: the page stays a page
VERDICTS = {"holds": "复核同意", "too_strong": "复核：说过头了", "wrong": "复核：不对", "unsupported": "复核：引的编号里没有"}
# What a test asks, in words a reader of the first page has.
ASKS = {
    "independent_of_production": "和产量有没有关系",
    "base_load_when_stopped": "停产时是不是还有一个底",
    "concentrated": "集不集中在少数几次",
    "only_some_groups": "是不是只在某些产品或组",
    "higher_than_peers": "比同类高不高",
    "batch_shape": "高在功率还是高在用时",
}
_LISTED = re.compile(r"^\s*(?:[-*•]\s+|\d+[.、)]\s*)")
_DAY = re.compile(
    r"(?<![\d.\-–~A-Za-z#])(?:(?P<year>20\d{2})[-年/.])?(?P<month>\d{1,2})(?:月|[-/])(?P<day>\d{1,2})"
    r"(?:日|(?![\d.%#]|[-–~]\d|\s*(?:点|时|小时|天|kW|千瓦|度|元|吨|批|号|倍|台|条|件)))"
)


_NUMERALS = {"一": 1, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9, "十": 10, "十一": 11, "十二": 12}
_MONTH = re.compile(
    r"(?<![\d.\-–~/A-Za-z#个第])(?P<month>1[0-2]|0?[1-9]|十[一二]?|[一二三四五六七八九])\s*月(?:份)?"
    r"(?P<part>上中旬|中下旬|上旬|中旬|下旬|初|中|底|末)?(?!\s*\d|\s*[一二三四五六七八九十]+\s*[日号])"
)
_PARTS = {None: (1, 31), "初": (1, 10), "上旬": (1, 10), "中": (11, 20), "中旬": (11, 20), "下旬": (21, 31), "底": (21, 31), "末": (21, 31), "上中旬": (1, 20), "中下旬": (11, 31)}


def periods_in(text: str, first_day: str, last_day: str) -> list[tuple[str, str, str]]:
    """The stretches without a day that a text names (a month, or part of one), clipped to the data period: (words, first, last)."""

    first, last = date.fromisoformat(first_day), date.fromisoformat(last_day)
    found: list[tuple[str, str, str]] = []
    for match in _MONTH.finditer(CITE.sub(" ", HANDLE.sub(" ", text))):
        month = _NUMERALS.get(match["month"]) or int(match["month"])
        low, high = _PARTS[match["part"]]
        for year in range(first.year, last.year + 1):
            try:
                start = date(year, month, low)
            except ValueError:
                continue
            end = (date(year + month // 12, month % 12 + 1, 1) - (date(2000, 1, 2) - date(2000, 1, 1))) if high == 31 else date(year, month, high)
            start, end = max(start, first), min(end, last)
            span = (match.group(0).replace(" ", ""), start.isoformat(), end.isoformat())
            if start <= end and span[1:] not in [entry[1:] for entry in found]:
                found.append(span)
    return found


def _stretch(days: list[tuple[str, float]], words: str, start: str, end: str) -> str:
    """A stretch's daily mean beside as many days just before it and as many at the start of the data."""

    inside = [value for key, value in days if start <= key <= end]
    if not inside:
        return ""
    count = len(inside)
    parts = [f"{words}（{start[5:]} 至 {end[5:]}，{count} 天）日均 {_say(float(np.mean(inside)))}"]
    before = [value for key, value in days if key < start][-count:]
    if before:
        parts.append(f"之前 {len(before)} 天日均 {_say(float(np.mean(before)))}")
    earlier = [value for key, value in days if key < start]
    if len(earlier) > len(before):  # the days just before do not reach back to the start: the start is said too
        opening = earlier[:count]
        parts.append(f"数据期开头 {len(opening)} 天日均 {_say(float(np.mean(opening)))}")
    return "，".join(parts)


def _say(value: float) -> str:
    return f"{value:,.0f}" if abs(value) >= 100 else f"{value:,.1f}"


def dates_in(text: str, first_day: str, last_day: str) -> list[str]:
    """The days of the period a text names, in its order."""

    first, last = date.fromisoformat(first_day), date.fromisoformat(last_day)
    found: list[str] = []
    for match in _DAY.finditer(CITE.sub(" ", HANDLE.sub(" ", text))):
        for year in [int(match["year"])] if match["year"] else range(first.year, last.year + 1):
            try:
                day = date(year, int(match["month"]), int(match["day"]))
            except ValueError:
                continue
            if first <= day <= last and day.isoformat() not in found:
                found.append(day.isoformat())
    return found


def meters_of(name: str, numbers: Numbers) -> list[str]:
    """The meters a cited id is about."""

    if name in numbers.rows:
        return [numbers.rows[name]["meter"]]
    if name in numbers.meters:
        return [name]
    request = (numbers.receipts.get(name) or {}).get("request") or {}
    found = [request["meter"]] if request.get("meter") else []
    if request.get("row") in numbers.rows:
        found.append(numbers.rows[request["row"]]["meter"])
    return [*found, *((request.get("reading") or {}).get("meters") or [])]


def objects_of(name: str, numbers: Numbers) -> list[str]:
    """The meters and source tables a cited id is about."""

    table = ((numbers.receipts.get(name) or {}).get("request") or {}).get("table")
    return [*meters_of(name, numbers), *([table] if table else [])]


def _segments(text: str, numbers: Numbers) -> list[tuple[str, list[str]]]:
    """The text up to each group of citations with what is cited there; groups with nothing said between them are one."""

    from .diagnosis import rows_of_handles

    parts: list[tuple[str, list[str]]] = []
    last = 0
    for found in CITE.finditer(text):
        said = text[last : found.start()]
        names = [token for token in re.split(r"[、,，;；\s]+", found.group(1).strip()) if token in numbers.entries]
        if parts and len(re.sub(r"\W", "", said)) < 2:
            parts[-1] = (parts[-1][0] + said, [*parts[-1][1], *names])
        else:
            parts.append((said, [*rows_of_handles(said, numbers), *names]))
        last = found.end()
    if HANDLE.search(text[last:]) or not parts:
        parts.append((text[last:], rows_of_handles(text[last:], numbers)))
    return [(said, list(dict.fromkeys(names))) for said, names in parts]


def first_page_items(headline: str, numbers: Numbers) -> list[dict[str, Any]]:
    """What the first page says, item by item: its listed lines and every other line that cites something or prints an amount."""

    found: list[dict[str, Any]] = []
    for line, text in enumerate(headline.split("\n")):
        said = text.strip()
        if not said or said.startswith("#") or not (_LISTED.match(said) or CITE.search(said) or HANDLE.search(said)):
            continue
        said = _LISTED.sub("", said)
        parts = _segments(said, numbers)
        names = list(dict.fromkeys(name for _text, part in parts for name in part))
        objects = list(dict.fromkeys(entry for name in names for entry in objects_of(name, numbers)))
        found.append({"id": f"H{len(found) + 1}", "line": line, "text": said, "cites": names, "objects": objects, "program": _lines_of(parts, numbers)})
    return found


def _lines_of(parts: list[tuple[str, list[str]]], numbers: Numbers) -> list[str]:
    lines: list[str] = []
    tests: list[str] = []
    for said, names in parts:
        days = dates_in(said, numbers.base["period"]["first_day"], numbers.base["period"]["last_day"])
        stretches = periods_in(said, numbers.base["period"]["first_day"], numbers.base["period"]["last_day"])
        read = {meter for name in names if (numbers.receipts.get(name) or {}).get("tool") == METER_TOOL for meter in meters_of(name, numbers)}
        tests += [line for name in names if name in numbers.receipts for line in [_test_line(name, numbers)] if line]
        lines += [line for name in names if name in numbers.receipts for line in [_read_line(name, days, numbers)] if line]
        for meter in dict.fromkeys(meter for name in names for meter in meters_of(name, numbers)):
            if days and meter not in read and numbers.ledger is not None and meter in numbers.ledger.grid.index:
                around = "；".join(entry for day in days for entry in [_around(_grid_days(meter, numbers), day, numbers)] if entry)
                if around:
                    lines.append(f"{_named(meter, numbers)}，整块表每天 kWh（没除以产量）：{around}")
            if stretches and numbers.ledger is not None and meter in numbers.ledger.grid.index:
                said_of = "；".join(entry for words, start, end in stretches for entry in [_stretch(_grid_days(meter, numbers), words, start, end)] if entry)
                if said_of:
                    lines.append(f"{_named(meter, numbers)}，整块表每天 kWh（没除以产量）：{said_of}")
    lines = list(dict.fromkeys([*lines, *tests]))
    return lines if len(lines) <= MAX_LINES else [*lines[:MAX_LINES], f"另有 {len(lines) - MAX_LINES} 处见各节"]


def _named(meter: str, numbers: Numbers) -> str:
    return f"{meter} {(numbers.meters.get(meter) or {}).get('name', '')}".strip()


def _grid_days(meter: str, numbers: Numbers) -> list[tuple[str, float]]:
    grid = numbers.ledger.grid
    full, daily = grid.full_days(meter), grid.meter_daily(meter)
    return [(day, float(value)) for day, kept, value in zip(grid.day_keys, full, daily, strict=True) if kept]


def _read_days(entry: dict[str, Any], numbers: Numbers) -> tuple[list[tuple[str, float]], str]:
    """A data receipt by day, days with too little data left out; as mean power where the hours picked differ from day to day."""

    by_day: dict[str, list[float]] = defaultdict(lambda: [0.0, 0.0, 0.0])
    for row in entry.get("rows") or []:
        total = by_day[str(row["t"])[:10]]
        for index, field in enumerate(("kwh", "hours_with_data", "hours_selected")):
            total[index] += float(row.get(field) or 0.0)
    least = float(numbers.ledger.grid.day_min_coverage) if numbers.ledger is not None else 0.0
    kept = {day: value for day, value in sorted(by_day.items()) if value[2] > 0 and value[1] > 0 and value[1] / value[2] >= least - 1e-9}
    if len({round(value[2], 2) for value in kept.values()}) > 1:
        return [(day, value[0] / value[1]) for day, value in kept.items()], "kW"
    return [(day, value[0] / value[1] * value[2]) for day, value in kept.items()], "kWh"


def _around(days: list[tuple[str, float]], day: str, numbers: Numbers) -> str:
    """One day, the days just before it and the days from it on (P48 of each, or as many as there are)."""

    count = int(numbers.ledger.params.value("probe_min_days")) if numbers.ledger is not None else 5
    before = [value for key, value in days if key < day][-count:]
    after = [value for key, value in days if key >= day][:count]
    if not before or not after:
        return ""
    own = next((value for key, value in days if key == day), None)
    parts = [f"当天 {_say(own)}" if own is not None else "当天数据不全"]
    for word, values in (("前", before), ("这天起", after)):
        parts.append(f"{word} {len(values)} 天平均 {_say(float(np.mean(values)))}（{_say(min(values))}–{_say(max(values))}）")
    return f"{day[5:]} " + "，".join(parts)


def _read_line(name: str, days: list[str], numbers: Numbers) -> str:
    """A data receipt around the days the text names, or over its window; empty for another receipt (registered records stand in the text's own citation)."""

    entry = numbers.receipts[name]
    if entry.get("tool") != METER_TOOL or entry.get("state", "ran") != "ran":
        return ""
    request = entry["request"]
    meter, when = request.get("meter", ""), request.get("when")
    values, unit = _read_days(entry, numbers)
    if not values:
        return ""
    head = f"{name} {_named(meter, numbers)}，{When.model_validate(when).text() if when else '全部时段'}"
    named = [day for day in days if values[0][0] <= day <= values[-1][0]]
    # The whole meter is known outside the window that was read too: a day at its edge has days before it.
    whole = not when and numbers.ledger is not None and meter in numbers.ledger.grid.index
    around = "；".join(text for day in named for text in [_around(_grid_days(meter, numbers) if whole else values, day, numbers)] if text)
    if around:
        return f"{head}，每天 {'kWh' if whole else unit}：{around}"
    amounts = [value for _day, value in values]
    if len(values) == 1:
        return f"{head}，{values[0][0][5:]} 一天 {_say(amounts[0])} {unit}"
    return f"{head}，{values[0][0][5:]} 至 {values[-1][0][5:]} 共 {len(values)} 天，每天 {_say(min(amounts))}–{_say(max(amounts))} {unit}，平均 {_say(float(np.mean(amounts)))}"


def _test_line(name: str, numbers: Numbers) -> str:
    """What a test came to, with its numbers; one that only says its row's definition again says just that."""

    entry = numbers.receipts[name]
    if entry.get("tool") != REGISTERED_TOOL or entry.get("state", "ran") != "ran":
        return ""
    request = entry.get("request") or {}
    test, measured = request.get("test") or {}, entry.get("measured") or {}
    result = entry.get("result_label") or ""
    what = ASKS.get(str(test.get("type")), "") or "和答复对不对得上"
    note = ""
    if test.get("type") == "change_at_date":
        what = f"从 {str(test.get('date', ''))[5:]} 起变没变"
        if measured.get("before_kwh_per_day") is not None:
            note = f"前 {measured.get('days_before')} 天每天 {_say(measured['before_kwh_per_day'])}，后 {measured.get('days_after')} 天每天 {_say(measured['after_kwh_per_day'])} kWh"
            also = measured.get("also_held") or {}
            if entry.get("result") == "supports" and also.get("dates"):
                note += f"；{also['of']} 天里还有 {also['dates']} 天分开也是“是”，差最大的是 {str(also.get('largest_change_on') or '')[5:]}"
    elif test.get("type") == "in_selection":
        what = f"集不集中在{measured.get('selection', '')}"
        if measured.get("share") is not None:
            lift = measured.get("lift")
            note = f"占 {measured['share']:.0%}" + (f"，每小时是别的时段的 {lift:.1f} 倍" if isinstance(lift, (int, float)) and np.isfinite(lift) else "")
    if entry.get("result") == "supports" and restates_the_row(entry, numbers):
        note = "只是重复这一行的定义"
    elif entry.get("result") == "cannot_test":
        note = str(entry.get("why") or "").split("：")[0]
    return f"{name} 检验 {request.get('row', '')} {what}：{result}" + (f"（{note}）" if note else "")


def reread(item: dict[str, Any], numbers: Numbers) -> str:
    """Which of what an item cites the second reader fetched again."""

    again: dict[str, list[str]] = {}
    for name in numbers.receipts:
        if name.startswith("V-"):
            for entry in objects_of(name, numbers):
                again.setdefault(entry, []).append(name)
    done = [f"{entry}（{'、'.join(again[entry])}）" for entry in item["objects"] if entry in again]
    left = [entry for entry in item["objects"] if entry not in again]
    return "；".join([*([f"复核员自己重取了 {'、'.join(done)}"] if done else []), *([f"没有重取 {'、'.join(left)}"] if left else [])])


def first_page_claims(headline: str, numbers: Numbers, kind: str) -> list[dict[str, Any]]:
    """The items as statements for the second reader, the program's lines beside them."""

    return [{"id": item["id"], "section": "headline", "quote": item["text"], "kind": kind, "cites": item["cites"], "program": item["program"]} for item in first_page_items(headline, numbers)]


def first_page_notes(headline: str, final: dict[str, Any], numbers: Numbers, draft: bool = True) -> dict[int, list[str]]:
    """Line number of the first page: what the program prints under it, with what the second reader did where that is known.

    In the draft an item the reader did not see as it stands says so; the
    formal report's first page may be the program's own list of the kept
    conclusions, which nobody read as a page.
    """

    reviewed = final.get("first_page") or []
    said = {re.sub(r"\s+", "", entry["quote"]): entry["verdict"] for entry in reviewed}
    notes: dict[int, list[str]] = {}
    for item in first_page_items(headline, numbers):
        lines = [f"程序取的数：{line}" for line in item["program"]]
        key = re.sub(r"\s+", "", item["text"])
        if reviewed and (draft or key in said):
            verdict = (VERDICTS.get(said[key], "") or "复核没有给结论") if key in said else "这一条复核以后改过"
            lines.append("；".join(part for part in (verdict, reread(item, numbers)) if part))
        if lines:
            notes[item["line"]] = lines
    return notes


__all__ = ["ASKS", "MAX_LINES", "dates_in", "periods_in", "first_page_claims", "first_page_items", "first_page_notes", "meters_of", "objects_of", "reread"]
