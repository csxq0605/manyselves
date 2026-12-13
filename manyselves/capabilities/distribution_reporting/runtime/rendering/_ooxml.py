"""Shared OOXML and python-docx primitives for deterministic DOCX renderers."""

from __future__ import annotations

import io
import zipfile
from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Any

from docx import Document
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Pt, RGBColor

FIXED_DOCX_TIME = datetime(2000, 1, 1, tzinfo=UTC)
_BORDER_EDGES = ("top", "left", "bottom", "right", "insideH", "insideV")


def xe(tag: str, attrs: dict[str, str] | None = None, parent: Any = None, text: str | None = None):
    el = OxmlElement(tag)
    for key, val in (attrs or {}).items():
        el.set(qn(key), val)
    if text is not None:
        el.text = text
    if parent is not None:
        parent.append(el)
    return el


def get_or_add(parent: Any, tag: str):
    found = parent.find(qn(tag))
    return found if found is not None else xe(tag, parent=parent)


def detach(element: Any) -> None:
    if element is not None and (parent := element.getparent()) is not None:
        parent.remove(element)


def remove_children(parent: Any, *tags: str) -> None:
    for tag in tags:
        detach(parent.find(qn(tag)))


def xml_run(tag: str, attrs: dict[str, str] | None = None, text: str | None = None):
    run = OxmlElement("w:r")
    xe(tag, attrs, run, text=text)
    return run


def fld_char_run(kind: str):
    return xml_run("w:fldChar", {"w:fldCharType": kind})


def instr_run(instruction: str):
    return xml_run("w:instrText", {"xml:space": "preserve"}, text=instruction)


def text_run(text: str):
    return xml_run("w:t", {"xml:space": "preserve"} if text[:1].isspace() or text[-1:].isspace() else None, text=text)


def set_attrs(target: Any, **attrs: Any) -> None:
    for key, val in attrs.items():
        setattr(target, key, val)


set_pf = set_attrs


def set_font(target: Any, *, name: str, cjk_name: str, size: float, color: RGBColor | None = None, bold: bool | None = None) -> None:
    target.font.name, target.font.size = name, Pt(size)
    if color is not None:
        target.font.color.rgb = color
    if bold is not None:
        target.font.bold = bold
    el = target._element if hasattr(target, "_element") else target.element
    fonts = el.get_or_add_rPr().get_or_add_rFonts()
    for attr, font in (("w:ascii", name), ("w:hAnsi", name), ("w:eastAsia", cjk_name)):
        fonts.set(qn(attr), font)


def shade_cell(cell: Any, fill: str) -> None:
    get_or_add(cell._tc.get_or_add_tcPr(), "w:shd").set(qn("w:fill"), fill)


def set_table_borders(table: Any, *, sz: int = 4, color: str = "000000", val: str = "single") -> None:
    tbl_pr = table._tbl.tblPr
    remove_children(tbl_pr, "w:tblBorders")
    borders = xe("w:tblBorders", parent=tbl_pr)
    for edge in _BORDER_EDGES:
        xe(f"w:{edge}", {"w:val": val, "w:sz": str(sz), "w:space": "0", "w:color": color}, borders)


def set_fixed_core_properties(document: Document, *, last_printed: bool = False, **attrs: Any) -> None:
    set_attrs(document.core_properties, created=FIXED_DOCX_TIME, modified=FIXED_DOCX_TIME, **({"last_printed": FIXED_DOCX_TIME} if last_printed else {}), **attrs)


def canonical_docx(data: bytes) -> bytes:
    target = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(data), "r") as src, zipfile.ZipFile(target, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as dst:
        for name in sorted(src.namelist()):
            info = zipfile.ZipInfo(name, date_time=(2000, 1, 1, 0, 0, 0))
            info.compress_type, info.external_attr = zipfile.ZIP_DEFLATED, src.getinfo(name).external_attr
            dst.writestr(info, src.read(name))
    return target.getvalue()


def save_canonical_docx(document: Document) -> bytes:
    buf = io.BytesIO()
    document.save(buf)
    return canonical_docx(buf.getvalue())


def iter_all_paragraphs(document: Document) -> Iterator[Any]:
    yield from document.paragraphs
    for table in document.tables:
        for row in table.rows:
            for cell in row.cells:
                yield from cell.paragraphs
