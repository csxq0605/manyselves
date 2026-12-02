"""The fact base a whole diagnosis is written from, and the numbers its text may use.

The base is everything the program computed before any model judged
anything: every difference (a meter's energy above a reference, under every
reference level) with its decomposition and details, the meters, the survey
answers with their confirmation status, the inferences about the data, the
production by day, the day types and the source columns nobody read.  One
conversation reads it once; the planning, the investigations, the writing
and the review fork from that reading, so nobody reads a part of it.

A number that decides something is written as a handle and read back by the
program (EveryMe 0.6: the pack's numbers are locked):

``{{ROW@LEVEL}}``  kWh of a row under one reference level
``{{ROW}}``        the same under its default level, naming it
``{{ROW.hours}}`` ``.days`` ``.mean_kw`` ``.money``
``{{ROW&ROW}}``    kWh two rows of one meter share under their default levels
``{{ROW+ROW}}``    kWh of rows of one meter with what they share counted once
                   (KB 4.7.1: one kWh has one carrier), default levels only
``{{METER.kwh}}``  a meter's whole period

There is no handle that adds meters: whether one meter contains another is
not known unless the inputs say so, and an unproven total is left empty
(business rules 2026-11-05, 6 and 10).
"""

from __future__ import annotations

import json
import re
from collections import Counter, defaultdict
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Iterable

import numpy as np

from .analysis import ANALYSIS_DIR, _axes, _context, _meter_overview
from .foundation import load_foundation
from .grid import Grid, load_grid
from .inputs import TableSource, read_table
from .lenses import LENSES, Candidate, run_lenses, save_lenses
from .ledger import Ledger, compose, system_of
from .preparation import ROLES
from .probes import TEST_TYPES, decompose
from .search_grid import search_grid
from .store import SiteData, read_json, write_json

BASE_FILE = "analysis/diagnosis-base.json"
BASE_KEY = "DIAG"
HANDLE = re.compile(r"\{\{\s*([^{}]+?)\s*\}\}")
CITE = re.compile(r"〔([^〔〕]*)〕")
UNIT = re.compile(r"(?P<number>\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?)\s*(?P<unit>kWh|千瓦时|度电|度(?![量数假])|万元|元(?!/|／)|kW(?!h)|千瓦|%|％|个?小时|h(?![a-zA-Z])|天|批|kg|公斤|吨|倍)")
FIELDS = {"hours": ("小时", "时长"), "days": ("天", "天数"), "mean_kw": ("kW", "平均超出"), "money": ("元", "多付的电费")}


# What the name alone did not say: a writer read "top_days" as batches (run of 2026-12-01).
SHAPE_NAMES = {"top_days_share": "share_in_top_fifth_of_days"}


def _round(value: Any, digits: int = 2) -> Any:
    return round(float(value), digits) if isinstance(value, (int, float)) and not isinstance(value, bool) else value


def _entry(ledger: Ledger, row: Candidate) -> dict[str, Any]:
    """One difference as every step reads it: what was compared, how much under each reference, when it happened."""

    parts = decompose(ledger.grid, row, ledger.lens_run.batches)
    screen = ledger.screening.get(row.id) or {}
    entry: dict[str, Any] = {
        "id": row.id,
        "meter": row.meter,
        "lens": f"{row.lens} {LENSES.get(row.lens, (row.lens, ''))[0]}",
        "what": row.title,
        "when": row.selection,
        "levels": [{"label": level["label"], "kwh": _round(level["excess_kwh"], 1), "reference": level["reference"], **({"favourable": True} if level.get("favourable") else {})} for level in row.levels],
        "default": row.default,
        "conservative": row.conservative,
        "energy_total": row.in_union,
    }
    if row.money is not None:
        entry["money"] = _round(row.money, 0)
    if row.notes:
        entry["notes"] = row.notes
    entry["shape"] = {SHAPE_NAMES.get(key, key): value for key, value in parts.items() if key != "excess_kwh" and value is not None}
    if entry["shape"].get("change"):
        entry["shape"]["change"] = {key: value for key, value in entry["shape"]["change"].items() if key != "note"}  # said once, in the task that reads the base
    entry["details"] = {key: value for key, value in row.details.items() if key not in ("stability",)}
    shared = ledger.difference_overlaps.get(row.id, [])
    if shared:
        entry["shares_energy_with"] = shared[:8]
    # What the program checked about the row: facts, not a verdict (which ones are too small to tell apart, what is missing).
    checks = [screen["reason"]] if screen.get("rule") not in (None, "S0", "S12") and screen.get("reason") else []
    if checks:
        entry["program_check"] = checks
    return entry


