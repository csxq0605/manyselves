"""The steps of the analysis as tools: S1 lenses, S2 items per system, S3 apply, S4 residual rounds, S5 judgments.

The analyst proposes the loss items and the program computes them: S1 runs
the lenses (the program's differences, the base and the ruler); in S2 the
analyst reads one system's differences, one lens at a time with its meters
side by side, and proposes items, each adopting differences or bringing a
reference spec, and says why every difference, the small ones too, is or is
not part of an item (a large difference no item adopts is still a row, at
most pending: the analyst can only add); S3
computes every item over the whole period, with the stability checks and
the proposal's cause tests, and screens the rows; S4 asks about the largest excess no item
explains; S5 is one round of judgments on every computed row with an excess,
the small ones too, per event (2026-11-28): the program groups the rows that
share their energy on one meter into candidate events (``events``) and the
model hands in one card per event (split into several when it holds
independent things): each row's relation to the event and the carrier of its
amount, the grading (EveryMe 0.5's mechanism states with the knowledge
base's necessary evidence and competing explanations, ``grading``), the
causes, a suggested choice and the point the person has to decide, with
read-only tools under a quota per event (P54, ``desk``); then the model
drafts what the person should look at first.  The screening is a check fact
on each row; only a person's mark or rule decides what is kept.

Each step is deterministic around the model's turns.  The program writes a
brief, the model answers, the program checks the answer (sent back once
when something blocks), settles it and recomputes the ledger.  Briefs are
saved so the checks compare against what was asked.
"""

from __future__ import annotations

from collections import defaultdict
from functools import lru_cache
from pathlib import Path
from typing import Any

import numpy as np
import yaml
from pydantic import ValidationError

from .caliber import object_facts
from .company_model import brief_task
from .desk import METER_TOOL, REGISTERED_TOOL
from .events import FAMILIES, build_events, carrier_of, family_of_lens, load_events, save_events, shares_with
from .features import ENVIRONMENT
from .frames import card_frame, row_tests, shared_citable
from .foundation import load_foundation
from .grading import CITABLE, STATE_ORDER, grade_issues, kb_competing, scope_problem
from .grid import PHASE_LABELS, PLANT_BY_POWER, Grid, load_grid
from .handles import handle_part
from .items import full_id, load_item_records, save_item_records
from .ledger import (
    ROUNDS_FILE,
    Ledger,
    compose,
    ledger_record,
    load_rounds,
    load_spec_records,
    save_spec_records,
    step_change_problems,
    system_of,
    systems,
    write_ledger,
)
from .lenses import ANALYSIS_DIR, LENSES, Candidate, run_lenses, save_lenses
from .preparation import PARAMETER_BY_KEY, ROLES
from .probes import RESULT_LABELS, TEST_TYPES, decompose, result_label, run_reading, run_test
from .screen import RULES, single_segment
from .specs import (
    DRIVERS,
    REFERENCE_TYPES,
    RESIDUAL_TYPES,
    Basis,
    DriverSpec,
    GroupingSpec,
    ReferenceSpec,
    ResidualSpec,
    basis_issues,
    confirmed_quote,
    spec_problems,
    unsourced_numbers,
)
from .store import SiteData, read_json, write_json
from .submissions import (
    EVIDENCE_LEVELS,
    GRADE_STATES,
    OUTSIDE_KB,
    PRIORITIES,
    RELATIONS,
    SUGGESTIONS,
    Cause,
    EventCause,
    EventJudgment,
    ItemsSubmission,
    JudgmentSubmission,
    LookPlan,
    LookSubmission,
    ResidualSubmission,
)

BRIEFS_DIR = f"{ANALYSIS_DIR}/briefs"
LOOKS_FILE = "looks.json"
JUDGMENTS_FILE = "judgments.json"

ROUND_LIMIT = 3  # the workflow holds three residual rounds; P33 can lower it


@lru_cache(maxsize=1)
def kb_reference() -> list[dict[str, Any]]:
    """The knowledge base's step-4 items as reference text: scope, evidence and pitfalls (never a checklist)."""

    data = yaml.safe_load(Path(__file__).with_name("kb_categories.yaml").read_text(encoding="utf-8"))
    return [
        {key: entry[key] for key in ("id", "title", "scope", "evidence", "evidence_items", "pitfalls") if key in entry}
        for entry in data["categories"]
    ]


def _save_brief(site: SiteData, brief: dict[str, Any]) -> None:
    write_json(site.path(f"{BRIEFS_DIR}/{brief['key']}.json"), brief)


def _brief(site: SiteData, key: str) -> dict[str, Any]:
    path = site.path(f"{BRIEFS_DIR}/{key}.json")
    if not path.is_file():
        raise ValueError(f"no brief {key} in run {site.run_id}")
    return read_json(path)


def _facts(site: SiteData) -> dict[str, Any]:
    return {fact.id: fact for fact in site.facts() or []}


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


def _preferences(ledger: Ledger, keys: tuple[str, ...]) -> list[dict[str, Any]]:
    return [
        {"id": PARAMETER_BY_KEY[key].id, "key": key, "value": ledger.params.value(key), "rule": PARAMETER_BY_KEY[key].rule}
        for key in keys
    ]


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


def _candidate_brief(ledger: Ledger, candidate_id: str, full: bool) -> dict[str, Any]:
    """One row of a loss item: what the program computed for it over the whole period."""

    candidate = ledger.by_id[candidate_id]
    screen = ledger.screening[candidate_id]
    entry: dict[str, Any] = {
        "id": candidate.id,
        "item": candidate.item,
        "lens": candidate.lens,
        "lens_name": LENSES.get(candidate.lens, (candidate.lens, ""))[0],
        "meter": candidate.meter,
        "title": candidate.title,
        "excess_kwh": round(candidate.excess, 1),
        "default": candidate.default,
        "screen": f"{screen['result']}（{screen['rule']} {screen['reason']}）",
    }
    if not full:
        return entry
    entry["meter_name"] = ledger.grid.names.get(candidate.meter, "")
    entry["meter_group"] = ledger.grid.groups.get(candidate.meter)
    details = {key: value for key, value in candidate.details.items() if key != "stability"}
    entry.update(
        {
            "selection": candidate.selection,
            "levels": candidate.levels,
            "conservative": candidate.conservative,
            "money": None if candidate.money is None else round(candidate.money, 1),
            "in_totals": candidate.in_union,
            "notes": candidate.notes,
            "overlaps": ledger.overlaps.get(candidate.id, [])[:5],
            "event_overlaps": ledger.event_overlaps(candidate.id),
            "decomposition": decompose(ledger.grid, candidate, ledger.lens_run.batches),
            "stability": candidate.details.get("stability"),
            "check_facts": [fact["text"] for fact in screen.get("facts", [])],
            "environment": {key: ENVIRONMENT[key] for key in ("code", "name", "status", "missing")},
            "single_segment": single_segment(candidate),
            "details": details,
        }
    )
    return entry


SMALL_DIFFERENCE = "低于定位线 P36（扣掉人确认的剩余规则 P40 后）：只给概要；采用了照样成行、进逐行分级；放下了不成行，列在选择表最后的小差额清单里给人看；可以和别的放进同一个参照规格"


def _difference_brief(ledger: Ledger, difference_id: str) -> dict[str, Any]:
    """One program difference as the analyst reads it before proposing items.

    A difference whose own row would be screened invalid on its size (not in
    ``must_answer``) comes without its decomposition and details.
    """

    difference = ledger.difference_by_id[difference_id]
    entry: dict[str, Any] = {
        "id": difference.id,
        "lens": difference.lens,
        "lens_name": LENSES.get(difference.lens, (difference.lens, ""))[0],
        "meter": difference.meter,
        "part": difference.part,
        "title": difference.title,
        "selection": difference.selection,
        "excess_kwh": round(difference.excess, 1),
        "levels": difference.levels,
        "default": difference.default,
        "conservative": difference.conservative,
        "in_totals": difference.in_union,
        "money": None if difference.money is None else round(difference.money, 1),
        "notes": difference.notes,
        "overlaps": ledger.difference_overlaps.get(difference.id, [])[:5],
        "adopted_by": ledger.adopted.get(difference.id),
    }
    if difference.id in ledger.unclaimed:
        entry["unclaimed"] = True  # a row of a program item of its own (D-…), at most pending; the task text says so once
    if difference.id not in ledger.must_answer:
        return {**entry, "small": SMALL_DIFFERENCE}
    return {**entry, "decomposition": decompose(ledger.grid, difference, ledger.lens_run.batches), "details": difference.details}


def _item_summary(ledger: Ledger, item_id: str) -> dict[str, Any]:
    item = ledger.items[item_id]
    proposal = item["proposal"]
    return {
        "id": item_id,
        "origin": item["origin"],
        "source": item.get("source", "model"),
        "title": proposal.get("title", ""),
        "rows": item.get("rows", []),
        "meters": sorted({ledger.by_id[row].meter for row in item.get("rows", []) if row in ledger.by_id}),
        "finding": proposal.get("finding", ""),
        "reasoning": proposal.get("reasoning", ""),
        "causes": proposal.get("causes", []),
        "missing_info": proposal.get("missing_info", ""),
        "related": proposal.get("related", []),
        "set_aside": item.get("set_aside"),
    }


# S1 ------------------------------------------------------------------------------


def lens_step(workspace: Path, run_id: str) -> dict[str, Any]:
    """S1: run every lens, compose the ledger and write one look brief per system."""

    site = SiteData(workspace, run_id)
    grid = load_grid(site)
    foundation = load_foundation(site)
    confirmations = site.confirmations()
    run = run_lenses(grid, foundation, site.parameter_set(), list(confirmations.confirmations) if confirmations else [])
    save_lenses(site.path(ANALYSIS_DIR), run)
    save_spec_records(site, [])
    save_item_records(site, [], [])
    write_json(site.path(f"{ANALYSIS_DIR}/{ROUNDS_FILE}"), {"rounds": []})
    ledger = compose(site)
    write_ledger(site, ledger)
    briefs = look_briefs(site, ledger)
    for brief in briefs:
        _save_brief(site, brief)
    return {"run_id": run_id, "summary": ledger.summary(), "briefs": briefs}


