"""The model's own calculations (2026-12-02): a short chain of generic operators that the program checks, runs and reads back.

The person said on 12-02 that the calculations the expert made, and our
lenses and tests do not, are exactly why a model is brought in to search.
The model may propose interesting items; a person excludes and chooses.

So the investigator gets the generic operators of the knowledge base
(appendix A: time windows, shifting, grouping, the time-of-use cost,
quantiles, aligned differences, ratios, the ordered split of a product's
difference, constraint margins…) and writes a chain of them as data.  The
program checks the chain before running it.  A chain it cannot run is
answered with diagnostics that name the step, the port or the parameter
and what was expected (as GenDAG §3.4 does, arXiv 2611.36311v1).  A chain
that passes runs on the run's frozen data and comes back as a receipt
like the other tools' receipts.

No code of the model runs: the operators are the program's, and the
chain is data (the 10-20 rule: borrow primitives, not model-written
scripts).  The operators keep the knowledge base's numbers (OP004,
OP006, …) so the model can match them to the knowledge base, but none of
them carries a site's object, value or threshold: every parameter comes
from the chain, and the chain says where it took it from.

Four kinds of value flow along a chain:

- series: energy per meter per grid cell (kWh), maybe tagged with an entity
  (a batch, a window) and shifted in time;
- windows: half-open time intervals with an entity and its fields;
- table: rows of keys and numbers;
- (a single number is a table of one row).
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any, Callable, Literal

import numpy as np
import pandas as pd
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from manyselves.kernel.contracts.decoding import read_json_text

from .grid import When

MAX_STEPS = 24  # GenDAG caps a plan at 15 nodes; raised to 24 for more complex chains
MAX_SHOW = 8
SHOW_ROWS = 60  # rows of one shown step a receipt carries
MAX_METERS = 12
MAX_OFFSETS = 12
MAX_WINDOWS = 5000
FREE_REJECTIONS = 3  # chains the check sends back without counting a call, per question (GenDAG lets the planner repair twice)
STEP_ID = re.compile(r"^s\d{1,2}$")

Kind = Literal["series", "windows", "table"]
KIND_TEXT = {"series": "逐表逐时段电量（series）", "windows": "时间窗（windows）", "table": "表（table）"}


class ComputeError(ValueError):
    """A chain the program cannot run, with what to change."""

    def __init__(self, step: str, field_name: str, problem: str, hint: str = "") -> None:
        super().__init__(problem)
        self.step, self.field_name, self.problem, self.hint = step, field_name, problem, hint

    def diagnostic(self) -> dict[str, str]:
        return {"step": self.step, "field": self.field_name, "problem": self.problem, "hint": self.hint}


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Step(_Strict):
    id: str = Field(description="s1、s2…，按顺序")
    op: str = Field(min_length=1, description="算子：catalog 里的名字（meter、batches、days、records、OP004…）")
    use: dict[str, str] = Field(default_factory=dict, description="输入端口 → 前面哪一步（写步号）")
    params: dict[str, Any] = Field(default_factory=dict, description="这个算子的参数")
    why: str = Field(default="", description="这一步的参数从哪来（问卷、知识库、底稿、自己定的范围）")


class ChainSpec(_Strict):
    """One chain in a batch request: same fields as the single-chain mode."""

    purpose: str = Field(min_length=1, description="这条链要回答什么，一句")
    steps: list[Step] = Field(min_length=1, max_length=MAX_STEPS)
    show: list[str] = Field(default_factory=list, max_length=MAX_SHOW, description="要看结果的步号（最多 8 个）；不写看最后一步")


class ChainRequest(_Strict):
    """A chain of generic operators on the run's data: checked, run, read back (the stateless Tool's request).

    Accepts either:
    - Single-chain mode: purpose + steps + optional show (backwards-compatible)
    - Batch mode: chains (list of 1–6 ChainSpec), purpose and steps omitted
    """

    # Single-chain mode (backwards-compatible)
    purpose: str | None = Field(default=None, min_length=1, description="这条链要回答什么，一句")
    steps: list[Step] | None = Field(default=None, min_length=1, max_length=MAX_STEPS)
    show: list[str] = Field(default_factory=list, max_length=MAX_SHOW, description="要看结果的步号（最多 8 个）；不写看最后一步")

    # Batch mode
    chains: list[ChainSpec] | None = Field(
        default=None, min_length=1, max_length=6,
        description="批量链（1–6 条）；和 steps 互斥，写一个",
    )

    @model_validator(mode="after")
    def _check_mode(self) -> "ChainRequest":
        has_steps = self.steps is not None
        has_chains = self.chains is not None
        if has_steps and has_chains:
            raise ValueError("steps 和 chains 只写一个")
        if not has_steps and not has_chains:
            raise ValueError("写 steps（单条链）或 chains（批量），写一个")
        if has_steps and self.purpose is None:
            raise ValueError("单条链模式下需要写 purpose")
        return self


# Parameters of each operator ---------------------------------------------------------------------


class MeterParams(_Strict):
    meters: list[str] = Field(min_length=1, max_length=MAX_METERS)
    start: str | None = None
    end: str | None = None


class BatchParams(_Strict):
    machines: list[str] = Field(default_factory=list)
    meters: list[str] = Field(default_factory=list)
    product_contains: str = ""
    group: str = ""
    usable_only: bool = False


class DaysParams(_Strict):
    start: str | None = None
    end: str | None = None


class RecordsParams(_Strict):
    table: str = Field(min_length=1)
    columns: list[str] = Field(default_factory=list, max_length=12)
    where: list[dict[str, str]] = Field(default_factory=list, max_length=6)
    group_by: list[str] = Field(default_factory=list, max_length=3)
    total: list[str] = Field(default_factory=list, max_length=6)


class RuleWindowParams(When):
    meter: str | None = None


class SetParams(_Strict):
    operation: Literal["intersect", "union", "difference"]
    match: list[str] = Field(default_factory=list, max_length=3)
    skip_same_entity: bool = False


class ThresholdParams(_Strict):
    meter: str | None = None
    above_kw: float | None = None
    below_kw: float | None = None
    min_hours: float = 0.0


class ShiftParams(_Strict):
    hours: list[float] = Field(min_length=1, max_length=MAX_OFFSETS)


class CutParams(_Strict):
    same_meter: bool = True


GROUP_TIME = ("meter", "entity", "date", "weekday", "hour", "month", "day_status", "tariff", "plant", "offset_h")


class GroupParams(_Strict):
    by: list[str] = Field(default_factory=list, max_length=4)
    same_meter: bool = True


class DemandParams(_Strict):
    minutes: int = 15
    by: list[str] = Field(default_factory=lambda: ["meter", "month"], max_length=3)


class StatsParams(_Strict):
    column: str
    by: list[str] = Field(default_factory=list, max_length=3)


class QuantileParams(_Strict):
    column: str
    q: float = Field(ge=0.0, le=1.0)
    by: list[str] = Field(default_factory=list, max_length=3)


class SortParams(_Strict):
    column: str
    k: int = Field(default=10, ge=1, le=SHOW_ROWS)
    descending: bool = True
    by: list[str] = Field(default_factory=list, max_length=3)


class PairParams(_Strict):
    on: list[str] = Field(default_factory=list, max_length=4)
    left_column: str
    right_column: str
    name: str = ""


class Factor(_Strict):
    name: str
    base: str
    current: str
    inverse: bool = False


class DecomposeParams(_Strict):
    factors: list[Factor] = Field(min_length=2, max_length=6)
    scale: str | None = None


class ScaleParams(_Strict):
    column: str
    multiply: float
    name: str = ""
    unit: str = ""


class Condition(_Strict):
    column: str
    op: Literal["eq", "ne", "gt", "ge", "lt", "le", "contains", "in", "empty", "filled"]
    value: Any = None


class FilterParams(_Strict):
    where: list[Condition] = Field(min_length=1, max_length=6)


class JoinParams(_Strict):
    on: list[str] = Field(min_length=1, max_length=4)
    columns: list[str] = Field(default_factory=list, max_length=8)
    flag: str = ""


class Limit(_Strict):
    column: str
    op: Literal["le", "ge", "lt", "gt", "eq"]
    limit: float | None = None
    limit_column: str | None = None
    tolerance: float = 0.0


class ConstraintParams(_Strict):
    checks: list[Limit] = Field(min_length=1, max_length=6)


@dataclass(frozen=True)
class Operator:
    name: str
    title: str
    ports: dict[str, tuple[Kind, ...]]  # port → kinds it takes
    required: tuple[str, ...]
    params: type[BaseModel]
    out: Kind | Literal["same"]
    run: Callable[..., Any] = field(repr=False, compare=False, default=None)  # type: ignore[assignment]


# The data the chain reads ---------------------------------------------------------------------------

# Columns that are levels, not amounts: adding them up over rows means nothing. Ops add the columns they make from levels.
LEVELS = frozenset({"mean_kw", "mean_price", "avg_kw", "kwh_per_unit", "coverage", "max_kw", "mean", "std", "min", "median", "max", "cv"})


@dataclass
class Data:
    """What one run gives a chain: the grid, the batches, the tariff and a reader of the tables nobody read."""

    grid: Any
    tasks: list[dict[str, Any]]
    read_records: Callable[[dict[str, Any]], dict[str, Any]]
    day_rows: list[dict[str, Any]] = field(default_factory=list)  # the foundation's DAY table
    used_meters: set[str] = field(default_factory=set)
    used_tables: set[str] = field(default_factory=set)
    levels: set[str] = field(default_factory=lambda: set(LEVELS))  # columns that are levels (means, ratios, quantiles): a receipt does not add them up

    def level(self, *names: str) -> None:
        self.levels.update(names)

    @property
    def times(self) -> np.ndarray:
        return self.grid.time

    def cell_of(self, stamps: np.ndarray) -> np.ndarray:
        """The grid cell that starts at each time, or -1 when no cell does (shifted out of the data period)."""

        times = self.grid.time
        position = np.searchsorted(times, stamps)
        found = (position < len(times)) & (times[np.minimum(position, len(times) - 1)] == stamps)
        return np.where(found, position, -1)

    def cells_between(self, start: pd.Timestamp, end: pd.Timestamp) -> np.ndarray:
        times = self.grid.time
        low = np.searchsorted(times, np.datetime64(start, "ns"), side="left")
        high = np.searchsorted(times, np.datetime64(end, "ns"), side="left")
        return np.arange(low, high)


def _day(text: str | None, fallback: str, step: str, field_name: str) -> date:
    try:
        return date.fromisoformat(text or fallback)
    except ValueError as exc:
        raise ComputeError(step, field_name, f"{text!r} 不是日期", "写 YYYY-MM-DD") from exc


def _period(data: Data, start: str | None, end: str | None, step: str) -> tuple[date, date]:
    keys = data.grid.day_keys
    first = _day(start, keys[0], step, "params.start")
    last = _day(end, keys[-1], step, "params.end")
    if last < first:
        raise ComputeError(step, "params.end", "end 早于 start")
    return first, last


def _series(frame: pd.DataFrame) -> pd.DataFrame:
    return frame[["meter", "entity", "t", "kwh", "cell"] + [name for name in frame.columns if name not in ("meter", "entity", "t", "kwh", "cell")]]


def op_meter(data: Data, step: str, params: MeterParams) -> pd.DataFrame:
    grid = data.grid
    unknown = [meter for meter in params.meters if meter not in grid.index]
    if unknown:
        raise ComputeError(step, "params.meters", f"没有这些表：{'、'.join(unknown)}", f"表编号照抄底稿 meters 里的：{'、'.join(grid.meters[:40])}")
    first, last = _period(data, params.start, params.end, step)
    day_of_cell = np.array(grid.day_keys)[grid.day]
    inside = (day_of_cell >= first.isoformat()) & (day_of_cell <= last.isoformat())
    parts = []
    for meter in params.meters:
        ok = grid.ok_of(meter) & inside
        cells = np.flatnonzero(ok)
        parts.append(pd.DataFrame({"meter": meter, "entity": "", "t": grid.time[cells], "kwh": grid.energy_of(meter)[cells], "cell": cells}))
        data.used_meters.add(meter)
    return _series(pd.concat(parts, ignore_index=True))


TASK_FIELDS = ("meter", "product", "group_key", "quantity", "kwh", "hours", "avg_kw", "kwh_per_unit", "prep_hours", "prep_kwh", "process_kwh", "stop_hours", "off_hours", "coverage")


def op_batches(data: Data, step: str, params: BatchParams) -> pd.DataFrame:
    rows = []
    for row in data.tasks:
        if not row.get("start") or not row.get("end"):
            continue
        machine = str(row.get("machine") or row.get("id", "").split("-")[0])
        if params.machines and machine not in params.machines:
            continue
        if params.meters and row.get("meter") not in params.meters:
            continue
        if params.product_contains and params.product_contains not in str(row.get("product") or ""):
            continue
        if params.group and params.group != str(row.get("group_key") or ""):
            continue
        if params.usable_only and row.get("kwh_per_unit") is None:
            continue
        line = {"entity": str(row.get("id")), "start": pd.Timestamp(row["start"]), "end": pd.Timestamp(row["end"]), "machine": machine, "文件行号": str(row.get("row") or "")}
        line.update({name: row.get(name) for name in TASK_FIELDS})
        for name, value in (row.get("groups") or {}).items():
            line[str(name)] = value
        rows.append(line)
    if not rows:
        raise ComputeError(step, "params", "没有符合条件的批次", "machines 写机台、meters 写表编号，照抄底稿；先不加条件看全部")
    if len(rows) > MAX_WINDOWS:
        raise ComputeError(step, "params", f"批次太多（{len(rows)}）", "加 machines 或 meters")
    return pd.DataFrame(rows)


DAY_FIELDS = ("day_status", "status_basis", "registered_hours", "max_run_hours", "stop_hours_by_power", "calendar_labels")


def op_days(data: Data, step: str, params: DaysParams) -> pd.DataFrame:
    """Every day of the data a window, with the foundation's DAY row: its status and what it rests on, and the calendar's own label."""

    grid = data.grid
    first, last = _period(data, params.start, params.end, step)
    found = {str(row.get("date")): row for row in data.day_rows}
    rows = []
    for key in grid.day_keys:
        if not first.isoformat() <= key <= last.isoformat():
            continue
        day = date.fromisoformat(key)
        line: dict[str, Any] = {"entity": key, "start": pd.Timestamp(day), "end": pd.Timestamp(day + timedelta(days=1)), "date": key, "weekday": day.isoweekday()}
        own = found.get(key, {})
        for name in DAY_FIELDS:
            value = own.get(name, grid.day_status.get(key, "") if name == "day_status" else None)
            line[name] = "、".join(map(str, value)) if isinstance(value, (list, tuple)) else value
        rows.append(line)
    return pd.DataFrame(rows)


def op_records(data: Data, step: str, params: RecordsParams) -> pd.DataFrame:
    found = data.read_records(params.model_dump())
    data.used_tables.add(params.table)
    frame = pd.DataFrame(found.get("rows") or [])
    measured = found.get("measured") or {}
    if measured.get("rows_shown", 0) < measured.get("rows_matched", 0) and not (params.group_by or params.total):
        raise ComputeError(step, "params.where", f"这张表满足条件的有 {measured['rows_matched']} 行，超过一步能接的 {MAX_WINDOWS} 行", "加 where 缩小，或用 group_by、total 先汇总")
    if frame.empty:
        raise ComputeError(step, "params.where", found.get("why") or "一行也没有", "先不加条件看看这张表")
    for name in frame.columns:
        numbers = pd.to_numeric(frame[name].astype(str).str.replace(",", "", regex=False), errors="coerce")
        if numbers.notna().sum() >= max(1, int(0.8 * frame[name].astype(str).str.strip().ne("").sum())):
            frame[name] = numbers
            data.level(name)  # nobody knows whether a column of the source adds up (a rate does not): OP009's sum adds it when it does
    return frame


def _runs(mask: np.ndarray) -> list[tuple[int, int]]:
    """The [first, last + 1) cell ranges where mask holds."""

    if not mask.any():
        return []
    edges = np.flatnonzero(np.diff(np.concatenate([[0], mask.astype(np.int8), [0]])))
    return list(zip(edges[::2].tolist(), edges[1::2].tolist(), strict=True))


def _windows_from_mask(data: Data, mask: np.ndarray, fields: dict[str, Any] | None = None, prefix: str = "W") -> pd.DataFrame:
    grid = data.grid
    step = np.timedelta64(int(round(grid.step_h * 3600)), "s")
    rows = []
    for number, (low, high) in enumerate(_runs(mask), start=1):
        start = pd.Timestamp(grid.time[low])
        rows.append({"entity": f"{prefix}{number}", "start": start, "end": pd.Timestamp(grid.time[high - 1] + step), "date": start.date().isoformat(), "hours": round((high - low) * grid.step_h, 3), **(fields or {})})
    return pd.DataFrame(rows, columns=["entity", "start", "end", "date", "hours", *(fields or {})])


def op_rule_windows(data: Data, step: str, params: RuleWindowParams) -> pd.DataFrame:
    grid = data.grid
    values = params.model_dump(exclude_none=True)
    meter = values.pop("meter", None)
    if meter is not None and meter not in grid.index:
        raise ComputeError(step, "params.meter", f"没有这块表：{meter}")
    try:
        when = When.model_validate(values)
        mask = grid.mask(when, meter)
    except ValueError as exc:
        raise ComputeError(step, "params", f"时段写不成：{exc}"[:300], "参数和 energy-meter-reading 的 when 一样：plant、phase、band、line、dates、weekdays、clock、tariff、day_status") from exc
    found = _windows_from_mask(data, mask)
    band = grid.band_note(when, meter)
    if band is not None:
        found.attrs["filter"] = band  # what the band dropped, read back with the chain's steps
    return found


def _cell_sets(data: Data, windows: pd.DataFrame) -> list[np.ndarray]:
    return [data.cells_between(row.start, row.end) for row in windows.itertuples()]


def op_set(data: Data, step: str, params: SetParams, left: pd.DataFrame, right: pd.DataFrame) -> pd.DataFrame:
    """OP004 on the grid's cells: each left window against the right windows (those with the same ``match`` fields, maybe not itself); the pieces keep the left window's entity and fields."""

    cells = data.grid.cells
    missing = [name for name in params.match if name not in left.columns or name not in right.columns]
    if missing:
        raise ComputeError(step, "params.match", f"两边都要有这些字段：{'、'.join(missing)}", f"left 有 {'、'.join(map(str, left.columns))}；right 有 {'、'.join(map(str, right.columns))}"[:300])
    right_sets = _cell_sets(data, right)
    if params.operation == "union":
        mask = np.zeros(cells, dtype=bool)
        for chosen in [*right_sets, *_cell_sets(data, left)]:
            mask[chosen] = True
        return _windows_from_mask(data, mask, prefix="U")
    plain = not params.match and not params.skip_same_entity
    other = np.zeros(cells, dtype=bool)
    if plain:
        for chosen in right_sets:
            other[chosen] = True
    keys = right[list(params.match)].astype(str).agg("|".join, axis=1).to_numpy() if params.match else None
    right_entities = right["entity"].astype(str).to_numpy()
    parts = []
    fields = [name for name in left.columns if name not in ("entity", "start", "end", "hours", "date")]
    for row, chosen in zip(left.to_dict("records"), _cell_sets(data, left), strict=True):
        if not plain:
            other = np.zeros(cells, dtype=bool)
            key = "|".join(str(row[name]) for name in params.match) if params.match else None
            for number, cells_of in enumerate(right_sets):
                if keys is not None and keys[number] != key:
                    continue
                if params.skip_same_entity and right_entities[number] == str(row["entity"]):
                    continue
                other[cells_of] = True
        own = np.zeros(cells, dtype=bool)
        own[chosen] = True
        mask = own & other if params.operation == "intersect" else own & ~other
        found = _windows_from_mask(data, mask, {name: row[name] for name in fields}, prefix="")
        if not found.empty:
            found["piece"] = np.arange(1, len(found) + 1)
            found["entity"] = row["entity"]
            parts.append(found)
    if not parts:
        return pd.DataFrame(columns=["entity", "start", "end", "date", "hours", *fields, "piece"])
    return pd.concat(parts, ignore_index=True)


def op_threshold(data: Data, step: str, params: ThresholdParams, series: pd.DataFrame) -> pd.DataFrame:
    if (params.above_kw is None) == (params.below_kw is None):
        raise ComputeError(step, "params", "above_kw 和 below_kw 写一个", "例如 below_kw: 5 找功率低于 5 kW 的连续时段")
    meters = sorted(set(series["meter"]))
    meter = params.meter or (meters[0] if len(meters) == 1 else None)
    if meter is None or meter not in meters:
        raise ComputeError(step, "params.meter", "series 里有几块表，写 meter 指定一块", f"可选：{'、'.join(meters)}")
    own = series[series["meter"] == meter]
    power = np.full(data.grid.cells, np.nan)
    valid = own["cell"].to_numpy() >= 0
    power[own["cell"].to_numpy()[valid]] = own["kwh"].to_numpy()[valid] / data.grid.step_h
    mask = (power > params.above_kw) if params.above_kw is not None else (power < params.below_kw)
    mask &= np.isfinite(power)
    found = _windows_from_mask(data, mask, {"meter": meter}, prefix="T")
    found = found[found["hours"] >= params.min_hours].reset_index(drop=True)
    if not found.empty:
        found["kwh"] = [round(float(np.nansum(power[data.cells_between(row.start, row.end)]) * data.grid.step_h), 3) for row in found.itertuples()]
        found["mean_kw"] = (found["kwh"] / found["hours"]).round(3)
    return found


def _offsets(params: ShiftParams) -> list[float]:
    return [float(value) for value in params.hours]


def op_shift(data: Data, step: str, params: ShiftParams, series: pd.DataFrame | None = None, windows: pd.DataFrame | None = None) -> pd.DataFrame:
    """OP006: move only the time coordinate by each given offset (hours); the offset is a field of the result."""

    parts = []
    for offset in _offsets(params):
        delta = pd.Timedelta(hours=offset)
        if series is not None:
            moved = series.copy()
            moved["t"] = moved["t"] + delta
            moved["cell"] = data.cell_of(moved["t"].to_numpy().astype("datetime64[ns]"))
        else:
            assert windows is not None
            moved = windows.copy()
            moved["start"] = moved["start"] + delta
            moved["end"] = moved["end"] + delta
        moved["offset_h"] = offset
        parts.append(moved)
    return pd.concat(parts, ignore_index=True)


def _tagged(data: Data, step: str, series: pd.DataFrame, windows: pd.DataFrame, same_meter: bool) -> pd.DataFrame:
    """The series rows that fall in each window, one row per (cell, window), tagged with the window's entity and fields."""

    pieces = []
    for number, chosen in enumerate(_cell_sets(data, windows)):
        if len(chosen):
            pieces.append(pd.DataFrame({"cell": chosen, "_w": number}))
    if not pieces:
        return series.iloc[0:0].assign(_w=pd.Series(dtype=int))
    links = pd.concat(pieces, ignore_index=True)
    fields = windows.drop(columns=["start", "end"]).reset_index(drop=True)
    fields = fields.rename(columns={"entity": "window"})
    fields["_w"] = np.arange(len(fields))
    merged = series[series["cell"] >= 0].merge(links, on="cell", how="inner").merge(fields, on="_w", how="left", suffixes=("", "_window"))
    if same_meter and "meter_window" in merged.columns:
        keep = merged["meter_window"].isna() | (merged["meter_window"].astype(str) == merged["meter"].astype(str))
        if len(merged) and not keep.any():
            windows_of = "、".join(sorted(set(merged["meter_window"].dropna().astype(str))))
            series_of = "、".join(sorted(set(merged["meter"].astype(str))))
            raise ComputeError(step, "params.same_meter", f"窗是 {windows_of} 表的，电量是 {series_of} 表的；same_meter 为 true 时只留同一块表的，一行都不剩", "要拿一块表的窗去截另一块表的电量，写 same_meter: false")
        merged = merged[keep]
    return merged


