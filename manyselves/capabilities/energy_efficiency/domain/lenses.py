from __future__ import annotations

import warnings
import zlib
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from statistics import NormalDist
from typing import Any

import numpy as np
import pandas as pd

from . import features as feature_records
from .grid import Grid, daterange_text, true_runs
from .handles import Foundation, handle_part
from .preparation import ParameterSet
from .store import read_json, write_json

ANALYSIS_DIR, LENS_FILE, LENS_ARRAYS = "analysis", "lenses.json", "lenses.npz"
LENSES: dict[str, tuple[str, str]] = {
    "L1": ("无需求用电", "没有生产需求时（产线没登记批次或全厂停；随生产的辅助表在全厂停时）高于底功率的电"),
    "L2a": ("本厂先例·加工单耗", "同线同组批次的运行单耗（运行档电量 ÷ 数量）高于组内参照的部分"),
    "L2b": ("本厂先例·准备段", "同线同组批次的准备段电量高于组内参照的部分"),
    "L2c": ("本厂先例·日电量", "日电量高于前后几天里产线电量最相近几天的参照的部分"),
    "L3": ("同类对标", "同一可比组在别的产线上做得更省：本线参照高于最好的别线参照的部分"),
    "L4": ("驱动残差·异常日", "日电量高出拟合值很多的天"),
    "L7": ("本表前后台阶", "没有产量可配或不随生产的表：从某天起比之前同一星期几、同一钟点高出的电"),
    "L8": ("特征·台阶、平台期、漂移", "知识库第 1 步的负荷台阶、平台期和缓慢漂移：在去掉产量影响的日电量、批次单耗或本表日电量上，比其余时段高的一段或按时间升高的部分"),
    "L5": ("批内停机", "加工窗口里、全厂仍在产时，本线低于运行档时高于底功率的电"),
    "L6": ("费用结构", "加工窗口里落在高于中间档电价时段的电和多付的钱（上限，不进电量合计）"),
    "D1": ("账实不符", "没登记批次、产线却在运行档的电（数据问题，不是损耗）"),
    "R": ("人定参照规则", "偏好里人确认的参照规则（P39）"),
    "M": ("模型提议的参照", "模型交的参照规格，参照待人确认"),
}
GENERIC = ("L2c", "L4", "L7", "L8")  # say where and how much, not by which mechanism: the residual is measured against them
NOT_IN_UNION = ("L6", "D1")
NORMAL_EDGE, PRECEDENT = "正常波动上沿", "本厂先例"
DAY_TYPES = {"all": "全天停", "part": "部分时段停", "none": "没停"}
WEEKDAY_NAMES = {1: "周一", 2: "周二", 3: "周三", 4: "周四", 5: "周五", 6: "周六", 7: "周日"}


def normal_edge(values: np.ndarray, k: float) -> float:
    values = np.asarray(values, dtype=float)
    values = values[np.isfinite(values)]
    if not len(values):
        return float("nan")
    median = float(np.median(values))
    return median + k * 1.4826 * float(np.median(np.abs(values - median)))


def _mad_sigma(values: np.ndarray) -> tuple[float, float]:
    median = float(np.median(values))
    return median, 1.4826 * float(np.median(np.abs(values - median)))


def distinguish_k(params: ParameterSet, comparisons: int) -> tuple[float, str]:
    if not bool(params.value("distinguish_by_error")):
        k = float(params.value("residual_sigma"))
        return k, f"P29（{k:g}）"
    alpha, n = float(params.value("reference_significance")), max(int(comparisons), 1)
    k = NormalDist().inv_cdf(1 - min(max(alpha / n, 1e-12), 0.5))
    return k, f"{k:.2f}（按 P46 {alpha:g} 和 {n} 个样本算：没有损耗时 {n} 个里有任何一个超过它的机会不超过 P46，P53）"


def level_label(quantile: float) -> str:
    return "组内最低" if quantile == 0 else f"P{int(round(quantile * 100))}"


def _lvl(label: str, reference: str, excess: float, *, raw: bool = False, **extra: Any) -> dict[str, Any]:
    return {"label": label, "reference": reference, "excess_kwh": excess if raw else round(float(excess), 2), **extra}


@dataclass
class Candidate:
    """One lens on one meter: the excess under each reference level and the cells of the default one."""

    id: str
    lens: str
    meter: str
    part: str | None
    title: str
    selection: str
    levels: list[dict[str, Any]]
    default: str
    cells: np.ndarray
    source: str = "program"
    in_union: bool = True
    money: float | None = None
    spec_id: str | None = None
    notes: list[str] = field(default_factory=list)
    details: dict[str, Any] = field(default_factory=dict)
    preferences: list[str] = field(default_factory=list)
    item: str | None = None

    @property
    def excess(self) -> float:
        return float(self.cells.sum())

    def level(self, label: str) -> dict[str, Any] | None:
        return next((level for level in self.levels if level["label"] == label), None)

    @property
    def conservative(self) -> str:
        return min(self.levels, key=lambda level: level["excess_kwh"])["label"] if self.levels else self.default

    def as_dict(self) -> dict[str, Any]:
        return {
            "id": self.id, "lens": self.lens, "meter": self.meter, "part": self.part,
            "title": self.title, "selection": self.selection, "levels": self.levels,
            "default": self.default, "conservative": self.conservative, "excess_kwh": round(self.excess, 2),
            "source": self.source, "in_union": self.in_union,
            "money": None if self.money is None else round(self.money, 2),
            "spec_id": self.spec_id, "notes": self.notes, "details": self.details,
            "preferences": self.preferences, "item": self.item,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any], cells: np.ndarray) -> "Candidate":
        return cls(
            data["id"], data["lens"], data["meter"], data.get("part"), data["title"], data["selection"],
            data["levels"], data["default"], cells, data.get("source", "program"), data.get("in_union", True),
            data.get("money"), data.get("spec_id"), list(data.get("notes", [])), dict(data.get("details", {})),
            list(data.get("preferences", [])), data.get("item"),
        )


@dataclass
class LensRun:
    candidates: list[Candidate]
    examined: dict[str, np.ndarray]  # lens -> meters × cells, the cells the lens had a reference for
    notes: dict[str, Any]
    driven: dict[str, float | None]
    batches: list[dict[str, Any]] = field(default_factory=list)


def _round(value: float | None, digits: int = 2) -> float | None:
    return None if value is None or not np.isfinite(value) else round(float(value), digits)


def _quantile(values: np.ndarray, q: float) -> float:
    return float(np.quantile(values, q)) if len(values) else float("nan")


def seed_of(text: str) -> int:
    return zlib.crc32(text.encode("utf-8"))


def _excess_cells(mask: np.ndarray, power: np.ndarray, ref: float, h: float) -> np.ndarray:
    return np.where(mask, np.clip(power - ref, 0, None) * h, 0.0)


def _week_to_week_sigma(rows: np.ndarray) -> np.ndarray:
    gaps = np.sort(np.abs(np.diff(rows, axis=0)), axis=0)  # NaN sorts last
    counts = np.isfinite(gaps).sum(axis=0)
    kept = np.where(np.arange(len(gaps))[:, None] < np.maximum(counts - 1, 1)[None, :], gaps, np.nan)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        return np.sqrt(np.pi) / 2 * np.nanmean(kept, axis=0)


def _sse(design: np.ndarray, values: np.ndarray) -> float:
    return float(((values - design @ np.linalg.lstsq(design, values, rcond=None)[0]) ** 2).sum())


def upward_shift(series: np.ndarray, minimum: int) -> np.ndarray:
    n = series.shape[-1]
    splits = np.arange(minimum, n - minimum + 1)
    sums = np.cumsum(series, axis=-1)
    before = sums[..., splits - 1] / splits
    after = (sums[..., -1:] - sums[..., splits - 1]) / (n - splits)
    return (after - before) * np.sqrt(splits * (n - splits) / n)


def week_block_null(series: np.ndarray, weeks: np.ndarray, minimum: int, draws: int, seed: int) -> np.ndarray:
    rng = np.random.default_rng(seed)
    blocks = [np.flatnonzero(weeks == label) for label in np.unique(weeks)]
    largest = np.empty(draws)
    for draw in range(draws):
        order = np.concatenate([blocks[number] for number in rng.permutation(len(blocks))])
        largest[draw] = upward_shift(series[order], minimum).max()
    return largest


def random_days_null(daily: np.ndarray, full: np.ndarray, window: int, neighbours: int, q: float, draws: int, seed: int) -> np.ndarray:
    rng = np.random.default_rng(seed)
    totals = np.zeros(draws)
    for day in full:
        near = full[np.abs(full - day) <= window]
        others = near[near != day]
        take = min(neighbours, len(near)) - 1
        if take > 0:
            picks = others[np.argsort(rng.random((draws, len(others))), axis=1)[:, :take]]
            references = np.quantile(np.concatenate([np.full((draws, 1), daily[day]), daily[picks]], axis=1), q, axis=1)
        else:
            references = np.full(draws, daily[day])
        totals += np.clip(daily[day] - references, 0.0, None)
    return totals


