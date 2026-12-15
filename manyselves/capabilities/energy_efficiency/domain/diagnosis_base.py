from __future__ import annotations

import json
import re
from collections import Counter, defaultdict
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Iterable

import numpy as np
import pandas as pd

from .analysis import ANALYSIS_DIR, _axes, _context, _meter_overview
from .foundation import load_foundation
from .grid import Grid, load_grid
from .handles import Foundation
from .inputs import TableSource, read_table, safe_relative
from .ledger import Ledger, compose, system_of
from .lenses import LENSES, Candidate, run_lenses, save_lenses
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
SHAPE_NAMES = {"top_days_share": "share_in_top_fifth_of_days"}


def _round(value: Any, digits: int = 2) -> Any:
    return round(float(value), digits) if isinstance(value, (int, float)) and not isinstance(value, bool) else value


def _entry(ledger: Ledger, row: Candidate) -> dict[str, Any]:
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
        entry["shape"]["change"] = {key: value for key, value in entry["shape"]["change"].items() if key != "note"}
    entry["details"] = {key: value for key, value in row.details.items() if key not in ("stability",)}
    shared = ledger.difference_overlaps.get(row.id, [])
    if shared:
        entry["shares_energy_with"] = shared[:8]
    checks = [screen["reason"]] if screen.get("rule") not in (None, "S0", "S12") and screen.get("reason") else []
    if checks:
        entry["program_check"] = checks
    return entry


def _production(site: SiteData, grid: Grid) -> dict[str, Any] | None:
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
    return {"note": "登记的产量按批次时长分摊到天（0 是没有登记批次）；这是唯一能说“产量相同、平稳、变多”的依据，引用时写编号 PROD-机台。没有登记不等于没有生产", "unit": unit, "days": [days[0], days[-1]] if days else [], "lines": [{"id": f"PROD-{machine}", "machine": machine, "batches": counts[machine], "total": round(sum(table[machine].values())), "by_day": [round(table[machine].get(day, 0.0)) for day in days]} for machine in sorted(table)], "batches_without_time_or_quantity": unplaced}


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
    return next(source for source in _sources(site.manifest) if (source.file, source.sheet) == (file, sheet))


def _examples(column: Any) -> str:
    values = [str(value).strip() for value in column.dropna().tolist() if str(value).strip()]
    counts = Counter(values)
    common = "、".join(f"{value[:20]}×{count}" if count > 1 else value[:20] for value, count in counts.most_common(4))
    return f"{len(values)} 格、{len(counts)} 种：{common}"


def unread_columns(site: SiteData) -> list[dict[str, Any]]:
    seen: set[tuple[str, str | None]] = set()
    found = []
    for source in _sources(site.manifest):
        if (source.file, source.sheet) in seen:
            continue
        seen.add((source.file, source.sheet))
        used = set(_walk(source.model_dump(mode="json")))
        try:
            frame = read_table(site.inputs, source, [])
        except Exception:
            continue
        left = [name for name in frame.columns if str(name) not in used and not str(name).startswith("Unnamed") and frame[name].notna().any()]
        if left:
            found.append({"id": f"COL-{len(found) + 1}", "file": source.file, "sheet": source.sheet, "rows": int(len(frame)), "read": sorted(used & {str(name) for name in frame.columns}), "not_read": [str(name) for name in left[:40]], "examples": {str(name): _examples(frame[name]) for name in left[:40]}})
    return found


