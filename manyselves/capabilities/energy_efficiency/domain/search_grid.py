"""Where to look: every meter against seven families of comparison, with what its following profile already shows.

The lenses find what their fixed comparisons see; a place they do not compare
has no difference, and nobody looks there unless something says to (run of
2026-12-02: the questions came only from the rows the lenses had drawn).  An
expert walks the plant the other way round: for each object, what it should
answer to and whether it does (KB 3.4.2, the state axis of the master next to
the object's own; KB 4.7.1, one question per object and mechanism).

Here, before any model reads anything, the program computes per meter:

- what it answers to (its master): a line its own batches, or its power band
  when it has none; any other meter the lines that run by their power band
  (a registered batch may stand still, KB 3.4.2 keeps the two apart);
- its power while the master is off, and in idle hours by how far the next
  run is, the same clock hours compared (KB 3.4.6 "夜间偏差要检查蓄冷", 3.4.7
  "夜间制冷可能为次日储冷": energy for what comes next falls as what comes
  next moves away; what does not fall does not follow it);
- on rest days (the lines ran under a quarter of a middle day's hours), the
  days it stayed at a working day's level while other rest days dropped (its
  own precedent);
- a served unit's energy while its main unit is off, for the equipment kinds
  a rule names (pumps and cooling towers serve chillers: rule-based fault
  detection, appendix C ZQ11/ZQ12 of other plants) and for utilities that
  start and stop together within production and within no production alike
  (inferred, to be confirmed);
- a daily fit on its driver and the share that does not follow (Lean Energy
  Analysis; ISO 50006 relevant variables; the intercept is not an
  irreducible base load, KB-LOSS-CONDITIONAL);
- days far off its own kind of day, alone or with several meters on the same
  day (KB 4.3.8 conditional residuals; KB 3.4.6 多回路同形尖峰);
- for lines, the same product on other machines, split into hours, power and
  quantity (KB OP017).

Each finding above the program's screening threshold (P36) is a clue: an
amount and what it already tells apart, citable as a receipt (G1, G2...), not
a conclusion.  The cells say, for every meter and family, the base rows that
fall there, the clues, or why the family does not apply; a cell with neither
is printed as such, so that what nobody looked at is visible.

Every threshold is generic and named here; nothing names a plant's equipment
beyond the one table of equipment kinds with the rule it comes from.
"""

from __future__ import annotations

import re
from collections import defaultdict
from typing import Any

import numpy as np
import pandas as pd

from .grid import Grid
from .store import SiteData

FAMILIES = ("停时/空档", "跟随需求", "同任务", "准备/切换", "电价时序", "时间结构", "计量")
FAMILY_TEXT = {
    "停时/空档": "主设备不运行、批次之间、全厂停时还用的电",
    "跟随需求": "该随生产或主机变的有没有跟着变：离下一段生产远近、休息日、主机停时",
    "同任务": "同样的产品、同样的任务，别的批次或别的机台用多少",
    "准备/切换": "开机、升温、换产这些准备段",
    "电价时序": "用电落在哪个电价时段",
    "时间结构": "同类日子里单独偏高的天、前后台阶、慢慢漂移",
    "计量": "几块表同一天一起跳、读数和记录对不上",
}
LENS_FAMILY = {"L1": 0, "L5": 0, "L2c": 1, "L2a": 2, "L3": 2, "L2b": 3, "L6": 4, "L4": 5, "L7": 5, "L8": 5, "D1": 6}

