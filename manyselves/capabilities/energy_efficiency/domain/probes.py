"""What the excess of a candidate looks like, and the cause tests the program runs for the model.

Decompositions do not depend on the knowledge base: when and where the
excess falls (days, weekdays, clock, plant state), how concentrated it is,
whether it changed at some date, whether it moves with production, and for
batch lenses whether the batches above the reference drew more power or ran
longer per unit.  A row whose amount per day is a fitted line (KB 1.4.2
drift) has no shape in time of its own: the line says nothing about when
something changed, how concentrated it is or whether it moves with production.

A cause test is one of a fixed list; the model picks it and its parameters,
the program computes it and fills in supports / contradicts / cannot_test
with the numbers and the rule (thresholds are preferences).  A test answers
supports only with enough full days or batches (P48, P49), in the direction
the model wrote, and beyond what the same data gives with the order, the
hours or the groups shuffled (P46, P47): a split, a selection or a group is
compared with what any other split, selection or group of the same size
gives, not with zero.  The tests that take no parameter (independent of
production, base load when stopped, concentrated) describe the row; they
have nothing to be compared with, so their 是 cannot carry a kept cause
alone (``baseline`` false), only their 否 counts against one.  On a fitted
line the tests over time cannot be run at all, and a test that restates how
the row was drawn says so (KB 6.2.2: support that is the same curve drawn
another way).  A cause the data contradicts is shown as contradicted; the
program does not judge the cause.  ``run_reading`` puts the model's reading
of a survey answer on the axes and says whether the data bears it out.
"""

from __future__ import annotations

import zlib
from typing import Any, Literal

import numpy as np
import pandas as pd
from pydantic import BaseModel, ConfigDict, Field

from .grid import Grid, SelectorError, When
from .lenses import Candidate
from .preparation import ParameterSet
from .specs import ReadingCheck

TEST_TYPES: dict[str, str] = {
    "independent_of_production": "本项逐日超出（没有超出时用本表逐日电量）和产线逐日电量的秩相关绝对值低于 P21：是“与生产无关”。只用本表数据完整的天，不少于 2 × P48 天。只描述，没有随机对照：“是”不能单独撑 kept，“否”照样算",
    "base_load_when_stopped": "全厂停时本表平均功率 ÷ 在产时不低于 P31：是“停产时不降”。只描述，没有随机对照：“是”不能单独撑 kept，“否”照样算",
    "change_at_date": "date 以后本项逐日超出按 expect 写的方向（higher 变多、lower 变少）变了：前后均值差不少于较大者 × P42，而且把逐日数打乱顺序、任挑一天分界，得到同样大或更大的差的比例不超过 P46，才是“从这天起变了”。只用本表数据完整的天，前后各不少于 P48 天。“是”只说前后不同，不说就是这一天：measured 的 also_held 写还有几天也会判“是”、差最大的是哪天。程序挑出的一段（L7、L8 的行）段外按定义是 0，在段的两头问“是”等于问它的定义；按直线拟合的行（漂移）查不了，看本表逐日的数",
    "concentrated": "最大的 P64 比例的事件（默认两成；批次视角按批次，其余按完整的天）占本项超出不少于 P43：是“集中在少数事件”。事件不到 P65 个（默认 5）查不了。只描述，没有随机对照：“是”不能单独撑 kept，“否”照样算",
    "in_selection": "本项超出落在 when 选出的时段里的比例不少于 P43，这些时段里每小时的超出不低于其余时段的 1 + P42 倍，而且把同样的时段整体平移到别的钟点、别的日子，得到同样高或更高倍数的比例不超过 P46：是“集中在这些时段”",
    "only_some_groups": "本项超出落在 groups 这些可比组里的比例不少于 P43，这些组每单位数量（准备段按每批）的超出不低于其余组的 1 + P42 倍，而且把批次的组名打乱、同样多的批次算作“这些组”，得到同样高或更高倍数的比例不超过 P46：是“只在某些产品或组”（加工单耗、准备段视角）",
    "higher_than_peers": "本线在 groups 里的批次单耗中位高于别线同组最好的中位，而且把两边批次打乱后（比单耗对数的均值）同样高或更高的比例不超过 P46：是“比同类高”。两边各不少于 P49 批（加工单耗视角）",
    "batch_shape": "高于参照的批次和其余批次比运行功率（power：higher、same、lower）和单位数量用时（time：longer、same、shorter）：比对数的均值，把两组打乱后同样大或更大的差的比例不超过 P46 才算高或低，否则算 same。写了的每一项都对上才是“是”；两组各不少于 P49 批（加工单耗视角）。用来分辨“功率高”和“用得久”。只写了 same 的，“是”只说明没看出差别，不能单独撑 kept",
}
BATCH_LENSES = ("L2a", "L2b", "L3")
RESULT_LABELS = {"supports": "是", "contradicts": "否", "cannot_test": "查不了"}
DESCRIPTIVE = ("independent_of_production", "base_load_when_stopped", "concentrated")
DRIFT = "1.4.2"
FITTED = "这一行每天的量是对时间拟合的一条直线，不是本表逐日的数：{what}。要看哪天起变、集中在哪几天，用本表逐日的数"
OVER_TIME = {"change_at_date": "直线从哪天分界都会“变多”", "concentrated": "最大的几天就是直线的末尾", "independent_of_production": "和产量比的是直线"}


