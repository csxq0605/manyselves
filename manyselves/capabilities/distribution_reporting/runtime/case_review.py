"""The same-case review: rows judging the same column of the same table, side by side.

A judgment rests on records, and records of one column of one table (the
same check, recorded the same way) are the same case: an NG in the
compliance sheet's spare-parts column means the same in every room.  Rows
judging such records should draw the same boundary, or say from the records
why not.  The reviewer reads every row on a case together, across rooms and
modules, with every record of that column, so a boundary set once is seen
everywhere it applies.

The case is read from the records alone, never from the words:

- a record's shape is its sheet, its checkpoint column and the labels of its
  readings;
- a row belongs to the cases of its field records (records with a checkpoint
  column or readings); a row resting only on summary or document-list
  entries belongs to the cases of those;
- a case is a shape at least two rows rest on.  A field case shows every
  record of that column, cited or not, so the exceptions are in view, and
  its rows in every module; a summary case shows the entries its rows cite
  (other entries are other subjects), and to a module only its own rows:
  entries of a summary sheet are about different things, so another
  module's rows on the same sheet are not the same case.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from ..domain.judgment_ledger import JudgmentRow
from .context_packs import Sites

Shape = tuple[str, str, tuple[str, ...]]


def record_shape(item: Any) -> Shape:
    labels = tuple(sorted({str(m.label) for m in item.measurements or () if getattr(m, "label", None)}))
    return (getattr(item.source, "sheet", None) or "", item.checkpoint_field or "", labels)


def _field(item: Any) -> bool:
    return not item.summary_entry and bool(item.checkpoint_field or item.measurements)


def field_shapes(sites: Sites) -> set[Shape]:
    """All shapes that satisfy _field, computed once over sites."""
    return {record_shape(item) for item in sites.items.values() if _field(item)}


def field_shape(shape: Shape, sites: Sites) -> bool:
    """A column of a site checklist (not a summary sheet's or document list's entries)."""
    return shape in field_shapes(sites)


def case_label(shape: Shape) -> str:
    sheet, field, labels = shape
    parts = [sheet or "（无表名）"]
    if field:
        parts.append(f"「{field}」栏")
    if labels:
        parts.append("读数：" + "、".join(labels))
    return " ".join(parts)


def row_cases(row: JudgmentRow, sites: Sites) -> list[Shape]:
    items = [sites.items[e] for e in row.evidence_ids if e in sites.items]
    field = [item for item in items if _field(item)]
    return list(dict.fromkeys(record_shape(item) for item in (field or items)))


def cases(ledger: Mapping[str, Sequence[JudgmentRow]], sites: Sites) -> dict[Shape, list[JudgmentRow]]:
    """Each shape two or more rows rest on, with those rows."""

    found: dict[Shape, list[JudgmentRow]] = {}
    for rows in ledger.values():
        for row in rows:
            for shape in row_cases(row, sites):
                found.setdefault(shape, []).append(row)
    return {shape: rows for shape, rows in found.items() if len(rows) >= 2}


def case_records(shape: Shape, rows: Sequence[JudgmentRow], sites: Sites) -> list[Any]:
    cited = [sites.items[e] for e in dict.fromkeys(e for row in rows for e in row.evidence_ids) if e in sites.items and record_shape(sites.items[e]) == shape]
    if not cited or not _field(cited[0]):
        return cited
    return [item for item in sites.items.values() if record_shape(item) == shape]


__all__ = ["case_label", "case_records", "cases", "field_shape", "field_shapes", "record_shape", "row_cases"]