def op_cut(data: Data, step: str, params: CutParams, series: pd.DataFrame, windows: pd.DataFrame) -> pd.DataFrame:
    """The part of a series inside each window, the window's entity as the series' entity (to shift or price per batch)."""

    merged = _tagged(data, step, series, windows, params.same_meter)
    merged["entity"] = merged["window"].astype(str)
    keep = ["meter", "entity", "t", "kwh", "cell", *(name for name in ("offset_h",) if name in merged.columns)]
    return _series(merged[keep].reset_index(drop=True))


def _keys(data: Data, frame: pd.DataFrame, by: list[str], step: str) -> list[str]:
    grid = data.grid
    for name in by:
        if name in frame.columns:
            continue
        stamps = pd.DatetimeIndex(frame["t"])
        cells = frame["cell"].to_numpy()
        valid = cells >= 0
        if name == "date":
            frame[name] = stamps.strftime("%Y-%m-%d")
        elif name == "weekday":
            frame[name] = stamps.dayofweek + 1
        elif name == "hour":
            frame[name] = stamps.hour
        elif name == "month":
            frame[name] = stamps.strftime("%Y-%m")
        elif name == "day_status":
            frame[name] = [grid.day_status.get(key, "") for key in stamps.strftime("%Y-%m-%d")]
        elif name == "tariff":
            names = np.array(grid.tariff_names + [""])
            frame[name] = np.where(valid, names[np.where(valid, grid.tariff[np.maximum(cells, 0)], len(grid.tariff_names))], "数据期外")
        elif name == "plant":
            frame[name] = np.where(valid, np.where(grid.stop[np.maximum(cells, 0)], "STOP", "RUN"), "数据期外")
        else:
            raise ComputeError(step, "params.by", f"没有这个分组键：{name}", f"可用：{'、'.join(GROUP_TIME)}，或者 windows 里的字段")
    return by