def fitted_in_time(candidate: Candidate) -> bool:
    """Whether the row's amount per day is a line fitted over time (the drift of KB 1.4.2)."""

    return candidate.details.get("feature") == DRIFT


def a_window(candidate: Candidate) -> bool:
    """Whether the row only counts a window the program picked: outside of it there is nothing by definition."""

    return candidate.lens in ("L7", "L8") and not fitted_in_time(candidate)


def tests_the_line(candidate: Candidate, request: TestRequest) -> str:
    """Why this test would test the fitted line and not the meter; empty when it would not."""

    if not fitted_in_time(candidate):
        return ""
    what = OVER_TIME.get(request.type, "")
    if request.type == "in_selection" and request.when is not None and (request.when.dates or request.when.weekdays or request.when.day_status):
        what = "按日子选的时段里直线有多高只看它在前还是在后"
    return FITTED.format(what=what) if what else ""


class TestRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: Literal[
        "independent_of_production",
        "base_load_when_stopped",
        "change_at_date",
        "concentrated",
        "in_selection",
        "only_some_groups",
        "higher_than_peers",
        "batch_shape",
    ]
    date: str | None = Field(default=None, description="change_at_date：YYYY-MM-DD")
    expect: Literal["higher", "lower"] | None = Field(default=None, description="change_at_date：这天以后变多（higher）还是变少（lower），必写")
    when: When | None = Field(default=None, description="in_selection：哪些时段")
    groups: list[str] = Field(default_factory=list, description="only_some_groups、higher_than_peers：可比组名")
    power: Literal["higher", "same", "lower"] | None = Field(default=None, description="batch_shape：你的原因预期高于参照的批次运行功率更高、不变还是更低")
    time: Literal["longer", "same", "shorter"] | None = Field(default=None, description="batch_shape：你的原因预期高于参照的批次单位数量用时更长、不变还是更短")


def _rng(*parts: Any) -> np.random.Generator:
    """A fixed seed per test: the same data, request and preferences give the same answer."""

    return np.random.default_rng(zlib.crc32("|".join(str(part) for part in parts).encode("utf-8")))


def _split_gaps_shuffled(values: np.ndarray, minimum: int, draws: int, rng: np.random.Generator) -> np.ndarray:
    """After-minus-before mean gaps at every split with at least ``minimum`` days each side, the days in random order (draws × splits)."""

    n = len(values)
    shuffled = values[np.argsort(rng.random((draws, n)), axis=1)]
    running = np.cumsum(shuffled, axis=1)
    splits = np.arange(minimum, n - minimum + 1)
    before = running[:, splits - 1] / splits
    after = (running[:, -1:] - running[:, splits - 1]) / (n - splits)
    return after - before


def _mean_gaps_shuffled(first: np.ndarray, second: np.ndarray, draws: int, rng: np.random.Generator) -> np.ndarray:
    """Mean of the first group minus mean of the second, the members shuffled between the groups."""

    pooled = np.concatenate([first, second])
    shuffled = pooled[np.argsort(rng.random((draws, len(pooled))), axis=1)]
    return shuffled[:, : len(first)].mean(axis=1) - shuffled[:, len(first) :].mean(axis=1)


def _share(part: float, whole: float) -> float | None:
    return None if whole <= 0 else round(part / whole, 3)


def _daily(grid: Grid, cells: np.ndarray) -> np.ndarray:
    return grid.daily(cells)


def _rank_corr(a: np.ndarray, b: np.ndarray) -> float | None:
    if len(a) < 5 or np.std(a) == 0 or np.std(b) == 0:
        return None
    value = pd.Series(a).rank().corr(pd.Series(b).rank())
    return None if value is None or not np.isfinite(value) else round(float(value), 3)


