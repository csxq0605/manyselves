"""Generic OOXML builders, Markdown parsers, footnote helpers, and DOCX validation."""

from __future__ import annotations

import io
import logging
import re
import zipfile
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from docx import Document
from docx.document import Document as DocumentObject
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.oxml.table import CT_Tbl
from docx.oxml.text.paragraph import CT_P
from docx.shared import Pt, RGBColor
from docx.table import Table
from docx.text.paragraph import Paragraph

# ---------------------------------------------------------------------------
# OOXML primitives (_ooxml.py)
# ---------------------------------------------------------------------------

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


# ---------------------------------------------------------------------------
# Markdown structure (markdown_content.py)
# ---------------------------------------------------------------------------

MarkdownBlockKind = Literal["title", "heading", "paragraph", "bullet", "numbered_list", "table"]
ContentKind = Literal["title", "heading", "paragraph", "list_item", "table_cell"]

_HEADING = re.compile(r"^(#{1,6})\s+(.+)$")
_BULLET = re.compile(r"^[-*•➢]\s+")
_PRESENT_BULLET = re.compile(r"^[-*•·➢]\s*")
_NUMBERED = re.compile(r"^\d+\s*[.．、）)]\s+")
_HEADING_NUM = re.compile(r"^(\d+(?:\.\d+)*)(?:[.．])?\s+")
UNRESOLVED_TOKEN_RE = re.compile(r"\[\[(?:CLAIM:C-[^\]\s]+|CITE:\d+|PHOTO:[^\]]+)\]\]|\[\^\d+\]")
_REPORT_TITLES = frozenset({"配电安全专家咨询报告", "配电安全评估报告", "配电系统安全评估报告"})


@dataclass(frozen=True, slots=True)
class MarkdownBlock:
    kind: MarkdownBlockKind
    text: str
    line_number: int
    raw_lines: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class ContentExpectation:
    kind: ContentKind
    text: str
    semantic_text: str
    line_number: int


def strip_inline_markdown(value: object) -> str:
    return "" if value is None else str(value).replace("**", "").replace("__", "").replace("`", "").strip()


def clean_markdown_heading(value: str) -> str:
    return re.sub(r"^#{1,6}\s*", "", value).strip()


def normalize_heading_title(value: str) -> str:
    return re.sub(r"[。．.：:]+", "", re.sub(r"\s+", "", strip_inline_markdown(clean_markdown_heading(value))))


def is_report_title(value: str) -> bool:
    return normalize_heading_title(value).removesuffix("（草稿）") in _REPORT_TITLES or bool(re.match(r"^#\s+.+报告(?:（草稿）)?\s*$", str(value).strip()))


def is_table_line(value: str) -> bool:
    return "|" in value and value.count("|") >= 2


def is_bullet_line(value: str) -> bool:
    return bool(_BULLET.match(value))


def is_numbered_list_line(value: str) -> bool:
    return bool(_NUMBERED.match(strip_inline_markdown(value)))


def clean_bullet_item_text(value: object) -> str:
    return _NUMBERED.sub("", _PRESENT_BULLET.sub("", strip_inline_markdown(value), count=1).strip(), count=1).strip()


def clean_numbered_item_text(value: object) -> str:
    return _NUMBERED.sub("", strip_inline_markdown(value), count=1).strip()


def table_cells(line: str) -> list[str]:
    return [cell.strip() for cell in line.strip().strip("|").split("|")]


def is_table_separator(line: str) -> bool:
    cells = table_cells(line)
    return bool(cells) and all(re.fullmatch(r":?-{3,}:?", cell) for cell in cells)


_table_cells, _is_table_separator = table_cells, is_table_separator


def parse_markdown_blocks(markdown: str) -> list[MarkdownBlock]:
    blocks: list[MarkdownBlock] = []
    table_lines: list[str] = []
    table_start = 0

    def flush() -> None:
        nonlocal table_lines, table_start
        if table_lines:
            blocks.append(MarkdownBlock("table", "\n".join(table_lines), table_start, tuple(table_lines)))
            table_lines, table_start = [], 0

    for line_no, raw in enumerate(markdown.splitlines(), 1):
        line = raw.strip()
        if not line or line in {"---", "***", "___"}:
            continue
        if is_table_line(line):
            table_start = table_start or line_no
            table_lines.append(line)
            continue
        flush()
        display = re.sub(r"^>\s*", "", line).strip()
        kind: MarkdownBlockKind = (
            "title" if is_report_title(display)
            else "heading" if _HEADING.match(display)
            else "bullet" if is_bullet_line(display)
            else "numbered_list" if is_numbered_list_line(display)
            else "paragraph"
        )
        blocks.append(MarkdownBlock(kind, display, line_no))
    flush()
    return blocks


def semantic_content_text(value: str) -> str:
    text = re.sub(r"^>\s*", "", re.sub(r"^#{1,6}\s*", "", strip_inline_markdown(value)))
    text = _NUMBERED.sub("", _PRESENT_BULLET.sub("", text, count=1), count=1)
    text = UNRESOLVED_TOKEN_RE.sub("", re.sub(r"^(\d+(?:\.\d+)+)\.\s+", r"\1 ", text))
    return re.sub(r"\s+", "", re.sub(r"\s*([：:])\s*", r"\1", re.sub(r"【([^】]+)】[:：]?", r"\1：", text))).strip()