def op_group(data: Data, step: str, params: GroupParams, series: pd.DataFrame, windows: pd.DataFrame | None = None) -> pd.DataFrame:
    frame = _tagged(data, step, series, windows, params.same_meter) if windows is not None else series.copy()
    if windows is not None:
        frame["entity"] = frame["window"].astype(str)
    by = _keys(data, frame, list(params.by), step)
    frame["hours"] = data.grid.step_h
    if by:
        out = frame.groupby(by, sort=True, dropna=False).agg(kwh=("kwh", "sum"), hours=("hours", "sum")).reset_index()
    else:
        out = pd.DataFrame({"kwh": [frame["kwh"].sum()], "hours": [frame["hours"].sum()]})
    out["mean_kw"] = np.where(out["hours"] > 0, out["kwh"] / out["hours"].where(out["hours"] > 0, 1), np.nan)
    return out


def op_cost(data: Data, step: str, params: GroupParams, energy: pd.DataFrame) -> pd.DataFrame:
    """OP024: energy times the run's dated tariff at each (maybe shifted) time; outside the data period the price is unknown."""

    frame = energy.copy()
    cells = frame["cell"].to_numpy()
    valid = cells >= 0
    prices = np.where(valid, data.grid.price[np.maximum(cells, 0)], np.nan)
    frame["cost"] = frame["kwh"].to_numpy() * prices
    frame["priced_kwh"] = np.where(np.isfinite(prices), frame["kwh"], 0.0)
    frame["unpriced_kwh"] = np.where(np.isfinite(prices), 0.0, frame["kwh"])
    by = _keys(data, frame, list(params.by), step)
    sums = {"kwh": ("kwh", "sum"), "cost": ("cost", "sum"), "priced_kwh": ("priced_kwh", "sum"), "unpriced_kwh": ("unpriced_kwh", "sum")}
    out = frame.groupby(by, sort=True, dropna=False).agg(**sums).reset_index() if by else pd.DataFrame({name: [frame[column].sum()] for name, (column, _how) in sums.items()})
    out.loc[out["unpriced_kwh"] > 0, "cost"] = np.nan  # part of it has no price: the sum would look cheaper than it is
    out["mean_price"] = np.where(out["priced_kwh"] > 0, out["cost"] / out["priced_kwh"].where(out["priced_kwh"] > 0, 1), np.nan)
    if data.grid.currency:
        out["currency"] = data.grid.currency
    return out