def change_point(daily: np.ndarray, keys: list[str], minimum: int = 7) -> dict[str, Any] | None:
    """The day that best splits the daily excess into two means (at least ``minimum`` days each side)."""

    if len(daily) < 2 * minimum or daily.sum() <= 0:
        return None
    best = None
    for split in range(minimum, len(daily) - minimum + 1):
        before, after = daily[:split].mean(), daily[split:].mean()
        gap = abs(after - before)
        if best is None or gap > best[0]:
            best = (gap, split, before, after)
    assert best is not None
    _gap, split, before, after = best
    return {"date": keys[split], "before_kwh_per_day": round(float(before), 1), "after_kwh_per_day": round(float(after), 1)}


def also_held(daily: np.ndarray, keys: list[str], higher: bool, largest: np.ndarray, minimum: int, margin: float, alpha: float) -> dict[str, Any]:
    """How many other days the same change would be found at, and the day with the largest one: a 是 does not pick the day."""

    found: list[tuple[float, str]] = []
    best: tuple[float, str] | None = None
    for split in range(minimum, len(daily) - minimum + 1):
        before, after = float(daily[:split].mean()), float(daily[split:].mean())
        signed = after - before if higher else before - after
        if best is None or signed > best[0]:
            best = (signed, keys[split])
        if signed > 0 and signed >= margin * max(before, after) and float((largest >= signed).mean()) <= alpha:
            found.append((signed, keys[split]))
    return {
        "dates": len(found),
        "of": max(0, len(daily) - 2 * minimum + 1),
        "from": found[0][1] if found else None,
        "to": found[-1][1] if found else None,
        "largest_change_on": best[1] if best else None,
    }


def exposure(grid: Grid, candidate: Candidate, full: np.ndarray, split: int) -> dict[str, Any]:
    """The excess before and after a date in totals, with the days and hours it falls on: a daily mean over all days says nothing about how many had such hours."""

    daily = grid.meter_daily(candidate.meter, candidate.cells)[full]
    hours = grid.meter_daily(candidate.meter, (candidate.cells > 0).astype(float))[full] * grid.step_h
    parts = {}
    for label, part in (("before", slice(None, split)), ("after", slice(split, None))):
        total, spent = float(daily[part].sum()), float(hours[part].sum())
        parts[f"{label}_kwh"] = round(total, 1)
        parts[f"{label}_days_with_it"] = int((daily[part] > 0).sum())
        parts[f"{label}_hours"] = round(spent, 1)
        parts[f"{label}_mean_kw"] = round(total / spent, 2) if spent else None
    return parts


