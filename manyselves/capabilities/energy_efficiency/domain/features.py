"""Feature records (知识库第 1、2 步): each object's operating features, computed on the series they apply to.

The knowledge base finds loss information in order: step 1 records each object's
features (seven dimensions; the operating ones are periods, base load, steps,
plateaus, couplings, spikes, drift, dispersion and distributions), step 2
computes them with operators that only compute, step 3 reads the results as
observations, and only step 4 matches observations to loss items.  Which
detector runs depends on whether its inputs exist, not on whether anyone
suspects the shape (KB :818).  The loss categories of step 4 are not the
skeleton here (2026-11-19); the features and operators of steps 1 and 2 are
the method (2026-11-28).

Computed here, the cells no lens covered: 1.2.2 负荷台阶, 1.2.3 负荷平台期 and
1.4.2 缓慢漂移, each on the series of an object that applies:

- ``residual``: an object that follows production (rank correlation with the
  lines' daily energy at least P21): its daily energy minus the linear fit on
  the lines' daily energy (KB 1.3.2 生产耦合, 1.4.2 "在同产品、负荷和环境条件下
  观察残差斜率或变点", 4.3.8 条件残差);
- ``batch``: a production line with usable batches: each batch's run intensity
  over its line-and-group median, in time order (KB 1.4.3, 第 7 步特定情况下
  历史最优基准);
- ``raw``: an object with no driver the program knows (no production to
  follow, no weather in the inputs): its daily energy.

Whether a shape can be told from the object's own noise (KB 3.4.9 "偏差小于可
识别误差时，保留为未能区分的差异"; 8.6 "效果与噪声同量级时，延长测量"): the shape
found is measured against the spread of the weekly means of what is left once
it is taken out (samples within a week are not independent, so the week is
the unit), and P47 series of noise drawn like the series' own (a part shared
by each week, the samples' own deviations drawn again) are searched and
measured the same way; a shape stands out when no more than P46 of them give
one as large.  Shuffling the series itself would not do: a plateau made of
whole weeks moves with its weeks into every draw.  The identifiable error of
a window is what windows that long reach in those draws (their 1 − P46
quantile): the longer the window, the less noise it carries.  These
algorithms are the program's choice, not the knowledge base's words.  A shape
is a candidate signal (KB SIGNAL), never a loss by itself; the background to
check comes from KB 3.4.6.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import numpy as np

FEATURES: dict[str, tuple[str, str]] = {
    "1.2.2": ("负荷台阶", "记录台阶前后功率、变化时刻、持续时间及对应设备/工艺状态，先排除倍率、补录和采集问题"),
    "1.2.3": ("负荷平台期", "记录平台期起止、平均功率、波动范围及产品/装载/模式，区分真实稳态与被平均掩盖的启停"),
    "1.4.2": ("缓慢漂移", "在同产品、负荷和环境条件下观察残差斜率或变点，关联校准/检修/设定变化，不凭两期总量认设备退化"),
}
BACKGROUND = {  # KB 3.4.6, verbatim
    "1.2.2": "平台偏高要检查产量、规格、装载、设定和计量边界",
    "1.2.3": "平台偏高要检查产量、规格、装载、设定和计量边界",
    "1.4.2": "缓慢漂移要检查环境、负荷、仪表和控制版本",
}
SERIES_TEXT = {
    "raw": "本表日电量（程序不知道它跟什么走：不随生产，输入里没有天气）",
    "residual": "本表日电量减去按产线日电量线性拟合的值（条件残差：去掉产量的影响）",
    "batch": "批次运行单耗 ÷ 同线同组批次单耗中位，按开工时间排（去掉产品和组的影响）",
}
# KB 1.3.1, recorded on every object: no input format of this pack carries weather, media or indoor service
# conditions, so the cell is unknown and says what is missing (KB 3.2 "缺失写未知；不得用行业常识补成现场事实").
# Which objects respond to the environment is not told by their names (no word list): the cell is on every
# object, and the model lists weather, service demand, control and metering as competing explanations.
ENVIRONMENT = {
    "code": "1.3.1",
    "name": "环境耦合",
    "record": "同步天气、介质、室内服务条件与能耗时标，分相同生产条件看响应和滞后；相关性不直接作因果。",  # KB 1.3.1, verbatim
    "status": "未知",
    "missing": ["与能耗同步时标的天气（室外温度、湿度）", "介质条件（如冷冻水、蒸汽、压缩空气的温度压力）", "室内服务条件（温湿度要求、服务时段和面积）"],
    "why": "输入里没有天气、介质、室内服务条件的数据，程序没法分相同生产条件看响应和滞后；缺失写未知（知识库 3.2），不能排除天气或服务需求的影响",
}
# The other operating features of KB step 1 and where they are read: listed so that every cell is accounted for.
ELSEWHERE: dict[str, tuple[str, str]] = {
    "1.1": ("周期性特征（日、周、班次）", "原始序列：L1 无需求时段、L6 电价时段、L7 星期×钟点画像；特征档案里按天的序列先去掉了各星期几平常的差别（weekday_offsets）；条件残差上的日内周期程序还没算"),
    "1.2.1": ("基准负荷", "L1 停时和批间底功率"),
    "1.3.2": ("生产耦合", "L2c 按产量配日、L4 按产量拟合"),
    "1.4.1": ("尖峰冲击负荷", "L4 异常日（到日为止，日内尖峰程序没算）"),
    "1.4.3": ("离散", "L2a、L2b 同线同组批次的分布"),
    "1.4.4": ("故障特征", "L5 批内停机"),
    "1.5": ("统计分布特征", "各视角的分位参照；条件残差的分布程序还没算"),
}
UNITS = {"raw": "kWh/天", "residual": "kWh/天", "batch": "（单耗 ÷ 组中位）"}


@dataclass
class Series:
    """One object's series for the features: values in time order, the week of each, what one unit is in kWh."""

    meter: str
    kind: str
    values: np.ndarray
    weeks: np.ndarray
    labels: list[str]
    kwh_per_unit: np.ndarray  # kWh for one unit of value on each sample: 1 for daily kWh, median intensity × quantity for a batch
    time: np.ndarray  # days from the first sample (for the drift line)
    minimum: int
    samples: list[Any] = field(default_factory=list)  # day index (daily) or the batch row (batch)


