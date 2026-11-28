"""Screening of the loss items' rows: valid, invalid or pending, from the computed values and the preference rules alone.

Only rows are screened: those of the analyst's items, of a person's rules,
and of the large differences no item adopts (at most pending, S12); the
program's differences themselves are not.  The program runs the rules in order and
the first that holds decides; every
result carries its rule id and the numbers it read.  Nothing the model wrote
enters here, with one narrow exception (S14): on a row of the step lens (L7),
the model's view that the step is a seasonal or planned change moves the row
from valid to pending, only when the program's own fact agrees (the rise keeps
out of the hours the plant stands still, P52) and only after every other rule;
the ledger then moves the valid rows on that meter that share at least P13 of
their own excess with that row, the same change seen by another lens, to
pending beside it (S15, ``ledger.step_followers``).  It never makes a row
invalid or takes it off the ledger; where the two disagree the row stays
valid and both are shown.  Otherwise the model's
opinion is shown beside the result, never in it.  A person's mark in the
workbook (取舍) wins over the screening.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .lenses import Candidate
from .preparation import ParameterSet

VALID, INVALID, PENDING = "有效", "无效", "待定"
RULES: dict[str, tuple[str, str]] = {
    "S1": (INVALID, "落在人确认的剩余规则（P40）里，扣掉以后低于电量下限"),
    "S2": (INVALID, "默认参照下的超出低于电量下限（P36）"),
    "S3": (INVALID, "默认参照下的超出低于本表全期电量 × 占比下限（P37）"),
    "S4": (PENDING, "账实不符：生产记录和电表对不上，先核数据"),
    "S5": (PENDING, "表的数据覆盖率低于下限（P38），数可能偏"),
    "S6": (
        PENDING,
        "参照没有信息量，或分不出：最保守的参照下超出为 0；或换成对本表有利、也说得通的参照（待机档、停时中位、正常波动上沿，倍数按 P53 或 P29；段外上四分位）后低于电量下限（P36、P37）；"
        "或不到可识别误差（读数台阶能造成的量：读数一步 × 时长；特征视角 L8 还有本对象自己的波动：按本序列噪声造的序列里同样长的一段能高出的量，P53）；或程序挑的参照日、台阶日期、一段不比随机挑的强（P46）",
    ),
    "S13": (PENDING, "像慢慢变化，不像从某天起变了：一条直线、或在台阶那天往上拐的折线（不跳）拟合逐日偏差不比台阶差（季节、天气、负荷渐变），要现场或外部数据确认"),
    "S10": (PENDING, "只在数据期的一半里出现：前后两半里较小的一半不到较大一半 × P44，可能是一次性的事或从某天起变了"),
    "S11": (PENDING, "规格的时段挪一个记录间隔，超出的变化超过 P45：时段写得太贴"),
    "S7": (PENDING, "可比组没人确认（A05 peer_group），只给方向"),
    "S8": (PENDING, "参照由模型提议、没人确认（确认后抄进偏好 P39）"),
    "S9": (PENDING, "费用视角只是上限，能不能挪要看排产约束"),
    "S12": (PENDING, "够大的程序差额，没有项采用（模型没提、人也没定规则）：只说明比参照多用了电，没人说明为什么像损耗"),
    "S14": (
        PENDING,
        "可能是季节性或计划性变化（模型判断，引用了台阶日期和表；程序核对抬升避开全厂停的时段，P52）：开机或变化本身不算损耗，开机后用量是否偏多要参照往年同期、设计负荷或同类表，转现场核实",
    ),
    "S15": (
        PENDING,
        "同一块表上和一条 S14 待定的台阶行共用的电量，占这一行超出不少于 P13：同一次季节性或计划性变化，别的视角看到的部分，跟着台阶行待定，一起转现场核实",
    ),
    "S0": (VALID, "以上规则都不成立"),
}


@dataclass
class ScreenContext:
    params: ParameterSet
    meter_kwh: dict[str, float]
    meter_coverage: dict[str, float]


STEP_CAUSE_NAMES = {"seasonal": "季节性", "planned": "计划性变化", "waste_like": "像浪费", "cannot_tell": "看不出"}


def screen(
    candidate: Candidate, context: ScreenContext, effective_kwh: float, unclaimed: bool = False, step: dict[str, Any] | None = None
) -> dict[str, Any]:
    """The first rule that holds; ``effective_kwh`` is the default excess outside the person's residual rules.

    ``unclaimed``: the row of a large difference no item adopts, at most pending.
    ``step``: on a row of the step lens (L7), the model's view of the step (``Judgment.step_change``), only
    once the program checked that it cites this row's date and meter.
    """

    params = context.params
    minimum = float(params.value("screen_min_kwh"))
    share = float(params.value("screen_min_share"))
    coverage_floor = float(params.value("screen_min_coverage"))
    raw = candidate.excess
    energy = context.meter_kwh.get(candidate.meter, 0.0)
    coverage = context.meter_coverage.get(candidate.meter, 1.0)
    conservative = candidate.level(candidate.conservative)
    favourable = next((level for level in candidate.levels if level.get("favourable")), None)
    null = candidate.details.get("null") or {}
    alpha = float(params.value("reference_significance"))
    resolution = float(candidate.details.get("resolution_kwh") or 0.0)
    floor = max(minimum, resolution)
    identifiable = float(candidate.details.get("identifiable_kwh") or 0.0) if bool(params.value("distinguish_by_error")) else 0.0
    measured = {
        "excess_kwh": round(raw, 1),
        "effective_kwh": round(effective_kwh, 1),
        "meter_kwh": round(energy, 1),
        "share": round(effective_kwh / energy, 4) if energy > 0 else None,
        "coverage": round(coverage, 4),
        "conservative_kwh": None if conservative is None else conservative["excess_kwh"],
        "favourable_kwh": None if favourable is None else favourable["excess_kwh"],
        "null_share_as_small": null.get("share_as_small"),
    }
    if resolution > 0:
        measured["resolution_kwh"] = round(resolution, 1)
    if identifiable > 0:
        measured["identifiable_kwh"] = round(identifiable, 1)
    share_as_small = null.get("share_as_small")
    if share_as_small is not None and null.get("draws"):
        error = (max(share_as_small * (1 - share_as_small), 1.0 / null["draws"]) / null["draws"]) ** 0.5
        if abs(share_as_small - alpha) <= 2 * error:
            measured["null_borderline"] = f"随机对照的比例 {share_as_small} 离显著性水平 {alpha:g} 不到两个抽样误差（{error:.3f}）：边界行，数据期稍变结果就可能翻"

    note = ""

    def result(rule: str) -> dict[str, Any]:
        outcome, text = RULES[rule]
        entry = {"result": outcome, "rule": rule, "reason": text, "measured": measured}
        return {**entry, "note": note} if note else entry

    if raw >= minimum and effective_kwh < minimum:
        return result("S1")
    if effective_kwh < minimum:
        return result("S2")
    if energy > 0 and effective_kwh < share * energy:
        return result("S3")
    if candidate.lens == "D1":
        return result("S4")
    if coverage < coverage_floor:
        return result("S5")
    if conservative is not None and conservative["excess_kwh"] <= 0:
        return result("S6")
    if favourable is not None and (favourable["excess_kwh"] < floor or (energy > 0 and favourable["excess_kwh"] < share * energy)):
        return result("S6")
    if effective_kwh < max(resolution, identifiable):
        return result("S6")
    if share_as_small is not None and share_as_small > alpha:
        return result("S6")
    drift = candidate.details.get("drift") or {}
    measured["line_fits_as_well"] = drift.get("line_fits_as_well")
    if drift.get("line_fits_as_well"):
        return result("S13")
    steady = candidate.details.get("stability") or {}
    measured["half_ratio"] = steady.get("half_ratio")
    if steady.get("half_ratio") is not None and steady["half_ratio"] < float(params.value("stability_half_share")):
        return result("S10")
    change = (steady.get("shift") or {}).get("change_share")
    measured["shift_change_share"] = change
    if change is not None and change > float(params.value("shift_change_share")):
        return result("S11")
    if candidate.lens == "L3" and not candidate.in_union:
        return result("S7")
    if candidate.source == "model":
        return result("S8")
    if candidate.lens == "L6":
        return result("S9")
    if unclaimed:
        return result("S12")
    if candidate.lens == "L7" and step is not None:
        schedule = candidate.details.get("schedule") or {}
        measured["step_cause"] = step.get("cause")
        measured["avoids_stop"] = schedule.get("avoids_stop")
        if step.get("cause") in ("seasonal", "planned"):
            if schedule.get("avoids_stop"):
                return result("S14")
            said = STEP_CAUSE_NAMES[step["cause"]]
            if schedule.get("avoids_stop") is None:
                note = f"模型认为是{said}；程序判断不了作息（{schedule.get('text') or '没有作息事实'}），两边没都同意，保持原筛选，并列写出"
            else:
                note = (
                    f"模型认为是{said}；程序：抬升有 {schedule['rise_in_stop_share']:.0%} 落在全厂停的时段（这段时间全厂停占 {schedule['stop_time_share']:.0%}），"
                    "不像按作息开机，两边没都同意，保持原筛选，并列写出"
                )
    return result("S0")


__all__ = ["INVALID", "PENDING", "RULES", "STEP_CAUSE_NAMES", "VALID", "ScreenContext", "screen"]