def _feature_brief(ledger: Ledger, meters: list[str]) -> dict[str, Any]:
    """The feature records (KB steps 1 and 2) of the system's meters, with what they are and where the other features are read."""

    features = ledger.lens_run.notes.get("features") or {}
    if not features:
        return {}
    return {
        **{key: features[key] for key in ("what", "features", "series", "method", "elsewhere") if key in features},
        "objects": [entry for entry in features.get("objects", []) if entry["meter"] in meters],
    }


def _lens_table(ledger: Ledger, ids: list[str]) -> list[dict[str, Any]]:
    """The system's differences one lens at a time, every meter of the lens on one line each: the same mechanism side by side."""

    table: dict[str, list[dict[str, Any]]] = {}
    must = set(ledger.must_answer)
    for item in ids:
        difference = ledger.difference_by_id[item]
        table.setdefault(difference.lens, []).append(
            {"id": item, "meter": difference.meter, "part": difference.part, "excess_kwh": round(difference.excess, 1), "large": item in must}
        )
    return [{"lens": lens, "name": LENSES.get(lens, (lens, ""))[0], "differences": rows} for lens, rows in table.items()]


def look_briefs(site: SiteData, ledger: Ledger) -> list[dict[str, Any]]:
    grid = ledger.grid
    foundation = load_foundation(site)
    pws = {row["meter"]: row for row in foundation.rows("PWS")} if "PWS" in foundation.tables else {}
    context = _context(site)
    must = set(ledger.must_answer)
    briefs = []
    for number, (system, meters) in enumerate(sorted(systems(grid).items()), start=1):
        ids = [difference.id for difference in ledger.differences if difference.meter in meters and difference.excess > 0]
        # One lens after another, the meters of a lens side by side (largest first within it): the 946b4f3 run's
        # three residual rounds (8.4 of its 54 minutes, one after another) adopted 32 rows, every one a difference of
        # a lens the look had already adopted on another meter (L5 on E08 only, D1 on E09 only, L2b on E05 and E08,
        # L1 stop on four of five meters); the look's brief listed them all, sorted by size across lenses.
        order = {lens: number for number, lens in enumerate(LENSES)}
        ids.sort(key=lambda item: (order.get(ledger.difference_by_id[item].lens, len(order)), -ledger.difference_by_id[item].excess))
        briefs.append(
            {
                "key": f"look-{handle_part(system)}",
                "run_id": site.run_id,
                "kind": "system",
                "system": system,
                "item_prefix": f"S{number}",
                "meters": [_meter_overview(grid, meter_id, ledger.lens_run.driven.get(meter_id), pws.get(meter_id)) for meter_id in meters],
                "lenses": {lens: LENSES[lens][1] for lens in LENSES},
                "by_lens": _lens_table(ledger, ids),
                "differences": [_difference_brief(ledger, item) for item in ids],
                "must_answer": [item for item in ids if item in must],
                "triggers": [trigger for trigger in ledger.triggers if trigger["system"] == system or set(trigger["meters"]) & set(meters)],
                "features": _feature_brief(ledger, meters),
                **context,
                "kb": kb_reference(),
                "axes": _axes(grid),
                "roles": ROLES,
                "test_types": TEST_TYPES,
                "preferences": _preferences(ledger, ("plant_stop_fraction", "idle_floor_quantile", "elasticity_trigger", "trigger_min_share", "screen_min_kwh")),
            }
        )
    return briefs


# Checks --------------------------------------------------------------------------


def _spec_index(submission: Any) -> dict[str, Any]:
    return {spec.id: spec for spec in submission.specs}


def _known_numbers(ledger: Ledger) -> list[float]:
    return [c.excess for c in ledger.differences] + [c.excess for c in ledger.candidates]


def _common_issues(site: SiteData, ledger: Ledger, submission: Any, meters: set[str] | None) -> tuple[list[dict[str, str]], list[dict[str, str]], dict[str, list[str]]]:
    facts = _facts(site)
    issues: list[dict[str, str]] = []
    hints: list[dict[str, str]] = []
    problems: dict[str, list[str]] = {}
    seen: set[str] = set()
    foundation = load_foundation(site)
    groups = {row["group"] for row in foundation.rows("GRP")} if "GRP" in foundation.tables else set()
    known = set(ledger.items) | set(ledger.by_id)
    taken = {(record["spec"]["id"]) for record in load_spec_records(site) if record.get("accepted") and record["spec"].get("kind") == "reference"}
    for spec in submission.specs:
        if spec.id in seen:
            issues.append({"key": f"spec {spec.id}", "problem": "规格编号重复"})
        seen.add(spec.id)
        found = spec_problems(ledger.grid, spec, groups, known, meters)
        if isinstance(spec, ReferenceSpec) and meters is None and spec.id in taken:
            found.append(f"参照规格编号 {spec.id} 已经用过，换一个")
        problems[spec.id] = found
        issues += [{"key": f"spec {spec.id}", "problem": text} for text in found]
        issues += basis_issues(getattr(spec, "basis", []), facts, f"spec {spec.id}", ledger.grid)
        for text in unsourced_numbers(spec.why, _known_numbers(ledger)):
            hints.append({"key": f"spec {spec.id}", "problem": f"“{text}”不是程序算的数；数由程序按规格算，why 里不用写"})
    return issues, hints, problems


def _item_issues(
    site: SiteData,
    ledger: Ledger,
    submission: Any,
    meters: set[str] | None,
    spec_problems_by_id: dict[str, list[str]],
    *,
    prose: bool = True,
    owners: bool = True,
    local_ids: list[str] | None = None,
) -> tuple[dict[str, list[str]], list[dict[str, str]]]:
    """Per proposed item: what blocks it (an item with a blocker is not computed), and hints.

    ``prose`` False checks a plan's items (no causes or text yet); ``owners`` False leaves out whether each
    reference spec hangs on one item (a few items of a plan, the plan checked that); ``local_ids`` are the
    item ids a related entry may name (the whole plan's when a few of its items are written).
    """

    facts = _facts(site)
    specs = _spec_index(submission)
    local = [proposal.id for proposal in submission.items]
    known_local = set(local_ids if local_ids is not None else local)
    existing = set(ledger.items)
    blocks: dict[str, list[str]] = defaultdict(list)
    hints: list[dict[str, str]] = []
    adopted_here: dict[str, str] = {}
    spec_owner: dict[str, list[str]] = defaultdict(list)
    for proposal in submission.items:
        problems = blocks[proposal.id]
        if local.count(proposal.id) > 1:
            problems.append("项编号重复")
        if not proposal.differences and not proposal.spec:
            problems.append("每项要采用至少一条程序差额（differences），或交一条参照规格（spec）")
        for difference_id in proposal.differences:
            difference = ledger.difference_by_id.get(difference_id)
            if difference is None:
                problems.append(f"没有程序差额 {difference_id}")
                continue
            if meters is not None and difference.meter not in meters:
                problems.append(f"差额 {difference_id} 不是本系统的表（{sorted(meters)}）")
            if difference.excess <= 0:
                problems.append(f"差额 {difference_id} 没有超出")
            if difference_id in ledger.adopted:
                problems.append(f"差额 {difference_id} 已被项 {ledger.adopted[difference_id]} 采用")
            elif difference_id in adopted_here:
                problems.append(f"差额 {difference_id} 也被本次的项 {adopted_here[difference_id]} 采用：一条差额只归一项")
            else:
                adopted_here[difference_id] = proposal.id
        if proposal.spec:
            spec = specs.get(proposal.spec)
            if spec is None:
                problems.append(f"spec 写的 {proposal.spec} 不在本次提交的 specs 里")
            elif not isinstance(spec, ReferenceSpec):
                problems.append(f"spec 要写参照规格（kind reference），{proposal.spec} 是 {spec.kind}")
            else:
                spec_owner[proposal.spec].append(proposal.id)
                if spec_problems_by_id.get(proposal.spec):
                    problems.append(f"参照规格 {proposal.spec} 算不了：{'；'.join(spec_problems_by_id[proposal.spec])}")
        if not prose:
            continue
        kinds = {cause.kind for cause in proposal.causes}
        if kinds <= {"loss"}:
            problems.append("causes 里至少要有一条不是损耗的解释（necessary、data 或 external）：程序算出的超出不一定是损耗")
        cause_ids = [cause.id for cause in proposal.causes]
        if len(set(cause_ids)) != len(cause_ids):
            problems.append("原因编号重复")
        for cause in proposal.causes:
            problems += [issue["problem"] for issue in basis_issues(cause.basis, facts, cause.id, ledger.grid)]
        unknown = [item for item in proposal.related if item not in known_local and item not in existing]
        if unknown:
            problems.append(f"related 里的 {unknown} 不是本次的项，也不是已有项的完整编号")
        numbers = _known_numbers(ledger)
        for text in (proposal.title, proposal.finding, proposal.reasoning):
            for found in unsourced_numbers(text, numbers):
                hints.append({"key": f"item {proposal.id}", "problem": f"“{found}”和程序算的数对不上；数由程序在全期算，文字里不用写"})
    for spec in submission.specs if owners else []:
        if isinstance(spec, ReferenceSpec):
            owned = spec_owner.get(spec.id, [])
            if len(owned) != 1:
                blocks[f"spec {spec.id}"].append("参照规格要挂在一个项上（项的 spec 写它的编号），不能没有，也不能挂在几项上" if not owned else f"参照规格挂在了几项上：{owned}")
    return {key: value for key, value in blocks.items() if value}, hints