def _production(site: SiteData, grid: Grid) -> dict[str, Any] | None:
    """Registered output by line and day, shared out over each batch's hours: the only thing that says "the same output"."""

    batches = site.batches()
    if not batches:
        return None
    days = list(grid.day_keys)
    table: dict[str, dict[str, float]] = defaultdict(lambda: defaultdict(float))
    counts: dict[str, int] = defaultdict(int)
    unplaced = 0
    for batch in batches:
        if batch.start is None or batch.end is None or batch.quantity is None or batch.end <= batch.start:
            unplaced += 1
            continue
        counts[batch.machine] += 1
        hours = (batch.end - batch.start).total_seconds() / 3600
        day = datetime(batch.start.year, batch.start.month, batch.start.day)
        while day < batch.end:
            inside = (min(batch.end, day + timedelta(days=1)) - max(batch.start, day)).total_seconds() / 3600
            if inside > 0:
                table[batch.machine][day.date().isoformat()] += batch.quantity * inside / hours
            day += timedelta(days=1)
    unit = site.manifest.production.quantity_unit if site.manifest.production else ""
    return {
        "note": "登记的产量按批次时长分摊到天（0 是没有登记批次）；这是唯一能说“产量相同、平稳、变多”的依据，引用时写编号 PROD-机台。没有登记不等于没有生产",
        "unit": unit,
        "days": [days[0], days[-1]] if days else [],
        "lines": [
            {"id": f"PROD-{machine}", "machine": machine, "batches": counts[machine], "total": round(sum(table[machine].values())), "by_day": [round(table[machine].get(day, 0.0)) for day in days]}
            for machine in sorted(table)
        ],
        "batches_without_time_or_quantity": unplaced,
    }


def _walk(value: Any) -> Iterable[str]:
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for item in value.values():
            yield from _walk(item)
    elif isinstance(value, (list, tuple)):
        for item in value:
            yield from _walk(item)


def _sources(manifest: Any) -> Iterable[TableSource]:
    for field in type(manifest).model_fields:
        value = getattr(manifest, field)
        for item in value if isinstance(value, list) else [value]:
            if isinstance(item, TableSource):
                yield item


def source_of(site: SiteData, file: str, sheet: str | None) -> TableSource:
    """The manifest's source for a file and sheet: how its table is read."""

    return next(source for source in _sources(site.manifest) if (source.file, source.sheet) == (file, sheet))


def _examples(column: Any) -> str:
    """What is in a column nobody read: how many cells are filled, how many different values, the commonest few."""

    values = [str(value).strip() for value in column.dropna().tolist() if str(value).strip()]
    counts = Counter(values)
    common = "、".join(f"{value[:20]}×{count}" if count > 1 else value[:20] for value, count in counts.most_common(4))
    return f"{len(values)} 格、{len(counts)} 种：{common}"


def unread_columns(site: SiteData) -> list[dict[str, Any]]:
    """Columns the source tables have and the run did not read: what a question may be answered from without asking anyone."""

    seen: set[tuple[str, str | None]] = set()
    found = []
    for source in _sources(site.manifest):
        if (source.file, source.sheet) in seen:
            continue
        seen.add((source.file, source.sheet))
        used = set(_walk(source.model_dump(mode="json")))
        try:
            frame = read_table(site.inputs, source, [])
        except Exception:  # a source the program reads another way (an asset tree): nothing to list
            continue
        left = [name for name in frame.columns if str(name) not in used and not str(name).startswith("Unnamed") and frame[name].notna().any()]
        if left:
            found.append(
                {
                    "id": f"COL-{len(found) + 1}",
                    "file": source.file,
                    "sheet": source.sheet,
                    "rows": int(len(frame)),
                    "read": sorted(used & {str(name) for name in frame.columns}),
                    "not_read": [str(name) for name in left[:40]],
                    "examples": {str(name): _examples(frame[name]) for name in left[:40]},
                }
            )
    return found


