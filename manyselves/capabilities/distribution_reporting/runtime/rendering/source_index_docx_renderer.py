"""Deterministically render the standalone evidence/source index to DOCX."""

from __future__ import annotations

import hashlib
import re
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

from docx import Document
from docx.enum.section import WD_ORIENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Inches, Pt, RGBColor

from ._ooxml import (
    canonical_docx,
    save_canonical_docx,
    set_attrs,
    set_fixed_core_properties,
    set_font,
    xe,
)
from .markdown_content import is_table_separator, table_cells

_HEADING = re.compile(r"^(#{1,6})\s+(.+?)\s*$")
_BULLET = re.compile(r"^-\s+(.+?)\s*$")


@dataclass(frozen=True, slots=True)
class SourceIndexRenderResult:
    output_ref: Path
    output_sha256: str
    paragraph_count: int


class SourceIndexDocxRenderer:
    """Render a compact-reference companion document from canonical Markdown."""

    BASE_FONT = "Calibri"
    CJK_FONT = "Arial Unicode MS"
    HEADING_BLUE = RGBColor(0x2E, 0x74, 0xB5)
    HEADING_DARK_BLUE = RGBColor(0x1F, 0x4D, 0x78)
    MUTED = RGBColor(0x66, 0x66, 0x66)
    _canonical_docx = staticmethod(canonical_docx)

    @classmethod
    def render(cls, markdown: str, output: Path) -> SourceIndexRenderResult:
        if not markdown.strip():
            raise ValueError("source-index Markdown cannot be blank")
        document = Document()
        cls._configure_document(document)
        expected = cls._write_content(document, markdown)
        cls._verify_visible_content(document, expected)

        output = Path(output)
        output.parent.mkdir(parents=True, exist_ok=True)
        data = save_canonical_docx(document)
        output.write_bytes(data)
        cls._verify_openable(output, expected)
        return SourceIndexRenderResult(output_ref=output, output_sha256=hashlib.sha256(data).hexdigest(), paragraph_count=len(expected))

    @classmethod
    def _font(cls, target, *, size: float, color: RGBColor | None = None, bold: bool | None = None) -> None:
        set_font(target, name=cls.BASE_FONT, cjk_name=cls.CJK_FONT, size=size, color=color, bold=bold)

    @classmethod
    def _configure_document(cls, document: Document) -> None:
        section = document.sections[0]
        section.orientation = WD_ORIENT.PORTRAIT
        section.page_width, section.page_height = Inches(8.5), Inches(11)
        section.top_margin = section.right_margin = section.bottom_margin = section.left_margin = Inches(1)
        section.header_distance = section.footer_distance = Inches(0.492)

        style_specs = (
            ("Normal", dict(size=11), dict(space_before=Pt(0), space_after=Pt(6), line_spacing=1.25)),
            ("Heading 1", dict(size=16, color=cls.HEADING_BLUE, bold=True), dict(space_before=Pt(18), space_after=Pt(10), keep_with_next=True)),
            ("Heading 2", dict(size=13, color=cls.HEADING_BLUE, bold=True), dict(space_before=Pt(14), space_after=Pt(7), keep_with_next=True)),
            ("List Bullet", dict(size=11), dict(left_indent=Inches(0.375), first_line_indent=Inches(-0.188), space_before=Pt(0), space_after=Pt(4), line_spacing=1.25)),
        )
        for name, font_kw, pf_kw in style_specs:
            style = document.styles[name]
            cls._font(style, **font_kw)
            set_attrs(style.paragraph_format, **pf_kw)

        set_fixed_core_properties(document, title="证据与来源索引", subject="配电安全专家咨询报告独立来源附件", author="Manyselves", last_modified_by="Manyselves")

        header = section.header.paragraphs[0]
        header.alignment = WD_ALIGN_PARAGRAPH.LEFT
        header.paragraph_format.space_after = Pt(0)
        cls._font(header.add_run("配电安全专家咨询报告 · 来源附件"), size=9, color=cls.MUTED)

        footer = section.footer.paragraphs[0]
        footer.alignment = WD_ALIGN_PARAGRAPH.RIGHT
        footer.paragraph_format.space_before = Pt(0)
        cls._font(footer.add_run("证据与来源索引  ·  "), size=9, color=cls.MUTED)
        page_run = footer.add_run()
        cls._font(page_run, size=9, color=cls.MUTED)
        for el in (
            xe("w:fldChar", {"w:fldCharType": "begin"}),
            xe("w:instrText", {"xml:space": "preserve"}, text=" PAGE "),
            xe("w:fldChar", {"w:fldCharType": "separate"}),
            xe("w:t", text="1"),
            xe("w:fldChar", {"w:fldCharType": "end"}),
        ):
            page_run._r.append(el)

    @classmethod
    def _write_content(cls, document: Document, markdown: str) -> list[str]:
        expected: list[str] = []
        title_written = False
        lines, index = markdown.splitlines(), 0
        while index < len(lines):
            line = lines[index].strip()
            index += 1
            if not line:
                continue
            if line.startswith("|"):
                raw_rows = [line]
                while index < len(lines) and lines[index].strip().startswith("|"):
                    raw_rows.append(lines[index])
                    index += 1
                rows = [table_cells(row) for row in raw_rows if not is_table_separator(row)]
                expected.extend(cls._write_table(document, rows))
            elif (heading := _HEADING.match(line)) is not None:
                level, text = len(heading.group(1)), heading.group(2).strip()
                if not title_written:
                    for body, size, color, bold, after in (
                        (text, 22, cls.HEADING_DARK_BLUE, True, 4),
                        ("独立附件 · 与报告正文脚注编号对应", 10, cls.MUTED, False, 14),
                    ):
                        p = document.add_paragraph()
                        set_attrs(p.paragraph_format, space_before=Pt(0), space_after=Pt(after), keep_with_next=True)
                        cls._font(p.add_run(body), size=size, color=color, bold=bold)
                    title_written = True
                else:
                    document.add_paragraph(text, style="Heading 1" if level <= 3 else "Heading 2")
                expected.append(text)
            elif (bullet := _BULLET.match(line)) is not None:
                text = bullet.group(1).strip()
                document.add_paragraph(text, style="List Bullet")
                expected.append(text)
            else:
                document.add_paragraph(line, style="Normal")
                expected.append(line)
        if not title_written:
            raise ValueError("source-index Markdown requires a heading")
        return expected

    @classmethod
    def _write_table(cls, document: Document, rows: list[list[str]]) -> list[str]:
        table = document.add_table(rows=len(rows), cols=max(len(row) for row in rows))
        table.style = "Table Grid"
        written: list[str] = []
        for r_idx, row in enumerate(rows):
            for c_idx, text in enumerate(row):
                cell = table.cell(r_idx, c_idx)
                cell.text = text
                if r_idx == 0:
                    for run in cell.paragraphs[0].runs:
                        run.bold = True
                if text:
                    written.append(text)
        return written

    @staticmethod
    def _verify_visible_content(document: Document, expected: list[str]) -> None:
        visible = [p.text.strip() for p in document.paragraphs]
        visible.extend(cell.text.strip() for tbl in document.tables for row in tbl.rows for cell in row.cells)
        vis_counts = Counter(visible)
        missing = [text for text, count in Counter(expected).items() if vis_counts[text] < count]
        if missing:
            raise ValueError(f"source-index DOCX omitted content: {missing[:5]}")

    @classmethod
    def _verify_openable(cls, output: Path, expected: list[str]) -> None:
        try:
            document = Document(output)
        except Exception as exc:
            raise ValueError("source-index DOCX is not Word/WPS-openable") from exc
        cls._verify_visible_content(document, expected)