def build_base(site: SiteData, ledger: Ledger) -> dict[str, Any]:
    from .diagnosis_assume import knowledge

    grid = ledger.grid
    foundation = load_foundation(site)
    pws = {row["meter"]: row for row in foundation.rows("PWS")} if "PWS" in foundation.tables else {}
    quality = {meter.id: list(site.quality(meter.id).notes()) for meter in site.manifest.meters}
    order = {lens: number for number, lens in enumerate(LENSES)}
    rows = sorted((row for row in ledger.differences if row.excess > 0), key=lambda row: (order.get(row.lens, len(order)), -row.excess))
    meters = [{**_meter_overview(grid, meter_id, ledger.lens_run.driven.get(meter_id), pws.get(meter_id)), "system": system_of(grid, meter_id), **({"quality": quality[meter_id]} if quality.get(meter_id) else {})} for meter_id in grid.meters]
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
    tariff = _tariff(site)
    peak = _peak_demand(foundation, (tariff or {}).get("demand_charge"), step_minutes=round(grid.step_h * 60))
    return {"site": site.manifest.site.name, "period": {"first_day": grid.day_keys[0], "last_day": grid.day_keys[-1], "days": len(grid.day_keys), "step_hours": grid.step_h}, "meters": meters, "meter_relations": "没有输入说明哪块表在哪块表下面：不同表的电量不能加成一个总数" if not topology else "输入里有台账和工厂树的候选对应（没有确认），没有确认过的上下级不能拿来加减", "differences": differences, "references": references(differences), "zero_differences": [row.id for row in ledger.differences if row.excess <= 0], "triggers": [{key: trigger[key] for key in ("id", "title", "meters", "text") if key in trigger} for trigger in ledger.triggers], "day_types": {key: day_types[key] for key in ("rule", "labels", "counts", "days", "meters") if key in day_types}, "production": _production(site, grid), "unread_columns": unread, **_context(site), "knowledge": known, "tariff": tariff, **({"peak_demand": peak} if peak else {}), "axes": _axes(grid), "test_types": TEST_TYPES, "roles": ROLES, "lenses": {lens: LENSES[lens][1] for lens in LENSES}, "parameters": {"P13": ledger.params.value("overlap_group_share"), "P36": ledger.params.value("screen_min_kwh")}, "search_grid": search_grid(site, grid, differences, p36, {entry["id"] for entry in known}, unread)}


def _demand_charge(site: SiteData) -> list[dict[str, Any]] | None:
    file = getattr(getattr(site.manifest, "tariff", None), "file", None)
    if not file or Path(file).suffix.lower() not in {".xlsx", ".xls"}:
        return None
    try:
        with pd.ExcelFile(safe_relative(site.inputs, file)) as book:
            explicit = getattr(getattr(site.manifest, "tariff", None), "demand_sheet", None)
            if explicit:
                sheet = explicit if explicit in book.sheet_names else None
            else:
                sheet = "基本电费" if "基本电费" in book.sheet_names else None
            if not sheet:
                return None
            frame = book.parse(sheet, dtype=object, keep_default_na=False)
            rows = [{str(k).strip(): str(v).strip() if isinstance(v, str) else v
                     for k, v in record.items() if str(v).strip()} for record in frame.to_dict("records")]
            return [row for row in rows if row] or None
    except Exception:
        # An optional billing sheet must not prevent a diagnosis on the interval data.
        return None


def _peak_demand(foundation: Foundation, demand_charge: list[dict[str, Any]] | None,
                 *, step_minutes: int = 15) -> dict[str, Any] | None:
    if "PK" not in foundation.tables:
        return None
    months = [{k: row[k] for k in ("month", "max_kw", "at", "top_meters")} for row in foundation.rows("PK")]
    if not months:
        return None
    return {
        "months": months,
        "note": f"PK 按 {step_minutes} 分钟网格取各分表同时有记录时的功率之和，月峰值仅作需量代理。"
                + ("基本电费计费方式见〔TARIFF〕。" if demand_charge else ""),
        "limits": "缺少供电关口总表和户号与电表的对应关系，无法量化基本电费影响。",
    }


def _tariff(site: SiteData) -> Any:
    path = site.path("tariff.json")
    charge = _demand_charge(site)
    if not path.is_file() and not charge:
        return None
    data = read_json(path) if path.is_file() else {}
    return {**({"demand_charge": charge} if charge else {}), "currency": data.get("currency"), "plan": getattr(site.manifest.tariff, "plan", None), "months": [{"from": (entry.get("valid_from") or "")[:10], "until": (entry.get("valid_until") or "")[:10], "periods": [f"{p['name']} {p['start']}-{p['end']} {p['price']}" for p in entry["periods"]]} for entry in data.get("tariffs", [])]}


def save_base(site: SiteData, base: dict[str, Any]) -> None:
    write_json(site.path(BASE_FILE), base)