NEAR_H, FAR_H = 12.0, 24.0  # idle hours with the next run within half a day / a day or more away
FOLLOW = 0.7  # far-idle power at least this share of near-idle power, same clock hours: does not follow what comes next
MIN_CELLS = 4  # cells per clock hour and bucket to compare
DAY_Z = 5.0  # robust z of a day against days of its own kind
SYNC_METERS = 3  # meters jumping on the same day
FACTOR = 1.05  # a machine's unit energy this much above the other machines' median, same product
REST_SHARE = 0.25  # a day whose line-hours are under a quarter of a middle day's is a rest day
PHI = 0.6  # on/off states this alike within production and within no production: start and stop together
SERVED_SHARE = 0.5  # a served unit at least this share of its main-on power while the main unit is off
INDEPENDENT = 0.5  # share of a utility's energy that does not follow production worth naming
SERVES = [  # equipment kinds: the served unit's name, the main unit's name, where the relation comes from
    (r"冷却塔|冷却水?泵|冷冻水?泵|冷水泵", r"冷水机|冷机|制冷机|主机", "泵和冷却塔随冷水主机运行（别家厂的计算链 ZQ11、ZQ12 用的规则）"),
]
COLUMN_HINT = re.compile(r"合格|良品|不良|废|装炉|投料|重量|产量|yield|scrap|load", re.I)
PARAMETERS = {
    "near_hours": NEAR_H,
    "far_hours": FAR_H,
    "follow_share": FOLLOW,
    "day_z": DAY_Z,
    "sync_meters": SYNC_METERS,
    "same_task_factor": FACTOR,
    "rest_share": REST_SHARE,
    "phi": PHI,
    "served_share": SERVED_SHARE,
}
METHOD = (
    "每块表先定它该跟着谁（产线跟本线批次，没有批次跟本线运行档；别的表跟“有产线在按功率运行”，不到一小时的不算），"
    "再算：主设备不运行时的功率；空闲时按离下一段运行多远分（半天内、一天以上），同钟点比功率；休息日（产线运行小时不到中位日四分之一）里哪些天没降；"
    "规则说明服务关系的（泵和冷却塔随冷水主机）、或在产和不在产里都同起同落的，主机停时它用多少；日电量对驱动回归后不随生产的份额；同类日子里单独偏高的天和几块表同一天跳；同产品跨机台的单耗拆成时长、功率、每批量。"
    "超过筛查门槛 P36 的写成线索 G-n：给量、说它已经分开了什么，不下结论。"
)


# The profile ---------------------------------------------------------------------


def hours_to_next(active: np.ndarray, step: float) -> np.ndarray:
    n = len(active)
    at = np.flatnonzero(active)
    if not len(at):
        return np.full(n, np.inf)
    j = np.searchsorted(at, np.arange(n))
    nxt = at[np.minimum(j, len(at) - 1)]
    return np.where(j < len(at), (nxt - np.arange(n)) * step, np.inf)


def debounce(active: np.ndarray, cells: int) -> np.ndarray:
    """Drop runs of active cells shorter than ``cells`` (a reading that crosses a threshold once is not a start)."""

    out = active.copy()
    edges = np.flatnonzero(np.diff(np.r_[0, active.astype(np.int8), 0]))
    for start, end in zip(edges[::2], edges[1::2]):
        if end - start < cells:
            out[start:end] = False
    return out


def _hour_cells(g: Grid) -> int:
    return max(1, int(round(1 / g.step_h)))


def plant_active(g: Grid) -> np.ndarray:
    """Some line runs by its power band, runs shorter than an hour left out (a registered batch may stand still)."""

    return debounce(g.line_known & (g.running > 0), _hour_cells(g))


def master_of(g: Grid, meter: str, plant: np.ndarray) -> tuple[np.ndarray, str]:
    if meter in g.lines:
        own = g.in_batch(meter)
        if own.any():
            return own, "本线批次"
        return debounce(g.band_of(meter) == 2, _hour_cells(g)), "本线运行档"
    return plant, "有产线在运行"


def floor_of(power: np.ndarray, ok: np.ndarray) -> float:
    values = power[ok]
    return float(np.percentile(values, 2)) if len(values) else 0.0