def build_base(site: SiteData, ledger: Ledger) -> dict[str, Any]:
    from .diagnosis_assume import knowledge

    grid = ledger.grid
    foundation = load_foundation(site)
    pws = {row["meter"]: row for row in foundation.rows("PWS")} if "PWS" in foundation.tables else {}
    quality = {meter.id: list(site.quality(meter.id).notes()) for meter in site.manifest.meters}
    order = {lens: number for number, lens in enumerate(LENSES)}
    rows = sorted((row for row in ledger.differences if row.excess > 0), key=lambda row: (order.get(row.lens, len(order)), -row.excess))
    meters = []
    for meter_id in grid.meters:
        meters.append(
            {
                **_meter_overview(grid, meter_id, ledger.lens_run.driven.get(meter_id), pws.get(meter_id)),
                "system": system_of(grid, meter_id),
                **({"quality": quality[meter_id]} if quality.get(meter_id) else {}),
            }
        )
    coverage = {row["meter"]: row for row in ledger.coverage}
    for meter in meters:
        row = coverage.get(meter["meter"])
        if row is not None:
            meter["not_compared_kwh"] = _round(row["not_examined_kwh"], 0)
    day_types = ledger.lens_run.notes.get("day_types") or {}
    topology = site.topology()
    differences = [_entry(ledger, row) for row in rows]
    known = knowledge()
    unread = unread_columns(site)
    p36 = float(ledger.params.value("screen_min_kwh"))
    return {
        "site": site.manifest.site.name,
        "period": {"first_day": grid.day_keys[0], "last_day": grid.day_keys[-1], "days": len(grid.day_keys), "step_hours": grid.step_h},
        "meters": meters,
        "meter_relations": "没有输入说明哪块表在哪块表下面：不同表的电量不能加成一个总数" if not topology else "输入里有台账和工厂树的候选对应（没有确认），没有确认过的上下级不能拿来加减",
        "differences": differences,
        "references": references(differences),
        "zero_differences": [row.id for row in ledger.differences if row.excess <= 0],
        "triggers": [{key: trigger[key] for key in ("id", "title", "meters", "text") if key in trigger} for trigger in ledger.triggers],
        "day_types": {key: day_types[key] for key in ("rule", "labels", "counts", "days", "meters") if key in day_types},
        "production": _production(site, grid),
        "unread_columns": unread,
        **_context(site),
        "knowledge": known,
        "tariff": _tariff(site),
        "axes": _axes(grid),
        "test_types": TEST_TYPES,
        "roles": ROLES,
        "lenses": {lens: LENSES[lens][1] for lens in LENSES},
        "parameters": {"P13": ledger.params.value("overlap_group_share"), "P36": ledger.params.value("screen_min_kwh")},
        "search_grid": search_grid(site, grid, differences, p36, {entry["id"] for entry in known}, unread),
    }


def _tariff(site: SiteData) -> Any:
    path = site.path("tariff.json")
    if not path.is_file():
        return None
    data = read_json(path)
    return {
        "currency": data.get("currency"),
        "plan": getattr(site.manifest.tariff, "plan", None),
        "months": [{"from": (entry.get("valid_from") or "")[:10], "until": (entry.get("valid_until") or "")[:10], "periods": [f"{p['name']} {p['start']}-{p['end']} {p['price']}" for p in entry["periods"]]} for entry in data.get("tariffs", [])],
    }


def save_base(site: SiteData, base: dict[str, Any]) -> None:
    write_json(site.path(BASE_FILE), base)


def load_base(site: SiteData) -> dict[str, Any]:
    return read_json(site.path(BASE_FILE))


# Numbers ------------------------------------------------------------------------


class HandleError(ValueError):
    """A handle the program cannot read back, with what it could be instead."""


def kwh_text(value: float) -> str:
    return f"{value:,.0f} kWh" if abs(value) >= 10 else f"{value:,.1f} kWh"