def op_demand(data: Data, step: str, params: DemandParams, series: pd.DataFrame) -> pd.DataFrame:
    if params.minutes not in (15, 30, 60) or params.minutes < data.grid.step_h * 60:
        raise ComputeError(step, "params.minutes", f"窗口 {params.minutes} 分钟用不了", f"写 15、30 或 60，且不短于网格 {data.grid.step_h * 60:g} 分钟")
    frame = series[series["cell"] >= 0].copy()
    frame["window_start"] = pd.DatetimeIndex(frame["t"]).floor(f"{params.minutes}min")
    windowed = frame.groupby(["meter", "window_start"], sort=True)["kwh"].sum().reset_index()
    windowed["kw"] = windowed["kwh"] / (params.minutes / 60)
    windowed["t"] = windowed["window_start"]
    windowed["cell"] = 0
    by = _keys(data, windowed, list(params.by), step)
    index = windowed.groupby(by)["kw"].idxmax()
    out = windowed.loc[index, [*by, "kw", "window_start"]].rename(columns={"kw": "max_kw"}).reset_index(drop=True)
    out["window_start"] = out["window_start"].dt.strftime("%Y-%m-%d %H:%M")
    return out


def _need(frame: pd.DataFrame, names: list[str], step: str, port: str) -> None:
    missing = [name for name in names if name not in frame.columns]
    if missing:
        raise ComputeError(step, f"params（{port}）", f"{port} 里没有列：{'、'.join(missing)}", f"有：{'、'.join(map(str, frame.columns))}"[:300])