def idle_by_lead(g: Grid, meter: str, active: np.ndarray) -> dict[str, Any]:
    """Idle power a day or more before the next run against idle power within half a day of it, the same clock hours weighted alike."""

    power, ok = g.power_of(meter), g.ok_of(meter)
    lead = hours_to_next(active, g.step_h)
    hour = g.minute // 60
    idle = ok & ~active & np.isfinite(lead)
    near, far = idle & (lead < NEAR_H), idle & (lead >= FAR_H)
    num_far = num_near = 0.0
    weight = 0
    for h in range(24):
        a, b = near & (hour == h), far & (hour == h)
        if a.sum() >= MIN_CELLS and b.sum() >= MIN_CELLS:
            num_far += float(power[b].mean()) * int(b.sum())
            num_near += float(power[a].mean()) * int(b.sum())
            weight += int(b.sum())
    return {
        "near_kw": round(num_near / weight, 1) if weight else None,
        "far_kw": round(num_far / weight, 1) if weight else None,
        "ratio": round(num_far / num_near, 2) if weight and num_near > 0 else None,
        "far_hours": round(float(far.sum()) * g.step_h, 1),
        "far_mask": far,
    }


def line_hours(g: Grid) -> np.ndarray:
    """Per cell, how many lines run by their power band."""

    return g.running.astype(float)


def driver_daily(g: Grid, meter: str, active: np.ndarray) -> np.ndarray:
    driver = active.astype(float) if meter in g.lines else line_hours(g)
    return g.daily(driver * g.step_h)


def daily_fit(g: Grid, meter: str, active: np.ndarray) -> dict[str, Any]:
    full = g.full_days(meter)
    y = g.meter_daily(meter)[full]
    x = driver_daily(g, meter, active)[full]
    if len(y) < 7 or np.ptp(x) == 0:
        return {"days": int(len(y))}
    slope, intercept = np.polyfit(x, y, 1)
    fit = intercept + slope * x
    r2 = 1 - float(((y - fit) ** 2).sum()) / max(float(((y - y.mean()) ** 2).sum()), 1e-9)
    return {
        "days": int(len(y)),
        "driver": "本线在批小时" if meter in g.lines else "产线运行小时（各线相加）",
        "r2": round(r2, 2),
        "independent_share": round(float(min(max(intercept, 0) * len(y) / max(float(y.sum()), 1e-9), 1.0)), 2),
    }


def on_state(g: Grid, meter: str) -> np.ndarray | None:
    power, ok = g.power_of(meter), g.ok_of(meter)
    values = power[ok]
    if not len(values):
        return None
    p5, p95 = np.percentile(values, 5), np.percentile(values, 95)
    if p95 <= 3 * max(p5, g.reading_quantum(meter), 0.5):
        return None  # does not switch
    return ok & (power > 0.5 * p95)


def off_state(g: Grid, meter: str) -> np.ndarray:
    power, ok = g.power_of(meter), g.ok_of(meter)
    values = power[ok]
    limit = max(2 * g.reading_quantum(meter), 0.05 * (float(np.percentile(values, 95)) if len(values) else 0.0))
    return ok & (power <= limit)


def rest_days(g: Grid) -> np.ndarray:
    """Per day: the lines ran less than REST_SHARE of a middle day's line-hours (a batch running past midnight does not make a work day)."""

    hours = g.daily(line_hours(g) * g.step_h)
    if not len(hours) or float(np.median(hours)) <= 0:
        return np.zeros(len(g.day_keys), dtype=bool)
    return hours < REST_SHARE * float(np.median(hours))


def by_people(g: Grid, meter: str) -> bool:
    return (g.groups.get(meter) or "") == "非生产"