def _spread(target: np.ndarray, energy: np.ndarray, mask: np.ndarray, amount: float) -> None:
    if amount <= 0:
        return
    weights = np.where(mask, energy, 0.0)
    total = weights.sum()
    if total > 0:
        target += weights / total * amount
    elif mask.any():
        target[mask] += amount / mask.sum()


def _clock_table(grid: Grid, energy: np.ndarray) -> np.ndarray:
    slots = np.minimum((grid.minute / (grid.step_h * 60)).astype(int), grid.cells_per_day - 1)
    table = np.full((len(grid.day_keys), grid.cells_per_day), np.nan)
    table[grid.day, slots] = energy
    return table


def _spread_by_shape(target: np.ndarray, grid: Grid, energy: np.ndarray, table: np.ndarray, day: int, peers: np.ndarray, amount: float) -> None:
    mask, peers = grid.day == day, peers[peers != day]
    if amount <= 0:
        return
    if len(peers):
        with np.errstate(all="ignore"):
            reference = np.nanmedian(table[peers], axis=0)
        slots = np.minimum((grid.minute[mask] / (grid.step_h * 60)).astype(int), grid.cells_per_day - 1)
        above = np.clip(energy[mask] - np.nan_to_num(reference[slots], nan=0.0), 0.0, None)
        if above.sum() > 0:
            target[np.flatnonzero(mask)] += above / above.sum() * amount
            return
    _spread(target, energy, mask, amount)


def _environment_cell() -> dict[str, Any]:
    cell = feature_records.ENVIRONMENT
    return {"code": cell["code"], "name": cell["name"], "status": cell["status"], "missing": list(cell["missing"]), "why": cell["why"], "record": cell["record"]}


def _group_rows(rows: list[dict[str, Any]], key: str) -> dict[str, list[dict[str, Any]]]:
    groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        groups[row[key]].append(row)
    return dict(groups)