def load_base(site: SiteData) -> dict[str, Any]:
    return read_json(site.path(BASE_FILE))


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
        self.entries.update(TARIFF=base.get("tariff"), DAYS=base.get("day_types"), PERIOD=base["period"])
        if base.get("peak_demand"):
            self.entries["PEAK_DEMAND"] = base["peak_demand"]
        self._pools: dict[str, set[float]] = {}

    def _row(self, name: str) -> dict[str, Any]:
        entry = self.rows.get(name.strip())
        if entry is None:
            near = [row for row in self.rows if name.strip() and (name.strip() in row or row.startswith(name.strip().split("-")[0] + "-"))][:6]
            raise HandleError(f"没有这一行：{name}" + (f"（可能是 {'、'.join(near)}）" if near else ""))
        return entry

    def read(self, handle: str) -> dict[str, Any]:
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
                aliases = {"最小档": entry.get("conservative"), "默认": entry.get("default")}
                resolved = aliases.get(label)
                level = next((item for item in entry["levels"] if item["label"] == resolved), None)
                if level is not None:
                    label = level["label"]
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

    def pool(self, name: str) -> set[float]:
        if name not in self._pools:
            found: set[float] = set()
            _collect(self.entries.get(name), found)
            self._pools[name] = found
        return self._pools[name]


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
    value = float(shown.replace(",", ""))
    digits = len(shown.split(".")[1]) if "." in shown else 0
    half = 0.5 * 10**-digits + 1e-9
    return any(abs(abs(item) - abs(value)) <= half or abs(abs(item) * 100 - abs(value)) <= half for item in pool)


def recompute(site: SiteData) -> None:
    confirmations = site.confirmations()
    run = run_lenses(load_grid(site), load_foundation(site), site.parameter_set(), list(confirmations.confirmations) if confirmations else [])
    save_lenses(site.path(ANALYSIS_DIR), run)


_SAID_ONCE = 24


def as_table(value: Any) -> Any:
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


_MODEL_BASE_KEYS = ("site", "period", "meters", "tariff", "peak_demand", "production", "day_types", "facts", "assumptions", "objects", "triggers", "unread_columns", "references", "test_types", "axes", "lenses", "zero_differences", "roles", "meter_relations", "parameters", "knowledge", "search_grid")
_MODEL_SHAPE_KEYS = frozenset({"hours", "days", "first_day", "last_day", "mean_excess_kw", "peak_kw", "share_in_top_fifth_of_days", "weekday_share", "night_share", "day_types", "change"})
_MODEL_ROW_KEYS = frozenset({"id", "meter", "lens", "what", "when", "default", "conservative", "energy_total", "money", "notes", "shares_energy_with", "program_check"})
_SLIM_SHAPE_KEYS = frozenset({"hours", "days", "mean_excess_kw", "peak_kw", "weekday_share", "night_share"})
_SLIM_ROW_KEYS = frozenset({"id", "meter", "lens", "what", "when", "default", "conservative", "energy_total", "money", "notes", "shares_energy_with"})


def _compact_reference(value: Any) -> Any:
    if not isinstance(value, str) or len(value) <= 80:
        return value
    fragments = re.findall(r"[^，。；;、,：:（）()]*\d+(?:\.\d+)?[^，。；;、,：:（）()]*", value)
    if fragments:
        return "；".join(dict.fromkeys(fragment.strip() for fragment in fragments if fragment.strip()))[:240]
    return value[:77] + "…"


def _compact_details(value: Any) -> Any:
    if isinstance(value, dict):
        return {key: _compact_details(item) for key, item in value.items() if not isinstance(item, list) or item}
    if isinstance(value, list):
        return [_compact_details(item) for item in value[:6]]
    return value


def _compact_difference(entry: dict[str, Any]) -> dict[str, Any]:
    compacted = {key: entry[key] for key in _MODEL_ROW_KEYS if key in entry}
    compacted["levels"] = [{key: (_compact_reference(level[key]) if key == "reference" else level[key]) for key in ("label", "kwh", "favourable", "reference") if key in level} for level in entry.get("levels", [])]
    shape = entry.get("shape") or {}
    compacted["shape"] = {key: _compact_details(shape[key]) for key in _MODEL_SHAPE_KEYS if key in shape}
    compacted["details"] = _compact_details(entry.get("details") or {})
    return compacted