class Numbers:
    """Reads handles and says which numbers a paragraph may quote from the entries it cites."""

    def __init__(self, base: dict[str, Any], ledger: Ledger, receipts: dict[str, dict[str, Any]] | None = None, register: dict[str, Any] | None = None) -> None:
        self.base = base
        self.register = {entry["id"]: entry for entry in (register or {}).get("assumptions", [])}
        self.ledger = ledger
        self.rows = {entry["id"]: entry for entry in base["differences"]}
        self.meters = {entry["meter"]: entry for entry in base["meters"]}
        self.receipts = receipts or {}
        self.clues = {entry["id"]: entry for entry in (base.get("search_grid") or {}).get("clues", [])}
        self.entries: dict[str, Any] = {**self.rows, **self.meters, **self.clues, **self.receipts}
        self.entries.update(self.register)
        for field in ("facts", "assumptions", "objects", "triggers", "unread_columns", "references", "knowledge"):
            for entry in base.get(field) or []:
                if entry.get("id"):
                    self.entries[entry["id"]] = entry
        production = base.get("production") or {}
        for line in production.get("lines", []):
            self.entries[line["id"]] = line
        for name in ("TARIFF", "DAYS", "PERIOD"):
            self.entries[name] = {"TARIFF": base.get("tariff"), "DAYS": base.get("day_types"), "PERIOD": base["period"]}[name]
        self._pools: dict[str, set[float]] = {}

    # Handles ------------------------------------------------------------------
    def _row(self, name: str) -> dict[str, Any]:
        entry = self.rows.get(name.strip())
        if entry is None:
            near = [row for row in self.rows if name.strip() and (name.strip() in row or row.startswith(name.strip().split("-")[0] + "-"))][:6]
            raise HandleError(f"没有这一行：{name}" + (f"（可能是 {'、'.join(near)}）" if near else ""))
        return entry

    def read(self, handle: str) -> dict[str, Any]:
        """The handle's value: text to print, what it is and the rows it rests on."""

        text = handle.strip()
        for mark in ("&", "+"):
            if mark in text:
                names = [part.strip() for part in text.split(mark)]
                return self._together(names, mark)
        if "@" in text:
            name, label = (part.strip() for part in text.split("@", 1))
            entry = self._row(name)
            level = next((item for item in entry["levels"] if item["label"] == label), None)
            if level is None:
                raise HandleError(f"{name} 没有“{label}”这一档，有 {'、'.join(item['label'] for item in entry['levels'])}")
            return {"text": kwh_text(level["kwh"]), "value": level["kwh"], "unit": "kWh", "rows": [name], "label": label, "what": f"{name} {entry['what']}，“{label}”参照"}
        if "." in text and text not in self.rows:
            name, field = text.rsplit(".", 1)
            if name in self.meters and field in ("kwh", "energy_kwh"):
                value = self.meters[name]["energy_kwh"]
                return {"text": kwh_text(value), "value": value, "unit": "kWh", "rows": [], "label": "", "what": f"{name} {self.meters[name]['name']} 全期电量"}
            entry = self._row(name)
            if field == "kwh":
                return self.read(name)
            if field in FIELDS:
                value = {"hours": entry["shape"].get("hours"), "days": entry["shape"].get("days"), "mean_kw": entry["shape"].get("mean_excess_kw"), "money": entry.get("money")}[field]
                if value is None:
                    raise HandleError(f"{name} 没有 {field}")
                unit, label = FIELDS[field]
                digits = {"hours": 0, "days": 0, "mean_kw": 1, "money": 0}[field]
                return {"text": f"{value:,.{digits}f} {unit}", "value": value, "unit": unit, "rows": [name], "label": "", "what": f"{name} {label}"}
            raise HandleError(f"没有 {field} 这个字段（有 hours、days、mean_kw、money）")
        entry = self._row(text)
        level = next(item for item in entry["levels"] if item["label"] == entry["default"])
        return {"text": f"{kwh_text(level['kwh'])}（{entry['default']}参照）", "value": level["kwh"], "unit": "kWh", "rows": [text], "label": entry["default"], "what": f"{text} {entry['what']}，默认“{entry['default']}”参照"}

    def _together(self, names: list[str], mark: str) -> dict[str, Any]:
        entries = [self._row(name) for name in names]
        if len({entry["meter"] for entry in entries}) > 1:
            raise HandleError("不同表的电量不加、不比共用：表的上下级没有确认；分开写，或者只写其中一块表")
        if not all(entry["energy_total"] for entry in entries):
            raise HandleError("这几行里有不进电量合计的行（不同口径），不能和别的行加")
        cells = [self.ledger.difference_by_id[name].cells for name in names]
        value = float((np.minimum.reduce(cells) if mark == "&" else np.maximum.reduce(cells)).sum())
        what = f"{'、'.join(names)} 默认参照下" + ("共用的电量" if mark == "&" else "合在一起、共用的只算一次")
        return {"text": kwh_text(value), "value": value, "unit": "kWh", "rows": names, "label": "默认", "what": what}

    # Quoted numbers --------------------------------------------------------------
    def pool(self, name: str) -> set[float]:
        if name not in self._pools:
            found: set[float] = set()
            _collect(self.entries.get(name), found)
            self._pools[name] = found
        return self._pools[name]