def odd_days(g: Grid, meter: str, active: np.ndarray, rest: np.ndarray) -> dict[int, tuple[float, float]]:
    """Days far off the meter's driver (KB 4.3.8 条件残差), with the robust z and the kWh above the fit.

    Production drives lines and utilities, rest or work day the loads of
    people.  The first and last day are left out: what ran before and after
    the data is unknown.
    """

    daily, full = g.meter_daily(meter), g.full_days(meter).copy()
    if len(full) < 3:
        return {}
    full[[0, -1]] = False
    if not by_people(g, meter):
        full &= ~rest  # a straight line on production does not hold at zero production (LEA uses change points); rest days have their own check
    y = daily[full]
    if len(y) < 7:
        return {}
    if by_people(g, meter):
        kind = rest[full]
        residual = y - np.where(kind, np.median(y[kind]) if kind.any() else 0, np.median(y[~kind]) if (~kind).any() else 0)
    else:
        x = driver_daily(g, meter, active)[full]
        if np.ptp(x) > 0:
            slope, intercept = np.polyfit(x, y, 1)
            residual = y - (intercept + slope * x)
        else:
            residual = y - np.median(y)
    centre = float(np.median(residual))
    mad = float(np.median(np.abs(residual - centre))) * 1.4826
    if mad <= max(0.01 * abs(float(np.median(y))), 1e-6):
        return {}
    days = np.flatnonzero(full)
    return {int(days[i]): (round(float(z), 1), round(float(residual[i] - centre), 0)) for i, z in enumerate((residual - centre) / mad) if abs(z) >= DAY_Z}


def same_task(g: Grid, site: SiteData, p36: float) -> dict[str, dict[str, Any]]:
    """Per line, the products whose unit energy is above the other machines' median, split into hours, power and quantity (KB OP017)."""

    batches = {(b.machine, b.row): b for b in (site.batches() or [])}
    rows = []
    for line in g.lines:
        index = g.batch[g.line_index[line]]
        energy = g.energy_of(line)
        for k in np.unique(index[index >= 0]):
            match = re.match(r"TASK\.(.+)\.R(\d+)$", g.task_ids[k])
            item = batches.get((match.group(1), int(match.group(2)))) if match else None
            if item is None or not item.product or not item.quantity:
                continue
            cells = index == k
            rows.append({"line": line, "product": item.product, "kwh": float(energy[cells].sum()), "hours": float(cells.sum()) * g.step_h, "qty": float(item.quantity)})
    frame = pd.DataFrame(rows)
    out: dict[str, dict[str, Any]] = {}
    if frame.empty:
        return out
    for product, group in frame.groupby("product"):
        machines = group["line"].unique()
        if len(machines) < 2:
            continue
        per = group.assign(unit=group.kwh / group.qty, kw=group.kwh / group.hours.clip(lower=g.step_h)).groupby("line").median(numeric_only=True)
        for line in machines:
            others = per.drop(index=line)
            ref_unit = float(others["unit"].median())
            if ref_unit <= 0 or per.loc[line, "unit"] < FACTOR * ref_unit:
                continue
            mine = group[group.line == line]
            excess = float(np.clip(mine.kwh - ref_unit * mine.qty, 0, None).sum())
            if excess < p36:
                continue
            entry = out.setdefault(line, {"products": [], "excess_kwh": 0.0})
            entry["excess_kwh"] += excess
            entry["products"].append(
                f"{product}：单耗是别的机台中位的 {per.loc[line, 'unit'] / ref_unit:.2f} 倍"
                f"（时长 {per.loc[line, 'hours'] / float(others['hours'].median()):.2f}、功率 {per.loc[line, 'kw'] / float(others['kw'].median()):.2f}、"
                f"每批量 {per.loc[line, 'qty'] / float(others['qty'].median()):.2f} 倍），{len(mine)} 批"
            )
    return out


# The clues -------------------------------------------------------------------------