def _answer_issues(
    answers: list[Any],
    field: str,
    expected: list[str],
    specs: dict[str, Any],
    local_items: set[str],
    questions: list[Any],
    needs_specs: dict[str, tuple[type, ...]],
    needs_items: tuple[str, ...],
) -> list[dict[str, str]]:
    issues = []
    counts: dict[str, int] = defaultdict(int)
    for answer in answers:
        target = getattr(answer, field)
        counts[target] += 1
        if target not in expected:
            issues.append({"key": f"{field} {target}", "problem": f"说明包里没有这个编号（有：{expected}）"})
            continue
        for spec_id in answer.specs:
            if spec_id not in specs:
                issues.append({"key": f"{field} {target}", "problem": f"写的规格 {spec_id} 不在本次提交的 specs 里"})
        for item_id in answer.items:
            if item_id not in local_items:
                issues.append({"key": f"{field} {target}", "problem": f"写的项 {item_id} 不在本次提交的 items 里"})
        needed = needs_specs.get(answer.disposition)
        if needed and not any(isinstance(specs.get(spec_id), needed) for spec_id in answer.specs):
            names = "、".join({ReferenceSpec: "参照", ResidualSpec: "剩余解释", GroupingSpec: "可比分组", DriverSpec: "驱动假设"}[kind] for kind in needed)
            issues.append({"key": f"{field} {target}", "problem": f"处置 {answer.disposition} 要在 specs 里交{names}规格并写进本条的 specs"})
        if answer.disposition in needs_items and not [item for item in answer.items if item in local_items]:
            issues.append({"key": f"{field} {target}", "problem": f"处置 {answer.disposition} 要提一个项（items 里写本次提交的项编号）"})
        if answer.disposition == "needs_data":
            asked = any(target in question.settles for question in questions)
            requested = any(getattr(specs.get(spec_id), "request", "") for spec_id in answer.specs)
            if not asked and not requested:
                issues.append({"key": f"{field} {target}", "problem": "要补资料的写一条现场问题（settles 写本编号），或在规格里写 request"})
    for target in expected:
        if counts[target] == 0:
            issues.append({"key": f"{field} {target}", "problem": "没有处置：说明包里每个都要写一条"})
        elif counts[target] > 1:
            issues.append({"key": f"{field} {target}", "problem": "写了不止一条"})
    return issues


TRIGGER_NEEDS = {
    "comparable_group": (GroupingSpec,),
    "driver": (DriverSpec, ResidualSpec),
}
SLICE_NEEDS = {"explained": (ResidualSpec,)}


def _set_aside_issues(brief: dict[str, Any], ledger: Ledger, parsed: LookSubmission) -> list[dict[str, str]]:
    """Every difference of the brief is adopted by an item of this submission or set aside, once.

    The small ones too: a difference nobody answers waits for the residual rounds, which run one after another and
    re-read everything (the 946b4f3 run: three rounds, 8.4 minutes, all 32 of their rows differences the look had
    listed).  Each program finding gets a disposition, as a code-scanning alert is fixed or dismissed with a reason
    (SARIF suppressions with a justification; GitHub code scanning's dismissal reasons).  A small one set aside is
    not a row: it is listed for the person at the end of the choice table, with the reason, and its energy counts as
    answered (not left to the residual rounds, 2026-11-30); a large one is a row whatever the answer (the analyst can
    only add).
    """

    issues = []
    adopted = {difference for proposal in parsed.items for difference in proposal.differences}
    meters = {entry["meter"] for entry in brief["meters"]}
    counts: dict[str, int] = defaultdict(int)
    for entry in parsed.set_aside:
        counts[entry.difference] += 1
        difference = ledger.difference_by_id.get(entry.difference)
        if difference is None or difference.meter not in meters:
            issues.append({"key": f"set_aside {entry.difference}", "problem": "不是本系统的程序差额"})
        elif entry.difference in adopted:
            issues.append({"key": f"set_aside {entry.difference}", "problem": "这条差额已被本次的项采用，不用再写暂不立项"})
    large = set(brief["must_answer"])
    for difference_id in [entry["id"] for entry in brief["differences"]]:
        if difference_id in ledger.adopted:
            continue
        if difference_id not in adopted and counts[difference_id] == 0:
            what = "够大的程序差额" if difference_id in large else "这条差额低于定位线 P36，也"
            issues.append({"key": f"difference {difference_id}", "problem": f"{what}要交代：被某项采用（differences），或在 set_aside 写为什么暂不立项"})
        elif counts[difference_id] > 1:
            issues.append({"key": f"difference {difference_id}", "problem": "set_aside 里写了不止一条"})
    return issues


def check_look(workspace: Path, run_id: str, key: str, submission: dict[str, Any], plan: bool = False) -> dict[str, Any]:
    """A system's look or a residual round; ``plan`` checks a look's plan (every structure, no item text yet)."""

    site = SiteData(workspace, run_id)
    brief = _brief(site, key)
    ledger = compose(site)
    if brief["kind"] == "system":
        parsed: Any = (LookPlan if plan else LookSubmission).model_validate(submission)
        meters: set[str] | None = {entry["meter"] for entry in brief["meters"]}
    else:
        parsed = ResidualSubmission.model_validate(submission)
        meters = None
    issues, hints, spec_problems_by_id = _common_issues(site, ledger, parsed, meters)
    blocks, item_hints = _item_issues(site, ledger, parsed, meters, spec_problems_by_id, prose=not plan)
    hints += item_hints
    for label, problems in blocks.items():
        issues += [{"key": label if label.startswith("spec ") else f"item {label}", "problem": text} for text in problems]
    if parsed.key != key:
        issues.append({"key": "key", "problem": f"key 要原样写 {key}"})
    specs = _spec_index(parsed)
    local_items = {proposal.id for proposal in parsed.items}
    if brief["kind"] == "system":
        expected = [trigger["id"] for trigger in brief["triggers"]]
        issues += _answer_issues(parsed.triggers, "trigger", expected, specs, local_items, parsed.site_questions, TRIGGER_NEEDS, ("possible_waste",))
        issues += _set_aside_issues(brief, ledger, parsed)
        if not parsed.mechanisms:
            issues.append({"key": "mechanisms", "problem": "每个系统都要做一次领域先验和问卷检查：列出本系统该看的机理，各写结果"})
        facts = _facts(site)
        for number, mechanism in enumerate(parsed.mechanisms, start=1):
            label = f"mechanism {number}"
            if mechanism.outcome == "item" and not [item for item in mechanism.items if item in local_items]:
                issues.append({"key": label, "problem": "结果写 item 要在 items 里写本次提交的项编号"})
            issues += basis_issues(mechanism.basis, facts, label, ledger.grid)
    else:
        expected = [entry["id"] for entry in brief["slices"]]
        issues += _answer_issues(parsed.slices, "slice", expected, specs, local_items, parsed.site_questions, SLICE_NEEDS, ("new_item",))
    return {"ok": not issues, "issues": issues, "hints": hints}


def settle(first_submission: dict[str, Any], first_check: dict[str, Any], corrected: dict[str, Any], errors: dict[str, Any]) -> dict[str, Any]:
    """Keep the corrected answer when the correction round returned one; otherwise the first."""

    attempt = next(iter(corrected.values()), None)
    notes = []
    if attempt is not None:
        submission, check, used = attempt["submission"], attempt["check"], True
    else:
        submission, check, used = first_submission, first_check, False
        if errors:
            notes.append("退回修改的那一轮失败了，保留第一次的答复：" + "；".join(str(value)[:200] for value in errors.values()))
    if check.get("issues"):
        notes.append("核对仍有问题，有问题的项和规格不算数：" + "；".join(f"{issue['key']}：{issue['problem']}" for issue in check["issues"][:10]))
    return {"submission": submission, "check": check, "corrected": used, "notes": notes}


def settle_checked(submission: dict[str, Any], problems: list[dict[str, Any]], fixed: bool, fix_error: str | None) -> dict[str, Any]:
    """``settle`` for an answer its model step's rules checked: the version the step kept, its check as the rules found it.

    The rules (``rules/candidates.py``) give ``check_look``'s issues as hard problems and its hints as soft ones, each
    with its key as ``where``; the check is put back in that shape.
    """

    check = {
        "ok": not any(problem["severity"] == "hard" for problem in problems),
        "issues": [{"key": problem["where"], "problem": problem["message"]} for problem in problems if problem["severity"] == "hard"],
        "hints": [{"key": problem["where"], "problem": problem["message"]} for problem in problems if problem["severity"] == "soft"],
    }
    corrected = {"correction": {"submission": submission, "check": check}} if fixed else {}
    return settle(submission, check, corrected, {"correction": fix_error} if fix_error else {})


# S2 read once, written a few items at a time --------------------------------------
#
# The 946b4f3 run's looks were one request per system: 生产工艺 thought 16,384 tokens (the cap) and then wrote 18,869
# tokens of items, 326 seconds; the next step waited for it.  Tokens come out at about 108 a second whatever the
# input, so the wait is the length of the longest answer.  Now the look reads once and hands in a plan (every item's
# differences or spec, the set-asides, the triggers, the mechanisms, the specs: everything the check of coverage
# needs); the items' text is written a few items per request, each forked from that reading, all at once (as the
# judging writes its events; Skeleton-of-Thought, arXiv 2307.15337).  The plan is checked and sent back before any
# item is written, so a coverage problem costs a short answer, not the whole look again.

ITEMS_PER_REQUEST = 4  # about 3.5K tokens of text a request; each fork also re-reads its way in (1–3K)


def _item_groups(ledger: Ledger, plan: LookPlan, key: str) -> dict[str, list[dict[str, Any]]]:
    """The plan's items a few to a request: the same family together (by the first difference's lens), in the plan's order.

    A group is named under its look's key: each group writes in a conversation forked under that name, and the
    systems' looks run at the same time, so a bare "G1" of two systems would be one conversation (the 11-29 22:25
    run: 生产辅助's G1 found 非生产's G1 still writing and failed; 生产工艺's would have continued another system's).
    """

    families: dict[str, list[dict[str, Any]]] = {}
    for item in plan.items:
        first = ledger.difference_by_id.get(item.differences[0]) if item.differences else None
        families.setdefault(family_of_lens(first.lens) if first else "spec", []).append(item.model_dump(mode="json", exclude_none=True))
    groups: dict[str, list[dict[str, Any]]] = {}
    for members in families.values():
        for start in range(0, len(members), ITEMS_PER_REQUEST):
            groups[f"{key}-G{len(groups) + 1}"] = members[start : start + ITEMS_PER_REQUEST]
    return groups


