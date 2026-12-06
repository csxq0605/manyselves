"""The lenses step of energy-candidates, and what every brief carries about the site.

``lens_step`` runs every lens (the program's differences, the base and the
ruler) and saves them; the diagnosis copies only these files from the run.
The rest is the context the diagnosis's briefs are built from: the survey
answers and the inferences about the data (``_context``), the axes of the
grid (``_axes``), a meter's overview (``_meter_overview``) and the
stop-versus-run facts (``_probe_context``).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np

from .caliber import object_facts
from .company_model import brief_task
from .foundation import load_foundation
from .grid import PHASE_LABELS, PLANT_BY_POWER, Grid, load_grid
from .ledger import compose
from .lenses import ANALYSIS_DIR, run_lenses, save_lenses
from .specs import DRIVERS, REFERENCE_TYPES, RESIDUAL_TYPES
from .store import SiteData


def _fact_rows(site: SiteData) -> list[dict[str, Any]]:
    return [
        {"id": fact.id, "topic": fact.topic, "answer": fact.answer, "status": fact.status, "confirmed": fact.confirmed}
        for fact in site.facts() or []
    ]


def brief_assumptions(site: SiteData) -> list[dict[str, Any]]:
    """The inferences about what the data measures: a drafted one gives its reasoning and fact ids, not the facts' full text."""

    keys = ("id", "topic", "inference", "origin", "meter_ids", "affects")
    listed = []
    for entry in site.assumptions():
        row = {key: entry[key] for key in keys if entry.get(key)}
        if entry.get("origin") == "drafted":
            row["reasoning"] = entry.get("reasoning", "")
            row["basis_fact_ids"] = entry.get("basis_fact_ids", [])
        else:
            row["basis"] = entry["basis"]
        listed.append(row)
    return listed


def _context(site: SiteData) -> dict[str, Any]:
    """What every brief carries about the site: the survey answers, the inferences about the data, the task and the focus."""

    context: dict[str, Any] = {"facts": _fact_rows(site), "assumptions": brief_assumptions(site)}
    objects = object_facts(site)
    if objects:
        # The objects' attributes the survey states, in its own words and checked against them (2026-11-29).
        context["objects"] = objects
    task = brief_task(site)
    if task:
        context["task"] = task
    focus = (site.task_scope() or {}).get("focus")
    if focus:
        context["focus"] = focus
    return context


def _axes(grid: Grid) -> dict[str, Any]:
    return {
        "period": {"first_day": grid.day_keys[0] if grid.day_keys else None, "last_day": grid.day_keys[-1] if grid.day_keys else None},
        "step_hours": grid.step_h,
        "plant": PLANT_BY_POWER,
        "registered": grid.plant_states,
        "lines": grid.lines,
        "bands": ["OFF", "LOW", "RUN"],
        "phases": PHASE_LABELS,
        "tariff": grid.tariff_names,
        "weekdays": "1 是周一，7 是周日",
        "clock": "HH:MM-HH:MM，可跨零点",
        "day_status": ["OPERATING", "REST"],
        "reference_types": REFERENCE_TYPES,
        "residual_types": RESIDUAL_TYPES,
        "drivers": {**DRIVERS, "<表编号>": "另一块表的日电量"},
    }


def _meter_overview(grid: Grid, meter_id: str, rho: float | None, pws: dict[str, Any] | None) -> dict[str, Any]:
    energy = grid.energy_of(meter_id)
    total = float(energy.sum())
    blocks = np.bincount(grid.minute // 360, weights=energy, minlength=4)
    weekdays = np.bincount(grid.weekday - 1, weights=energy, minlength=7)
    return {
        "meter": meter_id,
        "name": grid.names.get(meter_id, ""),
        "is_line": meter_id in grid.line_index,
        "energy_kwh": round(total, 1),
        "data_coverage": round(grid.coverage(meter_id), 4),
        "mean_kw": round(float(grid.power_of(meter_id)[grid.ok_of(meter_id)].mean()), 2) if grid.ok_of(meter_id).any() else None,
        "plant_stop_kwh": round(float(energy[grid.stop].sum()), 1),
        "clock_share": {label: round(float(blocks[number]) / total, 3) if total else None for number, label in enumerate(("0-6点", "6-12点", "12-18点", "18-24点"))},
        "weekday_share": {"一二三四五六日"[number]: round(float(weekdays[number]) / total, 3) if total else None for number in range(7)},
        "production_correlation": None if rho is None else round(rho, 3),
        "stop_vs_run": None if pws is None else {key: pws.get(key) for key in ("stop_kw", "run_kw", "ratio", "stop_share")},
    }


def lens_step(workspace: Path, run_id: str) -> dict[str, Any]:
    """Run every lens, save the differences, and say how many there are."""

    site = SiteData(workspace, run_id)
    grid = load_grid(site)
    foundation = load_foundation(site)
    confirmations = site.confirmations()
    run = run_lenses(grid, foundation, site.parameter_set(), list(confirmations.confirmations) if confirmations else [])
    save_lenses(site.path(ANALYSIS_DIR), run)
    return {"run_id": run_id, "summary": compose(site).summary()}


def _probe_context(site: SiteData) -> dict[str, Any]:
    foundation = load_foundation(site)
    return {row["meter"]: row for row in foundation.rows("PWS")} if "PWS" in foundation.tables else {}


__all__ = [
    "brief_assumptions",
    "lens_step",
]
