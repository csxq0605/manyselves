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
opinion is shown beside the result, never in it.

The result is a check fact for the person, not a decision (2026-11-28): every
row, small ones included, goes to the model's grading, and only a person's
mark or a person's rule decides what is kept.  Each result also lists the
check facts it read (``facts``): the locating lines P36 and P37 with this
row's numbers, the part a person's residual rule (P40) explains, whether the
excess sits in one half of the period (P44), whether it moves when the
selection shifts by one interval (P45), and how the conclusion turns on the
reference (``sensitivity``).  Since 2026-11-30 (the person chose to follow
the knowledge base) none of these makes a row invalid or pending: thresholds
only locate and order (知识库 961、1732; SOP 62、121、144), what the stretch of
time shows and what it lacks to be carried beyond it is the model's to say and
the person's to weigh (知识库 993、1025), and a reference that changes the
conclusion is shown beside the others (知识库 1929).  Invalid is left to the
person's own residual rule explaining all of a row (知识库 3.6 :1099).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np

from .lenses import Candidate
from .preparation import ParameterSet

VALID, INVALID, PENDING = "有效", "无效", "待定"
RULES: dict[str, tuple[str, str]] = {
    "S1": (INVALID, "人确认的剩余规则（P40）把这一行默认参照下的超出全解释了，扣掉以后不剩"),
    "S4": (PENDING, "账实不符：生产记录和电表对不上，先核数据"),
    "S5": (PENDING, "这一行超出所在的时段里，表的数据覆盖率低于下限（P38），数可能偏"),
    "S6": (
        PENDING,
        "分不出：不到可识别误差（读数台阶能造成的量：读数一步 × 时长；特征视角 L8 还有本对象自己的波动：按本序列噪声造的序列里同样长的一段能高出的量，P53）；"
        "或程序挑的参照日、台阶日期、一段不比随机挑的强（P46）",
    ),
    "S13": (PENDING, "像慢慢变化，不像从某天起变了：一条直线、或在台阶那天往上拐的折线（不跳）拟合逐日偏差不比台阶差（季节、天气、负荷渐变），要现场或外部数据确认"),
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
# Rules no longer used (2026-11-30, the person chose to follow the knowledge base): thresholds only locate and
# order (知识库 961、1732; SOP 62、121), so the floors and the sensitivity checks are facts on the row, not results.
RETIRED_RULES = {
    "S2": "低于电量下限 P36 判无效：改为定位事实（P36），只用于排序和“够大”线",
    "S3": "低于本表 × P37 判无效：改为定位事实（P37），只作排序参考（按绝对电量排，SOP 149）",
    "S10": "只在数据期一半里出现判待定：改为时间集中的检查事实（P44），各视角都一样",
    "S11": "规格时段挪一格变化大判待定：改为敏感性事实（P45）",
}


# The S6 branches: the difference cannot be told apart from nothing (知识库 3.4.9 :1025; step 7 :1927; SOP 154).
S6_BRANCHES = {
    "below_error": "不到可识别误差（分不出）",
    "random_as_strong": "程序挑的参照日、台阶日期或一段不比随机挑的强（分不出）",
}
# How the conclusion turns on the reference: shown beside the candidates (知识库 1929: 展示会改变结论的候选及敏感性;
# 993: 最小值不天然优于其他参照), never a reason to wait and never evidence that nothing is there.
SENSITIVITY = {
    "favourable_small": "换成对本表有利、也说得通的参照后不剩多少：结论随参照变，参照要人定，不等于没有多用",
    "conservative_zero": "最保守的普通参照下超出为 0：结论随参照变，参照要人定，不等于没有多用",
}


@dataclass
class ScreenContext:
    params: ParameterSet
    meter_kwh: dict[str, float]
    meter_coverage: dict[str, float]
    # With the grid, S5 reads the coverage of the row's own stretch of time (知识库 3.6 :1099: 局部缺口只阻断受影响范围);
    # without it, the meter's over the period.
    grid: Any = None


STEP_CAUSE_NAMES = {"seasonal": "季节性", "planned": "计划性变化", "waste_like": "像浪费", "cannot_tell": "看不出"}
SEGMENT_FEATURES = ("1.2.2", "1.2.3")  # a step or a plateau: one window of time on the feature lens


def single_segment(candidate: Candidate) -> bool:
    """A row of the feature lens (L8) that is one window of time (a step or a plateau), not the drift."""

    return candidate.lens == "L8" and candidate.details.get("feature") in SEGMENT_FEATURES


def large_enough(params: ParameterSet, effective_kwh: float) -> bool:
    """A difference the analyst cannot set aside off the ledger: its default excess, outside the person's rules, is at least P36.

    Absolute energy only (2026-11-30): ordering goes by absolute impact (decision_actions 15; SOP 149: 避免近零基数的
    高百分比排到首位); the share of the meter (P37) is a fact beside it.
    """

    minimum = float(params.value("screen_min_kwh"))
    return effective_kwh > 0 and effective_kwh >= minimum


def window_coverage(grid: Any, candidate: Candidate) -> float | None:
    """The meter's data coverage from the first to the last interval of the row's excess; None when the row has none."""

    cells = np.asarray(candidate.cells)
    where = np.flatnonzero(cells > 0)
    if not len(where) or candidate.meter not in grid.index:
        return None
    ok = grid.ok_of(candidate.meter)[where[0] : where[-1] + 1]
    return float(ok.mean()) if len(ok) else None


def _floor_facts(params: ParameterSet, raw: float, effective: float, energy: float) -> list[dict[str, Any]]:
    """The locating lines P36 and P37 and the person's residual rules (P40), as facts on this row's numbers.

    P36 and P37 only locate and order (知识库 961、1732; SOP 62、121): under them a row is small, not invalid.
    """

    minimum = float(params.value("screen_min_kwh"))
    share = float(params.value("screen_min_share"))
    facts = [
        {
            "id": "P36",
            "crossed": effective < minimum,
            "text": f"定位线 P36 {minimum:g} kWh：本行默认参照下 {effective:,.1f} kWh，" + ("低于定位线" if effective < minimum else "不低于定位线") + "（只用于排序，以及模型放下以后成不成行，不是结论）",
        }
    ]
    if energy > 0:
        facts.append(
            {
                "id": "P37",
                "crossed": effective < share * energy,
                "text": f"占本表 P37 {share:.2%}：本行占本表全期电量 {effective / energy:.2%}，" + ("低于" if effective < share * energy else "不低于") + "（只作参考，排序按绝对电量）",
            }
        )
    if raw - effective >= 0.05:
        facts.append(
            {
                "id": "P40",
                "crossed": True,
                "text": f"人确认的剩余规则（P40）解释了 {raw - effective:,.1f} kWh，按原有口径从本行扣掉，扣后 {effective:,.1f} kWh",
            }
        )
    return facts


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
    meter_coverage = context.meter_coverage.get(candidate.meter, 1.0)
    window = window_coverage(context.grid, candidate) if context.grid is not None else None
    coverage = meter_coverage if window is None else window
    # The plant's precedent (本厂先例) is not one of the program's references: S6 looks at the others only.
    own = [level for level in candidate.levels if not level.get("precedent")]
    conservative = min(own, key=lambda level: level["excess_kwh"]) if own else None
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
        "meter_coverage": round(meter_coverage, 4),
        "conservative_kwh": None if conservative is None else conservative["excess_kwh"],
        "favourable_kwh": None if favourable is None else favourable["excess_kwh"],
        "null_share_as_small": null.get("share_as_small"),
    }
    if resolution > 0:
        measured["resolution_kwh"] = round(resolution, 1)
    if identifiable > 0:
        measured["identifiable_kwh"] = round(identifiable, 1)
    borderline = int(params.value("null_borderline_errors"))
    share_as_small = null.get("share_as_small")
    if share_as_small is not None and null.get("draws"):
        error = (max(share_as_small * (1 - share_as_small), 1.0 / null["draws"]) / null["draws"]) ** 0.5
        if abs(share_as_small - alpha) <= borderline * error:
            measured["null_borderline"] = f"随机对照的比例 {share_as_small} 离显著性水平 {alpha:g} 不到 {borderline} 个抽样误差（{error:.3f}，P66）：边界行，数据期稍变结果就可能翻"

    note = ""
    facts = _floor_facts(params, raw, effective_kwh, energy)
    steady = candidate.details.get("stability") or {}
    half_share = float(params.value("stability_half_share"))
    concentrated = steady.get("half_ratio") is not None and steady["half_ratio"] < half_share
    measured["half_ratio"] = steady.get("half_ratio")
    if steady.get("half_ratio") is not None:
        # A fact on every lens (2026-11-30; on the feature lens's single windows since 2026-11-28): how far what the
        # period shows carries beyond it is the model's to say and the person's to weigh (知识库 993、1025 外推代表性).
        if concentrated:
            measured["time_concentrated"] = True
        facts.append(
            {
                "id": "P44",
                "crossed": concentrated,
                "text": f"时间集中 P44 {half_share:g}：前后两半（以 {steady.get('split_day')} 分）{steady.get('first_half_kwh', 0):,.1f} / {steady.get('second_half_kwh', 0):,.1f} kWh，"
                f"较小的一半是较大一半的 {steady['half_ratio']:.1%}，" + ("越线" if concentrated else "没越线") + "；只作提示，不据此待定：这段观测只说明这段时间，能不能外推到别的时段由模型说明、人决定",
            }
        )
    change = (steady.get("shift") or {}).get("change_share")
    measured["shift_change_share"] = change
    if change is not None:
        shift_line = float(params.value("shift_change_share"))
        facts.append(
            {
                "id": "P45",
                "crossed": change > shift_line,
                "text": f"时段挪一个记录间隔 P45 {shift_line:g}：超出变化 {change:.0%}，" + ("越线，时段写得太贴，结论随时段变" if change > shift_line else "没越线")
                + "；敏感性事实，不据此待定（知识库 1927 条件敏感性检查）",
            }
        )

    # S6 holds only where the difference cannot be told apart from nothing: under the identifiable error
    # (KB 3.4.9 :1025, P53) or the program's pick no better than a random one (step 7 :1927; SOP 154).  How the
    # conclusion turns on the reference (a favourable one leaves too little; the most conservative ordinary one
    # leaves none) is a sensitivity to show beside the candidates (step 7 :1929; :993 最小值不天然优于其他参照),
    # recorded as ``sensitivity`` and a fact, never a reason to wait and never evidence that nothing is there
    # (2026-11-30).  The plant's precedent (L1, 本厂先例) is a reference the person may pick: it takes no part here.
    branches = []
    sensitivity = []
    ordinary = [level["excess_kwh"] for level in candidate.levels if not level.get("favourable") and not level.get("precedent")]
    if ordinary and min(ordinary) <= 0:
        sensitivity.append("conservative_zero")
    if favourable is not None and (favourable["excess_kwh"] < floor or (energy > 0 and favourable["excess_kwh"] < share * energy)):
        sensitivity.append("favourable_small")
    elif conservative is not None and conservative["excess_kwh"] <= 0 and conservative.get("favourable") and not sensitivity:
        sensitivity.append("favourable_small")
    if effective_kwh < max(resolution, identifiable):
        branches.append("below_error")
    if share_as_small is not None and share_as_small > alpha:
        branches.append("random_as_strong")
    if branches:
        measured["s6"] = branches
    if sensitivity:
        measured["sensitivity"] = sensitivity
        lowest = min(ordinary) if ordinary else None
        for kind in sensitivity:
            if kind == "favourable_small" and favourable is not None:
                text = f"参照敏感性：换成对本表有利、也说得通的参照（{favourable.get('label', '')}）后只剩 {favourable['excess_kwh']:,.1f} kWh，低于定位线（P36、P37）"
            elif kind == "favourable_small":
                text = "参照敏感性：最保守的参照是对本表有利的参照，在它下面超出为 0"
            else:
                text = f"参照敏感性：最保守的普通参照下超出为 {lowest:,.1f} kWh"
            facts.append({"id": kind, "crossed": True, "text": text + "；结论随参照变，参照要人定，不等于没有多用（知识库 1929、993）"})

    def result(rule: str) -> dict[str, Any]:
        outcome, text = RULES[rule]
        entry = {"result": outcome, "rule": rule, "reason": text, "measured": measured, "facts": facts}
        return {**entry, "note": note} if note else entry

    # Invalid only where the person's own rule explains all of it (知识库 3.6 :1099: 撤回相应解释); a small row is
    # small, not invalid (P36 and P37 are facts above).
    if raw > 0 and effective_kwh <= 0.05:
        return result("S1")
    if candidate.lens == "D1":
        return result("S4")
    if coverage < coverage_floor:
        if window is not None:
            note = f"这一行超出所在的时段里本表覆盖 {window:.1%}（整块表全期 {meter_coverage:.1%}）"
        return result("S5")
    if branches:
        note = "这一行：" + "；".join(S6_BRANCHES[branch] for branch in branches)
        return result("S6")
    drift = candidate.details.get("drift") or {}
    measured["line_fits_as_well"] = drift.get("line_fits_as_well")
    if drift.get("line_fits_as_well"):
        return result("S13")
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


__all__ = [
    "INVALID",
    "PENDING",
    "RETIRED_RULES",
    "RULES",
    "S6_BRANCHES",
    "SEGMENT_FEATURES",
    "SENSITIVITY",
    "STEP_CAUSE_NAMES",
    "VALID",
    "ScreenContext",
    "large_enough",
    "screen",
    "single_segment",
    "window_coverage",
]