def _slim_difference(entry: dict[str, Any]) -> dict[str, Any]:
    slim = {key: entry[key] for key in _SLIM_ROW_KEYS if key in entry and entry[key] not in (None, "", [], {})}
    if entry.get("program_check"):
        slim["program_check"] = entry["program_check"]
    slim["levels"] = [
        {k: lv[k] for k in ("label", "kwh", "favourable") if k in lv and (k != "favourable" or lv[k])}
        for lv in entry.get("levels", [])
    ]
    shape = entry.get("shape") or {}
    slim_shape = {key: shape[key] for key in _SLIM_SHAPE_KEYS if key in shape and shape[key] not in (None, "", [], {})}
    if slim_shape:
        slim["shape"] = slim_shape
    return slim


def compact_base_for_model(base: dict[str, Any]) -> dict[str, Any]:
    """Project the full persisted base without changing its calculation source."""
    if len(json.dumps(base, ensure_ascii=False, default=str)) < 80_000:
        return reading(base)
    projected = {key: base.get(key) for key in _MODEL_BASE_KEYS if key in base}
    projected["differences"] = [_slim_difference(entry) for entry in base.get("differences", [])]
    if "search_grid" in projected and isinstance(projected["search_grid"], dict):
        grid = projected["search_grid"]
        if "clues" in grid:
            grid["clues"] = [{k: v for k, v in clue.items() if k != "numbers"} for clue in grid["clues"]]
    return reading(projected)


