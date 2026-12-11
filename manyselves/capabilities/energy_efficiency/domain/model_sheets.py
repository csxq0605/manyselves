from __future__ import annotations

import json
from typing import Any

from openpyxl import Workbook

from manyselves.packkit.excel import add_table_sheet

from .preparation import BASES, ROLES, STATUSES
from .workbook_specs import load_workbook_specs

_SPECS = load_workbook_specs()
TASK_LABELS = _SPECS["task_labels"]


def _text(value: Any) -> Any:

    if value is None or isinstance(value, (int, float, str, bool)):
        return value
    if isinstance(value, dict) and "value" in value and "basis" in value:
        unit = f" {value['unit']}" if value.get("unit") else ""
        return f"{_text(value['value'])}{unit}（{BASES.get(value['basis'], value['basis'])}，{STATUSES.get(value['status'], value['status'])}）"
    if isinstance(value, list) and all(isinstance(entry, (str, int, float)) for entry in value):
        return "、".join(str(entry) for entry in value)
    return json.dumps(value, ensure_ascii=False)


def task_rows(model: dict[str, Any]) -> list[list[Any]]:
    task = model.get("task") or {}
    rows = [[TASK_LABELS.get(key, key), _text(value)] for key, value in task.items() if key in TASK_LABELS and value]
    for pending in task.get("pending", []):
        rows.append([pending, "待定（没人写，不阻塞；结论的适用范围按待定理解）"])
    return rows


SOURCE_HEAD = _SPECS["headers"]["source"]


def source_rows(model: dict[str, Any]) -> list[list[Any]]:
    return [[entry["source_id"], entry["file"], _text(entry.get("roles", [])), _text(entry.get("sheets_read") or []), _text(entry.get("sheets_not_read") or []), entry.get("bytes"), entry.get("sha256")] for entry in model.get("sources", [])]


OBJECT_HEAD = _SPECS["headers"]["object"]


def object_rows(model: dict[str, Any]) -> list[list[Any]]:
    rows = []
    for kind, entries in (model.get("objects") or {}).items():
        for entry in entries:
            rest = {key: value for key, value in entry.items() if key != "id"}
            rows.append([kind, entry["id"], "；".join(f"{key}：{_text(value)}" for key, value in rest.items() if value not in (None, [], {}))])
    return rows


LINK_HEAD = _SPECS["headers"]["link"]


def link_rows(model: dict[str, Any]) -> list[list[Any]]:
    return [
        [link["type"], link["from"], link["to"], BASES.get(link.get("basis"), link.get("basis")), STATUSES.get(link.get("status"), link.get("status")), link.get("boundary"), link.get("confirmed_by"), link.get("note")]
        for link in model.get("links", [])
    ]


PARAMETER_HEAD = _SPECS["headers"]["parameter"]


def parameter_rows(model: dict[str, Any]) -> list[list[Any]]:
    return [
        [
            entry["id"],
            entry["topic"],
            _text(entry["value"]),
            entry.get("unit"),
            BASES.get(entry["basis"], entry["basis"]),
            STATUSES.get(entry["status"], entry["status"]),
            entry.get("source"),
            _text(entry.get("meters") or []) or "全部",
            entry.get("rule"),
            entry.get("rationale"),
            entry.get("replaces_when"),
            _text(entry.get("alternatives") or []),
            _text(entry.get("affected") or []),
            ROLES.get(entry.get("ask", ""), entry.get("ask")),
        ]
        for entry in model.get("parameters", [])
    ]


GAP_HEAD = _SPECS["headers"]["gap"]


def gap_rows(model: dict[str, Any]) -> list[list[Any]]:
    return [[gap["id"], gap["what"], gap["question"], gap["ask_label"], _text(gap["affects"]), gap["unlocks"], _text(gap["objects"])] for gap in model.get("gaps", [])]


CONFIRMATION_HEAD = _SPECS["headers"]["confirmation"]


def confirmation_rows(model: dict[str, Any]) -> list[list[Any]]:
    record = model.get("confirmations") or {}
    return [
        [entry.get("kind_label") or entry.get("kind"), entry.get("subject"), entry.get("result"), entry.get("confirmed_by"), entry.get("date"), entry.get("basis"), "；".join(entry.get("effects", []))]
        for entry in [*record.get("applied", []), *record.get("unmatched", [])]
    ]


INFERENCE_HEAD = _SPECS["headers"]["inference"]


def inference_rows(model: dict[str, Any]) -> list[list[Any]]:
    return [[entry["id"], entry["topic"], entry["inference"], entry.get("basis_text"), entry.get("origin"), STATUSES.get(entry["status"], entry["status"]), entry.get("confirmed_by")] for entry in model.get("inferences", [])]


def model_sheets(model: dict[str, Any] | None) -> list[tuple[str, list[str], list[list[Any]], list[str]]]:
    if not model:
        return []
    meta = _SPECS["model_sheets"]
    sheets: list[tuple[str, list[str], list[list[Any]], list[str]]] = [
        (meta["task"]["title"], meta["task"].get("head", ["项", "内容"]), task_rows(model), [meta["task"]["note"]]),
        (meta["sources"]["title"], SOURCE_HEAD, source_rows(model), [meta["sources"]["note"]]),
        (meta["objects"]["title"], OBJECT_HEAD, object_rows(model), [meta["objects"]["note"]]),
        (meta["links"]["title"], LINK_HEAD, link_rows(model), [meta["links"]["note"]]),
        (meta["parameters"]["title"], PARAMETER_HEAD, parameter_rows(model), [meta["parameters"]["note"]]),
        (meta["confirmations"]["title"], CONFIRMATION_HEAD, confirmation_rows(model), [meta["confirmations"]["note"]]),
        (meta["gaps"]["title"], GAP_HEAD, gap_rows(model), [meta["gaps"]["note"]]),
    ]
    rows = inference_rows(model)
    if rows:
        sheets.append((meta["inferences"]["title"], INFERENCE_HEAD, rows, [meta["inferences"]["note"]]))
    return sheets


def add_model_sheets(book: Workbook, model: dict[str, Any] | None) -> None:
    for title, head, rows, notes in model_sheets(model):
        add_table_sheet(book, title, head, rows, notes=notes, sanitize=False)


__all__ = ["add_model_sheets", "model_sheets"]