# A number may stand right after a Chinese character ("A级7小时"): only Latin letters, digits and the point join it to a word.
_NUMBER = re.compile(r"(?<![A-Za-z0-9_.])-?\d{1,3}(?:,\d{3})+(?:\.\d+)?|(?<![A-Za-z0-9_.])-?\d+(?:\.\d+)?")


def numbers_in(text: str) -> list[float]:
    return [float(item.replace(",", "")) for item in _NUMBER.findall(text)]


def _collect(value: Any, found: set[float]) -> None:
    if isinstance(value, bool) or value is None:
        return
    if isinstance(value, (int, float)):
        found.add(float(value))
    elif isinstance(value, str):
        found.update(numbers_in(value))
    elif isinstance(value, dict):
        for item in value.values():
            _collect(item, found)
    elif isinstance(value, (list, tuple)):
        for item in value:
            _collect(item, found)


def matches(shown: str, pool: set[float]) -> bool:
    """Whether a printed number is one of the pool's, at the decimals it is printed with (a percentage may be a share)."""

    value = float(shown.replace(",", ""))
    digits = len(shown.split(".")[1]) if "." in shown else 0
    half = 0.5 * 10**-digits + 1e-9
    return any(abs(abs(item) - abs(value)) <= half or abs(abs(item) * 100 - abs(value)) <= half for item in pool)


def recompute(site: SiteData) -> None:
    """The differences from this run's frozen inputs with the program as it is now: no model, no item, only the lenses."""

    confirmations = site.confirmations()
    run = run_lenses(load_grid(site), load_foundation(site), site.parameter_set(), list(confirmations.confirmations) if confirmations else [])
    save_lenses(site.path(ANALYSIS_DIR), run)


# The base as it is sent ---------------------------------------------------------

_SAID_ONCE = 24  # characters: a reference text at least this long, under at least three levels, is sent once under a number


def as_table(value: Any) -> Any:
    """Three or more like entries of plain values as one table, so their keys are sent once."""

    if isinstance(value, dict):
        return {key: as_table(item) for key, item in value.items()}
    if not isinstance(value, list):
        return value
    plain = len(value) >= 3 and all(isinstance(item, dict) and item and all(not isinstance(cell, (dict, list)) for cell in item.values()) for item in value)
    if not plain:
        return [as_table(item) for item in value]
    columns = list(dict.fromkeys(key for item in value for key in item))
    if sum(len(item) for item in value) * 3 < 2 * len(columns) * len(value):
        return value
    return {"columns": columns, "rows": [[item.get(column) for column in columns] for item in value]}


