"""Shared mapper carriers and evidence construction helpers."""

import hashlib
import re
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from openpyxl import Workbook, load_workbook
from openpyxl.utils import get_column_letter

from manyselves.capabilities.distribution_reporting.runtime.models.preparation import MappingGap
from manyselves.capabilities.distribution_reporting.runtime.models.reporting import (
    EvidenceItem,
    EvidenceMeasurement,
    SourceLocation,
)

BLANK_CELL = "未填写"
_DISPIMG_PATTERN = re.compile(r'DISPIMG\("([^"]+)"', re.IGNORECASE)
_TRAILING_UNIT = re.compile(r"\s*[（(][^（）()]*[）)]\s*$")
_DECLARED_UNIT = re.compile(r"[（(]([^（）()]+)[）)]\s*$")


def cell_text(value: Any, default: str = "") -> str:
    """Return a trimmed cell value, preserving the mapper blank convention."""
    return str(value).strip() if value not in (None, "") else default


def is_placeholder(value: Any) -> bool:
    return cell_text(value) in {"", "/", "\\", "--"}


_text = cell_text
_is_placeholder = is_placeholder


def blank_value(value: Any) -> bool:
    """A record field the source table left empty (``BLANK_CELL``, with or without a note)."""
    return not str(value or "").strip() or str(value).strip().startswith(BLANK_CELL)


def dispimg_refs(*values: Any) -> list[str]:
    refs: list[str] = []
    for value in values:
        if not isinstance(value, str):
            continue
        refs.extend(match.group(1) for match in _DISPIMG_PATTERN.finditer(value))
    return list(dict.fromkeys(refs))


def unbound_photo_gaps(workbook: Workbook, evidence: list[EvidenceItem]) -> list[MappingGap]:
    """Return a gap for each in-cell photo not attached to a mapped record."""
    bound = {p for item in evidence for p in item.photo_refs}
    gaps = []
    for sheet in workbook.worksheets:
        for row in sheet.iter_rows():
            for cell in row:
                for ref in dispimg_refs(cell.value):
                    if ref not in bound:
                        gaps.append(MappingGap(code="photo_without_record", message=f"图片未对应到可读取的检查记录：{sheet.title}!{cell.coordinate}", sheet=sheet.title, cell=cell.coordinate))
    return gaps


HEADER_ROWS = 3


def field_name(label: Any) -> str:
    """A table header label as a field name: without a trailing unit."""
    return _TRAILING_UNIT.sub("", str(label or "").strip()).strip()


def header_unit(sheet: Any, row: int, column: int, fallback: str) -> str:
    """The unit declared in a column header, e.g. "剩余电流(A)" -> "A"; falls back to `fallback`."""
    match = _DECLARED_UNIT.search(str(sheet.cell(row, column).value or "").strip())
    return match.group(1).strip() if match else fallback


def header_label(sheet: Any, row: int, column: int, fallback: str) -> str:
    """The checkpoint name the table's own label row gives a column."""
    return field_name(sheet.cell(row, column).value) or fallback


def _first_record_row(counts: dict[int, int]) -> int:
    rows = sorted(counts)
    if counts[rows[0]] == 1 and (later := [row for row in rows[1:] if counts[row] > 1]):
        return later[0]
    return rows[0]