def _kb(kind: str, line: bool, people: bool) -> list[str]:
    """The knowledge entries whose competing explanations a clue of this kind has to keep (kb_competing.yaml, the KB's loss and support entries)."""

    if kind == "idle":
        return ["KB-LOSS-IDLE", "KB-LOSS-HOLD", "KB-5.5-3"] if line else ["KB-LOSS-IDLE", "KB-5.5-1", "KB-NECESSARY"]
    if kind == "lead":
        return ["KB-LOSS-HOLD", "KB-LOSS-IDLE"] if line else ["KB-5.5-1", "KB-5.5-10", "KB-LOSS-SUPPORT"]
    if kind == "rest":
        return ["KB-LOSS-HOLD"] if line else (["KB-LOSS-IDLE", "KB-NECESSARY"] if people else ["KB-5.5-1", "KB-LOSS-SUPPORT"])
    if kind == "pair":
        return ["KB-5.5-1", "KB-5.5-8", "KB-LOSS-SUPPORT"]
    if kind == "independent":
        return ["KB-LOSS-CONDITIONAL", "KB-LOSS-SUPPORT"]
    if kind == "odd":
        return ["KB-LOSS-CONDITIONAL"]
    if kind == "sync":
        return ["KB-5.5-11", "KB-MEASUREMENT_ISSUE"]
    if kind == "task":
        return ["KB-LOSS-PROCESS", "KB-5.5-6", "KB-5.5-4"]
    return []