def references(differences: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The references several rows share, each under a number the text may cite (REF-n)."""

    counts = Counter(level["reference"] for entry in differences for level in entry["levels"])
    often = [text for text, count in counts.most_common() if count >= 3 and len(text) >= _SAID_ONCE]
    return [{"id": f"REF-{number}", "reference": text} for number, text in enumerate(often, start=1)]


def _same_everywhere(differences: list[dict[str, Any]]) -> dict[str, str]:
    """Explanations that are the same text in every row that has them."""

    seen: dict[str, list[str]] = defaultdict(list)
    for entry in differences:
        for key, value in entry["details"].items():
            if isinstance(value, str):
                seen[key].append(value)
    return {key: values[0] for key, values in seen.items() if len(values) >= 3 and len(set(values)) == 1 and len(values[0]) >= _SAID_ONCE}


def _percent(share: Any) -> int:
    return round(100 * float(share or 0))


def _part(change: dict[str, Any], side: str) -> list[Any]:
    return [change.get(f"{side}_{name}") for name in ("kwh", "days_with_it", "hours", "mean_kw", "kwh_per_day")]


def reading(base: dict[str, Any]) -> dict[str, Any]:
    """The base as the model reads it: every fact of the stored one, what repeats said once and like entries as tables.

    The stored base keeps its full form; numbers and handles are read back
    from that one.
    """

    sent = json.loads(json.dumps(base, ensure_ascii=False, default=str))
    names = {entry["reference"]: entry["id"] for entry in base["references"]}
    same = _same_everywhere(sent["differences"])
    for entry in sent["differences"]:
        for level in entry["levels"]:
            level["reference"] = names.get(level["reference"], level["reference"])
        entry["details"] = {key: value for key, value in entry["details"].items() if key not in same}
        shape = entry["shape"]
        if shape.get("weekday_share"):
            shape["weekday_share"] = [_percent(shape["weekday_share"].get(day)) for day in "一二三四五六日"]
        if shape.get("clock_share"):
            shape["clock_share"] = [_percent(shape["clock_share"].get(part)) for part in ("0-6点", "6-12点", "12-18点", "18-24点")]
        change = shape.get("change")
        if change and "before_kwh" in change:
            shape["change"] = {"date": change["date"], "before": _part(change, "before"), "after": _part(change, "after")}
        entry["lens"] = entry["lens"].split()[0]  # the lenses are named once
        if entry["energy_total"]:
            del entry["energy_total"]
        if isinstance(entry["details"].get("top_batches"), list):
            entry["details"]["top_batches"] = entry["details"]["top_batches"][:6]
    grid = sent.pop("search_grid", None)
    sent = {key: as_table(value) if key != "differences" else [as_table(entry) for entry in value] for key, value in sent.items()}
    if grid:  # the cells are the program's coverage table; the model reads the clues and the profiles they come from
        sent["search_grid"] = {
            "method": grid["method"],
            "families": {entry["name"]: entry["what"] for entry in grid["families"]},
            "parameters": grid["parameters"],
            "clues": [{key: value for key, value in entry.items() if key != "numbers"} for entry in grid["clues"]],
            "profiles": as_table(grid["profiles"]),
            "relations": as_table(grid["relations"]),
        }
    return {"references": sent.pop("references"), "details_same_in_all": same, **sent}


def base_step(workspace: Path, run_id: str, mode: str, register_from: str = "model") -> dict[str, Any]:
    """Build the base of this run and the one request that reads it; the register is drafted by the model or is the person's."""

    from .diagnosis_assume import REGISTER_KEY

    site = SiteData(workspace, run_id)
    recompute(site)
    ledger = compose(site)
    base = build_base(site, ledger)
    save_base(site, base)
    request = {"key": BASE_KEY, "kind": "diagnosis-base", "base": reading(base)}
    assume_request = {"key": REGISTER_KEY, "kind": "diagnosis-assumptions", "base": {"differences": len(base["differences"]), "note": "底稿就是上面读过的那一份"}}
    return {"run_id": run_id, "mode": mode, "register_from": register_from, "request": request, "assume_request": assume_request, "differences": len(base["differences"])}


__all__ = [
    "BASE_FILE",
    "BASE_KEY",
    "CITE",
    "FIELDS",
    "HANDLE",
    "HandleError",
    "Numbers",
    "UNIT",
    "as_table",
    "base_step",
    "build_base",
    "kwh_text",
    "load_base",
    "matches",
    "numbers_in",
    "reading",
    "recompute",
    "save_base",
    "source_of",
    "unread_columns",
]