def source_layout(path: Path, evidence: list[EvidenceItem], image_ids: set[str]) -> tuple[dict[str, dict[str, str]], dict[str, tuple[str, str]]]:
    """Return (sheet→col→header_text, image_id→(sheet, cell)) for the given workbook."""
    per_row: dict[str, dict[int, int]] = {}
    for item in evidence:
        if item.source.sheet and item.source.row:
            counts = per_row.setdefault(item.source.sheet, {})
            counts[item.source.row] = counts.get(item.source.row, 0) + 1
    first_row = {}
    for sheet, counts in per_row.items():
        first_row[sheet] = _first_record_row(counts)
    headers, cells = {}, {}
    workbook = load_workbook(path, read_only=False, data_only=False)
    try:
        for sheet in workbook.worksheets:
            if sheet.title in first_row:
                top = max(1, first_row[sheet.title] - HEADER_ROWS)
                merged = {(r, c): sheet.cell(s.min_row, s.min_col).value for s in sheet.merged_cells.ranges for r in range(s.min_row, s.max_row + 1) for c in range(s.min_col, s.max_col + 1)}
                columns = {}
                for col in range(1, sheet.max_column + 1):
                    texts = []
                    for row in range(top, first_row[sheet.title]):
                        value = merged.get((row, col), sheet.cell(row, col).value)
                        text = str(value).strip() if value not in (None, "") else ""
                        if text and not dispimg_refs(text) and text not in texts:
                            texts.append(text)
                    if texts:
                        columns[get_column_letter(col)] = " / ".join(texts)
                if columns:
                    headers[sheet.title] = columns
            for row in sheet.iter_rows():
                for cell in row:
                    for ref in dispimg_refs(cell.value):
                        if ref in image_ids:
                            cells.setdefault(ref, (sheet.title, cell.coordinate))
    finally:
        workbook.close()
    return headers, cells


@contextmanager
def cached_formula_workbook(path: Path) -> Iterator[tuple[Workbook, list[MappingGap]]]:
    """Yield (workbook, gaps) with formula cells resolved to cached scalars; DISPIMG kept raw."""
    workbook = load_workbook(path, read_only=False, data_only=False)
    try:
        values = load_workbook(path, read_only=False, data_only=True)
        gaps = []
        try:
            for sheet in workbook.worksheets:
                for row in sheet.iter_rows():
                    for cell in row:
                        if cell.data_type != "f" or dispimg_refs(cell.value):
                            continue
                        cached = values[sheet.title].cell(cell.row, cell.column)
                        is_err = cached.data_type == "e"
                        if cached.value is None or is_err:
                            msg = f"公式缺少可用缓存结果：{sheet.title}!{cell.coordinate}；{cell.value}"
                            if is_err:
                                msg += f"；缓存错误={cached.value}"
                            gaps.append(MappingGap(code="formula_result_error" if is_err else "formula_result_unavailable", message=msg, sheet=sheet.title, cell=cell.coordinate))
                            cell.value = None
                        else:
                            cell.value = cached.value
        finally:
            values.close()
        yield workbook, gaps
    finally:
        workbook.close()


def evidence_id(file_id: str, sheet: str, cell: str, submodule_id: str | None, fact: str) -> str:
    raw = "\0".join((file_id, sheet, cell, submodule_id or "", fact)).encode()
    return f"ev-{hashlib.sha256(raw).hexdigest()[:20]}"


def make_evidence(
    *,
    file_id: str,
    path: Path,
    sheet: str,
    cell: str,
    row: int,
    column: str,
    subject: str,
    fact: str,
    place: str | None = None,
    module_id: str | None = None,
    submodule_id: str | None = None,
    photo_refs: list[str] | None = None,
    value: str | float | int | None = None,
    unit: str | None = None,
    measurements: list[EvidenceMeasurement] | None = None,
    confidence: float = 1.0,
    needs_confirmation: bool = False,
    summary_entry: bool = False,
    program_note: str | None = None,
    checkpoint_field: str | None = None,
) -> EvidenceItem:
    return EvidenceItem(
        id=evidence_id(file_id, sheet, cell, submodule_id, fact),
        subject=subject,
        place=place,
        fact=fact,
        source=SourceLocation(file_id=file_id, path=path, sheet=sheet, cell=cell, row=row, column=column),
        value=value,
        unit=unit,
        measurements=measurements or [],
        confidence=confidence,
        needs_confirmation=needs_confirmation,
        module_id=module_id,
        submodule_id=submodule_id,
        photo_refs=photo_refs or [],
        summary_entry=summary_entry,
        program_note=program_note,
        checkpoint_field=checkpoint_field,
    )