def op_stats(data: Data, step: str, params: StatsParams, values: pd.DataFrame) -> pd.DataFrame:
    _need(values, [params.column, *params.by], step, "values")
    if params.column in data.levels:
        data.level("sum")  # a sum of means or per-unit values is not an amount either
    column = pd.to_numeric(values[params.column], errors="coerce")
    frame = values.assign(_v=column)
    grouped = frame.groupby(params.by, sort=True) if params.by else [((), frame)]
    rows = []
    for key, part in grouped:
        key = key if isinstance(key, tuple) else (key,)
        numbers = part["_v"].dropna()
        mean = float(numbers.mean()) if len(numbers) else math.nan
        std = float(numbers.std(ddof=1)) if len(numbers) > 1 else math.nan
        rows.append({**dict(zip(params.by, key, strict=True)), "count": int(len(numbers)), "sum": float(numbers.sum()), "mean": mean, "std": std, "min": float(numbers.min()) if len(numbers) else math.nan, "median": float(numbers.median()) if len(numbers) else math.nan, "max": float(numbers.max()) if len(numbers) else math.nan, "cv": std / mean if mean and not math.isnan(std) else math.nan})
    return pd.DataFrame(rows)


def op_quantile(data: Data, step: str, params: QuantileParams, values: pd.DataFrame) -> pd.DataFrame:
    _need(values, [params.column, *params.by], step, "values")
    frame = values.assign(_v=pd.to_numeric(values[params.column], errors="coerce")).dropna(subset=["_v"])
    name = f"q{params.q:g}"
    data.level(name)
    if params.by:
        out = frame.groupby(params.by, sort=True)["_v"].agg(**{name: lambda part: float(np.quantile(part, params.q)), "count": "count"}).reset_index()
    else:
        out = pd.DataFrame({name: [float(np.quantile(frame["_v"], params.q)) if len(frame) else math.nan], "count": [len(frame)]})
    return out


def op_sort(data: Data, step: str, params: SortParams, values: pd.DataFrame) -> pd.DataFrame:
    _need(values, [params.column, *params.by], step, "values")
    frame = values.assign(_v=pd.to_numeric(values[params.column], errors="coerce")).sort_values("_v", ascending=not params.descending, kind="stable")
    if params.by:
        frame = frame.groupby(params.by, sort=False).head(params.k)
    else:
        frame = frame.head(params.k)
    return frame.drop(columns=["_v"]).reset_index(drop=True)


def _paired(step: str, params: PairParams, left: pd.DataFrame, right: pd.DataFrame, same: bool, how: Callable[[pd.Series, pd.Series], pd.Series], name: str) -> pd.DataFrame:
    _need(left, [params.left_column, *params.on], step, "left")
    _need(right, [params.right_column, *params.on], step, "right")
    if same:
        frame = left.copy()
        a, b = pd.to_numeric(frame[params.left_column], errors="coerce"), pd.to_numeric(frame[params.right_column], errors="coerce")
    else:
        if not params.on and (len(left) != 1 or len(right) != 1):
            raise ComputeError(step, "params.on", "两张表不是同一步、又各有多行，要写 on（按哪几列对齐）", "例如 on: [entity] 或 on: [date]")
        if params.on:
            frame = left.merge(right[[*params.on, params.right_column]].rename(columns={params.right_column: "_right"}), on=params.on, how="inner")
        else:
            frame = left.assign(_right=right[params.right_column].iloc[0])
        a, b = pd.to_numeric(frame[params.left_column], errors="coerce"), pd.to_numeric(frame["_right"], errors="coerce")
        frame = frame.drop(columns=["_right"])
    frame[params.name or name] = how(a, b)
    return frame


def op_difference(data: Data, step: str, params: PairParams, left: pd.DataFrame, right: pd.DataFrame, same: bool = False) -> pd.DataFrame:
    name = params.name or "difference"
    frame = _paired(step, params, left, right, same, lambda a, b: a - b, name)
    frame[f"{name}_positive_part"] = frame[name].clip(lower=0)
    frame[f"{name}_negative_part"] = frame[name].clip(upper=0)
    if {params.left_column, params.right_column} & data.levels:
        data.level(name, f"{name}_positive_part", f"{name}_negative_part")
    return frame


def op_ratio(data: Data, step: str, params: PairParams, numerator: pd.DataFrame, denominator: pd.DataFrame, same: bool = False) -> pd.DataFrame:
    data.level(params.name or "ratio")
    return _paired(step, params, numerator, denominator, same, lambda a, b: a / b.where(b != 0), "ratio")


def op_product(data: Data, step: str, params: PairParams, left: pd.DataFrame, right: pd.DataFrame, same: bool = False) -> pd.DataFrame:
    if {params.left_column, params.right_column} <= data.levels:
        data.level(params.name or "product")
    return _paired(step, params, left, right, same, lambda a, b: a * b, "product")


def op_sum(data: Data, step: str, params: PairParams, left: pd.DataFrame, right: pd.DataFrame, same: bool = False) -> pd.DataFrame:
    if {params.left_column, params.right_column} & data.levels:
        data.level(params.name or "sum")
    return _paired(step, params, left, right, same, lambda a, b: a + b, "sum")


def op_decompose(data: Data, step: str, params: DecomposeParams, factors: pd.DataFrame) -> pd.DataFrame:
    """OP017: replace the factors one by one in the given order; each replacement's change is that factor's part of the total difference."""

    names = [name for factor in params.factors for name in (factor.base, factor.current)]
    _need(factors, names + ([params.scale] if params.scale else []), step, "factors")
    frame = factors.copy()

    def value(column: str, inverse: bool) -> pd.Series:
        numbers = pd.to_numeric(frame[column], errors="coerce")
        return 1.0 / numbers.where(numbers != 0) if inverse else numbers

    current = [value(factor.base, factor.inverse) for factor in params.factors]
    product = pd.concat(current, axis=1).prod(axis=1, min_count=len(current))
    first = product.copy()
    for number, factor in enumerate(params.factors):
        current[number] = value(factor.current, factor.inverse)
        replaced = pd.concat(current, axis=1).prod(axis=1, min_count=len(current))
        part = replaced - product
        frame[f"part_{factor.name}"] = part * (pd.to_numeric(frame[params.scale], errors="coerce") if params.scale else 1.0)
        product = replaced
    total = product - first
    frame["total_difference"] = total * (pd.to_numeric(frame[params.scale], errors="coerce") if params.scale else 1.0)
    frame["order"] = "→".join(factor.name for factor in params.factors)
    if not params.scale or params.scale in data.levels:  # parts per unit: not to be added up over rows
        data.level("total_difference", *(f"part_{factor.name}" for factor in params.factors))
    return frame


def op_scale(data: Data, step: str, params: ScaleParams, values: pd.DataFrame) -> pd.DataFrame:
    _need(values, [params.column], step, "values")
    frame = values.copy()
    frame[params.name or f"{params.column}_x"] = pd.to_numeric(frame[params.column], errors="coerce") * params.multiply
    if params.column in data.levels:
        data.level(params.name or f"{params.column}_x")
    return frame