def decompose(grid: Grid, candidate: Candidate, batch_rows: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """The generic split of one candidate's excess (default reference)."""

    cells = candidate.cells
    total = float(cells.sum())
    if total <= 0:
        return {"excess_kwh": 0.0}
    hit = cells > 0
    hours = float(hit.sum()) * grid.step_h
    daily = _daily(grid, cells)
    days = [grid.day_keys[day] for day in np.flatnonzero(daily > 0)]
    by_weekday = np.bincount(grid.weekday[hit] - 1, weights=cells[hit], minlength=7)
    blocks = np.bincount(grid.minute[hit] // 360, weights=cells[hit], minlength=4)
    stopped = float(cells[grid.stop].sum())
    ordered = np.sort(daily[daily > 0])[::-1]
    top = max(1, int(np.ceil(len(ordered) * 0.2)))
    line_daily = grid.daily(grid.line_energy())
    full = grid.full_days(candidate.meter)
    kept_keys = [key for key, kept in zip(grid.day_keys, full, strict=True) if kept]
    line = fitted_in_time(candidate)
    change = None if line else change_point(grid.meter_daily(candidate.meter, cells)[full], kept_keys)
    if change:
        change.update(exposure(grid, candidate, full, sum(1 for key in kept_keys if key < change["date"])))
        change["note"] = "程序在本表数据完整的天里挑的前后均值差最大的一天；拿它做换日检验时，程序和“打乱顺序后任挑一天”比，不会因为它是挑出来的就判是。日均是按所有天算的，没有这种时段的天算 0；所以先看 before_kwh、after_kwh 和各有多少小时、多少天，别拿日均之差当成现在还剩多少"
    result: dict[str, Any] = {
        "excess_kwh": round(total, 1),
        "hours": round(hours, 2),
        "mean_excess_kw": round(total / hours, 2) if hours else None,
        "days": len(days),
        "first_day": days[0] if days else None,
        "last_day": days[-1] if days else None,
        "weekday_share": None if line else {"一二三四五六日"[number]: _share(float(by_weekday[number]), total) for number in range(7) if by_weekday[number] > 0},
        "clock_share": {label: _share(float(blocks[number]), total) for number, label in enumerate(("0-6点", "6-12点", "12-18点", "18-24点")) if blocks[number] > 0},
        "plant_stop_share": _share(stopped, total),
        "top_days_share": None if line else _share(float(ordered[:top].sum()), total),
        "production_correlation": None if line else _rank_corr(daily, line_daily),
        "change": change,
    }
    if candidate.lens in ("L2a", "L3") and batch_rows:
        result["batches"] = batch_split(candidate, batch_rows)
    return result


def stability(grid: Grid, candidate: Candidate) -> dict[str, Any]:
    """Does the excess hold over the whole period: the two halves, the largest day, and for a spec row the shifted hours."""

    cells = candidate.cells
    total = float(cells.sum())
    result: dict[str, Any] = {}
    if total > 0 and len(grid.day_keys) >= 2:
        daily = grid.daily(cells)
        half = len(grid.day_keys) // 2
        first, second = float(daily[:half].sum()), float(daily[half:].sum())
        largest = int(np.argmax(daily))
        result.update(
            {
                "split_day": grid.day_keys[half],
                "first_half_kwh": round(first, 1),
                "second_half_kwh": round(second, 1),
                "half_ratio": round(min(first, second) / max(first, second), 3) if max(first, second) > 0 else None,
                "largest_day": grid.day_keys[largest],
                "largest_day_share": _share(float(daily[largest]), total),
            }
        )
    shift = candidate.details.get("shift")
    if shift:
        result["shift"] = shift
    return result


def above_and_rest(candidate: Candidate, batch_rows: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """The candidate's batches above its default reference, and the others it was compared with."""

    rows = [row for row in batch_rows if row["meter"] == candidate.meter and row["usable"] and row["run_kwh"] > 0 and row["run_hours"] > 0]
    if candidate.lens == "L3":
        rows = [row for row in rows if row["group"] == candidate.part]
    above_ids = {entry["task"] for entry in candidate.details.get("top_batches", [])}
    if candidate.lens == "L2a":
        references = {entry["group"]: entry.get(candidate.default) for entry in candidate.details.get("groups", [])}
        rows = [row for row in rows if references.get(row["group"]) is not None]
        above_ids = {row["task"] for row in rows if row["run_kwh"] / row["quantity"] > references[row["group"]]}
    return [row for row in rows if row["task"] in above_ids], [row for row in rows if row["task"] not in above_ids]


def batch_split(candidate: Candidate, batch_rows: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Batches above the reference against the rest: run power and run hours per unit."""

    above, rest = above_and_rest(candidate, batch_rows)
    if not above or not rest:
        return None

    def median(values: list[float]) -> float:
        return float(np.median(values))

    power_above = median([row["run_kwh"] / row["run_hours"] for row in above])
    power_rest = median([row["run_kwh"] / row["run_hours"] for row in rest])
    time_above = median([row["run_hours"] / row["quantity"] for row in above])
    time_rest = median([row["run_hours"] / row["quantity"] for row in rest])
    return {
        "above": len(above),
        "rest": len(rest),
        "run_kw_above": round(power_above, 2),
        "run_kw_rest": round(power_rest, 2),
        "power_gap": round(power_above / power_rest - 1, 3) if power_rest else None,
        "hours_per_unit_above": round(time_above, 5),
        "hours_per_unit_rest": round(time_rest, 5),
        "time_gap": round(time_above / time_rest - 1, 3) if time_rest else None,
    }


def _group_excess(candidate: Candidate, batch_rows: list[dict[str, Any]]) -> list[tuple[str, float, float]] | None:
    """Each compared batch of a batch-precedent row: (group, excess at the default reference, weight)."""

    if candidate.lens not in ("L2a", "L2b"):
        return None
    references = {entry["group"]: entry.get(candidate.default) for entry in candidate.details.get("groups", [])}
    key = "run_kwh" if candidate.lens == "L2a" else "prep_kwh"
    out = []
    for row in batch_rows:
        if row["meter"] != candidate.meter or not row["usable"] or row[key] <= 0 or references.get(row["group"]) is None:
            continue
        if candidate.lens == "L2a":
            value, weight = row[key] / row["quantity"], float(row["quantity"])
        else:
            value, weight = row[key], 1.0
        out.append((row["group"], max(0.0, (value - references[row["group"]]) * weight), weight))
    return out


def run_test(
    grid: Grid,
    candidate: Candidate,
    request: TestRequest,
    params: ParameterSet,
    pws: dict[str, dict[str, Any]],
    batch_rows: list[dict[str, Any]],
) -> dict[str, Any]:
    """One test of what the data looks like: supports (是), contradicts (否) or cannot_test (查不了), with the numbers and the rule.

    Every test reads enough samples (only the meter's full days; P48, P49),
    a stated direction where a change has one, and a baseline: what the
    same statistic gives with the order or the groups shuffled (P46, P47),
    or the share of hours or quantity the selection holds (P42).
    """

    rule = TEST_TYPES[request.type]
    cells = candidate.cells
    total = float(cells.sum())
    share_line = float(params.value("probe_share"))
    margin = float(params.value("probe_change_share"))
    alpha = float(params.value("reference_significance"))
    draws = int(params.value("null_draws"))
    min_days = int(params.value("probe_min_days"))
    min_batches = int(params.value("probe_min_batches"))
    rng = _rng(candidate.id, request.model_dump_json())

    def answer(result: str, measured: dict[str, Any], why: str = "", baseline: bool | None = None) -> dict[str, Any]:
        # baseline: the 是 was compared with what shuffled data gives (it can carry a kept cause); descriptive tests have none.
        held = request.type not in DESCRIPTIVE if baseline is None else baseline
        return {"type": request.type, "result": result, "measured": measured, "rule": rule, "why": why, "baseline": held}

    unfit = tests_the_line(candidate, request)
    if unfit:
        return answer("cannot_test", {}, unfit, baseline=False)
    try:
        if request.type == "independent_of_production":
            daily = grid.meter_daily(candidate.meter, cells if total > 0 else None)
            full = grid.full_days(candidate.meter)
            if int(full.sum()) < 2 * min_days:
                return answer("cannot_test", {"full_days": int(full.sum())}, f"本表数据完整的天不到 {2 * min_days} 天（2 × P48）")
            rho = _rank_corr(daily[full], grid.daily(grid.line_energy())[full])
            if rho is None:
                return answer("cannot_test", {}, "数没有变化")
            limit = float(params.value("driven_correlation"))
            return answer("supports" if abs(rho) < limit else "contradicts", {"rank_correlation": rho, "limit": limit, "full_days": int(full.sum())})
        if request.type == "base_load_when_stopped":
            row = pws.get(candidate.meter)
            if not row or row.get("ratio") is None:
                return answer("cannot_test", {}, "没有全厂停或在产的时段")
            limit = float(params.value("elasticity_trigger"))
            measured = {"stop_kw": row["stop_kw"], "run_kw": row["run_kw"], "ratio": row["ratio"], "limit": limit}
            return answer("supports" if row["ratio"] >= limit else "contradicts", measured)
        if total <= 0:
            return answer("cannot_test", {}, "本项在默认参照下没有超出")
        if request.type == "change_at_date":
            if not request.date or request.date not in grid.day_keys:
                return answer("cannot_test", {}, f"date 要是数据期里的一天（{grid.day_keys[0]} 到 {grid.day_keys[-1]}）")
            if request.expect is None:
                return answer("cannot_test", {}, "要写 expect：这天以后变多（higher）还是变少（lower）")
            full = grid.full_days(candidate.meter)
            keys = [key for key, kept in zip(grid.day_keys, full, strict=True) if kept]
            daily = grid.meter_daily(candidate.meter, cells)[full]
            split = sum(1 for key in keys if key < request.date)
            if split < min_days or len(keys) - split < min_days:
                return answer(
                    "cannot_test",
                    {"days_before": split, "days_after": len(keys) - split},
                    f"这天之前有 {split} 天、之后有 {len(keys) - split} 天本表数据完整，前后各要不少于 {min_days} 天（P48）",
                )
            before, after = float(daily[:split].mean()), float(daily[split:].mean())
            signed = after - before if request.expect == "higher" else before - after
            gaps = _split_gaps_shuffled(daily, min_days, draws, rng)
            largest = (gaps if request.expect == "higher" else -gaps).max(axis=1)
            chance = round(float((largest >= signed).mean()), 3)
            measured = {
                "before_kwh_per_day": round(before, 1),
                "after_kwh_per_day": round(after, 1),
                "days_before": split,
                "days_after": len(keys) - split,
                **exposure(grid, candidate, full, split),
                "expect": request.expect,
                "observed": "变多" if after > before else "变少" if after < before else "不变",
                "share_as_large_shuffled": chance,
                "limit": margin,
                "significance": alpha,
                "also_held": also_held(daily, keys, request.expect == "higher", largest, min_days, margin, alpha),
            }
            held = signed > 0 and signed >= margin * max(before, after) and chance <= alpha
            return answer("supports" if held else "contradicts", measured, "这一行只算程序挑出来的一段，段外按定义是 0：这一段两头的前后不同是它的定义，不是另一个证据" if a_window(candidate) else "")
        if request.type == "concentrated":
            if candidate.lens in BATCH_LENSES:
                values = np.array([entry["excess_kwh"] or 0 for entry in candidate.details.get("top_batches", [])])
                if candidate.lens == "L3" or not len(values):
                    return answer("cannot_test", {}, "本项没有逐批的超出")
                events = "批次"
                count = int(candidate.details.get("batches_above", len(values)))
            else:
                values = grid.meter_daily(candidate.meter, cells)[grid.full_days(candidate.meter)]
                values = values[values > 0]
                events = "天"
                count = len(values)
            least = int(params.value("concentrated_min_events"))
            fraction = float(params.value("concentrated_top_share"))
            if count < least:
                return answer("cannot_test", {"events": events, "count": count}, f"有超出的{events}不到 {least} 个（P65），“最大的 {fraction:.0%}”说明不了集中")
            ordered = np.sort(values)[::-1]
            top = max(1, int(np.ceil(count * fraction)))
            share = _share(float(ordered[:top].sum()), total)
            return answer("supports" if share is not None and share >= share_line else "contradicts", {"events": events, "count": count, "top": top, "share": share, "limit": share_line})
        if request.type == "in_selection":
            if request.when is None:
                return answer("cannot_test", {}, "in_selection 要写 when")
            ok = grid.ok_of(candidate.meter)
            mask = grid.mask(request.when, candidate.meter) & ok
            inside, outside = float(mask.sum()), float((ok & ~mask).sum())
            if inside == 0 or outside == 0:
                return answer("cannot_test", {"selection": request.when.text()}, "时段要只占本表有数据时间的一部分（现在是全部或没有）")
            part = float(cells[mask].sum())
            lift = _lift(part / inside, (total - part) / outside)
            share = _share(part, total)
            chance = _shifted_chance(cells, ok, grid.mask(request.when, candidate.meter), lift, grid.cells_per_day)
            measured = {
                "selection": request.when.text(),
                "share": share,
                "hours_share": _share(inside, inside + outside),
                "lift": lift,
                "share_as_large_shifted": chance,
                "limit": share_line,
                "margin": margin,
                "significance": alpha,
            }
            held = share is not None and share >= share_line and lift is not None and lift >= 1 + margin and chance is not None and chance <= alpha
            return answer("supports" if held else "contradicts", measured, "这一行在这些时段以外一点都没有：多半是它的定义，不是另一个证据" if held and total - part <= 0 else "")
        if request.type == "only_some_groups":
            rows = _group_excess(candidate, batch_rows)
            if rows is None or not request.groups:
                return answer("cannot_test", {}, "只适用于加工单耗、准备段视角，要写 groups")
            inside = [(excess, weight) for group, excess, weight in rows if group in request.groups]
            outside = [(excess, weight) for group, excess, weight in rows if group not in request.groups]
            if not inside or not outside:
                return answer("cannot_test", {"groups": request.groups}, "groups 要只占本线比较过的批次的一部分（现在是全部或没有）")
            part, rest = sum(entry[0] for entry in inside), sum(entry[0] for entry in outside)
            lift = _lift(part / sum(entry[1] for entry in inside), rest / sum(entry[1] for entry in outside))
            share = _share(part, part + rest)
            chance = _relabelled_chance([entry[1:] for entry in rows], len(inside), lift, draws, rng)
            measured = {
                "share": share,
                "lift": lift,
                "batches_in_groups": len(inside),
                "batches_other": len(outside),
                "share_as_large_relabelled": chance,
                "limit": share_line,
                "margin": margin,
                "significance": alpha,
            }
            held = share is not None and share >= share_line and lift is not None and lift >= 1 + margin and chance is not None and chance <= alpha
            return answer("supports" if held else "contradicts", measured)
        if request.type == "higher_than_peers":
            if candidate.lens not in ("L2a", "L3") or not request.groups:
                return answer("cannot_test", {}, "只适用于加工单耗、同类对标视角，要写 groups")
            measured = {}
            higher = []
            for group in request.groups:
                own = np.array([row["run_kwh"] / row["quantity"] for row in batch_rows if row["meter"] == candidate.meter and row["group"] == group and row["usable"] and row["run_kwh"] > 0])
                by_line: dict[str, list[float]] = {}
                for row in batch_rows:
                    if row["meter"] != candidate.meter and row["group"] == group and row["usable"] and row["run_kwh"] > 0:
                        by_line.setdefault(row["meter"], []).append(row["run_kwh"] / row["quantity"])
                lines = {line: np.array(values) for line, values in by_line.items() if len(values) >= min_batches}
                if len(own) < min_batches or not lines:
                    measured[group] = {"own_batches": int(len(own)), "why": f"本线或别线这组的批次不到 {min_batches} 批（P49）"}
                    continue
                best_line = min(lines, key=lambda line: float(np.median(lines[line])))
                gap = float(np.log(own).mean() - np.log(lines[best_line]).mean())
                chance = round(float((_mean_gaps_shuffled(np.log(own), np.log(lines[best_line]), draws, rng) >= gap - 1e-12).mean()), 3)
                measured[group] = {
                    "own_median": round(float(np.median(own)), 5),
                    "best_other": best_line,
                    "best_other_median": round(float(np.median(lines[best_line])), 5),
                    "own_batches": int(len(own)),
                    "other_batches": int(len(lines[best_line])),
                    "share_as_large_shuffled": chance,
                }
                higher.append(gap > 0 and float(np.median(own)) > float(np.median(lines[best_line])) and chance <= alpha)
            if not higher:
                return answer("cannot_test", measured, f"这些组在本线和别线上都要有不少于 {min_batches} 批可用的批次（P49）")
            return answer("supports" if all(higher) else "contradicts", measured)
        if request.type == "batch_shape":
            if candidate.lens != "L2a":
                return answer("cannot_test", {}, "只适用于加工单耗视角")
            if request.power is None and request.time is None:
                return answer("cannot_test", {}, "要写 power 或 time：你的原因预期功率、用时怎么变")
            above, rest = above_and_rest(candidate, batch_rows)
            if len(above) < min_batches or len(rest) < min_batches:
                return answer("cannot_test", {"above": len(above), "rest": len(rest)}, f"高于参照的批次和其余批次各要不少于 {min_batches} 批（P49）")
            measured = {"above": len(above), "rest": len(rest), "significance": alpha}
            held = True
            directional = False
            for name, expected, value, words in (
                ("power", request.power, lambda row: row["run_kwh"] / row["run_hours"], ("higher", "same", "lower")),
                ("time", request.time, lambda row: row["run_hours"] / row["quantity"], ("longer", "same", "shorter")),
            ):
                first = np.log(np.array([value(row) for row in above]))
                second = np.log(np.array([value(row) for row in rest]))
                gap = float(first.mean() - second.mean())
                chance = round(float((np.abs(_mean_gaps_shuffled(first, second, draws, rng)) >= abs(gap) - 1e-12).mean()), 3)
                observed = words[1] if chance > alpha else words[0] if gap > 0 else words[2]
                measured[name] = {"gap": round(float(np.exp(gap) - 1), 3), "share_as_large_shuffled": chance, "observed": observed, "expected": expected}
                if expected is not None and expected != observed:
                    held = False
                if expected is not None and expected != words[1] and expected == observed:
                    directional = True
            return answer("supports" if held else "contradicts", measured, baseline=directional)
    except SelectorError as exc:
        return answer("cannot_test", {}, str(exc))
    return answer("cannot_test", {}, "没有这种检验")


def _shifted_chance(cells: np.ndarray, ok: np.ndarray, selection: np.ndarray, lift: float | None, cells_per_day: int) -> float | None:
    """The share of circular shifts of the selection (to other clock times and days) whose lift is as large or larger.

    Shifting keeps the selection's shape (how long, how often) and the
    series' own pattern; only where the selection sits changes.  Shifts by
    whole days are left out: for a clock window they select the same hours.
    """

    if lift is None:
        return None
    n = len(cells)
    selected = selection.astype(float)
    inside_energy = _circular_correlation(cells, selected)
    inside_hours = _circular_correlation(ok.astype(float), selected)
    total, hours = float(cells.sum()), float(ok.sum())
    shifts = np.arange(1, n)
    shifts = shifts[shifts % cells_per_day != 0] if cells_per_day > 0 else shifts
    if not len(shifts):
        return None
    inside_e, inside_h = inside_energy[shifts], inside_hours[shifts]
    outside_e, outside_h = total - inside_e, hours - inside_h
    valid = (inside_h > 0) & (outside_h > 0)
    if not valid.any():
        return None
    with np.errstate(divide="ignore", invalid="ignore"):
        lifts = np.where(outside_e > 0, (inside_e / inside_h) / (outside_e / outside_h), np.inf)
    lifts = lifts[valid]
    return round(float((lifts >= lift - 1e-12).mean()), 3)


def _circular_correlation(values: np.ndarray, selection: np.ndarray) -> np.ndarray:
    """For every shift s: sum over t of values[t] * selection[(t - s) mod n]."""

    return np.real(np.fft.ifft(np.fft.fft(values) * np.conj(np.fft.fft(selection))))


def _relabelled_chance(rows: list[tuple[float, float]], inside: int, lift: float | None, draws: int, rng: np.random.Generator) -> float | None:
    """The share of random relabellings (``inside`` batches called the groups) whose lift is as large or larger."""

    if lift is None or inside <= 0 or inside >= len(rows):
        return None
    excess = np.array([row[0] for row in rows])
    weight = np.array([row[1] for row in rows])
    order = np.argsort(rng.random((draws, len(rows))), axis=1)
    chosen = np.zeros((draws, len(rows)), dtype=bool)
    np.put_along_axis(chosen, order[:, :inside], True, axis=1)
    in_e, in_w = (chosen * excess).sum(axis=1), (chosen * weight).sum(axis=1)
    out_e, out_w = excess.sum() - in_e, weight.sum() - in_w
    with np.errstate(divide="ignore", invalid="ignore"):
        lifts = np.where(out_e > 0, (in_e / in_w) / (out_e / out_w), np.where(in_e > 0, np.inf, 0.0))
    return round(float((lifts >= lift - 1e-12).mean()), 3)


def result_label(outcome: dict[str, Any]) -> str:
    """是 / 否 / 查不了; a 是 with nothing to compare against says so."""

    label = RESULT_LABELS[outcome["result"]]
    if outcome["result"] == "supports" and not outcome.get("baseline", True):
        label += "（只描述，没和随机对照比，不能单独撑 kept）"
    return label


def _lift(inside: float, outside: float) -> float | None:
    """How many times the excess per hour (or per unit) inside is the one outside."""

    if outside > 0:
        return round(inside / outside, 3)
    return None if inside <= 0 else float("inf")


def run_reading(grid: Grid, check: ReadingCheck, params: ParameterSet) -> dict[str, Any]:
    """What the data says about the analyst's reading of a survey answer: do these meters use more (or less) per hour in these hours."""

    margin = float(params.value("probe_change_share"))
    rule = f"这些表在“{check.when.text()}”时每小时的电量是其余时段的几倍：不低于 1 + P42 倍算“多”，不高于 1 ÷ (1 + P42) 算“少”"
    inside_kwh = inside_hours = outside_kwh = outside_hours = 0.0
    unknown = [meter_id for meter_id in check.meters if meter_id not in grid.index]
    if unknown:
        return {"type": "reading", "result": "cannot_test", "measured": {}, "rule": rule, "why": f"没有这些表：{'、'.join(unknown)}"}
    try:
        for meter_id in check.meters:
            ok = grid.ok_of(meter_id)
            mask = grid.mask(check.when, meter_id) & ok
            energy = grid.energy_of(meter_id)
            inside_kwh += float(energy[mask].sum())
            outside_kwh += float(energy[ok & ~mask].sum())
            inside_hours += float(mask.sum()) * grid.step_h
            outside_hours += float((ok & ~mask).sum()) * grid.step_h
    except SelectorError as exc:
        return {"type": "reading", "result": "cannot_test", "measured": {}, "rule": rule, "why": str(exc)}
    if inside_hours == 0 or outside_hours == 0:
        return {"type": "reading", "result": "cannot_test", "measured": {}, "rule": rule, "why": "时段要只占这些表有数据时间的一部分"}
    lift = _lift(inside_kwh / inside_hours, outside_kwh / outside_hours)
    measured = {
        "selection": check.when.text(),
        "meters": check.meters,
        "energy_share": _share(inside_kwh, inside_kwh + outside_kwh),
        "hours_share": _share(inside_hours, inside_hours + outside_hours),
        "lift": lift,
        "expect": check.expect,
    }
    if lift is None:
        return {"type": "reading", "result": "cannot_test", "measured": measured, "rule": rule, "why": "这些表没有用电"}
    held = lift >= 1 + margin if check.expect == "higher" else lift <= 1 / (1 + margin)
    return {"type": "reading", "result": "supports" if held else "contradicts", "measured": measured, "rule": rule, "why": ""}


__all__ = ["DESCRIPTIVE", "DRIFT", "RESULT_LABELS", "TEST_TYPES", "result_label", "TestRequest", "a_window", "above_and_rest", "change_point", "decompose", "fitted_in_time", "run_reading", "run_test", "stability"]