def scoped_base_context(base: dict[str, Any], row_ids: set[str], meter_ids: set[str], register: dict[str, Any], clue_ids: set[str] | None = None, *, for_writer: bool = False, for_review: bool = False) -> dict[str, Any]:
    """Return the small, self-contained context needed by one diagnosis shard."""
    differences = {entry["id"]: entry for entry in base.get("differences", []) if entry.get("id")}
    selected = set(row_ids)
    if not for_review:
        for row_id in tuple(row_ids):
            for shared in differences.get(row_id, {}).get("shares_energy_with") or ():
                shared_id = shared.get("id") if isinstance(shared, dict) else shared
                if isinstance(shared_id, str) and shared_id:
                    selected.add(shared_id)
    resolved_meters = set(meter_ids) | {str(differences[row_id]["meter"]) for row_id in selected if row_id in differences and differences[row_id].get("meter")}
    resolved_object_ids = set()
    for item in base.get("objects") or []:
        item_meter = item.get("meter")
        item_meters = item.get("meters")
        item_meter_ids = item.get("meter_ids")
        if item.get("id") in selected or (item_meter and item_meter in resolved_meters) or (item_meters and any(m in resolved_meters for m in (item_meters if isinstance(item_meters, (list, set)) else [item_meters]))) or (item_meter_ids and any(m in resolved_meters for m in (item_meter_ids if isinstance(item_meter_ids, (list, set)) else [item_meter_ids]))) or (not (item_meter or item_meters or item_meter_ids)):
            obj_id = item.get("id") or item.get("name")
            if obj_id:
                resolved_object_ids.add(obj_id)
    wanted_clues = set(clue_ids or ())
    grid_clues = (base.get("search_grid") or {}).get("clues") or []
    matched_clues = [{key: value for key, value in entry.items() if key != "numbers"} for entry in grid_clues if entry.get("id") in wanted_clues or (resolved_meters and entry.get("meter") in resolved_meters)]
    ref_ids = {lv.get("reference") for r in [differences[row_id] for row_id in selected if row_id in differences] for lv in r.get("levels") or () if isinstance(lv.get("reference"), str)}
    filtered_references = [ref for ref in base.get("references", []) if not ref_ids or ref.get("id") in ref_ids]
    relations = base.get("meter_relations") or []
    filtered_meter_relations = relations if isinstance(relations, str) else [
        rel for rel in relations if not resolved_meters or not isinstance(rel, dict)
        or any(str(v) in resolved_meters for v in rel.values())]
    triggers = [entry for entry in base.get("triggers", []) if entry.get("id") in selected]
    filtered_meters = [meter for meter in base.get("meters", []) if not resolved_meters or (meter.get("id") or meter.get("meter")) in resolved_meters]
    selected_diffs = [(_slim_difference if for_review else _compact_difference)(differences[row_id]) for row_id in differences if row_id in selected]
    allowed_handles = {}
    for entry in selected_diffs:
        did = entry.get("id", "")
        if did:
            handles = [f"{{{{{did}}}}}"]
            for lv in entry.get("levels") or ():
                if lv.get("label"):
                    handles.append(f"{{{{{did}@{lv['label']}}}}}")
            handles.extend([f"{{{{{did}.hours}}}}", f"{{{{{did}.days}}}}", f"{{{{{did}.mean_kw}}}}"])
            if entry.get("money") is not None:
                handles.append(f"{{{{{did}.money}}}}")
            allowed_handles[did] = handles
    fields = ("facts", "assumptions")
    filtered_data = {}
    for field in fields:
        values = base.get(field) or []
        filtered_data[field] = [item for item in values if not resolved_meters or not (item.get("meter") or item.get("meters") or item.get("meter_ids")) or (item.get("meter") in resolved_meters) or (item.get("meters") and any(m in resolved_meters for m in (item.get("meters") if isinstance(item.get("meters"), (list, set)) else [item.get("meters")]))) or (item.get("meter_ids") and any(m in resolved_meters for m in (item.get("meter_ids") if isinstance(item.get("meter_ids"), (list, set)) else [item.get("meter_ids")]))) or (item.get("id") in selected) or (not (item.get("meter") or item.get("meters") or item.get("meter_ids") or item.get("object") or item.get("objects"))) or (item.get("object") in resolved_object_ids if item.get("object") else False) or (item.get("objects") and any(o in resolved_object_ids for o in (item.get("objects") if isinstance(item.get("objects"), (list, set)) else [item.get("objects")])))]
    filtered_objects = [obj for obj in base.get("objects", []) if obj.get("id") in resolved_object_ids or obj.get("name") in resolved_object_ids]
    filtered_register = register
    if isinstance(register, dict) and resolved_meters:
        filtered_register = dict(register)
        for list_field in ("assumptions", "entries", "items"):
            if list_field in register and isinstance(register[list_field], list):
                filtered_register[list_field] = [item for item in register[list_field] if not (item.get("meter") and item.get("meter") not in resolved_meters) and not (item.get("meters") and not any(m in resolved_meters for m in (item.get("meters") if isinstance(item.get("meters"), (list, set)) else [item.get("meters")]))) and not (item.get("meter_ids") and not any(m in resolved_meters for m in (item.get("meter_ids") if isinstance(item.get("meter_ids"), (list, set)) else [item.get("meter_ids")]))) and not (item.get("object") and item.get("object") not in resolved_object_ids) and not (item.get("objects") and not any(o in resolved_object_ids for o in (item.get("objects") if isinstance(item.get("objects"), (list, set)) else [item.get("objects")])))]
    allowed_assumption_ids = [entry["id"] for entry in (filtered_register.get("assumptions") or []) if isinstance(entry, dict) and entry.get("id")] if isinstance(filtered_register, dict) else []
    billing = {"tariff": base.get("tariff")}
    if base.get("peak_demand"):
        billing["peak_demand"] = base["peak_demand"]
    if for_writer or for_review:
        return {
            "site": base.get("site"),
            "period": base.get("period"),
            **billing,
            "meters": filtered_meters,
            "differences": selected_diffs,
            "allowed_handles": allowed_handles,
            "allowed_assumption_ids": allowed_assumption_ids,
            "clues": matched_clues,
            "register": filtered_register,
            "references": filtered_references,
            "objects": filtered_objects,
            "triggers": triggers,
            "facts": [item for item in filtered_data["facts"] if item.get("id") in selected],
            "meter_relations": filtered_meter_relations,
            "roles": base.get("roles", {}),
        }
    context: dict[str, Any] = {
        "site": base.get("site"),
        "period": base.get("period"),
        "register": filtered_register,
        "meters": filtered_meters,
        "differences": selected_diffs,
        "clues": matched_clues,
        "allowed_handles": allowed_handles,
        "allowed_assumption_ids": allowed_assumption_ids,
        "knowledge": base.get("knowledge", []),
        "roles": base.get("roles", {}),
        "unread_columns": base.get("unread_columns", []),
        **billing,
        "production": base.get("production"),
        "day_types": base.get("day_types"),
        "test_types": base.get("test_types"),
        "references": filtered_references,
        "meter_relations": filtered_meter_relations,
        "triggers": triggers,
        "parameters": base.get("parameters", {}),
    }
    context["facts"] = filtered_data["facts"]
    if isinstance(filtered_register, dict) and filtered_register.get("assumptions"):
        context["assumptions"] = []
    else:
        context["assumptions"] = filtered_data["assumptions"]
    context["objects"] = filtered_objects
    return context