class _Lenses:
    def __init__(self, grid: Grid, foundation: Foundation, params: ParameterSet, confirmations: list[Any]) -> None:
        self.grid, self.foundation, self.params, self.h = grid, foundation, params, grid.step_h
        self.candidates: list[Candidate] = []
        self.examined: dict[str, np.ndarray] = {}
        self.notes: dict[str, Any] = {}
        self.lines = [m for m in grid.lines if grid.ok_of(m).any()]
        self.others = [m for m in grid.meters if m not in grid.line_index and grid.ok_of(m).any()]
        self.line_daily = grid.daily(grid.line_energy())
        self.minimum_kw: dict[str, tuple[float, str]] = {
            entry.subject: (float(entry.minimum_kw), entry.confirmed_by)
            for entry in confirmations
            if entry.kind == "service" and entry.result != "rejected" and entry.minimum_kw is not None
        }
        self.tasks = {row["id"]: row for row in (foundation.rows("TASK") if "TASK" in foundation.tables else [])}
        self.group_status = (
            {row["group"]: str(row.get("comparable") or "CANDIDATE").split("（")[0] for row in foundation.rows("GRP")}
            if "GRP" in foundation.tables
            else {}
        )

    def blank(self) -> np.ndarray:
        return np.zeros((len(self.grid.meters), self.grid.cells), dtype=bool)

    def add(self, candidate: Candidate) -> None:
        self.candidates.append(candidate)

    def _cand(
        self, lens: str, meter: str, part: str | None, title: str, selection: str,
        levels: list[dict[str, Any]], default: str, cells: np.ndarray, *,
        cid: str | None = None, in_union: bool = True, money: float | None = None,
        notes: list[str] | None = None, details: dict[str, Any] | None = None,
        preferences: list[str] | None = None,
    ) -> Candidate:
        return Candidate(
            cid or "-".join(filter(None, [lens, handle_part(meter), part])),
            lens, meter, part, title, selection, levels, default, cells,
            in_union=in_union, money=money, notes=notes or [], details=details or {}, preferences=preferences or [],
        )

    def _quantiles(self, key: str, default_key: str, *, sort_all: bool = False) -> tuple[list[float], float]:
        default_q = float(self.params.value(default_key))
        quantiles = [float(v) for v in self.params.value(key)]
        if sort_all or default_q not in quantiles:
            quantiles = sorted({*quantiles, default_q})
        return quantiles, default_q

    def _is_flat(self, full: np.ndarray) -> bool:
        return not len(self.lines) or (len(full) > 0 and np.ptp(self.line_daily[full]) <= 0)

    def _weekday_of_day(self) -> np.ndarray:
        weekday = np.zeros(len(self.grid.day_keys), dtype=int)
        weekday[self.grid.day] = self.grid.weekday
        return weekday

    def _fence_preferences(self) -> list[str]:
        return ["P46", "P53"] if bool(self.params.value("distinguish_by_error")) else ["P29"]

    def _fence_text(self, how: str) -> str:
        if bool(self.params.value("distinguish_by_error")):
            return f"按 P46 和样本数算（{how}；没有损耗时这些样本里有任何一个超过它的机会不超过 P46，P53）"
        return f"P29（{float(self.params.value('residual_sigma')):g}）"

    # Driven by production ----------------------------------------------------
    def driven(self) -> dict[str, float | None]:
        threshold, min_days = float(self.params.value("driven_correlation")), int(self.params.value("driven_min_days"))
        self.rho: dict[str, float | None] = {}
        for meter_id in self.others:
            full = self.grid.full_days(meter_id)
            if full.sum() < min_days:
                self.rho[meter_id] = None
                continue
            own, lines = pd.Series(self.grid.meter_daily(meter_id)[full]), pd.Series(self.line_daily[full])
            value = None if own.nunique() < 2 or lines.nunique() < 2 else own.rank().corr(lines.rank())
            self.rho[meter_id] = None if value is None or not np.isfinite(value) else float(value)
        self.driven_meters = [m for m, v in self.rho.items() if v is not None and v >= threshold]
        return self.rho

    def floor(self, meter_id: str, mask: np.ndarray) -> tuple[float, str]:
        if meter_id in self.minimum_kw:
            value, by = self.minimum_kw[meter_id]
            return value, f"现场必要功率 {value:g} kW（{by} 确认）"
        quantile = float(self.params.value("idle_floor_quantile", meter_id))
        power = self.grid.power_of(meter_id)[mask & self.grid.ok_of(meter_id)]
        value = _quantile(power, quantile) if len(power) else 0.0
        return value, f"底功率 {value:.2f} kW（本表{'不在运行档' if meter_id in self.grid.line_index else '全厂停'}时功率的 P{int(round(quantile * 100))}）"

    def favourable(self, meter_id: str, mask: np.ndarray, label: str, text: str) -> tuple[float, str, str] | None:
        if meter_id in self.minimum_kw:
            return None
        power = self.grid.power_of(meter_id)[mask & self.grid.ok_of(meter_id)]
        if not len(power):
            return None
        value = float(np.median(power))
        return value, f"{text} {value:.2f} kW（对本表有利的参照：假设这部分都必要，没有依据，只看结论随参照变不变；换成它以后不够大的筛为待定，S6）", label

    def _floor_candidate(
        self, lens: str, meter_id: str, part: str | None, title: str, selection: str,
        mask: np.ndarray, floor: tuple[float, str], favourable: tuple[float, str, str] | None = None,
    ) -> Candidate:
        power, mask, (value, text) = self.grid.power_of(meter_id), mask & self.grid.ok_of(meter_id), floor
        at_floor = _excess_cells(mask, power, value, self.h)
        at_zero = _excess_cells(mask, power, 0.0, self.h)
        hours, step = float(mask.sum()) * self.h, self.grid.power_step(meter_id)
        levels = [_lvl("零", "零（这些时段本可以不用电）", at_zero.sum()), _lvl("底功率", text, at_floor.sum())]
        if favourable is not None and favourable[0] > value:
            levels.append(_lvl(favourable[2], favourable[1], _excess_cells(mask, power, favourable[0], self.h).sum(), favourable=True))
        details: dict[str, Any] = {"hours": round(hours, 2), "floor_kw": _round(value, 3), "energy_kwh": round(float(at_zero.sum()), 2)}
        if step > 0:
            details |= {
                "power_step_kw": _round(step, 4),
                "resolution_kwh": _round(step * hours, 1),
                "resolution_note": "读数按固定步长走：底功率、中位和读数本身各可能差半步，超出不到“一步 × 时长”分不出是读数台阶还是真用电（S6）",
            }
        return self._cand(lens, meter_id, part, title, selection, levels, "底功率", at_floor, details=details, preferences=["P20", "P22"])

    # L1 ------------------------------------------------------------------------
    def no_demand(self) -> None:
        grid, examined = self.grid, self.blank()
        self.floors: dict[str, tuple[float, str]] = {}
        self.favourables: dict[str, tuple[float, str, str] | None] = {}
        self.idle: dict[str, np.ndarray] = {}
        for meter_id in self.lines:
            run, ok = grid.band_of(meter_id) == 2, grid.ok_of(meter_id)
            self.floors[meter_id] = self.floor(meter_id, ~run)
            self.favourables[meter_id] = self.favourable(meter_id, grid.band_of(meter_id) == 1, "待机档", "本线功率档 LOW 时功率的中位")
            # Outside production records only a plant stop (by power) counts.
            idle = ok & ~run & ((~grid.in_batch(meter_id) & ~grid.phase_of(meter_id, "OUTSIDE")) | grid.stop)
            self.idle[meter_id] = examined[grid.row(meter_id)] = idle
            self.add(self._floor_candidate("L1", meter_id, "between", "没登记批次、全厂没停时，本线不在运行档的用电", "生产记录覆盖期内本线没登记批次，全厂没停（按功率），本线不在运行档", idle & ~grid.stop, self.floors[meter_id], self.favourables[meter_id]))
            self.add(self._floor_candidate("L1", meter_id, "stop", "全厂停时本线的用电", "全厂停（按功率），本线不在运行档；含跨停产的登记批次", idle & grid.stop, self.floors[meter_id], self.favourables[meter_id]))
        for meter_id in self.driven_meters:
            mask = grid.stop & grid.ok_of(meter_id)
            if not mask.any():
                continue
            self.floors[meter_id] = self.floor(meter_id, grid.stop)
            self.favourables[meter_id] = self.favourable(meter_id, grid.stop, "停时中位", "本表全厂停时功率的中位")
            examined[grid.row(meter_id)] = mask
            self.add(self._floor_candidate("L1", meter_id, "stop", "全厂停时这块随生产的表的用电", "全厂停（按功率）", mask, self.floors[meter_id], self.favourables[meter_id]))
        self.examined["L1"] = examined
        self.notes["L1"] = {"stop_hours": round(float(grid.stop.sum()) * self.h, 2), "stop_days": daterange_text(sorted({grid.day_keys[day] for day in np.unique(grid.day[grid.stop])})), "driven_meters": self.driven_meters}

    # Own-plant shutdown precedent ----------------------------------------------
    def stop_precedent(self) -> None:
        grid, coverage_floor = self.grid, float(self.params.value("screen_min_coverage"))
        groups: dict[str, set[str]] = defaultdict(set)
        for row in self.batch_rows:
            groups[row["meter"]].add(row["group"])
        second: dict[str, np.ndarray] = {}
        lines: dict[str, dict[str, Any]] = {}
        for meter_id, idle in self.idle.items():
            half = np.zeros(grid.cells, dtype=bool)
            stretches = []
            for start, end in true_runs(idle):
                middle = start + (end - start) // 2
                half[middle:end] = True
                stretches.append((int(start), int(end), int(middle)))
            second[meter_id] = half
            energy, hours = grid.energy_of(meter_id), float(half.sum()) * self.h
            lines[meter_id] = {
                "settled_kw": _round(float(energy[half].sum()) / hours, 2) if hours > 0 else None,
                "stretches": len(stretches),
                "hours": round(float(idle.sum()) * self.h, 2),
                "second_half_hours": round(hours, 2),
                "coverage": round(grid.coverage(meter_id), 4),
                "longest": [
                    {
                        "from": pd.Timestamp(grid.time[s]).strftime("%Y-%m-%d %H:%M"),
                        "to": (pd.Timestamp(grid.time[e - 1]) + pd.Timedelta(hours=self.h)).strftime("%Y-%m-%d %H:%M"),
                        "hours": round((e - s) * self.h, 2),
                        "second_half_kw": _round(float(energy[m:e].sum()) / ((e - m) * self.h), 2),
                        "plant_stop_share": round(float(grid.stop[s:e].mean()), 2),
                    }
                    for s, e, m in sorted(stretches, key=lambda x: x[0] - x[1])[:5]
                ],
            }
        usable = {m for m, info in lines.items() if info["settled_kw"] is not None and info["coverage"] >= coverage_floor}
        references: dict[str, dict[str, Any]] = {}
        for meter_id in lines:
            others = sorted(usable - {meter_id})
            same = [other for other in others if groups.get(other, set()) & groups.get(meter_id, set())]
            peers = same or others
            if peers:
                references[meter_id] = {
                    "reference_kw": round(float(np.median([lines[other]["settled_kw"] for other in peers])), 2),
                    "basis": "做过同组产品的别的线" if same else "别的线（没有做过同组产品的线）",
                    "peers": peers,
                }
        for candidate in self.candidates:
            if candidate.lens != "L1" or candidate.meter not in references:
                continue
            ref = references[candidate.meter]
            cells = self._row_mask(candidate) & second[candidate.meter]
            excess = float(_excess_cells(cells, grid.power_of(candidate.meter), ref["reference_kw"], self.h).sum())
            names = "、".join(f"{other} {lines[other]['settled_kw']:g} kW" for other in ref["peers"])
            candidate.levels.append(
                _lvl(
                    PRECEDENT,
                    f"本厂先例 {ref['reference_kw']:g} kW：{ref['basis']}（{names}）停下来以后的平均功率的中位。每段连续空档只算后半段，前半段是清机、保温、降温；"
                    "本行也只比各段后半段。是本厂做到过的水平，不是工艺批准：机型、产品和保温要求是否相同、能不能照做，要现场确认（知识库 LOSS-IDLE：历史真实停机先例及其条件）",
                    excess,
                    precedent=True,
                )
            )
            candidate.details["precedent"] = {**ref, "this_line": {k: lines[candidate.meter][k] for k in ("settled_kw", "stretches", "hours", "second_half_hours")}, "row_second_half_hours": round(float(cells.sum()) * self.h, 2)}
        self.notes.setdefault("L1", {})["precedent"] = {
            "lines": lines,
            "references": references,
            "rule": "每段连续空档（本线不在运行档、没登记批次或全厂停）只算后半段，停下来以后的功率 = 这些后半段的电量 ÷ 时长；一条线的本厂先例取做过同组产品的别的线（没有就取别的线）的中位，表的数据覆盖率不到 P38 的线不当参照",
        }

    def _row_mask(self, candidate: Candidate) -> np.ndarray:
        return self.idle[candidate.meter] & (self.grid.stop if candidate.part == "stop" else ~self.grid.stop)

    # Day types -----------------------------------------------------------------
    def day_types(self) -> None:
        grid = self.grid
        cells = np.bincount(grid.day, minlength=len(grid.day_keys))
        stopped = np.bincount(grid.day, weights=grid.stop.astype(float), minlength=len(grid.day_keys))
        kind, whole = np.where(stopped >= cells, "all", np.where(stopped > 0, "part", "none")), cells >= grid.cells_per_day
        meters = {}
        for meter_id in grid.meters:
            ok = grid.ok_of(meter_id)
            if not ok.any():
                continue
            full, daily, power, entry = grid.full_days(meter_id), grid.meter_daily(meter_id), grid.power_of(meter_id), {}
            for key in DAY_TYPES:
                days = full & whole & (kind == key)
                if not days.any():
                    continue
                in_days = ok & days[grid.day]
                entry[key] = {
                    "days": int(days.sum()),
                    "median_kwh": _round(float(np.median(daily[days])), 1),
                    "min_kwh": _round(float(daily[days].min()), 1),
                    "stopped_kw": _round(float(power[in_days & grid.stop].mean()), 2) if (in_days & grid.stop).any() else None,
                    "producing_kw": _round(float(power[in_days & ~grid.stop].mean()), 2) if (in_days & ~grid.stop).any() else None,
                }
            meters[meter_id] = entry
        self.notes["day_types"] = {
            "rule": "按全厂停（按功率，P20）的时长分：全天停、部分时段停、没停；每块表只算数据完整的天，日电量取中位和最小，另给这类日子里全厂停和在产时的平均功率",
            "labels": DAY_TYPES,
            "days": {key: daterange_text([grid.day_keys[d] for d in np.flatnonzero(whole & (kind == key))]) for key in DAY_TYPES},
            "counts": {key: int((whole & (kind == key)).sum()) for key in DAY_TYPES},
            "meters": meters,
        }

    # Batches -------------------------------------------------------------------
    def batches(self) -> None:
        grid, coverage = self.grid, float(self.params.value("screen_min_coverage"))
        self.batch_rows: list[dict[str, Any]] = []
        for meter_id in self.lines:
            index = grid.batch[grid.line_index[meter_id]]
            run, processing, preparing, energy = grid.band_of(meter_id) == 2, grid.phase_of(meter_id, "PROCESSING"), grid.phase_of(meter_id, "PREPARING"), grid.energy_of(meter_id)
            for number in np.unique(index[index >= 0]):
                task_id = grid.task_ids[number]
                row = self.tasks.get(task_id)
                if row is None:
                    continue
                cells = index == number
                run_cells, prep_cells = cells & processing & run, cells & preparing
                self.batch_rows.append({
                    "task": task_id, "meter": meter_id, "group": row.get("group_key") or row.get("product") or "未写",
                    "quantity": row.get("quantity"), "usable": row.get("kwh_per_unit") is not None and (row.get("coverage") or 0) >= coverage and not row.get("shared_meter"),
                    "end": row.get("end"), "run_cells": run_cells, "prep_cells": prep_cells,
                    "run_kwh": float(energy[run_cells].sum()), "run_hours": float(run_cells.sum()) * self.h,
                    "prep_kwh": float(energy[prep_cells].sum()), "prep_hours": float(prep_cells.sum()) * self.h,
                })

    def _batch_lens(self, lens: str, key: str, cells_key: str) -> dict[tuple[str, str], dict[str, float]]:
        grid, (quantiles, default_q) = self.grid, self._quantiles("batch_reference_quantiles", "batch_default_quantile")
        examined, references, is_intensity = self.blank(), {}, lens == "L2a"
        for meter_id in self.lines:
            rows = [r for r in self.batch_rows if r["meter"] == meter_id and r["usable"] and r[key] > 0]
            cells, totals, fenced, group_details, batch_details, energy = np.zeros(grid.cells), {q: 0.0 for q in quantiles}, 0.0, [], [], grid.energy_of(meter_id)
            for group, members in sorted(_group_rows(rows, "group").items()):
                if len(members) < 2:
                    continue
                values = np.array([r[key] / r["quantity"] for r in members] if is_intensity else [r[key] for r in members])
                weights = np.array([r["quantity"] for r in members], dtype=float) if is_intensity else np.ones(len(members))
                refs = {q: _quantile(values, q) for q in quantiles}
                references[(meter_id, group)] = refs
                for q in quantiles:
                    totals[q] += float((np.clip(values - refs[q], 0, None) * weights).sum())
                k, _k_text = distinguish_k(self.params, len(values))
                edge = normal_edge(values, k)
                fenced += float((np.clip(values - edge, 0, None) * weights).sum())
                for value, weight, row in zip(values, weights, members, strict=True):
                    examined[grid.row(meter_id)] |= row[cells_key]
                    excess = max(0.0, (value - refs[default_q]) * weight)
                    _spread(cells, energy, row[cells_key], excess)
                    if excess > 0:
                        batch_details.append({"task": row["task"], "group": group, "end": row["end"], "value": _round(value, 5), "reference": _round(refs[default_q], 5), "excess_kwh": _round(excess, 1), "hours": _round(row["run_hours" if is_intensity else "prep_hours"], 2)})
                group_details.append({"group": group, "batches": len(members), **{level_label(q): _round(refs[q], 5) for q in quantiles}, NORMAL_EDGE: _round(edge, 5), "edge_k": _round(k, 3), "max": _round(float(values.max()), 5)})
            if not group_details:
                continue
            batch_details.sort(key=lambda entry: -(entry["excess_kwh"] or 0))
            unit, kind_word = ("kWh/单位数量", "单耗") if is_intensity else ("kWh/批", "准备段电量")
            fence_text = self._fence_text("每组按本组批数算，见 groups 的 edge_k")
            levels = [
                *(_lvl(level_label(q), f"同线同组批次{kind_word}的{level_label(q)}（{unit}，各组分别取）", totals[q]) for q in quantiles),
                _lvl(NORMAL_EDGE, f"同线同组批次{kind_word}的中位 + k × 稳健标准差（{unit}，各组分别取；k {fence_text}）：组内批次正常波动的上沿（对本表有利的参照：高出它的才超出正常波动；换成它以后不够大的筛为待定，S6）", fenced, favourable=True),
            ]
            self.add(self._cand(
                lens, meter_id, None,
                f"批次{'运行单耗' if is_intensity else '准备段电量'}高于同线同组参照",
                "本线批次的" + ("加工段运行档" if is_intensity else "准备段"),
                levels, level_label(default_q), cells,
                details={"groups": group_details, "batches_above": len(batch_details), "batches": sum(e["batches"] for e in group_details), "top_batches": batch_details[:10]},
                preferences=["P08", "P23", "P24", *self._fence_preferences(), "P38"],
            ))
        self.examined[lens] = examined
        return references

    def peers(self, references: dict[tuple[str, str], dict[str, float]]) -> None:
        grid, (quantiles, default_q) = self.grid, self._quantiles("batch_reference_quantiles", "batch_default_quantile", sort_all=True)
        coverage_floor, examined = float(self.params.value("screen_min_coverage")), self.blank()
        by_group: dict[str, list[str]] = defaultdict(list)
        for meter_id, group in references:
            by_group[group].append(meter_id)
        groups, left_out = 0, {}
        for group, meters in sorted(by_group.items()):
            status = self.group_status.get(group, "CANDIDATE")
            if len(meters) < 2 or status == "REJECTED":
                continue
            groups += 1
            for meter_id in sorted(meters):
                others = [o for o in meters if o != meter_id]
                for other in others:
                    if grid.coverage(other) < coverage_floor:
                        left_out[other] = round(grid.coverage(other), 4)
                others = [o for o in others if grid.coverage(o) >= coverage_floor]
                if not others:
                    continue
                rows = [r for r in self.batch_rows if r["meter"] == meter_id and r["group"] == group and r["usable"] and r["run_kwh"] > 0]
                quantity = sum(r["quantity"] for r in rows)
                best = {q: (min(references[(o, group)][q] for o in others), min(others, key=lambda o: references[(o, group)][q])) for q in quantiles}
                totals = {q: max(0.0, references[(meter_id, group)][q] - best[q][0]) * quantity for q in quantiles}
                cells, gap, energy = np.zeros(grid.cells), max(0.0, references[(meter_id, group)][default_q] - best[default_q][0]), grid.energy_of(meter_id)
                for row in rows:
                    examined[grid.row(meter_id)] |= row["run_cells"]
                    _spread(cells, energy, row["run_cells"], gap * row["quantity"])
                confirmed = status == "CONFIRMED"
                self.add(self._cand(
                    "L3", meter_id, group,
                    f"可比组 {group}：本线参照高于别线最好的参照", f"本线 {group} 批次的加工段运行档",
                    [_lvl(level_label(q), f"别线同组单耗的{level_label(q)}里最低的（{best[q][1]}）", totals[q]) for q in quantiles],
                    level_label(default_q), cells,
                    cid=f"L3-{handle_part(meter_id)}-{handle_part(group)}",
                    in_union=confirmed,
                    notes=[] if confirmed else ["可比组没人确认（A05 peer_group），只给方向，不进合计"],
                    details={"group": group, "comparable": status, "own_reference": _round(references[(meter_id, group)][default_q], 5), "best_other": best[default_q][1], "best_reference": _round(best[default_q][0], 5), "quantity": _round(quantity, 2), "batches": len(rows)},
                    preferences=["P08", "P23", "P24"],
                ))
        self.examined["L3"] = examined
        self.notes["L3"] = {"groups_on_several_lines": groups}
        if left_out:
            self.notes["L3"]["not_a_reference"] = {"meters": left_out, "why": f"数据覆盖率低于 P38（{coverage_floor:g}）的表不给别线当参照：参照一侧和观察一侧按同样的数据检查（知识库 4.3.1 计量对称性）"}

    # Days ----------------------------------------------------------------------
    def day_precedent(self) -> None:
        grid = self.grid
        window, neighbours, draws = int(self.params.value("day_window_days")), int(self.params.value("day_neighbours")), int(self.params.value("null_draws"))
        quantiles, default_q = self._quantiles("day_reference_quantiles", "day_default_quantile")
        examined, by_time = self.blank(), []
        for meter_id in self.others:
            full = np.flatnonzero(grid.full_days(meter_id))
            if len(full) < 3:
                continue
            flat = self._is_flat(full)
            if flat:
                by_time.append(meter_id)
            match = "时间最近" if flat else "产线日电量最接近"
            daily, energy = grid.meter_daily(meter_id), grid.energy_of(meter_id)
            table, cells, totals, days, centers, residuals = _clock_table(grid, energy), np.zeros(grid.cells), {q: 0.0 for q in quantiles}, [], [], []
            for day in full:
                near = full[np.abs(full - day) <= window]
                others = near[near != day]
                distance = np.abs(others - day) if flat else np.abs(self.line_daily[others] - self.line_daily[day])
                closest = others[np.argsort(distance, kind="stable")][: max(neighbours - 1, 0)]
                order = np.concatenate([[day], closest]).astype(int)
                center = float(np.median(daily[closest])) if len(closest) else float(daily[day])
                centers.append(center)
                residuals.append(float(daily[day]) - center)
                for q in quantiles:
                    totals[q] += max(0.0, daily[day] - _quantile(daily[order], q))
                excess = max(0.0, daily[day] - _quantile(daily[order], default_q))
                examined[grid.row(meter_id)] |= grid.day == day
                if excess > 0:
                    _spread_by_shape(cells, grid, energy, table, day, order, excess)
                    days.append((grid.day_keys[day], round(excess, 1)))
            days.sort(key=lambda entry: -entry[1])
            spread = np.asarray(residuals)
            med, sigma = _mad_sigma(spread)
            k, k_text = distinguish_k(self.params, len(full))
            edge = med + k * sigma
            fenced = float(np.clip(daily[full] - (np.asarray(centers) + edge), 0, None).sum())
            null = random_days_null(daily, full, window, neighbours, default_q, draws, seed_of(f"L2c-{meter_id}"))
            observed = float(cells.sum())
            levels = [
                *(_lvl(level_label(q), f"前后 {window} 天里{match}的 {neighbours} 天（含当天），本表日电量的{level_label(q)}", totals[q]) for q in quantiles),
                _lvl(NORMAL_EDGE, f"参照日（不含当天）日电量的中位，加上各天相对它的偏差的中位 + k × 稳健标准差（k {k_text}）：日间正常波动的上沿（对本表有利的参照：高出它的才超出正常波动；换成它以后不够大的筛为待定，S6）", fenced, favourable=True),
            ]
            self.add(self._cand(
                "L2c", meter_id, None,
                "日电量高于时间相近日子的参照" if flat else "日电量高于产线电量相近日子的参照", "本表数据完整的天",
                levels, level_label(default_q), cells,
                details={
                    "matched_on": "时间" if flat else "产线日电量", "days_above": len(days), "full_days": int(len(full)),
                    "normal_spread": {"median_kwh": _round(med, 1), "sigma_kwh": _round(sigma, 1), "k": _round(k, 3), "edge_kwh": _round(edge, 1)},
                    "top_days": days[:10],
                    "null": {
                        "what": f"同一窗口里随机挑参照日（这天加 {neighbours - 1} 个随机的天），按同一分位算的超出，抽 {draws} 次",
                        "draws": draws, "mean_kwh": _round(float(null.mean()), 1), "sd_kwh": _round(float(null.std()), 1),
                        "ratio": _round(observed / float(null.mean()), 3) if null.mean() > 0 else None,
                        "share_as_small": _round(float((null <= observed).mean()), 3),
                    },
                },
                preferences=["P25", "P26", "P27", "P28", *self._fence_preferences(), "P38", "P46", "P47"],
            ))
        self.examined["L2c"] = examined
        if by_time:
            self.notes["L2c"] = {"matched_by_time": by_time, "why": "产线日电量在这些表数据完整的天里没有差别（没有产线或产量不变），没有产量可配，参照日改取前后时间最近的天；这样比出来的是和前后几天比偏高的日子，从某天起一直在的损耗前后几天都有，比不出来"}

    def driver_residual(self) -> None:
        grid = self.grid
        share, min_days, window = float(self.params.value("residual_min_share")), int(self.params.value("residual_min_days")), int(self.params.value("day_window_days"))
        examined, fits = self.blank(), {}
        for meter_id in self.others:
            full = np.flatnonzero(grid.full_days(meter_id))
            if len(full) < min_days:
                continue
            daily = grid.meter_daily(meter_id)[full]
            if meter_id in self.driven_meters:
                slope, intercept = np.polyfit(self.line_daily[full], daily, 1)
                fit, fits[meter_id] = intercept + slope * self.line_daily[full], f"按产线日电量线性拟合：{intercept:.1f} + {slope:.4f} × 产线电量"
            else:
                span = int(self.params.value("residual_window_days"))
                fit = pd.Series(daily).rolling(span, center=True, min_periods=int(self.params.value("residual_window_min_days"))).median().to_numpy()
                fits[meter_id] = f"前后共 {span} 天的滚动中位（P57）"
            residual = daily - fit
            finite = np.isfinite(residual)
            if not finite.any():
                continue
            _center, sigma = _mad_sigma(residual[finite])
            median = float(np.median(daily))
            sigma_times, k_text = distinguish_k(self.params, int(finite.sum()))
            hit = finite & (residual > sigma_times * sigma) & (residual > share * median)
            cells, energy = np.zeros(grid.cells), grid.energy_of(meter_id)
            table, quiet, days = _clock_table(grid, energy), full[~hit], []
            for position, day in enumerate(full):
                examined[grid.row(meter_id)] |= grid.day == day
                if hit[position]:
                    _spread_by_shape(cells, grid, energy, table, day, quiet[np.abs(quiet - day) <= window], float(residual[position]))
                    days.append((grid.day_keys[day], round(float(residual[position]), 1)))
            self.add(self._cand(
                "L4", meter_id, None, "异常日：日电量高出拟合值很多", "本表数据完整的天",
                [_lvl("拟合值", fits[meter_id] + f"；残差超过 k 倍稳健标准差（k {k_text}）且超过日中位电量的 {share:g} 倍（P30）", cells.sum())],
                "拟合值", cells,
                details={"days": days, "sigma_kwh": _round(float(sigma), 1), "k": _round(sigma_times, 3), "median_day_kwh": _round(median, 1), "fit": fits[meter_id]},
                preferences=["P21", *self._fence_preferences(), "P30", "P55", "P56", "P57", "P58"],
            ))
        self.examined["L4"] = examined

    # Own history ---------------------------------------------------------------
    def _step_schedule(self, cells: np.ndarray, later: np.ndarray, ratio: float, minimum: int) -> dict[str, Any]:
        grid = self.grid
        stopped, hours = grid.stop & later, int(later.sum())
        time_share, stop_days = (float(stopped.sum()) / hours if hours else 0.0), len(np.unique(grid.day[stopped]))
        rise = float(cells[later].sum())
        rise_share = float(cells[stopped].sum()) / rise if rise > 0 else None
        what = (
            "抬升的电量（默认档）落在全厂停时段（按功率，P20）的占比，和台阶之后全厂停时段占全部时段的比例比："
            f"低于后者 × P52（{ratio:g}）记为避开（像按作息开机或加量），不低于记为不避开（加在没人用的时候，像忘关或泄漏）；"
            f"全厂停要在台阶之后至少 P48（{minimum} 天）里出现才算日常作息，否则判断不了。"
            "只描述数据，不判原因。宿舍这类夜里有人用的地方、24 小时运行的设备，开机也不避开"
        )
        entry: dict[str, Any] = {"rise_in_stop_share": None if rise_share is None else round(rise_share, 3), "stop_time_share": round(time_share, 3), "stop_days": stop_days, "ratio": ratio, "what": what}
        if time_share <= 0 or rise_share is None:
            return {**entry, "avoids_stop": None, "text": "判断不了：台阶之后没有全厂停的时段（按功率判，要有产线表），或抬升的电量为 0"}
        if stop_days < minimum:
            return {**entry, "avoids_stop": None, "text": f"判断不了：台阶之后全厂停（按功率）只出现在 {stop_days} 天，不到 P48（{minimum} 天），不是日常作息"}
        avoids = rise_share < ratio * time_share
        return {**entry, "avoids_stop": avoids, "text": f"抬升{'避开' if avoids else '不避开'}全厂停的时段：抬升的电量 {rise_share:.0%} 落在全厂停的时段，这段时间全厂停占 {time_share:.0%}"}

    def _step_revert(self, meter_id: str, series: np.ndarray, full: np.ndarray, daily: np.ndarray, split: int, minimum: int, alpha: float, draws: int) -> dict[str, Any]:
        what = (
            f"台阶之后的天里，用同样的方法找向下的台阶（整周打乱 {draws} 次，比例不超过 P46 才算）；之后不到两倍 P48（{2 * minimum} 天）判断不了。"
            "回落的日子按同一星期几、同一钟点的偏差找（和找台阶用的一样）；还剩多少按电量写：台阶前、台阶后到回落前、回落后各段的日均。"
            "没回落既不支持也不反对季节性：多数现场的数据看不到季节结束"
        )
        after, days = series[split:], full[split:]
        n = len(after)
        if n < 2 * minimum:
            return {"found": None, "days_after": n, "text": f"之后只有 {n} 天，不到两倍 P48，判断不了有没有回落", "what": what}
        drops = upward_shift(-after, minimum)
        best = int(np.argmax(drops))
        back = minimum + best
        null = week_block_null(-after, (days - days[0]) // 7, minimum, draws, seed_of(f"L7-back-{meter_id}"))
        chance = round(float((null >= drops[best]).mean()), 3)
        if drops[best] <= 0 or chance > alpha:
            return {"found": False, "days_after": n, "share_as_large_shuffled": chance, "text": f"之后 {n} 天没回落", "what": what}
        peak = float(after[:back].mean())
        rise, fall = peak - float(series[:split].mean()), peak - float(after[back:].mean())
        date = self.grid.day_keys[days[back]]
        low, high, now = (float(part.mean()) for part in (daily[:split], daily[split : split + back], daily[split + back :]))
        gone = round((high - now) / (high - low), 3) if high > low else None
        text = f"{date} 起比台阶后低：日均台阶前 {low:.0f}、台阶后 {high:.0f}、这天以后 {now:.0f} kWh"
        if gone is not None:
            text += f"，抬升的 {gone:.0%} 退了，还比台阶前高 {now - low:.0f} kWh/天" if now > low else "，已退到台阶前或更低"
        return {
            "found": True, "date": date, "days_after": n, "share_as_large_shuffled": chance,
            "share_of_rise": round(fall / rise, 3) if rise > 0 else None,
            "before_kwh_per_day": _round(low, 1), "raised_kwh_per_day": _round(high, 1),
            "after_back_kwh_per_day": _round(now, 1), "share_of_rise_kwh": gone, "text": text, "what": what,
        }

    def own_step(self) -> None:
        grid = self.grid
        alpha, draws, minimum, ratio = float(self.params.value("reference_significance")), int(self.params.value("null_draws")), int(self.params.value("probe_min_days")), float(self.params.value("step_stop_ratio"))
        examined, hour, weekday_of_day = self.blank(), (grid.minute // 60).astype(int), self._weekday_of_day()
        looked: dict[str, dict[str, Any]] = {}
        made: list[Candidate] = []
        for meter_id in self.others:
            full = np.flatnonzero(grid.full_days(meter_id))
            if len(full) < 2 * minimum:
                continue
            flat = self._is_flat(full)
            if not flat and meter_id in self.driven_meters:
                continue
            ok, power, energy = grid.ok_of(meter_id), grid.power_of(meter_id), grid.energy_of(meter_id)
            position = np.full(len(grid.day_keys), -1)
            position[full] = np.arange(len(full))
            use = ok & (position[grid.day] >= 0)
            examined[grid.row(meter_id)] |= use
            key = position[grid.day[use]] * 24 + hour[use]
            counts, sums = np.bincount(key, minlength=len(full) * 24), np.bincount(key, weights=power[use], minlength=len(full) * 24)
            profile = np.where(counts > 0, sums / np.maximum(counts, 1), np.nan).reshape(len(full), 24)
            weekday, center, sigma = weekday_of_day[full], np.full((8, 24), np.nan), np.full((8, 24), np.nan)
            with warnings.catch_warnings():
                warnings.simplefilter("ignore", RuntimeWarning)
                for dow in np.unique(weekday):
                    rows = profile[weekday == dow]
                    center[dow] = np.nanmedian(rows, axis=0)
                    if len(rows) >= 2:
                        sigma[dow] = _week_to_week_sigma(rows)
                floor = max(grid.power_step(meter_id), 1e-3 * float(np.nanpercentile(power[ok], 95)), 1e-9)
                sigma = np.where(np.isfinite(sigma), np.maximum(sigma, floor), floor)
                series = np.nan_to_num(np.nanmean(np.clip((profile - center[weekday]) / sigma[weekday], -10.0, 10.0), axis=1))
            shifts = upward_shift(series, minimum)
            best = int(np.argmax(shifts))
            split = minimum + best
            date = grid.day_keys[full[split]]
            null = week_block_null(series, (full - full[0]) // 7, minimum, draws, seed_of(f"L7-{meter_id}"))
            chance = round(float((null >= shifts[best]).mean()), 3)
            looked[meter_id] = {"why": "没有产量可配" if flat else "不随生产（P21）", "date": date, "rose": bool(shifts[best] > 0), "share_as_large_shuffled": chance}
            if shifts[best] <= 0 or chance > alpha:
                continue
            days = full.astype(float)
            step_sse = float(((series[:split] - series[:split].mean()) ** 2).sum() + ((series[split:] - series[split:].mean()) ** 2).sum())
            line_sse = _sse(np.column_stack([np.ones(len(days)), days]), series)
            bend_sse = _sse(np.column_stack([np.ones(len(days)), days, np.clip(days - days[split], 0, None)]), series)
            k, k_text = distinguish_k(self.params, 24 * len(np.unique(weekday)))
            medians, apart = np.zeros((8, 24)), np.zeros((8, 24))
            with warnings.catch_warnings():
                warnings.simplefilter("ignore", RuntimeWarning)
                for dow in np.unique(weekday):
                    before, after = profile[:split][weekday[:split] == dow], profile[split:][weekday[split:] == dow]
                    if not len(before) or not len(after):
                        continue
                    medians[dow] = np.nan_to_num(np.clip(np.nanmedian(after, axis=0) - np.nanmedian(before, axis=0), 0, None))
                    level = np.maximum(np.nanpercentile(before, 75, axis=0), np.nanmedian(before, axis=0) + k * sigma[dow])
                    apart[dow] = np.nan_to_num(np.clip(np.nanpercentile(after, 25, axis=0) - level, 0, None))
            later, cells = use & (position[grid.day] >= split), np.zeros(grid.cells)
            raised = np.where(apart > 0, medians, 0.0)
            wd_l, hr_l, e_l = grid.weekday[later], hour[later], energy[later]
            cells[later] = np.minimum(raised[wd_l, hr_l] * grid.step_h, e_l)
            by_medians = float(np.minimum(medians[wd_l, hr_l] * grid.step_h, e_l).sum())
            beyond = float(np.minimum(apart[wd_l, hr_l] * grid.step_h, e_l).sum())
            daily = grid.meter_daily(meter_id)[full]
            candidate = self._cand(
                "L7", meter_id, None, f"从 {date} 起比之前同时段用电高", f"本表数据完整的天，{date} 及以后",
                [
                    _lvl("台阶前同时段中位", f"{date} 前后同一星期几、同一钟点的功率中位之差，所有时段；高出的部分乘时长（时段里时开时停的表，中位会来回跳，偏大）", by_medians),
                    _lvl("明显抬高的时段", f"只算明显抬高的时段（{date} 之后的下四分位高出之前的上四分位、也高出之前中位 + k × 标准差，k {k_text}），按前后中位之差乘时长", cells.sum()),
                    _lvl("抬高时段超出正常波动的部分", f"同样这些时段，只算 {date} 之后的下四分位高出之前上四分位和之前中位 + k × 标准差（同一时段相邻两周之差估的，去掉最大的一个；k 同上）的部分（对本表有利的参照：不够大的筛为待定，S6）", beyond, favourable=True),
                ],
                "明显抬高的时段", cells,
                details={
                    "date": date, "days_before": split, "days_after": int(len(full) - split),
                    "before_kwh_per_day": _round(float(daily[:split].mean()), 1), "after_kwh_per_day": _round(float(daily[split:].mean()), 1),
                    "null": {"what": f"把整周打乱顺序（每周自己的星期规律不变），再找最大的向上台阶，抽 {draws} 次；比例是得到同样大或更大台阶的次数占比", "draws": draws, "share_as_small": chance},
                    "drift": {"line_fits_as_well": min(line_sse, bend_sse) <= step_sse, "step_sse": _round(step_sse, 3), "line_sse": _round(line_sse, 3), "bend_sse": _round(bend_sse, 3), "what": "按时段标准化后的逐日偏差，分别用台阶、一条直线、在同一天往上拐的折线（不跳）拟合的残差平方和；直线或折线不比台阶差时更像慢慢变化（季节、天气、负荷渐变）"},
                    "schedule": self._step_schedule(cells, later, ratio, minimum),
                    "revert": self._step_revert(meter_id, series, full, daily, split, minimum, alpha, draws),
                },
                preferences=["P21", *self._fence_preferences(), "P46", "P47", "P48", "P52"],
            )
            self.add(candidate)
            made.append(candidate)
        for candidate in made:
            day = np.datetime64(candidate.details["date"])
            near = [
                {"meter": other, "name": grid.names.get(other, ""), "date": entry["date"], "share_as_large_shuffled": entry["share_as_large_shuffled"]}
                for other, entry in looked.items()
                if other != candidate.meter and entry["rose"] and abs(int((np.datetime64(entry["date"]) - day).astype("timedelta64[D]").astype(int))) <= minimum
            ]
            candidate.details["together"] = {"meters": near, "window_days": minimum, "what": f"本视角看过的其他表里，最大向上台阶的日期在本行台阶前后 P48（{minimum} 天）以内的；不论显著不显著都列出（比例是整周打乱后出现同样大台阶的占比），只作提示，不下结论"}
        self.examined["L7"] = examined
        if looked:
            self.notes["L7"] = {"looked_at": looked, "why": "这些表没有产量可配，或不随生产（和产线日电量的秩相关低于 P21）：程序找本表从某天起比之前同时段高的台阶；整周打乱后出现同样大台阶的比例不超过 P46 才列出来"}

    # Features (KB steps 1 and 2) -----------------------------------------------
    def _daily_cells(self, meter_id: str, series: feature_records.Series, per_sample: list[float], start: int) -> np.ndarray:
        grid = self.grid
        window, neighbours, energy = int(self.params.value("day_window_days")), int(self.params.value("day_neighbours")), grid.energy_of(meter_id)
        table, days = _clock_table(grid, energy), np.asarray(series.samples, dtype=int)
        inside = np.zeros(len(days), dtype=bool)
        inside[start : start + len(per_sample)] = True
        outside, cells = days[~inside], np.zeros(grid.cells)
        for offset, amount in enumerate(per_sample):
            if amount <= 0:
                continue
            day = int(days[start + offset])
            peers = outside[np.abs(outside - day) <= window]
            if not len(peers):
                peers = outside[np.argsort(np.abs(outside - day), kind="stable")[:neighbours]]
            _spread_by_shape(cells, grid, energy, table, day, peers, float(amount))
        return cells

    def _batch_cells(self, meter_id: str, series: feature_records.Series, per_sample: list[float], start: int) -> np.ndarray:
        energy, cells = self.grid.energy_of(meter_id), np.zeros(self.grid.cells)
        for offset, amount in enumerate(per_sample):
            _spread(cells, energy, series.samples[start + offset]["run_cells"], float(amount))
        return cells

    def _feature_row(self, series: feature_records.Series, record: dict[str, Any], cells: np.ndarray, draws: int, number: int) -> Candidate:
        short = {"raw": "本表日电量", "residual": "去掉产量影响后的日电量", "batch": "批次运行单耗（÷ 同线同组中位）"}[series.kind]
        drift = record["feature"] == "1.4.2"
        if drift:
            title, default = f"{record['feature_name']}：{short}按时间升高", "数据期开头的水平"
            levels = [
                _lvl(default, f"{short}对时间拟合的直线在数据期第一天的值（{record['first']}）：之后高出它的部分", record["excess_kwh"], raw=True),
                _lvl("超出可识别斜率的部分", "斜率减去本序列的噪声能给出的斜率（1 − P46 分位）再算：只算分得出的那部分升高（对本表有利的参照：换成它以后不够大的筛为待定，S6）", record["excess_beyond_kwh"], raw=True, favourable=True),
            ]
            fits = {"line_fits_as_well": not record["step_fits_better"], "what": "同一序列分别用一条直线和一个台阶（从某天起一个新水平）拟合的残差平方和；直线不比台阶差时更像慢慢变化，要现场或外部数据确认（S13）"}
        else:
            title, default = f"{record['feature_name']}：{record['first']} 到 {record['last']}，{short}比其余时段高", "段外中位"
            levels = [
                _lvl(default, f"同一序列在这段以外的中位（{record['reference']:g} {record['unit']}）：段内高出它的部分", record["excess_kwh"], raw=True),
                _lvl("段外上四分位", "同一序列在这段以外的上四分位：段内高出它的部分（对本表有利的参照：换成它以后不够大的筛为待定，S6）", record["excess_upper_kwh"], raw=True, favourable=True),
            ]
            fits = {"line_fits_as_well": record["line_fits_as_well"], "what": "同一序列分别用“这段一个水平、其余一个水平”和一条直线拟合的残差平方和；直线不比它差时更像慢慢变化，要现场或外部数据确认（S13）"}
        selection = f"本线可用批次的加工段运行档，{record['first']} 到 {record['last']}" if series.kind == "batch" else f"本表数据完整的天，{record['first']} 到 {record['last']}"
        use_error = bool(self.params.value("distinguish_by_error"))
        details: dict[str, Any] = {
            "feature": record["feature"], "feature_name": record["feature_name"], "record_kind": record["kind"],
            "series": series.kind, "series_text": feature_records.SERIES_TEXT[series.kind],
            "record": feature_records.compact(record), "background": feature_records.BACKGROUND[record["feature"]],
            "kb_record": feature_records.FEATURES[record["feature"]][1],
            **({"identifiable_kwh": record["identifiable_kwh"], "identifiable_note": "可识别误差：按本序列自己的噪声造的序列里，同样长的一段（漂移是同样的斜率）能高出的量（1 − P46 分位），换算成电量；超出不到它时分不出是不是本表自己的波动，筛为待定（S6，P53）。时段越长，它越小"} if use_error else {}),
            "null": {"what": f"按本序列去掉这个形状后的噪声（每周共有的一部分加每个样本自己的一部分）造 {draws} 组序列，同样找最高的一段（漂移是最陡的斜率）、同样按周噪声比；比例是得到同样大或更大的占比", "draws": draws, "share_as_small": record["share_as_large_in_noise"]},
            "drift": fits,
        }
        return self._cand(
            "L8", series.meter, f"{series.kind}-{'drift' if drift else number}", title, selection, levels, default, cells,
            details=details,
            preferences=[*(["P21"] if series.kind == "residual" else []), "P46", "P47", "P49" if series.kind == "batch" else "P48", *(["P53"] if use_error else [])],
        )

    def _record_feature(self, series: feature_records.Series, record: dict[str, Any], lay: Any, draws: int, number: int, start: int, why: str | None) -> dict[str, Any]:
        if why is None:
            candidate = self._feature_row(series, record, lay(series.meter, series, record["per_sample_kwh"], start), draws, number)
            self.add(candidate)
            record["row"] = candidate.id
        else:
            record["row"], record["why_no_row"] = None, why
        return feature_records.compact(record)

    def _series_features(self, series: feature_records.Series, entry: dict[str, Any], alpha: float, draws: int) -> None:
        seed = seed_of(f"L8-{series.meter}-{series.kind}")
        found, down = feature_records.segments(series, draws, alpha, seed)
        drift = feature_records.drift(series, draws, seed + 104729)
        has_l7 = any(c.lens == "L7" and c.meter == series.meter for c in self.candidates)
        lay = self._batch_cells if series.kind == "batch" else self._daily_cells
        drift_entry = None if drift is None else feature_records.drift_record(series, drift, alpha)
        drift_row = drift_entry is not None and drift_entry["stands_out"] and (not drift_entry["step_fits_better"] or not any(w["stands_out"] for w in found))
        records: list[dict[str, Any]] = []
        for number, window in enumerate(found, start=1):
            rec = feature_records.window_record(series, window, alpha, number)
            why = (
                "分不出：本序列的噪声给出同样高一段的比例超过 P46" if not rec["stands_out"]
                else "从某天起抬高的台阶，在原始序列上由 L7（按星期×钟点）看：本表已有 L7 的行" if series.kind == "raw" and rec["feature"] == "1.2.2" and rec["end_index"] >= rec["of"] and has_l7
                else "一条直线拟合得和它一样好：算作缓慢漂移，见漂移那条" if drift_row and rec["line_fits_as_well"]
                else None
            )
            records.append(self._record_feature(series, rec, lay, draws, number, rec["start_index"], why))
        if drift_entry is not None:
            why = None if drift_row else ("分不出：本序列的噪声给出同样陡斜率的比例超过 P46，或在下降" if not drift_entry["stands_out"] else "一个台阶（从某天起一个新水平）拟合得比直线好：算作台阶或平台期，见那几条")
            records.append(self._record_feature(series, drift_entry, lay, draws, 0, 0, why))
        entry.update({"records": records, "lower": feature_records.down_record(series, down, alpha), "cells": {code: "算了" for code in feature_records.FEATURES}})

    def _feature_entry(self, meter_id: str, role: str, kind: str, samples: int) -> dict[str, Any]:
        return {"meter": meter_id, "name": self.grid.names.get(meter_id, ""), "role": role, "series": kind, "samples": samples, "unit": feature_records.UNITS[kind], "environment": _environment_cell()}

    def feature_shapes(self) -> None:
        grid = self.grid
        alpha, draws = float(self.params.value("reference_significance")), int(self.params.value("null_draws"))
        days_min, batches_min = int(self.params.value("probe_min_days")), int(self.params.value("probe_min_batches"))
        examined, objects = self.blank(), []
        self.weekday_of_day = self._weekday_of_day()
        for meter_id in self.others:
            full = np.flatnonzero(grid.full_days(meter_id))
            flat = self._is_flat(full)
            driven = meter_id in self.driven_meters and not flat
            kind = "residual" if driven else "raw"
            entry = self._feature_entry(meter_id, "随生产（P21）" if driven else ("没有产量可配" if flat else "不随生产（P21）"), kind, int(len(full)))
            weeks = len(np.unique((full - full[0]) // 7)) if len(full) else 0
            if len(full) < 2 * days_min or weeks < 3:
                why = f"数据不够：数据完整的天只有 {len(full)} 天，不到两倍 P48（{2 * days_min} 天）" if len(full) < 2 * days_min else f"数据不够：只有 {weeks} 周，形状的两段各占掉一个水平以后估不出一周的噪声（至少 3 周）"
                entry["cells"] = {code: why for code in feature_records.FEATURES}
                objects.append(entry)
                continue
            daily = grid.meter_daily(meter_id)[full].astype(float)
            if driven:
                slope, intercept = np.polyfit(self.line_daily[full], daily, 1)
                values = daily - (intercept + slope * self.line_daily[full])
                entry["fit"] = f"{intercept:.1f} + {slope:.4f} × 产线日电量（按数据完整的天线性拟合，和 L4 一样）"
            else:
                values = daily
            values, offsets = feature_records.weekday_adjusted(values, self.weekday_of_day[full])
            entry["weekday_offsets"] = {WEEKDAY_NAMES[d]: round(v, 1) for d, v in sorted(offsets.items())}
            series = feature_records.Series(meter_id, kind, values, (full - full[0]) // 7, [grid.day_keys[d] for d in full], np.ones(len(full)), (full - full[0]).astype(float), days_min, [int(d) for d in full])
            examined[grid.row(meter_id)] |= np.isin(grid.day, full) & grid.ok_of(meter_id)
            self._series_features(series, entry, alpha, draws)
            objects.append(entry)
        for meter_id in self.lines:
            rows = [r for r in self.batch_rows if r["meter"] == meter_id and r["usable"] and r["run_kwh"] > 0 and (r["quantity"] or 0) > 0]
            medians = {g: float(np.median([r["run_kwh"] / r["quantity"] for r in m])) for g, m in _group_rows(rows, "group").items() if len(m) >= 2}
            rows = sorted((r for r in rows if r["group"] in medians and medians[r["group"]] > 0 and r["run_cells"].any()), key=lambda r: int(np.flatnonzero(r["run_cells"])[0]))
            entry = self._feature_entry(meter_id, "产线", "batch", len(rows))
            first_day = np.array([int(grid.day[np.flatnonzero(r["run_cells"])[0]]) for r in rows])
            weeks = len(np.unique((first_day - first_day[0]) // 7)) if len(rows) else 0
            if len(rows) < 2 * batches_min or weeks < 3:
                why = f"数据不够：可用批次（同组至少 2 批）只有 {len(rows)} 批，不到两倍 P49（{2 * batches_min} 批）" if len(rows) < 2 * batches_min else f"数据不够：可用批次只落在 {weeks} 周里，形状的两段各占掉一个水平以后估不出一周的噪声（至少 3 周）"
                entry["cells"] = {code: why for code in feature_records.FEATURES}
                objects.append(entry)
                continue
            series = feature_records.Series(
                meter_id, "batch",
                np.array([r["run_kwh"] / r["quantity"] / medians[r["group"]] for r in rows]),
                (first_day - first_day[0]) // 7,
                [f"{grid.day_keys[d]}（{r['task']}）" for d, r in zip(first_day, rows, strict=True)],
                np.array([medians[r["group"]] * r["quantity"] for r in rows]),
                (first_day - first_day[0]).astype(float), batches_min, rows,
            )
            for row in rows:
                examined[grid.row(meter_id)] |= row["run_cells"]
            self._series_features(series, entry, alpha, draws)
            objects.append(entry)
        self.examined["L8"] = examined
        self.notes["features"] = {
            "what": "知识库第 1、2 步的特征档案：每个对象在适用的序列上算负荷台阶（1.2.2）、负荷平台期（1.2.3）、缓慢漂移（1.4.2），只算不判；分得出的成为 L8 的差额，分不出的也记下。别的运行特征由其他视角看，见 elsewhere",
            "features": {code: {"name": name, "record": text, "background": feature_records.BACKGROUND[code]} for code, (name, text) in feature_records.FEATURES.items()},
            "series": feature_records.SERIES_TEXT,
            "method": {kind: feature_records.method_text(feature_records.Series("", kind, np.zeros(0), np.zeros(0), [], np.zeros(0), np.zeros(0), batches_min if kind == "batch" else days_min), draws, alpha) for kind in ("residual", "batch", "raw")},
            "elsewhere": {code: {"name": name, "where": where} for code, (name, where) in feature_records.ELSEWHERE.items()},
            "environment": _environment_cell(),
            "objects": objects,
        }

    # Shapes and money ----------------------------------------------------------
    def in_batch_stops(self) -> None:
        grid, examined = self.grid, self.blank()
        for meter_id in self.lines:
            processing = grid.phase_of(meter_id, "PROCESSING")
            examined[grid.row(meter_id)] = processing & grid.ok_of(meter_id)
            mask = processing & (grid.band_of(meter_id) != 2) & ~grid.stop
            self.add(self._floor_candidate("L5", meter_id, None, "加工窗口里本线停着、全厂仍在产的用电", "本线加工段，不在运行档，全厂没停（按功率）", mask, self.floors[meter_id], self.favourables.get(meter_id)))
        self.examined["L5"] = examined

    def tariff(self) -> None:
        grid = self.grid
        if not grid.tariff_names:
            return
        examined, dear = self.blank(), np.isfinite(grid.price) & np.isfinite(grid.reference_price) & (grid.price > grid.reference_price)
        for meter_id in self.lines:
            processing = grid.phase_of(meter_id, "PROCESSING") & grid.ok_of(meter_id)
            examined[grid.row(meter_id)] = processing
            mask = processing & dear
            cells = np.where(mask, grid.energy_of(meter_id), 0.0)
            money = float((cells * np.nan_to_num(grid.price - grid.reference_price)).sum())
            names = sorted({grid.tariff_names[c] for c in np.unique(grid.tariff[mask]) if c >= 0})
            self.add(self._cand(
                "L6", meter_id, None, "加工落在高价时段：多付的电费（上限）",
                "本线加工段，电价高于中间档的时段（" + ("、".join(names) or "电价表里没有这样的时段") + "）",
                [_lvl("中间档电价", "按时长加权的中位电价；钱是上限，挪不挪要看排产约束", cells.sum())],
                "中间档电价", cells, in_union=False, money=money,
                notes=["只是上限：能不能挪到低价时段要看交货、换线等排产约束"],
                details={"periods": names, "currency": grid.currency},
            ))
        self.examined["L6"] = examined

    def unregistered_run(self) -> None:
        grid = self.grid
        for meter_id in self.lines:
            mask = (grid.phase_of(meter_id, "BETWEEN") | grid.phase_of(meter_id, "OUTSIDE")) & (grid.band_of(meter_id) == 2) & grid.ok_of(meter_id)
            cells = np.where(mask, grid.energy_of(meter_id), 0.0)
            days = sorted({grid.day_keys[d] for d in np.unique(grid.day[mask])})
            self.add(self._cand(
                "D1", meter_id, None, "没登记批次、本线却在运行档", "本线批次之外，运行档",
                [_lvl("零", "零：没登记批次就不该到运行档（可能是漏登、试机或登记时间不准）", cells.sum())],
                "零", cells, in_union=False,
                notes=["数据问题，不是损耗：生产记录和电表对不上"],
                details={"hours": round(float(mask.sum()) * self.h, 2), "days": daterange_text(days)},
            ))

    def suspected_totals(self) -> None:
        grid = self.grid
        if len(grid.meters) < 3 or self.params.entry("meters_independent").basis != "ASSUMED":
            return
        corr_line, under_line, min_n = float(self.params.value("caliber_pair_correlation")), float(self.params.value("caliber_pair_under")), int(self.params.value("total_pair_min_intervals"))
        found = {}
        for meter_id in grid.meters:
            others = [o for o in grid.meters if o != meter_id]
            common = grid.ok_of(meter_id) & np.logical_and.reduce([grid.ok_of(o) for o in others])
            if common.sum() < min_n:
                continue
            own, rest = grid.power_of(meter_id)[common], grid.power[[grid.row(o) for o in others]][:, common].sum(axis=0)
            if own.std() == 0 or rest.std() == 0:
                continue
            correlation = float(np.corrcoef(own, rest)[0, 1])
            under = float(np.mean(rest <= own * 1.02 + 0.01 * float(np.percentile(own, 95))))
            if correlation >= corr_line and under >= under_line:
                found[meter_id] = {"correlation": round(correlation, 3), "share_rest_under": round(under, 3), "rest_over_meter": _round(float(rest.sum() / own.sum()), 3) if own.sum() > 0 else None}
        for candidate in self.candidates:
            if candidate.meter in found:
                info = found[candidate.meter]
                candidate.details["suspected_total"] = info
                candidate.notes.append(f"疑似总表：本表和其余各表之和同步（相关 {info['correlation']}），其余之和 {info['share_rest_under']:.0%} 的时间不超过本表；表之间的上下级没人确认（P06），本行可能和分表上的行重复，合计时要现场核实")
        if found:
            self.notes["suspected_total"] = found


def run_lenses(grid: Grid, foundation: Foundation, params: ParameterSet, confirmations: list[Any]) -> LensRun:
    lenses = _Lenses(grid, foundation, params, confirmations)
    driven = lenses.driven()
    lenses.no_demand()
    lenses.batches()
    lenses.stop_precedent()
    lenses.day_types()
    references = lenses._batch_lens("L2a", "run_kwh", "run_cells")
    lenses._batch_lens("L2b", "prep_kwh", "prep_cells")
    lenses.peers(references)
    lenses.day_precedent()
    lenses.driver_residual()
    lenses.own_step()
    lenses.feature_shapes()
    lenses.in_batch_stops()
    lenses.tariff()
    lenses.unregistered_run()
    lenses.suspected_totals()
    batches = [{k: v for k, v in row.items() if not k.endswith("_cells")} for row in lenses.batch_rows]
    return LensRun(lenses.candidates, lenses.examined, lenses.notes, driven, batches)


def save_lenses(directory: Path, run: LensRun) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    arrays = {f"c:{c.id}": c.cells.astype(np.float32) for c in run.candidates} | {f"e:{lens}": mask for lens, mask in run.examined.items()}
    np.savez_compressed(directory / LENS_ARRAYS, **arrays)
    write_json(directory / LENS_FILE, {"candidates": [c.as_dict() for c in run.candidates], "notes": run.notes, "driven": run.driven, "batches": run.batches, "lenses": {lens: {"name": name, "reference": text} for lens, (name, text) in LENSES.items()}})


def load_lenses(directory: Path) -> LensRun:
    data, arrays = read_json(directory / LENS_FILE), np.load(directory / LENS_ARRAYS, allow_pickle=False)
    candidates = [Candidate.from_dict(entry, arrays[f"c:{entry['id']}"].astype(float)) for entry in data["candidates"]]
    examined = {name[2:]: arrays[name].astype(bool) for name in arrays.files if name.startswith("e:")}
    return LensRun(candidates, examined, data["notes"], data["driven"], data.get("batches", []))


__all__ = ["ANALYSIS_DIR", "DAY_TYPES", "GENERIC", "LENSES", "NOT_IN_UNION", "PRECEDENT", "Candidate", "LensRun", "level_label", "load_lenses", "run_lenses", "save_lenses"]