def _condition(frame: pd.DataFrame, item: Condition) -> pd.Series:
    column = frame[item.column]
    if item.op in ("empty", "filled"):
        blank = column.isna() | column.astype(str).str.strip().isin(["", "None", "nan"])
        return blank if item.op == "empty" else ~blank
    if item.op in ("gt", "ge", "lt", "le"):
        try:
            limit = float(item.value)
        except (TypeError, ValueError):  # a date or other text: compared as written (ISO dates sort as text)
            texts, value = column.astype(str), str(item.value)
            return {"gt": texts > value, "ge": texts >= value, "lt": texts < value, "le": texts <= value}[item.op]
        numbers = pd.to_numeric(column, errors="coerce")
        return {"gt": numbers > limit, "ge": numbers >= limit, "lt": numbers < limit, "le": numbers <= limit}[item.op].fillna(False)
    texts = column.astype(str)
    if item.op == "contains":
        return texts.str.contains(str(item.value), regex=False)
    if item.op == "in":
        values = item.value if isinstance(item.value, list) else [item.value]
        return texts.isin([str(value) for value in values])
    matched = texts == str(item.value)
    numeric = pd.to_numeric(column, errors="coerce")
    try:
        matched |= numeric == float(item.value)
    except (TypeError, ValueError):
        pass
    return matched if item.op == "eq" else ~matched


def op_filter(data: Data, step: str, params: FilterParams, values: pd.DataFrame) -> pd.DataFrame:
    _need(values, [item.column for item in params.where], step, "values")
    keep = pd.Series(True, index=values.index)
    for item in params.where:
        keep &= _condition(values, item)
    return values[keep].reset_index(drop=True)


def op_join(data: Data, step: str, params: JoinParams, left: pd.DataFrame, right: pd.DataFrame) -> pd.DataFrame:
    _need(left, list(params.on), step, "left")
    if params.flag:
        _need(right, list(params.on), step, "right")
        present = set(right[list(params.on)].astype(str).agg("|".join, axis=1))
        frame = left.copy()
        frame[params.flag] = left[list(params.on)].astype(str).agg("|".join, axis=1).isin(present)
        return frame
    columns = list(params.columns) or [name for name in right.columns if name not in params.on]
    _need(right, [*params.on, *columns], step, "right")
    keyed = right[[*params.on, *columns]].copy()
    for name in params.on:
        keyed[name] = keyed[name].astype(str)
    frame = left.copy()
    for name in params.on:
        frame[f"_{name}"] = frame[name]
        frame[name] = frame[name].astype(str)
    for name in columns:
        if name in data.levels:
            data.level(f"{name}_right" if name in left.columns else name)
    frame = frame.merge(keyed.drop_duplicates(subset=list(params.on)), on=list(params.on), how="left", suffixes=("", "_right"))
    for name in params.on:
        frame[name] = frame.pop(f"_{name}")
    return frame


def op_constraint(data: Data, step: str, params: ConstraintParams, values: pd.DataFrame) -> pd.DataFrame:
    """OP034: each stated condition's margin and whether it holds; conditions not stated are not checked."""

    frame = values.copy()
    holds = pd.Series(True, index=frame.index)
    for number, item in enumerate(params.checks, start=1):
        _need(frame, [item.column, *([item.limit_column] if item.limit_column else [])], step, "values")
        if (item.limit is None) == (item.limit_column is None):
            raise ComputeError(step, f"params.checks[{number}]", "limit 和 limit_column 写一个")
        left = pd.to_numeric(frame[item.column], errors="coerce")
        right = pd.to_numeric(frame[item.limit_column], errors="coerce") if item.limit_column else float(item.limit)  # type: ignore[arg-type]
        margin = right - left if item.op in ("le", "lt") else left - right
        frame[f"margin_{number}"] = margin
        tolerance = item.tolerance
        ok = {"le": margin >= -tolerance, "lt": margin > -tolerance, "ge": margin >= -tolerance, "gt": margin > -tolerance, "eq": margin.abs() <= tolerance}[item.op]
        frame[f"holds_{number}"] = ok.fillna(False)
        holds &= frame[f"holds_{number}"]
    frame["all_hold"] = holds
    return frame


CATALOG: dict[str, Operator] = {
    item.name: item
    for item in (
        Operator("meter", "取表计电量：几块表在一段日期里每个网格时段的电量（只取有完整读数的时段）", {}, (), MeterParams, "series", op_meter),
        Operator("batches", "取批次：生产记录里每一批的起止和底座算好的量（电量、时长、数量、单耗、准备段、登记停机…），每批一个窗", {}, (), BatchParams, "windows", op_batches),
        Operator("days", "取日子：数据期每一天一个窗，带星期、底座判的日状态（day_status：OPERATING、REST）和依据、登记批次时长、按功率全厂停的小时、日历文件里写的状态（calendar_labels）", {}, (), DaysParams, "windows", op_days),
        Operator("records", "读表：unread_columns 里的一张表（COL-n），参数同 energy-source-records，结果当表用", {}, (), RecordsParams, "table", op_records),
        Operator("OP026", "生成规则时间窗：按 energy-meter-reading 的 when 那些维度（全厂停没停、产线批次段、功率档、日期、星期、钟点、电价时段、日状态）选出的连续时段", {}, (), RuleWindowParams, "windows", op_rule_windows),
        Operator("OP004", "时间区间交并差：left 的每个窗和 right 的窗求交（intersect）、去掉（difference），或两边合并（union）；match 写字段名时只和这些字段相同的 right 窗比（如 machine），skip_same_entity 为 true 时不和同一个 entity 比（平移后的批次查撞不撞邻批）；结果保留 left 的 entity 和字段", {"left": ("windows",), "right": ("windows",)}, ("left", "right"), SetParams, "windows", op_set),
        Operator("OP005", "按阈值提取连续时段：一块表功率连续高于 above_kw 或低于 below_kw、至少 min_hours 的时段", {"series": ("series",)}, ("series",), ThresholdParams, "windows", op_threshold),
        Operator("OP006", "时间平移：只平移时间坐标，hours 可写几个候选偏移量，结果带 offset_h；series 平移后按新时刻计价，windows 平移后可再和别的窗求交", {"series": ("series",), "windows": ("windows",)}, (), ShiftParams, "same", op_shift),
        Operator("cut", "按窗截取：series 落在每个窗里的部分，窗的 entity 当它的 entity（逐批平移、逐批计价前用）", {"series": ("series",), "windows": ("windows",)}, ("series", "windows"), CutParams, "series", op_cut),
        Operator("OP007", "按指定字段分组汇总电量：by 写 meter、entity、date、weekday、hour、month、day_status、tariff、plant、offset_h 或窗的字段；给了 windows 只算窗里的", {"series": ("series",), "windows": ("windows",)}, ("series",), GroupParams, "table", op_group),
        Operator("OP024", "分时电度费用：电量乘本次运行电价文件在那个时刻的电价，按 by 汇总；平移到数据期外的电量不计价，单列 unpriced_kwh", {"energy": ("series",)}, ("energy",), GroupParams, "table", op_cost),
        Operator("OP025", "计费窗口需量：按 minutes 分钟窗求平均功率，取每组最大值和它的时刻", {"series": ("series",)}, ("series",), DemandParams, "table", op_demand),
        Operator("OP009", "描述统计：一列的个数、合计、均值、标准差、最小、中位、最大、变异系数，可按 by 分组（按组加总也用它）", {"values": ("table", "windows")}, ("values",), StatsParams, "table", op_stats),
        Operator("OP012", "分位数：一列的 q 分位（线性插值），可按 by 分组", {"values": ("table", "windows")}, ("values",), QuantileParams, "table", op_quantile),
        Operator("OP010", "排序截取：按一列排序取前 k 行，可按 by 每组各取", {"values": ("table", "windows")}, ("values",), SortParams, "same", op_sort),
        Operator("OP014", "对齐差值：left_column − right_column（按 on 对齐；left、right 是同一步就逐行算），另给正部和负部", {"left": ("table", "windows"), "right": ("table", "windows")}, ("left", "right"), PairParams, "same", op_difference),
        Operator("OP015", "比值：numerator 的列 ÷ denominator 的列（按 on 对齐；同一步就逐行算）", {"numerator": ("table", "windows"), "denominator": ("table", "windows")}, ("numerator", "denominator"), PairParams, "same", op_ratio),
        Operator("OP040", "配对乘积：两列相乘（按 on 对齐；同一步就逐行算）", {"left": ("table", "windows"), "right": ("table", "windows")}, ("left", "right"), PairParams, "same", op_product),
        Operator("OP049", "同键和：两列相加（按 on 对齐；同一步就逐行算）", {"left": ("table", "windows"), "right": ("table", "windows")}, ("left", "right"), PairParams, "same", op_sum),
        Operator("OP017", "分解多因子乘积差：每行的乘积从 base 列换成 current 列，按 factors 的顺序逐个替换，每次替换的变化就是这个因子的分量（inverse 为 true 的因子取倒数，如 ÷投料速率、÷良品率）；scale 列可把每单位的分量乘成总量", {"factors": ("table", "windows")}, ("factors",), DecomposeParams, "same", op_decompose),
        Operator("OP036", "换算：一列乘一个常数（写清来历）", {"values": ("table", "windows")}, ("values",), ScaleParams, "same", op_scale),
        Operator("OP034", "约束违背量：逐条比较一列和限值（或另一列），给余量和成不成立；没写的条件不算满足", {"values": ("table", "windows")}, ("values",), ConstraintParams, "same", op_constraint),
        Operator("filter", "筛行：按列的条件留下一部分行（eq、ne、gt、ge、lt、le、contains、in、empty、filled）", {"values": ("table", "windows")}, ("values",), FilterParams, "same", op_filter),
        Operator("join", "接列：按 on 把 right 的列接到 left 的每一行上（如把读表得到的投料量、良品率接到批次上；重名的列加 _right）；写 flag 时只加一列真假：这一行的 on 在 right 里有没有", {"left": ("table", "windows"), "right": ("table", "windows")}, ("left", "right"), JoinParams, "same", op_join),
    )
}


