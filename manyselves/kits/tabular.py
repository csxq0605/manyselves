"""Excel workbook helpers + tiny file/JSON utilities for capability packs."""

from __future__ import annotations

import hashlib
import json
import os
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import pandas as pd
from openpyxl import Workbook
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation
from openpyxl.worksheet.worksheet import Worksheet

# ---------------------------------------------------------------------------
# Excel helpers (verbatim from manyselves.utils.excel)
# ---------------------------------------------------------------------------


def sanitize_cell(value: Any) -> Any:
    if isinstance(value, str):
        return ILLEGAL_CHARACTERS_RE.sub("", value)
    if isinstance(value, (list, dict)):
        return ILLEGAL_CHARACTERS_RE.sub("", str(value))
    return value


def style_sheet(sheet: Worksheet, widths: Sequence[int], *, head: int = 1, wrap: bool = True) -> None:
    for number, width in enumerate(widths, start=1):
        sheet.column_dimensions[get_column_letter(number)].width = width
    if wrap:
        for row in sheet.iter_rows():
            for cell in row:
                cell.alignment = Alignment(wrap_text=True, vertical="top")
    for cell in sheet[head]:
        cell.font = Font(bold=True)


def paint_columns(sheet: Worksheet, names: Sequence[str], colors: Mapping[str, str], first_row: int) -> None:
    for column, name in enumerate(names, start=1):
        if name in colors:
            for row in range(first_row, sheet.max_row + 1):
                sheet.cell(row=row, column=column).fill = PatternFill("solid", fgColor=colors[name])


def add_list_validation(sheet: Worksheet, column: int, first_row: int, options: Sequence[str]) -> None:
    validation = DataValidation(type="list", formula1='"' + ",".join(options) + '"', allow_blank=True)
    sheet.add_data_validation(validation)
    if sheet.max_row >= first_row:
        letter = get_column_letter(column)
        validation.add(f"{letter}{first_row}:{letter}{sheet.max_row}")


def add_table_sheet(
    book: Workbook,
    title: str,
    head: Sequence[str],
    rows: Sequence[Sequence[Any]],
    *,
    notes: Sequence[str] = (),
    widths: Sequence[int] | None = None,
    colors: Mapping[str, str] | None = None,
    freeze: str | None = None,
    dropdown: tuple[str, Sequence[str]] | None = None,
    sanitize: bool = True,
) -> Worksheet:
    sheet = book.create_sheet(title)
    for note in notes:
        sheet.append([note])
    head_row = len(notes) + 1
    sheet.append(list(head))
    for cell in sheet[head_row]:
        cell.font = Font(bold=True)
    for row in rows:
        sheet.append([sanitize_cell(value) if sanitize else value for value in row])
    if widths is not None:
        style_sheet(sheet, widths, head=head_row)
    if colors:
        paint_columns(sheet, head, colors, head_row + 1)
    if dropdown is not None:
        column_name, options = dropdown
        add_list_validation(sheet, list(head).index(column_name) + 1, head_row + 1, options)
    if freeze is not None:
        sheet.freeze_panes = freeze
    return sheet


def read_checked_sheet(
    path: Path,
    name: str,
    needed: Sequence[str],
    *,
    error_cls: type[Exception] = ValueError,
    label: str = "",
) -> pd.DataFrame:
    try:
        frame = pd.read_excel(path, sheet_name=name, dtype=str).fillna("")
    except Exception as exc:
        raise error_cls(f"{label or path.name} 的“{name}”页读不出来：{exc}") from exc
    frame.columns = [str(column).strip() for column in frame.columns]
    for column in needed:
        if column not in frame.columns:
            raise error_cls(f"“{name}”页没有“{column}”栏")
    return frame


# ---------------------------------------------------------------------------
# File / JSON utilities
# ---------------------------------------------------------------------------

_JSON_INDENT = 2


def read_json(path: Path) -> Any:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def write_json_atomic(path: Path, data: Any) -> Path:
    path = Path(path)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=_JSON_INDENT), encoding="utf-8")
    os.replace(tmp, path)
    return path


def safe_relative(root: Path, relative: str) -> Path:
    root = Path(root).resolve()
    candidate = (root / relative).resolve()
    if not str(candidate).startswith(str(root)):
        raise ValueError(f"路径逃出根目录：{relative!r} → {candidate}")
    return candidate


def file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


__all__ = [
    "add_list_validation",
    "add_table_sheet",
    "file_sha256",
    "paint_columns",
    "read_checked_sheet",
    "read_json",
    "safe_relative",
    "sanitize_cell",
    "style_sheet",
    "write_json_atomic",
]