def item_requests(workspace: Path, run_id: str, key: str, plan: dict[str, Any]) -> dict[str, Any]:
    """One request per group of the plan's items."""

    groups = _item_groups(compose(SiteData(workspace, run_id)), LookPlan.model_validate(plan), key)
    return {"requests": [{"run_id": run_id, "key": key, "group": group, "items": items} for group, items in groups.items()]}


def check_items(workspace: Path, run_id: str, key: str, group: str, submission: dict[str, Any], plan: dict[str, Any]) -> dict[str, Any]:
    """A few items of a look written out: the items the request listed, as planned, each passing the look's item check."""

    site = SiteData(workspace, run_id)
    brief = _brief(site, key)
    ledger = compose(site)
    parsed_plan = LookPlan.model_validate(plan)
    wanted = {item["id"]: item for item in _item_groups(ledger, parsed_plan, key).get(group, [])}
    parsed = ItemsSubmission.model_validate(submission)
    issues: list[dict[str, str]] = []
    if parsed.key != key:
        issues.append({"key": "key", "problem": f"key 要原样写 {key}"})
    written = [proposal.id for proposal in parsed.items]
    for item_id in sorted(set(written) - set(wanted)):
        issues.append({"key": f"item {item_id}", "problem": f"这一次只写 {sorted(wanted)}：别的项各有自己的请求，这里写的不收"})
    for item_id in wanted:
        if written.count(item_id) == 0:
            issues.append({"key": f"item {item_id}", "problem": "计划里的这一项没写"})
        elif written.count(item_id) > 1:
            issues.append({"key": f"item {item_id}", "problem": "这一项写了不止一次"})
    for proposal in parsed.items:
        planned = wanted.get(proposal.id)
        if planned is None:
            continue
        if sorted(proposal.differences) != sorted(planned.get("differences", [])) or proposal.spec != planned.get("spec"):
            issues.append({"key": f"item {proposal.id}", "problem": f"差额和规格要照计划写：differences {planned.get('differences', [])}，spec {planned.get('spec')}（覆盖和触发都按计划核过了）"})
    own = [proposal for proposal in parsed.items if proposal.id in wanted]
    meters = {entry["meter"] for entry in brief["meters"]}
    view = LookSubmission.model_construct(key=key, items=own, specs=parsed_plan.specs)
    blocks, hints = _item_issues(site, ledger, view, meters, {}, owners=False, local_ids=[item.id for item in parsed_plan.items])
    for label, problems in blocks.items():
        issues += [{"key": label if label.startswith("spec ") else f"item {label}", "problem": text} for text in problems]
    return {"ok": not issues, "issues": issues, "hints": hints, "fix": {"issues": issues, "hints": hints if issues else []}}


def assemble_look(workspace: Path, run_id: str, key: str, plan_result: dict[str, Any], results: dict[str, Any], errors: dict[str, Any]) -> dict[str, Any]:
    """The look as the plan and the item requests left it, checked once more as a whole; the shape ``settle`` gives."""

    plan = LookPlan.model_validate(plan_result["submission"])
    groups = _item_groups(compose(SiteData(workspace, run_id)), plan, key)
    notes = list(plan_result.get("notes", []))
    corrected = bool(plan_result.get("corrected"))
    written: dict[str, dict[str, Any]] = {}
    for group, result in results.items():
        corrected = corrected or bool(result.get("corrected"))
        wanted = {item["id"] for item in groups.get(group, [])}
        for item in (result.get("submission") or {}).get("items", []):
            if isinstance(item, dict) and item.get("id") in wanted:  # a group's request writes its own items only
                written.setdefault(item["id"], item)
    items = [written[item.id] for item in plan.items if item.id in written]
    missing = [item.id for item in plan.items if item.id not in written]
    if missing:
        notes.append(f"项 {missing} 写的请求失败了，没有收下（够大的差额由程序自成一项，小额的留给补找）：" + "；".join(str(value)[:200] for value in errors.values()))
    submission = {**plan.model_dump(mode="json", exclude_none=True), "items": items}
    check = check_look(workspace, run_id, key, submission)
    if check["issues"]:
        notes.append("核对仍有问题，有问题的项和规格不算数：" + "；".join(f"{issue['key']}：{issue['problem']}" for issue in check["issues"][:10]))
    return {"submission": submission, "check": check, "corrected": corrected, "notes": notes}


def _accepted(site: SiteData, ledger: Ledger, submission: Any, origin: str, prefix: str, meters: set[str] | None) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """The spec records and the item records of one settled answer; an item or spec with a blocker is kept but not computed."""

    _issues, _hints, problems = _common_issues(site, ledger, submission, meters)
    blocks, _item_hints = _item_issues(site, ledger, submission, meters, problems)
    facts = _facts(site)
    specs = []
    for spec in submission.specs:
        found = problems.get(spec.id, []) + [issue["problem"] for issue in basis_issues(getattr(spec, "basis", []), facts, spec.id, ledger.grid)] + blocks.get(f"spec {spec.id}", [])
        specs.append({"origin": origin, "spec": spec.model_dump(mode="json", exclude_none=True), "accepted": not found, "problems": found})
    rejected = {record["spec"]["id"] for record in specs if not record["accepted"]}
    local = {proposal.id: full_id(prefix, proposal.id) for proposal in submission.items}
    items = []
    for proposal in submission.items:
        data = proposal.model_dump(mode="json", exclude_none=True)
        data["local_id"] = proposal.id
        data["id"] = local[proposal.id]
        data["related"] = [local.get(item, item) for item in proposal.related]
        found = list(blocks.get(proposal.id, []))
        if proposal.spec and proposal.spec in rejected:
            found.append(f"参照规格 {proposal.spec} 没有收下")
        items.append({"id": local[proposal.id], "origin": origin, "proposal": data, "accepted": not found, "problems": found})
    return specs, items


# S3 ------------------------------------------------------------------------------


def apply_looks(workspace: Path, run_id: str, results: dict[str, Any], errors: dict[str, Any]) -> dict[str, Any]:
    """S3: the systems' items and specs into the ledger, computed over the whole period; one item per residual round the preferences allow."""

    site = SiteData(workspace, run_id)
    ledger = compose(site)
    kept = [record for record in load_spec_records(site) if not record["origin"].startswith("S2")]
    stored = load_item_records(site)
    items = [record for record in stored["items"] if not record["origin"].startswith("S2")]
    set_aside = [record for record in stored["set_aside"] if not record.get("origin", "").startswith("S2")]
    looks = {}
    for key, result in sorted(results.items()):
        brief = _brief(site, key)
        try:
            submission = LookSubmission.model_validate(result["submission"])
        except ValidationError as exc:
            looks[key] = {"system": brief["system"], "error": f"答复读不了：{exc.errors()[0]['msg']}"}
            continue
        meters = {entry["meter"] for entry in brief["meters"]}
        origin = f"S2 {brief['system']}"
        specs, proposals = _accepted(site, ledger, submission, origin, brief["item_prefix"], meters)
        kept += specs
        items += proposals
        set_aside += [{**entry.model_dump(mode="json"), "origin": origin} for entry in submission.set_aside]
        looks[key] = {"system": brief["system"], **result}
    for key, error in errors.items():
        looks[key] = {"system": _brief(site, key)["system"] if site.path(f"{BRIEFS_DIR}/{key}.json").is_file() else key, "error": str(error)[:500]}
    save_spec_records(site, kept)
    save_item_records(site, items, set_aside)
    write_json(site.path(f"{ANALYSIS_DIR}/{LOOKS_FILE}"), {"looks": looks})
    ledger = compose(site)
    write_ledger(site, ledger)
    rounds = min(int(ledger.params.value("residual_rounds")), ROUND_LIMIT)
    return {
        "run_id": run_id,
        "summary": ledger.summary(),
        "rounds": [{"key": f"R{number}", "run_id": run_id, "round": number} for number in range(1, rounds + 1)],
    }


# S4 ------------------------------------------------------------------------------


def _model_explained(ledger: Ledger) -> float:
    return float((ledger.residual * ledger.residual_model).sum())


def residual_brief(workspace: Path, run_id: str, number: int) -> dict[str, Any]:
    site = SiteData(workspace, run_id)
    ledger = compose(site)
    rounds = load_rounds(site)
    limit = min(int(ledger.params.value("residual_rounds")), ROUND_LIMIT)
    if number > limit or any(entry.get("stopped") for entry in rounds if entry["round"] < number):
        return {"run_id": run_id, "round": number, "briefs": []}
    open_slices = [entry for entry in ledger.slices if entry["kwh"] - entry["model_explained_kwh"] > 0]
    if not open_slices:
        return {"run_id": run_id, "round": number, "briefs": []}
    grid = ledger.grid
    set_aside = {entry["difference"]: entry for entry in ledger.set_aside}
    meters = {entry["meter"] for entry in open_slices}
    # Only what nobody answered: a difference set aside with a reason was answered by the look (its energy is not in
    # the residual either); the large ones among them are rows already (S12).
    free = [
        difference
        for difference in ledger.differences
        if difference.meter in meters and difference.excess > 0 and difference.id not in ledger.adopted and difference.id not in set_aside
    ]
    free.sort(key=lambda difference: -difference.excess)
    brief = {
        "key": f"residual-R{number}",
        "run_id": run_id,
        "kind": "residual",
        "round": number,
        "item_prefix": f"R{number}",
        "residual_open_kwh": round(ledger.residual_total(), 1),
        "model_explained_kwh": round(_model_explained(ledger), 1),
        "found_kwh": round(ledger.found_total(), 1),
        "slices": open_slices,
        "differences": [
            {**_difference_brief(ledger, difference.id), "set_aside": set_aside.get(difference.id)}
            for difference in free
        ],
        # The analyst's and the rules' items; the large differences nobody adopted are in ``differences`` (unclaimed).
        "items_so_far": [_item_summary(ledger, item_id) for item_id, item in ledger.items.items() if item.get("accepted") and item.get("source") != "program"],
        "specs_so_far": [
            {"origin": record["origin"], "kind": record["spec"]["kind"], "id": record["spec"]["id"], "objects": record["spec"].get("objects"), "accepted": record["accepted"], "why": record["spec"].get("why", "")[:120]}
            for record in ledger.specs
        ],
        "rounds_so_far": load_rounds(site),
        **_context(site),
        "kb": [{"id": entry["id"], "title": entry["title"]} for entry in kb_reference()],
        "axes": _axes(grid),
        "roles": ROLES,
        "test_types": TEST_TYPES,
    }
    _save_brief(site, brief)
    return {"run_id": run_id, "round": number, "briefs": [brief]}


