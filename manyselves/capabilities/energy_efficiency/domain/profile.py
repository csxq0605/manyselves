"""A compact picture of each meter for the model and the register."""

from __future__ import annotations

import statistics
from datetime import datetime, timedelta
from typing import Any

from .inputs import MeterQuality, MeterSpec
from .series import MeterSeries, days_between


def _r(value: float | None, digits: int = 1) -> float | None:
    return None if value is None else round(float(value), digits)


def meter_profile(
    spec: MeterSpec,
    series: MeterSeries,
    quality: MeterQuality,
    period: tuple[datetime, datetime],
) -> dict[str, Any]:
    start, end = period
    whole = series.measure(start, end)
    days = []
    for day in days_between(start, end):
        begin, finish = max(day, start), min(day + timedelta(days=1), end)
        measure = series.measure(begin, finish)
        # Coverage of the whole calendar day, so a day the period cuts short
        # does not read as a full day with little use.
        days.append(
            {
                "date": day.date().isoformat(),
                "energy_kwh": _r(measure.energy_kwh),
                "avg_kw": _r(measure.avg_kw),
                "coverage": round(measure.covered_minutes / (24 * 60), 3),
                "from": begin.strftime("%H:%M") if begin > day else None,
                "until": finish.strftime("%H:%M") if finish < day + timedelta(days=1) else None,
            }
        )
    hours: dict[str, list[list[float]]] = {
        "weekday": [[] for _ in range(24)],
        "weekend": [[] for _ in range(24)],
    }
    hourly_powers: list[float] = []
    for day in days_between(start, end):
        kind = "weekend" if day.weekday() >= 5 else "weekday"
        for hour in range(24):
            begin = day + timedelta(hours=hour)
            finish = begin + timedelta(hours=1)
            if begin < start or finish > end:
                continue
            measure = series.measure(begin, finish)
            if measure.records and measure.avg_kw is not None:
                hours[kind][hour].append(measure.avg_kw)
                hourly_powers.append(measure.avg_kw)
    curve = {
        kind: [_r(statistics.fmean(values)) if values else None for values in buckets]
        for kind, buckets in hours.items()
    }
    return {
        "meter_id": spec.id,
        "name": spec.name,
        "unit_kind": spec.unit_kind,
        "semantics": spec.semantics,
        "interval_minutes": spec.interval_minutes,
        "group": spec.group,
        "production_machines": spec.production_machines,
        "period_energy_kwh": _r(whole.energy_kwh),
        "period_avg_kw": _r(whole.avg_kw),
        "period_coverage": round(whole.coverage, 4),
        "days": days,
        "hour_of_day_kw": curve,
        "max_hourly_kw": _r(max(hourly_powers)) if hourly_powers else None,
        "quality_notes": quality.notes(),
    }


def _num(value: float) -> str:
    """A number as written: fixed point, no exponent, no trailing zeros."""

    text = f"{value:.1f}".rstrip("0").rstrip(".")
    return "0" if text == "-0" else text


def _value(day: dict[str, Any], unit_kind: str) -> str:
    if unit_kind == "energy":
        value = day["energy_kwh"]
        return "无数据" if value is None else _num(value)
    value = day["avg_kw"]
    return "无数据" if value is None else f"{_num(value)} kW"


__all__ = [
    "meter_profile",
]