def catalog_text() -> str:
    """The catalog as the tool's instructions show it: one line per operator, its ports and parameters."""

    lines = []
    for item in CATALOG.values():
        ports = "、".join(f"{port}({'/'.join(kinds)}{'' if port in item.required else '，可不接'})" for port, kinds in item.ports.items()) or "不接输入"
        params = "、".join(item.params.model_fields)
        lines.append(f"- {item.name}：{item.title}。输入 {ports}；参数 {params}；输出 {'同输入' if item.out == 'same' else item.out}")
    return "\n".join(lines)


# Check, then run ----------------------------------------------------------------------------------------


def check_chain(request: ChainRequest) -> tuple[dict[str, Kind], dict[str, BaseModel], list[dict[str, str]]]:
    """Every problem of the chain the program can see before running it: ids, operators, ports, kinds and parameters."""

    if request.steps is None:
        raise ValueError("check_chain requires single-chain mode (steps); use run_chains for batch mode")
    problems: list[dict[str, str]] = []
    kinds: dict[str, Kind] = {}
    params: dict[str, BaseModel] = {}
    names = "、".join(CATALOG)
    for step in request.steps:
        if not STEP_ID.match(step.id) or step.id in kinds or step.id in params:
            problems.append({"step": step.id, "field": "id", "problem": "步号要写 s1、s2…，不能重复", "hint": "按顺序写 s1、s2、s3…"})
            continue
        operator = CATALOG.get(step.op)
        if operator is None:
            problems.append({"step": step.id, "field": "op", "problem": f"没有这个算子：{step.op}", "hint": f"可用：{names}"})
            continue
        seen: list[Kind] = []
        for port, source in step.use.items():
            if port not in operator.ports:
                problems.append({"step": step.id, "field": f"use.{port}", "problem": f"{step.op} 没有输入端口 {port}", "hint": f"它的端口：{'、'.join(operator.ports) or '没有'}"})
                continue
            kind = kinds.get(source)
            if kind is None:
                problems.append({"step": step.id, "field": f"use.{port}", "problem": f"{source} 不是前面算成的一步", "hint": "只能接排在它前面、自己检查通过的步"})
                continue
            if kind not in operator.ports[port]:
                problems.append({"step": step.id, "field": f"use.{port}", "problem": f"{port} 要的是 {'或'.join(KIND_TEXT[item] for item in operator.ports[port])}，{source} 给的是 {KIND_TEXT[kind]}", "hint": _kind_hint(kind, operator.ports[port])})
                continue
            seen.append(kind)
        missing = [port for port in operator.required if port not in step.use]
        if step.op == "OP006" and len([port for port in ("series", "windows") if port in step.use]) != 1:
            missing = ["series 或 windows（接一个）"]
        if missing:
            problems.append({"step": step.id, "field": "use", "problem": f"{step.op} 少了输入：{'、'.join(missing)}", "hint": f"它的端口：{'、'.join(operator.ports)}"})
        try:
            given, _read = read_json_text(dict(step.params), operator.params.model_json_schema())  # a list sent as its JSON text, read back where the operator's parameters say so
            params[step.id] = operator.params.model_validate(given)
        except ValidationError as exc:
            for error in exc.errors()[:4]:
                where = ".".join(str(part) for part in error["loc"])
                problems.append({"step": step.id, "field": f"params.{where}", "problem": error["msg"][:160], "hint": f"{step.op} 的参数：{'、'.join(operator.params.model_fields)}"})
        if operator.out == "same":
            kinds[step.id] = seen[0] if seen else "table"
        else:
            kinds[step.id] = operator.out
    for name in request.show:
        if name not in kinds:
            full = f"；链最多 {MAX_STEPS} 步，这条已经 {MAX_STEPS} 步，要的那步放不下：换掉最后一步，或者在已有的汇总步上加 by（比如 OP009、OP007 的 by 写 machine）" if len(request.steps) >= MAX_STEPS else ""
            problems.append({"step": name, "field": "show", "problem": f"{name} 不是这条链里的一步", "hint": f"show 只能写这条链里的步（{request.steps[0].id}…{request.steps[-1].id}），最多 3 个；不写就给最后一步{full}"})
    return kinds, params, problems


def _kind_hint(have: Kind, want: tuple[Kind, ...]) -> str:
    if have == "series" and "table" in want:
        return "先用 OP007（或 OP024）把电量汇总成表"
    if have == "windows" and "series" in want:
        return "先用 meter 取电量，再用 cut 或 OP007 的 windows 端口把窗接上"
    if have == "table" and "windows" in want:
        return "窗要从 batches、days、OP026、OP005 或 OP004 来"
    if have == "series" and "windows" in want:
        return "电量变成时间窗用 OP005（按功率门槛）；按钟点、日子、批次段的窗用 OP026、days、batches"
    if have == "table" and "series" in want:
        return "series 只从 meter、cut、OP006 来；表不能再变回逐时段电量"
    return f"这个端口收 {'、'.join(want)}"