def apply_residual(workspace: Path, run_id: str, number: int, results: dict[str, Any], errors: dict[str, Any]) -> dict[str, Any]:
    site = SiteData(workspace, run_id)
    key = f"residual-R{number}"
    path = site.path(f"{BRIEFS_DIR}/{key}.json")
    rounds = [entry for entry in load_rounds(site) if entry["round"] != number]
    if not path.is_file() or (not results and not errors):
        return {"run_id": run_id, "round": number, "ran": False}
    brief = read_json(path)
    origin = f"S4 第 {number} 轮"
    records = [record for record in load_spec_records(site) if record["origin"] != origin]
    stored = load_item_records(site)
    items = [record for record in stored["items"] if record["origin"] != origin]
    ledger = compose(site)
    answers: dict[str, Any] = {}
    for result in results.values():
        try:
            submission = ResidualSubmission.model_validate(result["submission"])
        except ValidationError:
            continue
        specs, proposals = _accepted(site, ledger, submission, origin, brief["item_prefix"], None)
        records += specs
        items += proposals
        answers = {"submission": result["submission"], "check": result["check"], "notes": result.get("notes", [])}
    save_spec_records(site, records)
    save_item_records(site, items, stored["set_aside"])
    ledger = compose(site)
    write_ledger(site, ledger)
    gain = (ledger.found_total() - brief["found_kwh"]) + (_model_explained(ledger) - brief["model_explained_kwh"])
    share = float(ledger.params.value("residual_stop_share"))
    before = brief["residual_open_kwh"] - brief["model_explained_kwh"]
    nothing = bool(answers) and all(
        entry["disposition"] in ("cannot_tell", "needs_data") for entry in answers["submission"].get("slices", [])
    )
    stopped = bool(errors) or gain < share * max(before, 0.0) or nothing
    reason = (
        "这一轮失败" if errors else "剩余前几片都标成看不出或要补资料" if nothing else f"新增 {gain:.0f} kWh，少于剩余 {before:.0f} kWh × P34 {share:g}" if stopped else ""
    )
    rounds.append(
        {
            "round": number,
            "residual_before_kwh": round(before, 1),
            "gain_kwh": round(gain, 1),
            "residual_after_kwh": round(ledger.residual_total() - _model_explained(ledger), 1),
            "stopped": stopped,
            "reason": reason,
            "answers": answers,
            "error": "；".join(str(value)[:300] for value in errors.values()) if errors else None,
        }
    )
    rounds.sort(key=lambda entry: entry["round"])
    write_json(site.path(f"{ANALYSIS_DIR}/{ROUNDS_FILE}"), {"rounds": rounds})
    return {"run_id": run_id, "round": number, "ran": True, "stopped": stopped, "gain_kwh": round(gain, 1), "summary": ledger.summary()}


# S5 ------------------------------------------------------------------------------


def _probe_context(site: SiteData) -> dict[str, Any]:
    foundation = load_foundation(site)
    return {row["meter"]: row for row in foundation.rows("PWS")} if "PWS" in foundation.tables else {}


def _cause_results(ledger: Ledger, candidate: Candidate, cause: Cause, pws: dict[str, Any]) -> list[dict[str, Any]]:
    """A cause's test on one row, and the data beside each reading of its survey basis (``basis`` is the basis's position)."""

    results = []
    if cause.test is not None:
        outcome = run_test(ledger.grid, candidate, cause.test, ledger.params, pws, ledger.lens_run.batches)
        results.append({"candidate": candidate.id, "cause": cause.id, "basis": None, **outcome, "result_label": result_label(outcome)})
    for number, entry in enumerate(cause.basis):
        if entry.reading_check is None:
            continue
        outcome = run_reading(ledger.grid, entry.reading_check, ledger.params)
        results.append({"candidate": candidate.id, "cause": cause.id, "basis": number, **outcome, "result_label": RESULT_LABELS[outcome["result"]]})
    return results


def proposal_tests(site: SiteData, ledger: Ledger) -> dict[str, list[dict[str, Any]]]:
    """The cause tests written when the items were proposed, run on each row of the item, with the data beside the survey readings."""

    pws = _probe_context(site)
    results: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for candidate in ledger.candidates:
        item = ledger.items.get(candidate.item or "")
        if not item:
            continue
        for cause in item["proposal"].get("causes", []):
            results[candidate.id] += _cause_results(ledger, candidate, Cause.model_validate(cause), pws)
    return {key: value for key, value in results.items() if value}


def _peer(ledger: Ledger, row_id: str, event_id: str, segment: str, objects: list[dict[str, Any]]) -> dict[str, Any]:
    """One row of a family's side-by-side table: where it is, what it measured, how much under each reference.

    The scalar facts of the row's details are carried as they are (numbers, flags, short names); a row with hours
    and energy also gets its mean power over those hours, so lines can be set beside each other in kW.  The survey's
    attributes of the row's meter (machine model, years in service, products it is limited to …) are named with
    their ids, so like is set beside like.
    """

    candidate = ledger.by_id[row_id]
    facts = {key: value for key, value in candidate.details.items() if isinstance(value, (bool, int, float)) or (isinstance(value, str) and len(value) <= 40)}
    hours, energy = candidate.details.get("hours"), candidate.details.get("energy_kwh")
    if isinstance(hours, (int, float)) and isinstance(energy, (int, float)) and hours > 0:
        facts["mean_kw"] = round(energy / hours, 2)
    return {
        "row": row_id,
        "event": event_id,
        "segment": segment,
        "meter": candidate.meter,
        "meter_name": ledger.grid.names.get(candidate.meter, ""),
        "lens": candidate.lens,
        "title": candidate.title,
        "excess_kwh": round(candidate.excess, 1),
        "levels": {level["label"]: round(level["excess_kwh"], 1) for level in candidate.levels},
        "default": candidate.default,
        "screen": ledger.screening[row_id]["rule"],
        "facts": facts,
        **({"objects": attributes} if (attributes := {entry["attribute"]: f"{entry['value']}（{entry['id']}）" for entry in objects if candidate.meter in entry["meters"]}) else {}),
    }


def judge_briefs(workspace: Path, run_id: str) -> dict[str, Any]:
    """S5: the events judged by mechanism family (``events.FAMILIES``), every row with an excess, the small ones too.

    A family is cut at about P50 rows (a meter's events kept together), in the order of the systems and their meters,
    so the objects next to each other in a segment are the comparable ones.  Every segment of a family carries the
    family's whole side-by-side table (``family.peers``): every row of the family on every meter, so a line is
    judged beside the others even when they are in another segment.  The 946b4f3 run cut by system: the no-demand
    use of nine lines sat in eight segments, and the line whose between-batch power was three to four times the
    others' could not be set beside them.

    What every segment shares (the survey, the inferences, the knowledge base, the rules, the ids any card may cite)
    is sent first and the same in every request (the task's ``shared_fields``), then the family's table, then the
    segment's own rows, so a request reuses the prefix an earlier one sent.

    The tool quota is per event (P54, EveryMe 0.6's review gives each case four calls, the last its verdict):
    a segment has P54 times its events (``tool_calls``), the reading's to use; what it leaves is shared out over the
    events, each writing its cards (its correction round included) in a conversation of its own (``card_requests``).
    """

    site = SiteData(workspace, run_id)
    ledger = compose(site)
    write_ledger(site, ledger)
    grid = ledger.grid
    looks = looks_of(site)
    context = _context(site)
    tests = proposal_tests(site, ledger)
    chunk_rows = int(ledger.params.value("judge_chunk_rows"))
    per_event = max(0, int(ledger.params.value("judge_tool_calls")))
    events = build_events(ledger)
    save_events(site, events)
    shared = shares_with(ledger, events)
    citable = shared_citable(
        ledger, events, [fact["id"] for fact in context["facts"]], [entry["id"] for entry in context["assumptions"] if entry.get("id")], [entry["id"] for entry in context.get("objects", [])]
    )
    common = {
        **context,
        "screen_rules": {rule: f"{outcome}：{text}" for rule, (outcome, text) in RULES.items()},
        "grading": {
            "states": {key: label for key, label in GRADE_STATES.items() if key != "not_checked"},
            "outside_kb": OUTSIDE_KB,
            "order": [GRADE_STATES[key] for key in STATE_ORDER],
        },
        "card": {"relations": RELATIONS, "evidence_levels": EVIDENCE_LEVELS, "suggestions": SUGGESTIONS, "priorities": PRIORITIES},
        "kb_competing": kb_competing(),
        "kb": kb_reference(),
        "roles": ROLES,
        "test_types": TEST_TYPES,
        "axes": _axes(grid),
        "timezone": site.manifest.site.timezone,
        "citable": citable,
    }
    briefs = []
    for family, (name, what) in FAMILIES.items():
        listed = [event for event in events if event["family"] == family]
        if not listed:
            continue
        chunks: list[list[dict[str, Any]]] = [[]]
        for meter_id in dict.fromkeys(event["meter"] for event in listed):
            on_meter = [event for event in listed if event["meter"] == meter_id]
            size = sum(len(event["rows"]) for event in on_meter)
            if chunks[-1] and sum(len(event["rows"]) for event in chunks[-1]) + size > chunk_rows:
                chunks.append([])
            chunks[-1].extend(on_meter)
        chunks = [chunk for chunk in chunks if chunk]
        keys = [f"judge-{handle_part(name)}" + (f"-{number + 1}" if len(chunks) > 1 else "") for number in range(len(chunks))]
        peers = [_peer(ledger, row, event["id"], key, context.get("objects", [])) for key, chunk in zip(keys, chunks, strict=True) for event in chunk for row in event["rows"]]
        for key, chunk in zip(keys, chunks, strict=True):
            ids = [row for event in chunk for row in event["rows"]]
            item_ids = sorted({ledger.by_id[row].item for row in ids if ledger.by_id[row].item})
            chunk_systems = list(dict.fromkeys(event["system"] for event in chunk))
            limit = per_event * len(chunk)
            brief = {
                **common,
                "family": {"id": family, "name": name, "what": what, "segments": keys, "peers": peers},
                "key": key,
                "run_id": run_id,
                "kind": "judge",
                "systems": chunk_systems,
                "events": [{key_: event[key_] for key_ in ("id", "family", "system", "meter", "group", "rows")} for event in chunk],
                "frames": [
                    card_frame(ledger, event, [entry for row in event["rows"] for entry in tests.get(row, [])], {row: shared[row] for row in event["rows"] if row in shared})
                    for event in chunk
                ],
                "judge": [{**_candidate_brief(ledger, row, full=True), "tests": tests.get(row, [])} for row in ids],
                "items": [_item_summary(ledger, item_id) for item_id in item_ids if item_id in ledger.items],
                "invalid": [],
                "tool_calls": limit,
                "tool_quota": {"per_event": per_event, "events": len(chunk), "tools": [METER_TOOL, REGISTERED_TOOL]},
                "tools_on": limit > 0,
                "system_look": [
                    {"system": entry.get("system"), "triggers": entry.get("submission", {}).get("triggers", []), "mechanisms": entry.get("submission", {}).get("mechanisms", [])}
                    for entry in looks.values()
                    if "submission" in entry and entry.get("system") in chunk_systems
                ],
                "day_types": _day_types(ledger, {event["meter"] for event in chunk}),
            }
            _save_brief(site, brief)
            briefs.append(brief)
    return {"run_id": run_id, "briefs": briefs}