def search_grid(site: SiteData, g: Grid, differences: list[dict[str, Any]], p36: float, knowledge: set[str], unread: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """The cells, the clues and the profile of every meter (see the module's text)."""

    cells: dict[tuple[str, int], dict[str, Any]] = defaultdict(lambda: {"rows": [], "clues": [], "na": None, "hint": None})
    for row in differences:
        family = LENS_FAMILY.get(str(row.get("lens", "")).split()[0] if row.get("lens") else "")
        if family is not None:
            cells[(row["meter"], family)]["rows"].append(row["id"])
    clues: list[dict[str, Any]] = []

    def clue(meter: str, family: int, kind: str, text: str, kwh: float | None, told_apart: str = "", **numbers: Any) -> None:
        line, people = meter in g.lines, by_people(g, meter)
        entry = {
            "meter": meter,
            "family": FAMILIES[family],
            "kind": kind,
            "text": text,
            "kwh": None if kwh is None else round(float(kwh), 0),
            "told_apart": told_apart,
            "decisive": bool(told_apart),
            "kb": [name for name in _kb(kind, line, people) if name in knowledge],
            "numbers": numbers,
        }
        clues.append(entry)
        cells[(meter, family)]["clues"].append(entry)

    plant = plant_active(g)
    rest = rest_days(g)
    actives = {meter: master_of(g, meter, plant) for meter in g.meters}
    products: dict[str, set[str]] = defaultdict(set)
    for item in site.batches() or []:
        if item.product:
            products[item.machine].add(item.product)
    leads = {meter: idle_by_lead(g, meter, actives[meter][0]) for meter in g.meters}
    profiles: list[dict[str, Any]] = []
    odd: dict[str, dict[int, tuple[float, float]]] = {}
    for meter in g.meters:
        active, master = actives[meter]
        power, ok, energy = g.power_of(meter), g.ok_of(meter), g.energy_of(meter)
        if not ok.any():
            continue
        idle, run = ok & ~active, ok & active
        lead = leads[meter]
        floor = floor_of(power, ok)
        margin = max(2 * g.reading_quantum(meter), 0.1 * (lead["near_kw"] or 0))
        reaches = lead["far_kw"] is not None and lead["far_kw"] - floor >= margin
        excess_own = float(np.clip(power[lead["far_mask"]] - floor, 0, None).sum() * g.step_h) if reaches else 0.0
        peers = [leads[o]["far_kw"] for o in g.lines if o != meter and leads[o]["far_kw"] is not None and products[o] & products[meter]] if meter in g.lines else []
        peer_floor = min(peers) if peers else None
        excess_peer = float(np.clip(power[lead["far_mask"]] - peer_floor, 0, None).sum() * g.step_h) if peer_floor is not None and lead["far_kw"] is not None and lead["far_kw"] - peer_floor >= margin else 0.0
        fit = daily_fit(g, meter, active)
        run_kw = round(float(power[run].mean()), 1) if run.any() else None
        idle_kw = round(float(power[idle].mean()), 1) if idle.any() else None
        idle_kwh = round(float(energy[idle].sum()), 0)
        profiles.append(
            {
                "meter": meter,
                "master": master,
                "run_kw": run_kw,
                "idle_kw": idle_kw,
                "idle_kwh": idle_kwh,
                "near_kw": lead["near_kw"],
                "far_kw": lead["far_kw"],
                "far_to_near": lead["ratio"],
                "far_hours": lead["far_hours"],
                "independent_share": fit.get("independent_share"),
                "r2": fit.get("r2"),
            }
        )
        odd[meter] = odd_days(g, meter, active, rest)
        what = "本线批次" if meter in g.lines and master == "本线批次" else ("本线运行" if meter in g.lines else "有产线运行")
        if idle_kwh >= p36 and (idle_kw or 0) >= 2 * max(g.reading_quantum(meter), 0.1):
            clue(meter, 0, "idle", f"不在{what}时平均 {idle_kw} kW（{what}时 {run_kw} kW），这部分共 {idle_kwh:,.0f} kWh", idle_kwh, idle_kw=idle_kw, run_kw=run_kw)
        daily, full = g.meter_daily(meter), g.full_days(meter)
        work = full & ~rest
        work_mid = float(np.median(daily[work])) if work.any() else 0.0
        rest_list = [int(d) for d in np.flatnonzero(full & rest)]
        if work_mid > 0 and rest_list:
            like_work = [d for d in rest_list if daily[d] >= FOLLOW * work_mid]
            others = [float(daily[d]) for d in rest_list if d not in like_work]
            if like_work and others:  # a rest day that did drop is the meter's own precedent
                ref = float(np.median(others))
                excess = float(sum(max(float(daily[d]) - ref, 0.0) for d in like_work))
                if excess >= p36:
                    days = "、".join(g.day_keys[d] for d in like_work[:5]) + ("…" if len(like_work) > 5 else "")
                    clue(
                        meter,
                        1,
                        "rest",
                        f"产线运行不到平常四分之一的 {len(rest_list)} 天里，有 {len(like_work)} 天本表用电在开工日中位（{work_mid:,.0f} kWh）的 {FOLLOW:.0%} 以上（{days}），按其余这类日子的中位 {ref:,.0f} kWh 算多 {excess:,.0f} kWh",
                        excess,
                        f"同是产线几乎不开的日子，其余 {len(others)} 天本表降到 {ref:,.0f} kWh 左右，这 {len(like_work)} 天没降：本表自己有降下来的先例",
                        rest_days=len(rest_list),
                        like_work=len(like_work),
                        work_mid_kwh=round(work_mid, 0),
                        ref_kwh=round(ref, 0),
                    )
        ratio = lead["ratio"]
        excess = max(excess_own, excess_peer)
        if ratio is not None and ratio >= FOLLOW and excess >= p36:
            ref = (f"比自身最低功率多 {excess_own:,.0f} kWh" if reaches else "这段功率就在本表自己的最低水平") + (f"，比做同样产品的别的产线在这种空闲里的最低水平多 {excess_peer:,.0f} kWh" if peer_floor is not None else "")
            nxt = "本线批次" if meter in g.lines and master == "本线批次" else ("本线运行" if meter in g.lines else "产线运行")
            clue(
                meter,
                1,
                "lead",
                f"离下一段{nxt}一天以上的空闲共 {lead['far_hours']:,.0f} 小时，平均 {lead['far_kw']} kW；半天内就要开的空闲同钟点平均 {lead['near_kw']} kW，前者是后者的 {ratio:.2f} 倍；{ref}",
                excess,
                f"同钟点比，离下一段{nxt}一天以上时的功率是半天内就要开时的 {ratio:.2f} 倍：为下一段做准备（预冷、蓄冷、预热、保压）的用电离得远时应该更低，这一比把“为下一段准备”和“不随要不要用变”分开了",
                far_kw=lead["far_kw"],
                near_kw=lead["near_kw"],
                far_hours=lead["far_hours"],
                excess_own_kwh=round(excess_own, 0),
                excess_peer_kwh=round(excess_peer, 0),
            )
        share = fit.get("independent_share")
        if share is not None and meter not in g.lines and not by_people(g, meter) and share >= INDEPENDENT and not cells[(meter, 0)]["clues"]:
            total = float(energy.sum())
            clue(meter, 1, "independent", f"日电量对{fit['driver']}回归，不随生产的部分约占 {share:.0%}（R² {fit['r2']}），约 {share * total:,.0f} kWh；截距不等于去不掉的基础负荷", share * total, share=share, r2=fit["r2"])
    # A served unit while its main unit is off.
    pairs = []
    for served in g.meters:
        for main in g.meters:
            if served == main:
                continue
            for s_pat, m_pat, source in SERVES:
                if re.search(s_pat, g.names.get(served, "")) and re.search(m_pat, g.names.get(main, "")) and not re.search(s_pat, g.names.get(main, "")):
                    pairs.append((served, main, source, True))
    states = {meter: on_state(g, meter) for meter in g.meters}
    utilities = [meter for meter in g.meters if meter not in g.lines]
    for a in utilities:
        for b in utilities:
            if a >= b or states[a] is None or states[b] is None:
                continue
            phis = []
            for stratum in (plant, ~plant):  # alike within production and within no production: not only the shared schedule
                x, y = states[a][stratum].astype(float), states[b][stratum].astype(float)
                if len(x) > 10 and x.std() > 0 and y.std() > 0:
                    phis.append(float(np.corrcoef(x, y)[0, 1]))
            if len(phis) == 2 and min(phis) >= PHI:
                served, main = (a, b) if states[a].sum() >= states[b].sum() else (b, a)
                pairs.append((served, main, f"两块表在产和不在产时都同起同落（phi 都在 {min(phis):.2f} 以上），是推断的关系，要现场确认", False))
    relations = []
    seen: set[tuple[str, str]] = set()
    for served, main, source, by_rule in pairs:
        if (served, main) in seen:
            continue
        seen.add((served, main))
        off = off_state(g, main) & g.ok_of(served)
        on = g.ok_of(main) & ~off_state(g, main) & g.ok_of(served)
        kwh = float(g.energy_of(served)[off].sum())
        hours = float(off.sum()) * g.step_h
        off_kw = kwh / hours if hours else 0.0
        on_kw = float(g.power_of(served)[on].mean()) if on.any() else 0.0
        relations.append({"served": served, "main": main, "by": "规则" if by_rule else "推断", "main_off_hours": round(hours, 0), "served_kwh_main_off": round(kwh, 0), "served_kw_main_off": round(off_kw, 1), "served_kw_main_on": round(on_kw, 1)})
        if kwh >= p36 and hours > 0 and on_kw > 0 and off_kw >= SERVED_SHARE * on_kw:
            name = g.names.get(main, main)
            clue(
                served,
                1,
                "pair",
                f"{name}（{main}）停着的 {hours:,.0f} 小时里本表平均 {off_kw:.1f} kW（{name}开着时 {on_kw:.1f} kW），共 {kwh:,.0f} kWh；关系：{source}",
                kwh,
                f"{name}停着时本表的功率是它开着时的 {off_kw / on_kw:.2f} 倍：本表为{name}服务，主机停着时它不在为主机服务" if by_rule else "",
                main=main,
                main_off_hours=round(hours, 0),
                kw_main_off=round(off_kw, 1),
                kw_main_on=round(on_kw, 1),
            )
    # Days that stand out: several meters on one day, or one meter alone.
    by_day: dict[int, list[tuple[str, float, float]]] = defaultdict(list)
    for meter, days in odd.items():
        for day, (z, kwh) in days.items():
            by_day[day].append((meter, z, kwh))
    sync = {day: hits for day, hits in sorted(by_day.items()) if len(hits) >= SYNC_METERS}
    for day, hits in sync.items():
        for meter, z, kwh in hits:
            clue(meter, 6, "sync", f"{g.day_keys[day]} 本表和另外 {len(hits) - 1} 块表同一天偏离各自的同类日子（本表 z {z}，比拟合多 {kwh:,.0f} kWh）：先查共同原因和采集", max(kwh, 0.0), day=g.day_keys[day], z=z)
    for meter, days in odd.items():
        alone = sorted(day for day in days if day not in sync and days[day][1] > 0)
        kwh = float(sum(days[day][1] for day in alone))
        if alone and kwh >= p36:
            listed = "、".join(f"{g.day_keys[day]}（多 {days[day][1]:,.0f} kWh）" for day in alone[:4]) + ("…" if len(alone) > 4 else "")
            clue(meter, 5, "odd", f"同类日子里本表单独偏高的 {len(alone)} 天：{listed}，合计 {kwh:,.0f} kWh", kwh, days=len(alone))
    # The same product on other machines.
    for line, entry in same_task(g, site, p36).items():
        clue(line, 2, "task", f"同产品跨机台：{'；'.join(entry['products'][:3])}；按别的机台的单耗算多 {entry['excess_kwh']:,.0f} kWh", entry["excess_kwh"])
    hints = sorted({column for table in unread or [] for column in table.get("not_read", []) if COLUMN_HINT.search(column)})
    with_batches = {line for line in g.lines if g.in_batch(line).any()}
    for meter in g.meters:
        if meter not in with_batches:
            for family in (2, 3):
                cells[(meter, family)]["na"] = "不是有批次的产线表"
        elif hints:
            cells[(meter, 2)]["hint"] = f"生产记录里没读的列可以拆因子：{'、'.join(hints[:6])}"
    order = {meter: position for position, meter in enumerate(g.meters)}
    clues.sort(key=lambda entry: (order[entry["meter"]], FAMILIES.index(entry["family"])))
    for number, entry in enumerate(clues, start=1):
        entry["id"] = f"G{number}"
    table = []
    for meter in g.meters:
        row = []
        for family in range(len(FAMILIES)):
            cell = cells[(meter, family)]
            row.append({"rows": cell["rows"], "clues": [entry["id"] for entry in cell["clues"]], **({"na": cell["na"]} if cell["na"] else {}), **({"hint": cell["hint"]} if cell["hint"] else {})})
        table.append({"meter": meter, "cells": row})
    counts = {"cells": 0, "applicable": 0, "rows": 0, "clues": 0, "clues_only": 0, "empty": 0}
    for row in table:
        for cell in row["cells"]:
            counts["cells"] += 1
            if cell.get("na") and not cell["rows"]:
                continue
            counts["applicable"] += 1
            counts["rows"] += bool(cell["rows"])
            counts["clues"] += bool(cell["clues"])
            counts["clues_only"] += bool(cell["clues"]) and not cell["rows"]
            counts["empty"] += not cell["rows"] and not cell["clues"]
    return {
        "method": METHOD,
        "families": [{"name": name, "what": FAMILY_TEXT[name]} for name in FAMILIES],
        "parameters": {**PARAMETERS, "P36": p36},
        "clues": [{key: entry[key] for key in ("id", "meter", "family", "kind", "text", "kwh", "told_apart", "decisive", "kb", "numbers")} for entry in clues],
        "profiles": profiles,
        "relations": relations,
        "cells": table,
        "counts": counts,
    }


def clue_place(plan: dict[str, Any] | None, report: dict[str, Any] | None = None) -> dict[str, tuple[str, str]]:
    """Where each clue went: ("question", Q…) or ("leftover", why), from the plan and then the written report."""

    found: dict[str, tuple[str, str]] = {}
    for entry in (plan or {}).get("questions", []):
        for name in entry["question"].get("clues") or []:
            found.setdefault(name, ("question", entry["question"]["id"]))
    for source in ((plan or {}).get("leftovers") or [], (report or {}).get("leftovers") or []):
        for entry in source:
            for name in entry.get("clues") or []:
                found.setdefault(name, ("leftover", entry.get("why", "")))
    return found


__all__ = ["FAMILIES", "FAMILY_TEXT", "LENS_FAMILY", "PARAMETERS", "clue_place", "search_grid"]