def references(differences: list[dict[str, Any]]) -> list[dict[str, Any]]:
    counts = Counter(level["reference"] for entry in differences for level in entry["levels"])
    often = [text for text, count in counts.most_common() if count >= 3 and len(text) >= _SAID_ONCE]
    return [{"id": f"REF-{number}", "reference": text} for number, text in enumerate(often, start=1)]


def _same_everywhere(differences: list[dict[str, Any]]) -> dict[str, str]:
    seen: dict[str, list[str]] = defaultdict(list)
    for entry in differences:
        for key, value in (entry.get("details") or {}).items():
            if isinstance(value, str):
                seen[key].append(value)
    return {key: values[0] for key, values in seen.items() if len(values) >= 3 and len(set(values)) == 1 and len(values[0]) >= _SAID_ONCE}


def _percent(share: Any) -> int:
    return round(100 * float(share or 0))


def _part(change: dict[str, Any], side: str) -> list[Any]:
    return [change.get(f"{side}_{name}") for name in ("kwh", "days_with_it", "hours", "mean_kw", "kwh_per_day")]


def reading(base: dict[str, Any]) -> dict[str, Any]:
    sent = json.loads(json.dumps(base, ensure_ascii=False, default=str))
    names = {entry["reference"]: entry["id"] for entry in base["references"]}
    same = _same_everywhere(sent["differences"])
    for entry in sent["differences"]:
        for level in entry.get("levels") or []:
            if "reference" in level:
                level["reference"] = names.get(level["reference"], level["reference"])
        if "details" in entry:
            entry["details"] = {key: value for key, value in entry["details"].items() if key not in same}
        shape = entry.get("shape") or {}
        if shape.get("weekday_share"):
            shape["weekday_share"] = [_percent(shape["weekday_share"].get(day)) for day in "一二三四五六日"]
        if shape.get("clock_share"):
            shape["clock_share"] = [_percent(shape["clock_share"].get(part)) for part in ("0-6点", "6-12点", "12-18点", "18-24点")]
        change = shape.get("change")
        if change and "before_kwh" in change:
            shape["change"] = {"date": change["date"], "before": _part(change, "before"), "after": _part(change, "after")}
        if "lens" in entry:
            entry["lens"] = entry["lens"].split()[0]
        if entry.get("energy_total"):
            del entry["energy_total"]
        if isinstance((entry.get("details") or {}).get("top_batches"), list):
            entry["details"]["top_batches"] = entry["details"]["top_batches"][:6]
    grid = sent.pop("search_grid", None)
    sent = {key: as_table(value) if key != "differences" else [as_table(entry) for entry in value] for key, value in sent.items()}
    if grid:
        sent["search_grid"] = {"method": grid["method"], "families": {entry["name"]: entry["what"] for entry in grid["families"]}, "parameters": grid["parameters"], "clues": [{key: value for key, value in entry.items() if key != "numbers"} for entry in grid["clues"]], "profiles": as_table(grid["profiles"]), "relations": as_table(grid["relations"])}
    return {"references": sent.pop("references"), "details_same_in_all": same, **sent}


def base_step(workspace: Path, run_id: str, mode: str, register_from: str = "model") -> dict[str, Any]:
    from .diagnosis_assume import REGISTER_KEY

    site = SiteData(workspace, run_id)
    recompute(site)
    ledger = compose(site)
    base = build_base(site, ledger)
    save_base(site, base)
    compact = compact_base_for_model(base)
    request = {"key": BASE_KEY, "kind": "diagnosis-base", "base": compact}
    assume_request = {"key": REGISTER_KEY, "kind": "diagnosis-assumptions", "base": compact}
    return {"run_id": run_id, "mode": mode, "register_from": register_from, "request": request, "assume_request": assume_request, "differences": len(base["differences"])}


__all__ = ["BASE_FILE", "BASE_KEY", "CITE", "FIELDS", "HANDLE", "HandleError", "Numbers", "UNIT", "as_table", "base_step", "build_base", "compact_base_for_model", "kwh_text", "load_base", "matches", "numbers_in", "reading", "scoped_base_context", "recompute", "save_base", "source_of", "unread_columns"]