def _day_types(ledger: Ledger, meters: set[str]) -> dict[str, Any] | None:
    """The days by how long the plant stood still, and these meters' use by day type (lens notes; a fact, not a row)."""

    notes = ledger.lens_run.notes.get("day_types")
    if not notes:
        return None
    return {**{key: notes[key] for key in ("rule", "labels", "days", "counts")}, "meters": {meter: notes["meters"][meter] for meter in sorted(meters) if meter in notes["meters"]}}


def cause_row(card: EventJudgment, cause: EventCause) -> str:
    """The row a cause is checked on: its own, or the card's carrier."""

    return cause.row or carrier_of(card)


def probe_results(site: SiteData, ledger: Ledger, submission: JudgmentSubmission) -> list[dict[str, Any]]:
    pws = _probe_context(site)
    results = []
    for card in submission.events:
        for cause in card.causes:
            candidate = ledger.by_id.get(cause_row(card, cause))
            if candidate is not None:
                results += _cause_results(ledger, candidate, cause, pws)
    return results


def citable_ids(site: SiteData, ledger: Ledger, events: list[dict[str, Any]]) -> set[str]:
    """Every id a card may cite: what the brief shows of this run (rows, differences, items, events, survey, inferences, triggers, slices)."""

    return (
        set(ledger.by_id)
        | set(ledger.items)
        | set(ledger.difference_by_id)
        | set(_facts(site))
        | {entry["id"] for entry in site.assumptions() if entry.get("id")}
        | {entry["id"] for entry in object_facts(site)}
        | {trigger["id"] for trigger in ledger.triggers}
        | {entry["id"] for entry in ledger.slices}
        | {event["id"] for event in events}
    )


def card_labels(submission: JudgmentSubmission) -> list[str]:
    """How each card is named in the check: by its event, and its place when the event was split."""

    counts: dict[str, int] = defaultdict(int)
    for card in submission.events:
        counts[card.event] += 1
    seen: dict[str, int] = defaultdict(int)
    labels = []
    for card in submission.events:
        seen[card.event] += 1
        labels.append(f"event {card.event}" + (f"（第 {seen[card.event]} 张）" if counts[card.event] > 1 else ""))
    return labels


# The correction round (2026-11-29): every problem the check finds is still sent back once, and the model still
# fixes it; what changed is what travels.  The 946b4f3 run sent the whole check (every receipt and hint) and the whole
# last answer back, 48–82 thousand characters per segment, and had the model hand in every card again.  Now the request
# carries the problems, the events they are on and those events' rows; the model hands in the cards of those events
# only, and the program puts them in place of the first answer's cards for the same events (merge_patch).  The model
# has its first answer in the conversation.  After that round, an id the run does not have is dropped from the cards
# (counted as not cited, so the 0.5 check does not take it as evidence) and said beside the card.


def merge_patch(first: dict[str, Any], patch: dict[str, Any], redo: set[str] | None = None) -> dict[str, Any]:
    """The first submission with the cards of every event sent back (``redo``) or answered by the patch replaced by the patch's cards."""

    answered = {card.get("event") for card in patch.get("events", [])} | set(redo or ())
    kept = [card for card in first.get("events", []) if card.get("event") not in answered]
    return {**first, "events": kept + list(patch.get("events", []))}


def _clean(card: EventJudgment, citable: set[str]) -> tuple[dict[str, Any], list[str]]:
    """The card with the ids the run does not have dropped from cites and related, and what was dropped."""

    data = card.model_dump(mode="json")
    dropped: list[str] = []

    def keep(refs: list[str]) -> list[str]:
        out = []
        for ref in refs:
            if ref in citable:
                out.append(ref)
            else:
                dropped.append(ref)
        return out

    data["related"] = keep(data.get("related", []))
    grade = data["grade"]
    grade["cites"] = keep(grade.get("cites", []))
    for entry in grade.get("necessary_evidence", []):
        entry["cites"] = keep(entry.get("cites", []))
    for entry in grade.get("competing", []):
        entry["cites"] = keep(entry.get("cites", []))
    notes = [f"退回修改后仍引了这次运行里没有的编号 {sorted(set(dropped))}，程序从引用里去掉了（按没引算）"] if dropped else []
    return data, notes


def _issue_event(key: str, labels: dict[str, str]) -> str | None:
    """The event an issue is on: its key starts with the card's label (``event EV01``, ``event EV01（第 2 张）``)."""

    found = [label for label in labels if key == label or key.startswith(label + " ") or key.startswith(label + "（")]
    return labels[max(found, key=len)] if found else None