def run_chain(data: Data, request: ChainRequest) -> dict[str, Any]:
    """Run a checked chain: every step in order, the shown steps read back."""

    kinds, params, problems = check_chain(request)
    if problems:
        raise ChainRejectedError(problems)
    values: dict[str, pd.DataFrame] = {}
    sizes = []
    filters: dict[str, dict[str, Any]] = {}
    for step in request.steps:
        operator = CATALOG[step.op]
        inputs = {port: values[source] for port, source in step.use.items()}
        extra: dict[str, Any] = {}
        if step.op in ("OP014", "OP015", "OP040", "OP049"):
            first, second = list(operator.ports)
            extra["same"] = step.use.get(first) == step.use.get(second)
        try:
            frame = operator.run(data, step.id, params[step.id], **inputs, **extra)
        except ComputeError:
            raise
        except (KeyError, ValueError, TypeError, IndexError) as exc:
            raise ComputeError(step.id, "", f"没算成：{exc}"[:300], "看这一步的输入里有没有要的列，或者先 show 前一步看看") from exc
        if kinds[step.id] == "windows" and len(frame) > MAX_WINDOWS:
            raise ComputeError(step.id, "", f"窗太多（{len(frame)} 个）", "缩短日期或加条件")
        values[step.id] = frame
        sizes.append({"id": step.id, "op": step.op, "kind": kinds[step.id], "rows": int(len(frame))})
        if step.op == "OP026" and frame.attrs.get("filter"):  # pandas carries attrs on to derived frames: read it where it was made
            filters[step.id] = frame.attrs["filter"]
    shown = request.show or [request.steps[-1].id]
    found = {"steps": sizes, "results": {name: _shown(values[name], kinds[name], data) for name in shown}}
    if filters:
        found["filters"] = filters  # a power band that dropped readings, step by step, whether shown or not
    return found


class ChainRejectedError(ValueError):
    def __init__(self, problems: list[dict[str, str]]) -> None:
        super().__init__("; ".join(item["problem"] for item in problems)[:300])
        self.problems = problems


def run_chains(data: Data, request: ChainRequest) -> dict[str, Any]:
    """Run a batch of chains in one call: check all first, then run each, return combined receipt.

    If any chain fails validation, raises ``ChainRejectedError`` with diagnostics that identify
    the chain index and purpose, preserving the free_rejections semantics of single-chain mode.
    Each chain runs against its own independent data tracker so provenance (used_meters,
    used_tables) is recorded per chain.
    """
    assert request.chains is not None, "run_chains requires batch mode (chains field)"
    chain_requests = [
        ChainRequest(purpose=spec.purpose, steps=spec.steps, show=spec.show)
        for spec in request.chains
    ]
    # Check every chain before running any.
    all_problems: list[dict[str, str]] = []
    for i, cr in enumerate(chain_requests):
        _, _, problems = check_chain(cr)
        for p in problems:
            all_problems.append({**p, "chain_index": str(i), "chain_purpose": cr.purpose or ""})
    if all_problems:
        raise ChainRejectedError(all_problems)

    chain_receipts: list[dict[str, Any]] = []
    for cr in chain_requests:
        # Each chain gets its own data tracker so used_meters/used_tables are per-chain.
        per_chain_data = Data(
            grid=data.grid,
            tasks=data.tasks,
            read_records=data.read_records,
            day_rows=data.day_rows,
        )
        found = run_chain(per_chain_data, cr)
        chain_receipts.append({
            "purpose": cr.purpose,
            **found,
            "_used_meters": sorted(per_chain_data.used_meters),
            "_used_tables": sorted(per_chain_data.used_tables),
        })
        data.used_meters |= per_chain_data.used_meters
        data.used_tables |= per_chain_data.used_tables
    return {"chains": chain_receipts}


def _cell(value: Any) -> Any:
    if isinstance(value, (float, np.floating)):
        return None if not np.isfinite(value) else round(float(value), 4 if abs(value) < 100 else 2)
    if isinstance(value, (np.integer,)):
        return int(value)
    if isinstance(value, (np.bool_,)):
        return bool(value)
    if isinstance(value, pd.Timestamp):
        return value.strftime("%Y-%m-%d %H:%M")
    if isinstance(value, dict):
        return {str(key): _cell(item) for key, item in value.items()}
    if value is None or (isinstance(value, float) and math.isnan(value)):
        return None
    return value if isinstance(value, (int, str, bool)) else str(value)


def _shown(frame: pd.DataFrame, kind: Kind, data: Data) -> dict[str, Any]:
    """A step's result as the receipt carries it: its rows (at most SHOW_ROWS) and the sums of its numbers."""

    if kind == "series":
        summary = frame.groupby(["meter", *(["offset_h"] if "offset_h" in frame.columns else [])], sort=True).agg(kwh=("kwh", "sum"), cells=("kwh", "size"), first=("t", "min"), last=("t", "max")).reset_index()
        summary["hours"] = summary["cells"] * data.grid.step_h
        summary["entities"] = [int(frame[frame["meter"] == meter]["entity"].nunique()) for meter in summary["meter"]]
        rows = [{name: _cell(value) for name, value in row.items() if name != "cells"} for row in summary.to_dict("records")]
        return {"kind": kind, "rows": rows[:SHOW_ROWS], "row_count": int(len(frame)), "note": "series 只给每块表的合计；要看逐时段的数，接 OP007 按 date 或 hour 汇总再看"}
    numeric = [name for name in frame.columns if pd.api.types.is_numeric_dtype(frame[name]) and not pd.api.types.is_bool_dtype(frame[name]) and name not in ("weekday", "hour", "offset_h", "cell", "count", "piece")]
    pieces = kind == "windows" and "piece" in frame.columns  # OP004's pieces keep the fields of the whole window they were cut from
    added = [name for name in numeric if name not in data.levels and (not pieces or name == "hours")]
    total = {name: _cell(float(pd.to_numeric(frame[name], errors="coerce").sum())) for name in added}
    rows = [{str(name): _cell(value) for name, value in row.items()} for row in frame.head(SHOW_ROWS).to_dict("records")]
    found: dict[str, Any] = {"kind": kind, "row_count": int(len(frame)), "total": total}  # the totals before the rows: a long answer is cut at its end
    skipped = [name for name in numeric if name not in added]
    if skipped:
        found["not_totalled"] = skipped  # means, ratios, quantiles, per-unit parts: their sum over rows means nothing
    if pieces and len(skipped) > len([name for name in skipped if name in data.levels]):
        found["pieces_note"] = "这些窗是从整窗（比如整批）切出来的片段，kwh、quantity 这类字段还是整窗的，不加；片段里的电量用 OP007 或 cut 接 meter 去算"
    if len(frame) > SHOW_ROWS:
        found["note"] = f"共 {len(frame)} 行，只给前 {SHOW_ROWS} 行；合计按全部行算。要看别的行，接 OP010 排序或 filter 筛"
    found["rows"] = rows
    return found


__all__ = [
    "CATALOG",
    "ChainRequest",
    "ChainRejectedError",
    "ChainSpec",
    "ComputeError",
    "Data",
    "FREE_REJECTIONS",
    "catalog_text",
    "check_chain",
    "run_chain",
    "run_chains",
]