def markdown_content_expectations(markdown: str) -> list[ContentExpectation]:
    out: list[ContentExpectation] = []
    for blk in parse_markdown_blocks(markdown):
        if blk.kind == "table":
            vals: list[tuple[ContentKind, str]] = [("table_cell", c) for ln in blk.raw_lines if not is_table_separator(ln) for c in table_cells(ln) if c]
        elif blk.kind == "title":
            vals = [("title", clean_markdown_heading(blk.text))]
        elif blk.kind == "heading":
            hd = strip_inline_markdown(clean_markdown_heading(blk.text))
            vals = [("heading", m.group(1) if (m := _HEADING_NUM.match(hd)) else hd)]
        elif blk.kind == "bullet":
            vals = [("list_item", clean_bullet_item_text(blk.text))]
        elif blk.kind == "numbered_list":
            vals = [("list_item", clean_numbered_item_text(blk.text))]
        else:
            vals = [("paragraph", blk.text)]
        out.extend(ContentExpectation(k, t, sem, blk.line_number) for k, t in vals if (sem := semantic_content_text(t)))
    return out


# ---------------------------------------------------------------------------
# Footnote helpers (report_footnotes.py)
# ---------------------------------------------------------------------------

CITATION_TOKEN = re.compile(r"\[\[CITE:(\d+)\]\]")
FOOTNOTE_REFERENCE = re.compile(r"\[\^(\d+)\]")
_FOOTNOTE_DEFINITION = re.compile(r"^\[\^(\d+)\]:\s*(.*)$")
_CITATION_ONLY_LINE = re.compile(r"^(?:\s*\[\[CITE:\d+\]\])+\s*$")


def split_footnote_definitions(markdown: str) -> tuple[str, dict[int, str]]:
    body, defs = [], {}
    for line in markdown.splitlines():
        if m := _FOOTNOTE_DEFINITION.match(line.strip()):
            defs[int(m.group(1))] = m.group(2).strip()
        else:
            body.append(line)
    return "\n".join(body).rstrip() + "\n", defs


# ---------------------------------------------------------------------------
# Rendered-DOCX validator (rendered_docx_validator.py)
# ---------------------------------------------------------------------------

LOGGER = logging.getLogger(__name__)
_UNRESOLVED_TOKEN = UNRESOLVED_TOKEN_RE


def validate_rendered_markdown_docx(output_path: Path, approved_markdown: str, *, expected_title: str | None = None, reject_unresolved_tokens: bool = False) -> list[str]:
    """Return post-render content warnings; raises ValueError if the file is not openable."""
    try:
        rendered = Document(output_path)
    except Exception as exc:
        raise ValueError("rendered file is not Word/WPS-openable") from exc

    visible_text = "\n".join(_visible_parts(rendered))
    semantic_visible = semantic_content_text(visible_text)
    missing, cursor = [], 0
    for item in markdown_content_expectations(approved_markdown):
        if (pos := semantic_visible.find(item.semantic_text, cursor)) < 0:
            missing.append(item)
        else:
            cursor = pos + len(item.semantic_text)

    warnings: list[str] = []
    if missing:
        warnings.append(f"rendered DOCX may have omitted approved Markdown content: {', '.join(f'line {i.line_number}: {i.text[:80]!r}' for i in missing[:8])}")
    if expected_title is not None and expected_title not in visible_text:
        warnings.append("rendered DOCX is missing the approved title")
    if reject_unresolved_tokens and (unresolved := sorted(set(_UNRESOLVED_TOKEN.findall(visible_text)))):
        warnings.append(f"rendered DOCX contains unresolved content tokens: {', '.join(repr(i[:80]) for i in unresolved[:8])}")
    for warning in warnings:
        LOGGER.warning("DOCX post-render validation warning path=%s: %s", output_path, warning)
    return warnings


def _visible_parts(document: DocumentObject) -> Iterator[str]:
    for child in document.element.body.iterchildren():
        if isinstance(child, CT_P):
            if text := "".join(r.text for r in Paragraph(child, document).runs if r.font.superscript is not True).strip():
                yield text
        elif isinstance(child, CT_Tbl):
            yield from (c.text for row in Table(child, document).rows for c in row.cells if c.text.strip())


__all__ = [
    # OOXML primitives
    "FIXED_DOCX_TIME",
    "xe",
    "get_or_add",
    "detach",
    "remove_children",
    "xml_run",
    "fld_char_run",
    "instr_run",
    "text_run",
    "set_attrs",
    "set_pf",
    "set_font",
    "shade_cell",
    "set_table_borders",
    "set_fixed_core_properties",
    "canonical_docx",
    "save_canonical_docx",
    "iter_all_paragraphs",
    # Markdown types
    "MarkdownBlockKind",
    "ContentKind",
    "MarkdownBlock",
    "ContentExpectation",
    # Markdown regexes
    "UNRESOLVED_TOKEN_RE",
    # Markdown functions
    "strip_inline_markdown",
    "clean_markdown_heading",
    "normalize_heading_title",
    "is_report_title",
    "is_table_line",
    "is_bullet_line",
    "is_numbered_list_line",
    "clean_bullet_item_text",
    "clean_numbered_item_text",
    "table_cells",
    "is_table_separator",
    "parse_markdown_blocks",
    "semantic_content_text",
    "markdown_content_expectations",
    # Footnote helpers
    "CITATION_TOKEN",
    "FOOTNOTE_REFERENCE",
    "split_footnote_definitions",
    # Validator
    "validate_rendered_markdown_docx",
    "LOGGER",
]