def check_judgment(
    workspace: Path,
    run_id: str,
    key: str,
    submission: dict[str, Any],
    receipts: list[dict[str, Any]] | None = None,
    first: dict[str, Any] | None = None,
    final: bool = False,
    event_receipts: dict[str, list[dict[str, Any]]] | None = None,
) -> dict[str, Any]:
    """The program's check of one segment's event cards; ``receipts`` are the tool calls its cards may cite, carried in the result.

    ``event_receipts``: each event's own receipts when its cards were written in a conversation of their own (the
    segment's reading and that event's calls, numbered along that conversation): a card cites those of its event.

    ``final``: the cards are past their correction round (each event's in its own request), so the ids the run does
    not have are dropped as after a correction round.

    ``first``: the segment's first answer when ``submission`` is the correction round's cards (those of the events sent
    back); they take the place of the first answer's cards for the same events and the whole is checked.  ``fix`` is
    what the correction round is sent: the problems, the events they are on, and those events' rows.  ``submission``
    is the answer as checked, with the ids the run does not have dropped once the correction round is past.
    """

    site = SiteData(workspace, run_id)
    receipts = list(receipts or [])

    def receipts_of(event: str) -> dict[str, dict[str, Any]]:
        listed = receipts if event_receipts is None else event_receipts.get(event, receipts)
        return {entry["receipt"]: entry for entry in listed if entry.get("receipt")}

    brief = _brief(site, key)
    ledger = compose(site)
    if first is not None:
        sent_back = set(check_judgment(workspace, run_id, key, first, receipts, event_receipts=event_receipts)["fix"]["redo"])
        submission = merge_patch(first, submission, sent_back)
    parsed = JudgmentSubmission.model_validate({**submission, "key": key})
    facts = _facts(site)
    issues: list[dict[str, str]] = []
    hints: list[dict[str, str]] = []
    if submission.get("key") != key:
        hints.append({"key": "key", "problem": f"key 写成了 {submission.get('key')!r}，程序按 {key} 收"})
    expected = {event["id"]: event["rows"] for event in brief["events"]}
    every_event = load_events(site, ledger)
    # The tests written with the proposal, and any new test written with the judgment (which counts over the old one).
    # A cause restated without a basis keeps the proposal's basis and the data beside its readings; with one, its own.
    proposed = [entry for rows in proposal_tests(site, ledger).values() for entry in rows]
    judged = probe_results(site, ledger, parsed)
    tests = {(entry["candidate"], entry["cause"]): entry["result"] for entry in proposed if entry["basis"] is None}
    tests.update({(entry["candidate"], entry["cause"]): entry["result"] for entry in judged if entry["basis"] is None})
    # A 是 counts for a kept cause only when the test compared it with shuffled data; a descriptive 是 does not.
    baseline = {(entry["candidate"], entry["cause"]): entry.get("baseline", True) for entry in proposed if entry["basis"] is None}
    baseline.update({(entry["candidate"], entry["cause"]): entry.get("baseline", True) for entry in judged if entry["basis"] is None})

    def counted(row: str, cause_id: str) -> bool:
        return tests.get((row, cause_id)) == "supports" and bool(baseline.get((row, cause_id), True))

    readings: dict[tuple[str, str], list[str]] = defaultdict(list)
    restated = {(cause_row(card, cause), cause.id) for card in parsed.events for cause in card.causes if cause.basis}
    for entry in [*(entry for entry in proposed if (entry["candidate"], entry["cause"]) not in restated), *judged]:
        if entry["basis"] is not None:
            readings[(entry["candidate"], entry["cause"])].append(entry["result"])
    citable = citable_ids(site, ledger, every_event)
    placed: dict[str, list[str]] = defaultdict(list)
    for card, label in zip(parsed.events, card_labels(parsed), strict=True):
        if card.event not in expected:
            issues.append({"key": label, "problem": f"这一段没有这一件；events 里的编号是 {sorted(expected)}"})
            continue
        rows: list[Candidate] = []
        written: list[str] = []
        for role in card.rows:
            row_label = f"{label} {role.row}"
            written.append(role.row)
            placed[card.event].append(role.row)
            candidate = ledger.by_id.get(role.row)
            if candidate is None or role.row not in expected[card.event]:
                issues.append({"key": row_label, "problem": f"行 {role.row} 不在这一件里：{card.event} 的行是 {expected[card.event]}"})
                continue
            rows.append(candidate)
            labels = [level["label"] for level in candidate.levels]
            if role.reference_choice not in [*labels, "other"]:
                issues.append({"key": row_label, "problem": f"reference_choice 写这一行 levels 里的 label（{labels}）或 other"})
            change = role.step_change
            if candidate.lens == "L7":
                if change is None:
                    issues.append({"key": row_label, "problem": "本表前后台阶（L7）的行要写 step_change：这个台阶像什么（seasonal、planned、waste_like、cannot_tell），照抄台阶日期和表名或分组，写依据"})
                else:
                    issues += [{"key": row_label, "problem": text} for text in step_change_problems(ledger.grid, candidate, change.model_dump(mode="json"))]
                    issues += basis_issues(change.basis, facts, f"{row_label} step_change", ledger.grid)
                    schedule = candidate.details.get("schedule") or {}
                    if change.cause in ("seasonal", "planned") and not schedule.get("avoids_stop"):
                        hints.append({"key": row_label, "problem": f"程序的作息事实是“{schedule.get('text', '没有')}”，不是避开全厂停的时段：这一行保持原筛选，你的判断和程序事实并列写出"})
            elif change is not None:
                issues.append({"key": row_label, "problem": "step_change 只给本表前后台阶（L7）的行写，这一行不写"})
            problem = scope_problem(candidate, role)
            if problem:
                issues.append({"key": row_label, "problem": problem})
        if len(set(written)) != len(written):
            issues.append({"key": label, "problem": "同一行在这张卡里写了不止一次"})
        carriers = [role.row for role in card.rows if role.relation == "carrier"]
        if len(carriers) != 1:
            issues.append({"key": label, "problem": f"每张卡恰好一行写 carrier（金额载体，知识库 4.7.1），这张写了 {len(carriers)} 行"})
        if not rows:
            continue
        # Causes: each is checked on its row (the carrier by default) against that row's tests and its item's proposal.
        pairs = [(cause_row(card, cause), cause.id) for cause in card.causes]
        if len(set(pairs)) != len(pairs):
            issues.append({"key": label, "problem": "同一行的原因编号重复"})
        by_id: dict[str, list[str]] = defaultdict(list)
        for row, cause_id in pairs:
            by_id[cause_id].append(row)
        own_tests: set[str] = set()
        for cause in card.causes:
            row = cause_row(card, cause)
            cause_label = f"{label} {row}:{cause.id}"
            if row not in written:
                issues.append({"key": cause_label, "problem": f"原因写的行 {row} 不在这张卡的 rows 里"})
                continue
            candidate = ledger.by_id.get(row)
            if candidate is None:
                continue
            if cause.test is not None:
                own_tests |= {f"T:{cause.id}", f"T:{row}:{cause.id}"}
            issues += basis_issues(cause.basis, facts, cause_label, ledger.grid)
            item = ledger.items.get(candidate.item or "")
            proposed_basis = {entry.get("id"): entry.get("basis", []) for entry in (item["proposal"].get("causes", []) if item else [])}
            basis = cause.basis or [Basis.model_validate(entry) for entry in proposed_basis.get(cause.id, [])]
            if cause.level == "field_supported" and not confirmed_quote(basis, facts):
                issues.append({"key": cause_label, "problem": "证据等级写“数据推断且现场证据支持”要有已核实问卷行的原话（basis 里 quote；知识库 5.4：现场证据要记录回答者知道什么、依据什么）；没有就写 hypothesis"})
            if cause.status != "kept":
                continue
            result = tests.get((row, cause.id))
            if result == "contradicts":
                issues.append({"key": cause_label, "problem": "检验结果是“否”，和这个原因对不上，不能写 kept：写 dropped，或写 open 并提一个现场问题"})
            elif "contradicts" in readings.get((row, cause.id), []):
                issues.append({"key": cause_label, "problem": "你对问卷的理解（reading_check）和数据对不上，不能写 kept：核对原话，或写 open 并提一个现场问题"})
            elif not counted(row, cause.id) and (cause.kind == "loss" or not confirmed_quote(basis, facts)):
                need = "一条结果为“是”、而且和随机对照比过的检验" if cause.kind == "loss" else "一条结果为“是”、而且和随机对照比过的检验，或已核实问卷行的原话（quote）"
                described = "；只描述数据形态的检验（与生产无关、停产时不降、集中在少数事件，或批次形态只写了 same）的“是”不算" if result == "supports" else ""
                issues.append({"key": cause_label, "problem": f"写 kept 要有{need}{described}；没有就写 open（可以加一条方向明确的检验，或提现场问题）"})
        own_tests |= _own_tests(ledger, card, [*proposed, *judged])
        for measure in card.measures:
            resolved = []
            for ref in measure.depends_on:
                row, _sep, cause_id = ref.rpartition(":")
                if row:
                    found = cause_id in by_id and row in by_id[cause_id]
                    resolved.append((row, cause_id) if found else None)
                elif len(by_id.get(ref, [])) == 1:
                    resolved.append((by_id[ref][0], ref))
                elif ref in by_id:
                    issues.append({"key": label, "problem": f"措施依赖的 {ref} 在几行上都有，写成 行编号:原因编号"})
                    resolved.append(None)
                else:
                    resolved.append(None)
            missing = [ref for ref, found in zip(measure.depends_on, resolved, strict=True) if found is None and (ref.rpartition(":")[0] or ref not in by_id)]
            if missing:
                issues.append({"key": label, "problem": f"措施依赖的原因 {missing} 不在本卡的 causes 里"})
            if measure.type in ("repair", "retrofit"):
                supported = [pair for pair in resolved if pair is not None and counted(*pair)]
                if not supported:
                    issues.append({"key": label, "problem": f"原因没确认时只给管理和运行调整：{measure.type} 要依赖一个检验支持的原因（depends_on）"})
        # related names what else this card goes with; it resolves against the same ids as the grade's cites (the
        # 2026-11-29 run sent 23 issues back for an inference, trigger or survey row there that cites accepts).
        by_receipt = receipts_of(card.event)
        unknown = sorted({ref for ref in card.related if ref not in citable | set(by_receipt) | own_tests})
        if unknown:
            issues.append({"key": label, "problem": f"related 里的 {unknown} 不是这次运行里的编号；能写的是{CITABLE}"})
        problems, notes = grade_issues(rows, card, citable | set(by_receipt) | own_tests, by_receipt)
        issues += [{"key": label, "problem": text} for text in problems]
        hints += [{"key": label, "problem": text} for text in notes]
        numbers = [candidate.excess for candidate in rows] + [level["excess_kwh"] for candidate in rows for level in candidate.levels]
        numbers += [value for candidate in rows for key_ in ("before_kwh_per_day", "after_kwh_per_day") if isinstance(value := candidate.details.get(key_), (int, float))]
        texts = [card.sentence, card.thinking, card.suggestion_reason, card.attention, card.priority_reason, card.note, card.grade.confidence]
        texts += [text for cause in card.causes for text in (cause.cause, cause.against)]
        texts += [measure.action for measure in card.measures]
        for role in card.rows:
            texts += [role.reference_reason, role.note]
            if role.step_change is not None:
                texts.append(role.step_change.reason)
            if role.scope is not None:
                texts += [role.scope.supports, role.scope.extrapolation_missing]
        for text in texts:
            for found in unsourced_numbers(text, numbers):
                hints.append({"key": label, "problem": f"“{found}”和程序算的数对不上；数以选择表为准"})
    for event_id, rows_ in expected.items():
        written = placed.get(event_id, [])
        if not written:
            issues.append({"key": f"event {event_id}", "problem": "没有判断：events 里每件都要至少一张卡"})
            continue
        lacking = [row for row in rows_ if row not in written]
        if lacking:
            issues.append({"key": f"event {event_id}", "problem": f"{lacking} 没写进任何一张卡：这一件的每一行都要写一次（是另一件事就拆一张卡，event 写同一个编号）"})
        twice = sorted({row for row in written if written.count(row) > 1})
        if twice:
            issues.append({"key": f"event {event_id}", "problem": f"{twice} 写进了不止一张卡：每一行只归一张卡（知识库 4.7.1 唯一归属）"})
    labels = {label: card.event for card, label in zip(parsed.events, card_labels(parsed), strict=True)}
    labels.update({f"event {event_id}": event_id for event_id in expected})
    redo = sorted({event for issue in issues if (event := _issue_event(issue["key"], labels))})
    fix = {
        "issues": issues,
        "hints": [hint for hint in hints if _issue_event(hint["key"], labels) in redo],
        "redo": redo,
        "rows": {event_id: expected[event_id] for event_id in redo if event_id in expected},
    }
    # Past the correction round, an id the run does not have is dropped so the 0.5 check does not count it as evidence.
    past = first is not None or final
    cleaned, card_notes = [], []
    for card in parsed.events:
        data, notes = _clean(card, citable | set(receipts_of(card.event)) | _own_tests(ledger, card, [*proposed, *judged]))
        cleaned.append(data)
        card_notes.append(notes if past else [])
    return {
        "ok": not issues,
        "run_id": run_id,
        "issues": issues,
        "hints": hints,
        "receipts": receipts if event_receipts is None else segment_receipts(event_receipts),
        **({} if event_receipts is None else {"event_receipts": event_receipts}),
        "fix": fix,
        "submission": {"key": key, "events": cleaned if past else [card.model_dump(mode="json") for card in parsed.events]},
        "card_notes": card_notes,
    }