def weekday_adjusted(values: np.ndarray, weekday: np.ndarray) -> tuple[np.ndarray, dict[int, float]]:
    """Daily values with each weekday's usual difference taken out (its median minus the median of all days).

    A window that holds more Sundays than the rest would otherwise sit lower or higher for that alone; a
    step or plateau moves every weekday alike, so it stays.  Returns the adjusted values and the differences.
    """

    overall = float(np.median(values))
    offsets = {int(day): float(np.median(values[weekday == day])) - overall for day in np.unique(weekday)}
    return values - np.array([offsets[int(day)] for day in weekday]), offsets


def _pairs(n: int, minimum: int) -> tuple[np.ndarray, np.ndarray]:
    """Every window [a, b) at least ``minimum`` long, leaving at least ``minimum`` outside."""

    starts, ends = [], []
    for length in range(minimum, n - minimum + 1):
        a = np.arange(0, n - length + 1)
        starts.append(a)
        ends.append(a + length)
    if not starts:
        return np.zeros(0, dtype=int), np.zeros(0, dtype=int)
    return np.concatenate(starts), np.concatenate(ends)


def _window_stats(values: np.ndarray, a: np.ndarray, b: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Mean inside minus mean outside of each window, and that shift × sqrt(L × (n − L) / n) (rows of ``values`` are draws)."""

    n = values.shape[-1]
    sums = np.concatenate([np.zeros(values.shape[:-1] + (1,)), np.cumsum(values, axis=-1)], axis=-1)
    inside = sums[..., b] - sums[..., a]
    length = (b - a).astype(float)
    shift = inside / length - (sums[..., -1:] - inside) / (n - length)
    return shift, shift * np.sqrt(length * (n - length) / n)


def _weeks(weeks: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Each sample's week as 0..K−1, the samples × weeks indicator, and the samples in each week."""

    _labels, index = np.unique(weeks, return_inverse=True)
    indicator = np.zeros((len(weeks), int(index.max()) + 1))
    indicator[np.arange(len(weeks)), index] = 1.0
    return index, indicator, indicator.sum(axis=0)


def _robust_sd(rows: np.ndarray) -> np.ndarray:
    """1.4826 × median absolute deviation along the last axis."""

    center = np.median(rows, axis=-1, keepdims=True)
    return 1.4826 * np.median(np.abs(rows - center), axis=-1)


def _within(residual: np.ndarray, index: np.ndarray, indicator: np.ndarray, counts: np.ndarray) -> np.ndarray:
    """What the samples' own spread around their week adds to a week's mean (pooled over all weeks; rows are draws)."""

    means = residual @ indicator / counts
    spare = len(index) - len(counts)
    if spare <= 0:
        return np.zeros(residual.shape[0])
    pooled = ((residual - means[:, index]) ** 2).sum(axis=1) / spare
    return pooled * float(np.mean(1.0 / counts))


def _week_sd(residual: np.ndarray, index: np.ndarray, indicator: np.ndarray, counts: np.ndarray) -> np.ndarray:
    """The noise a whole week's mean carries (rows are draws): the robust spread of the weekly means of a residual,
    never below what the samples' own spread around their weeks gives (that part rests on every sample, not on a
    few weeks, so it holds the yardstick steady when the weeks share little)."""

    means = residual @ indicator / counts
    return means.std(axis=-1, ddof=1) if means.shape[-1] > 1 else np.zeros(residual.shape[0])


def _window_fit(values: np.ndarray, start: np.ndarray, end: np.ndarray) -> np.ndarray:
    """The series minus one level inside [start, end) and another outside (rows are draws, one window each)."""

    n = values.shape[-1]
    sums = np.concatenate([np.zeros((values.shape[0], 1)), np.cumsum(values, axis=-1)], axis=-1)
    rows = np.arange(values.shape[0])
    inside = sums[rows, end] - sums[rows, start]
    length = (end - start).astype(float)
    position = np.arange(n)[None, :]
    mask = (position >= start[:, None]) & (position < end[:, None])
    fitted = np.where(mask, (inside / length)[:, None], ((sums[:, -1] - inside) / (n - length))[:, None])
    return values - fitted


def _noise_model(values: np.ndarray, residual: np.ndarray, index: np.ndarray, indicator: np.ndarray, counts: np.ndarray) -> tuple[float, float, np.ndarray]:
    """The series' own noise: a part shared by the samples of a week, and a part of each sample.

    The part of each sample is the samples' deviations from their own week's mean in the series as it is,
    drawn again with replacement: a heavy tail (like batches with a stop in them) stays as heavy, and a
    cluster of such samples is not fitted away as if it were a shape.  The shared part is what the weekly
    means of the series, once the shape found is taken out, spread beyond that.  Returns the spread of the
    weekly means, the shared spread and the deviations.
    """

    means = values @ indicator / counts
    deviations = values - means[index]
    week_sd = float(_week_sd(residual[None, :], index, indicator, counts)[0])
    within = float(_within(values[None, :], index, indicator, counts)[0])
    shared = max(week_sd**2 - within, 0.0) ** 0.5
    return week_sd, shared, deviations


def _draw_noise(rng: np.random.Generator, draws: int, index: np.ndarray, shared: float, deviations: np.ndarray) -> np.ndarray:
    weeks = int(index.max()) + 1
    return rng.normal(0.0, 1.0, (draws, weeks))[:, index] * shared + rng.choice(deviations, size=(draws, len(index)))


def scan(values: np.ndarray, weeks: np.ndarray, minimum: int, draws: int, seed: int) -> dict[str, Any] | None:
    """The window that sits highest above the rest, and how often noise like this series' own gives one as high.

    The window is the one whose shift (mean inside − mean outside) is largest once scaled by
    sqrt(L × (n − L) / n), so long and short windows compete fairly.  It is measured against the spread of the
    weekly means of what is left once it is taken out (robust: a few unusual weeks do not set the yardstick;
    samples within a week are not independent, so the week is the unit).  How often noise gives as large a
    ratio comes from ``draws`` series of noise drawn like the series' own (a part shared by each week and a
    part of each sample, both from the series after the window is taken out), searched and scaled the same
    way, so the many windows looked at and the few weeks the spread rests on are both accounted for.  A
    window made of whole weeks is not carried into its own yardstick, as shuffling the series would.

    Returns the window, its shift, the share of draws at least as large, and per draw the largest shift of a
    window as long as the one found, in the series' units (its 1 − alpha quantile is the identifiable shift).
    """

    n = len(values)
    a, b = _pairs(n, minimum)
    if not len(a) or len(np.unique(weeks)) < 2:
        return None
    shift, stat = _window_stats(values, a, b)
    best = int(np.argmax(stat))
    first, last = int(a[best]), int(b[best])
    same = (b - a) == (last - first)
    index, indicator, counts = _weeks(weeks)
    residual = _window_fit(values[None, :], np.array([first]), np.array([last]))
    week_sd, shared, deviations = _noise_model(values, residual[0], index, indicator, counts)
    floor = 1e-12 * (float(np.abs(values).max()) + 1.0)
    observed = float(stat[best]) / max(week_sd, floor)
    rng = np.random.default_rng(seed)
    largest = np.empty(draws)
    same_length = np.empty(draws)
    chunk = max(1, int(4_000_000 // max(len(a), 1)))
    for begin in range(0, draws, chunk):
        noise = _draw_noise(rng, min(chunk, draws - begin), index, shared, deviations)
        null_shift, null_stat = _window_stats(noise, a, b)
        top = np.argmax(null_stat, axis=1)
        spread = np.maximum(_week_sd(_window_fit(noise, a[top], b[top]), index, indicator, counts), floor)
        largest[begin : begin + len(noise)] = null_stat[np.arange(len(noise)), top] / spread
        same_length[begin : begin + len(noise)] = null_shift[:, same].max(axis=1) / spread
    return {
        "start": first,
        "end": last,
        "shift": float(shift[best]),
        "stat": float(stat[best]),
        "share_as_large": float((largest >= observed).mean()) if np.isfinite(observed) else 0.0,
        "null_shift_same_length": same_length * week_sd,
        "noise": {"week_sd": week_sd, "shared_sd": shared, "sample_sd": float(deviations.std())},
    }


def _sse_step(values: np.ndarray, minimum: int) -> float:
    """Residual sum of squares of the best single split (a step), at least ``minimum`` samples each side."""

    n = len(values)
    best = float(((values - values.mean()) ** 2).sum())
    for split in range(minimum, n - minimum + 1):
        left, right = values[:split], values[split:]
        best = min(best, float(((left - left.mean()) ** 2).sum() + ((right - right.mean()) ** 2).sum()))
    return best


def _sse_line(time: np.ndarray, values: np.ndarray) -> float:
    coefficients = np.polyfit(time, values, 1)
    return float(((values - np.polyval(coefficients, time)) ** 2).sum())


def _sse_window(values: np.ndarray, start: int, end: int) -> float:
    inside = values[start:end]
    outside = np.concatenate([values[:start], values[end:]])
    return float(((inside - inside.mean()) ** 2).sum() + ((outside - outside.mean()) ** 2).sum())


def segments(series: Series, draws: int, alpha: float, seed: int) -> tuple[list[dict[str, Any]], dict[str, Any] | None]:
    """The windows above the rest that stand out, strongest first; and the strongest downward one (described only).

    After a window stands out, its own shift (mean inside − mean outside) is taken off its samples, which keep
    their noise (so the same window cannot come back), and the search runs again on what is left, at most n ÷ (2 × minimum) times (each window needs
    ``minimum`` samples inside and out).
    """

    values = series.values.astype(float).copy()
    n = len(values)
    found: list[dict[str, Any]] = []
    for round_number in range(max(1, n // (2 * series.minimum))):
        result = scan(values, series.weeks, series.minimum, draws, seed + round_number)
        if result is None:
            break
        if result["shift"] <= 0 or result["share_as_large"] > alpha:
            if not found:
                found.append({**result, "stands_out": False, "work": values.copy()})
            break
        found.append({**result, "stands_out": True, "work": values.copy()})
        values[result["start"] : result["end"]] -= float(result["shift"])
    down = scan(-series.values.astype(float), series.weeks, series.minimum, draws, seed + 7919)
    return found, down


def drift(series: Series, draws: int, seed: int) -> dict[str, Any] | None:
    """The straight line through the series against time, and how often noise like the series' own gives as steep a rise.

    The slope is measured against what the weekly noise of the series minus the line makes of a slope (each
    week's noise moves every sample of that week); the draws are noise drawn as in ``scan``, fitted and
    scaled the same way.
    """

    values, time = series.values.astype(float), series.time.astype(float)
    if len(values) < 2 * series.minimum or np.ptp(time) <= 0 or len(np.unique(series.weeks)) < 2:
        return None
    slope, intercept = np.polyfit(time, values, 1)
    centred = time - time.mean()
    spread = float((centred**2).sum())
    index, indicator, counts = _weeks(series.weeks)
    leverage = float(np.sqrt(((centred @ indicator) ** 2).sum())) / spread  # slope moved by unit noise on each week

    def slope_sd(rows: np.ndarray, slopes: np.ndarray) -> np.ndarray:
        residual = rows - rows.mean(axis=1, keepdims=True) - slopes[:, None] * centred[None, :]
        return _week_sd(residual, index, indicator, counts) * leverage

    residual = values - (intercept + slope * time)
    week_sd, shared, deviations = _noise_model(values, residual, index, indicator, counts)
    floor = 1e-12 * (float(np.abs(values).max()) + 1.0)
    own_sd = max(float(slope_sd(values[None, :], np.array([slope]))[0]), floor)
    rng = np.random.default_rng(seed)
    noise = _draw_noise(rng, draws, index, shared, deviations)
    null_slopes = noise @ centred / spread
    ratio = null_slopes / np.maximum(slope_sd(noise, null_slopes), floor)
    return {
        "slope": float(slope),
        "intercept": float(intercept),
        "share_as_large": float((ratio >= slope / own_sd).mean()),
        "null_slopes": ratio * own_sd,
        "noise": {"week_sd": week_sd, "shared_sd": shared, "sample_sd": float(deviations.std())},
        "line_sse": _sse_line(time, values),
        "step_sse": _sse_step(values, series.minimum),
    }


def _label_range(series: Series, start: int, end: int) -> tuple[str, str]:
    return series.labels[start], series.labels[end - 1]


def shape_kind(series: Series, start: int, end: int) -> str:
    n = len(series.values)
    if end >= n and start > 0:
        return "台阶：从这天起高，到数据期末没回落"
    if start <= 0 and end < n:
        return "台阶：从数据期开头起偏高，到这段末尾回落"
    return "平台期：有起有止"


def feature_of(series: Series, start: int, end: int) -> str:
    """A window that runs to either end of the data is a step (up from a date, or down at one); one with both ends inside, a plateau."""

    n = len(series.values)
    return "1.2.2" if (end >= n and start > 0) or (start <= 0 and end < n) else "1.2.3"


_OBJECT_LEVEL = ("number", "feature_name", "series", "direction", "of", "unit")  # said once per object or by the feature code


def compact(record: dict[str, Any]) -> dict[str, Any]:
    """A record without its per-sample lists, indices and what its object already says: what the brief and the workbook show."""

    return {
        key: value
        for key, value in record.items()
        if not key.startswith("per_sample") and not key.endswith("_index") and key not in _OBJECT_LEVEL
    }


def down_record(series: Series, down: dict[str, Any] | None, alpha: float) -> dict[str, Any] | None:
    """The strongest window below the rest: described only (a lower period can be a reference the analyst proposes)."""

    if down is None:
        return None
    start, end = down["start"], down["end"]
    first, last = _label_range(series, start, end)
    return {
        "direction": "低于其余时段",
        "first": first,
        "last": last,
        "samples": int(end - start),
        "shift": round(-float(down["shift"]), 4),
        "unit": UNITS[series.kind],
        "share_as_large_in_noise": round(float(down["share_as_large"]), 3),
        "stands_out": bool(down["shift"] > 0 and down["share_as_large"] <= alpha),
    }


def window_record(series: Series, found: dict[str, Any], alpha: float, number: int) -> dict[str, Any]:
    """One window as a feature record (KB 特征档案模板 fields), with the excess against the median outside it."""

    work = found["work"]
    start, end = found["start"], found["end"]
    outside = np.concatenate([work[:start], work[end:]])
    reference = float(np.median(outside))
    upper = float(np.quantile(outside, 0.75))
    inside = work[start:end].astype(float)  # what earlier windows left: overlapping windows do not count the same excess twice
    weights = series.kwh_per_unit[start:end]
    excess = np.clip(inside - reference, 0, None) * weights
    excess_upper = np.clip(inside - upper, 0, None) * weights
    identifiable_shift = float(np.quantile(found["null_shift_same_length"], 1 - alpha))
    feature = feature_of(series, start, end)
    first, last = _label_range(series, start, end)
    plateau_sse = _sse_window(work, start, end)
    line_sse = _sse_line(series.time.astype(float), work)
    return {
        "number": number,
        "feature": feature,
        "feature_name": FEATURES[feature][0],
        "series": series.kind,
        "direction": "高于其余时段",
        "kind": shape_kind(series, start, end),
        "first": first,
        "last": last,
        "samples": int(end - start),
        "of": int(len(series.values)),
        "shift": round(float(found["shift"]), 4),
        "unit": UNITS[series.kind],
        "range": [round(float(np.quantile(inside, 0.1)), 4), round(float(np.quantile(inside, 0.9)), 4)],
        "reference": round(reference, 4),
        "excess_kwh": round(float(excess.sum()), 1),
        "excess_upper_kwh": round(float(excess_upper.sum()), 1),
        "identifiable_kwh": round(max(identifiable_shift, 0.0) * float(weights.sum()), 1),
        "share_as_large_in_noise": round(float(found["share_as_large"]), 3),
        "stands_out": bool(found["stands_out"]),
        "line_fits_as_well": bool(line_sse <= plateau_sse),
        "start_index": int(start),
        "end_index": int(end),
        "per_sample_kwh": [round(float(value), 3) for value in excess],
        "per_sample_upper_kwh": [round(float(value), 3) for value in excess_upper],
    }


def drift_record(series: Series, result: dict[str, Any], alpha: float) -> dict[str, Any]:
    time = series.time.astype(float)
    rise = np.clip(result["slope"] * (time - time[0]), 0, None)
    identifiable_slope = max(float(np.quantile(result["null_slopes"], 1 - alpha)), 0.0)
    weights = series.kwh_per_unit
    stands_out = result["slope"] > 0 and result["share_as_large"] <= alpha
    beyond = np.clip((result["slope"] - identifiable_slope) * (time - time[0]), 0, None)
    return {
        "number": 1,
        "feature": "1.4.2",
        "feature_name": FEATURES["1.4.2"][0],
        "series": series.kind,
        "direction": "上升" if result["slope"] > 0 else "下降",
        "kind": "一条直线：按时间慢慢变",
        "first": series.labels[0],
        "last": series.labels[-1],
        "samples": int(len(series.values)),
        "of": int(len(series.values)),
        "slope_per_day": round(float(result["slope"]), 5),
        "unit": UNITS[series.kind] + "，每天",
        "excess_kwh": round(float((rise * weights).sum()), 1),
        "excess_beyond_kwh": round(float((beyond * weights).sum()), 1),
        "identifiable_kwh": round(float((identifiable_slope * (time - time[0]) * weights).sum()), 1),
        "identifiable_slope_per_day": round(identifiable_slope, 5),
        "share_as_large_in_noise": round(float(result["share_as_large"]), 3),
        "stands_out": bool(stands_out),
        "step_fits_better": bool(result["step_sse"] < result["line_sse"]),
        "per_sample_kwh": [round(float(value), 3) for value in rise * weights],
        "per_sample_beyond_kwh": [round(float(value), 3) for value in beyond * weights],
    }


def method_text(series: Series, draws: int, alpha: float) -> str:
    unit = "批" if series.kind == "batch" else "天"
    adjusted = "" if series.kind == "batch" else "先去掉各星期几平常的差别（各星期几的中位减全部天的中位），"
    return (
        f"在{SERIES_TEXT[series.kind]}上，{adjusted}找比其余时段高的一段（段内、段外各不少于 {series.minimum} {unit}，按“段内均值 − 段外均值”标准化后取最大）；"
        "和本序列去掉这一段以后剩下的噪声比：一周之内的样本不独立，所以按周均值的稳健离散（中位绝对偏差）当尺子，几周不寻常的定不了尺子；"
        f"再按本序列的噪声（每周共有的一部分加每个样本自己的一部分，都按稳健离散估）造 {draws} 组噪声序列，同样找、同样比，"
        f"得到同样大或更大的比例不超过 P46（{alpha:g}）才算分得出。找到一段后把它自己的高出量去掉（噪声留着）再找，直到分不出为止。"
        "可识别误差：这些噪声序列里同样长的一段能高出的量（1 − P46 分位），段越长越小。"
        "缓慢漂移：对时间拟合一条直线，斜率按去掉直线后的周噪声换算的离散比，噪声序列同样拟合、同样比"
    )


__all__ = [
    "BACKGROUND",
    "ELSEWHERE",
    "ENVIRONMENT",
    "FEATURES",
    "SERIES_TEXT",
    "UNITS",
    "Series",
    "compact",
    "down_record",
    "weekday_adjusted",
    "drift",
    "drift_record",
    "feature_of",
    "method_text",
    "scan",
    "segments",
    "shape_kind",
    "window_record",
]