def _own_tests(ledger: Ledger, card: EventJudgment, results: list[dict[str, Any]] | None = None) -> set[str]:
    """The card's own tests: its causes with a test, and the tests on its rows (``frames.row_tests``)."""

    found = {ref for cause in card.causes if cause.test is not None for ref in (f"T:{cause.id}", f"T:{cause_row(card, cause)}:{cause.id}")}
    return found | row_tests(ledger, {role.row for role in card.rows}, results)


def settle_judgment(first_submission: dict[str, Any], first_check: dict[str, Any], corrected: dict[str, Any], errors: dict[str, Any]) -> dict[str, Any]:
    """The segment's cards as the program checked them: the first answer with the patch merged in when the correction round returned one.

    The check carries the cards as checked (``submission``; past the correction round, with the ids the run does not
    have dropped) and the program's notes beside each card (``card_notes``, in the same order); those are what the
    register reads.  A problem still open after the round is noted here; rows no card holds become an entry of the
    program's in the register.
    """

    attempt = next(iter(corrected.values()), None)
    notes = []
    if attempt is not None:
        check, used = attempt["check"], True
    else:
        check, used = first_check, False
        if errors:
            notes.append("退回修改的那一轮失败了，保留第一次的答复：" + "；".join(str(value)[:200] for value in errors.values()))
    submission = check.get("submission") or (attempt or {}).get("submission") or first_submission
    if check.get("issues"):
        notes.append("退回修改一次后核对仍有问题，有问题的项不算数（没写进卡的行由程序补成一件）：" + "；".join(f"{issue['key']}：{issue['problem']}" for issue in check["issues"][:10]))
    return {"submission": submission, "check": check, "corrected": used, "notes": notes}


# One request per event (2026-11-29).  In the 946b4f3 run a segment's chain was: read and plan (2.7 minutes on
# average, 95% of it thinking), one or two rounds of tools, then every card of the segment in one request (4.2
# minutes on average, 5.5 at most), then, after the check, every card again (the nine correction rounds wrote 173
# thousand tokens, as much as the first answers).  The model writes about 108 tokens a second in each request and
# reads a long input in seconds, so the time is the length of the longest chain of writing.  Now the segment is
# read, and its data fetched, once; each event's cards are written in a request forked from that reading, all at
# once; each event is checked on its own and sent back once in its own fork.  The cards are checked again as a
# whole, with the same predicates, before they are kept.  Practice: Skeleton-of-Thought (Ning et al., ICLR 2024:
# a skeleton, then the points in parallel), LLMCompiler (Kim et al., ICML 2024: plan the calls, run them in
# parallel; up to 3.7 times faster than one step after another); the checklist review pack reads a document once
# and judges each item in a fork of that reading.


def card_requests(workspace: Path, run_id: str, key: str, plan: dict[str, Any] | None, tools_on: bool, used: int = 0) -> dict[str, Any]:
    """One request per event of the segment, in the brief's order: the event's frame, the plan's entry for it and its calls.

    The segment's calls (P54 times its events, ``tool_calls`` in the brief) are the reading's to use; what the reading
    did not use (``used``) is shared out evenly over the events, the remainder to the first in the brief's order.  Each
    event writes its cards in a conversation of its own, all at once, so each has calls of its own: a share fixed
    before any of them starts, the same whichever finishes first (the calls of one event's correction round come out
    of that event's share).
    """

    brief = _brief(SiteData(workspace, run_id), key)
    planned = {entry.get("event"): entry for entry in (plan or {}).get("plan", []) if isinstance(entry, dict)}
    frames = {frame["event"]: frame for frame in brief.get("frames", [])}
    events = brief["events"]
    left = max(0, int(brief.get("tool_calls") or 0) - used) if tools_on else 0
    share, extra = divmod(left, len(events)) if events else (0, 0)
    return {
        "requests": [
            {"key": key, "event": event["id"], "frame": frames.get(event["id"], {}), "plan": planned.get(event["id"]),
             "tools_on": tools_on, "tool_calls": share + (1 if number < extra else 0)}
            for number, event in enumerate(events)
        ]
    }


def segment_receipts(event_receipts: dict[str, list[dict[str, Any]]]) -> list[dict[str, Any]]:
    """A segment's receipts once each, in the events' order: the reading's (every event's conversation goes on from it), then each event's own."""

    seen: set[tuple[str | None, str]] = set()
    out: list[dict[str, Any]] = []
    for listed in event_receipts.values():
        for entry in listed:
            mark = (entry.get("event"), str(entry.get("receipt")))
            if mark not in seen:
                seen.add(mark)
                out.append(entry)
    return out


def check_event(
    workspace: Path,
    run_id: str,
    key: str,
    event: str,
    submission: dict[str, Any],
    receipts: list[dict[str, Any]] | None = None,
    first: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """The check of one event's cards: the segment's check (``check_judgment``) on these cards, kept to this event.

    A card of another event is a problem here: that event has a request of its own.
    """

    def own(answer: dict[str, Any] | None) -> dict[str, Any] | None:
        if answer is None:
            return None
        return {"key": key, "events": [card for card in answer.get("events", []) if isinstance(card, dict) and card.get("event") == event]}

    stray = sorted({str(card.get("event")) for card in submission.get("events", []) if isinstance(card, dict) and card.get("event") != event})
    check = check_judgment(workspace, run_id, key, own(submission) or {}, receipts, own(first))
    label = f"event {event}"

    def mine(entry: dict[str, str]) -> bool:
        return entry["key"] == label or entry["key"].startswith(label + " ") or entry["key"].startswith(label + "（")

    issues = [issue for issue in check["issues"] if mine(issue)]
    if stray:
        issues.append({"key": label, "problem": f"这一次只写 {event} 的卡：{stray} 各有自己的请求，这里写的不收"})
    hints = [hint for hint in check["hints"] if mine(hint) or hint["key"] == "key"]
    brief_rows = {item["id"]: item["rows"] for item in _brief(SiteData(workspace, run_id), key)["events"]}
    fix = {"issues": issues, "hints": hints if issues else [], "redo": [event] if issues else [], "rows": {event: brief_rows.get(event, [])} if issues else {}}
    return {**check, "ok": not issues, "issues": issues, "hints": hints, "fix": fix}


def assemble_judgment(
    workspace: Path,
    run_id: str,
    key: str,
    results: dict[str, Any],
    errors: dict[str, Any],
    receipts: list[dict[str, Any]] | None = None,
    event_receipts: dict[str, list[dict[str, Any]]] | None = None,
) -> dict[str, Any]:
    """The segment's cards as each event's request left them, in the brief's order, checked once more as a whole.

    The result has the shape the register reads (``settle_judgment``): the cards as checked, the check, whether a
    correction round was used, and the program's notes (an event whose request failed, a problem still open).
    """

    brief = _brief(SiteData(workspace, run_id), key)
    cards: list[dict[str, Any]] = []
    notes: list[str] = []
    corrected = False
    for event in brief["events"]:
        result = results.get(event["id"])
        if not result:
            continue
        cards += list((result.get("submission") or {}).get("events", []))
        corrected = corrected or bool(result.get("corrected"))
    failed = sorted(event["id"] for event in brief["events"] if event["id"] in errors or not results.get(event["id"]))
    if failed:
        notes.append(f"{failed} 写卡的请求失败了，没有模型的卡（这几件的行由程序补成一件）：" + "；".join(str(errors.get(event, ""))[:200] for event in failed if errors.get(event)))
    check = check_judgment(workspace, run_id, key, {"key": key, "events": cards}, receipts, final=True, event_receipts=event_receipts)
    open_issues = [issue for issue in check["issues"] if _issue_event(issue["key"], {f"event {event}": event for event in failed}) is None]
    if open_issues:
        notes.append("退回修改一次后核对仍有问题，有问题的项不算数（没写进卡的行由程序补成一件）：" + "；".join(f"{issue['key']}：{issue['problem']}" for issue in open_issues[:10]))
    return {"submission": check["submission"], "check": check, "corrected": corrected, "notes": notes}


def save_judgments(site: SiteData, results: dict[str, Any], errors: dict[str, Any]) -> dict[str, Any]:
    data = {"results": results, "errors": {key: str(value)[:500] for key, value in errors.items()}}
    write_json(site.path(f"{ANALYSIS_DIR}/{JUDGMENTS_FILE}"), data)
    return data


def looks_of(site: SiteData) -> dict[str, Any]:
    path = site.path(f"{ANALYSIS_DIR}/{LOOKS_FILE}")
    return read_json(path)["looks"] if path.is_file() else {}


__all__ = [
    "BRIEFS_DIR",
    "brief_assumptions",
    "apply_looks",
    "apply_residual",
    "assemble_judgment",
    "assemble_look",
    "card_requests",
    "item_requests",
    "check_event",
    "check_items",
    "check_judgment",
    "merge_patch",
    "settle_judgment",
    "check_look",
    "judge_briefs",
    "kb_reference",
    "lens_step",
    "ledger_record",
    "looks_of",
    "probe_results",
    "proposal_tests",
    "residual_brief",
    "save_judgments",
    "settle",
    "system_of",
]
