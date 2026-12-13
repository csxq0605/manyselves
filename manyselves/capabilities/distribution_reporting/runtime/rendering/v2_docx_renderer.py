from __future__ import annotations

import hashlib
import io
import re
import tempfile
from copy import deepcopy
from pathlib import Path
from typing import Any

from docx import Document
from docx.enum.style import WD_STYLE_TYPE
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.opc.constants import RELATIONSHIP_TYPE as RT
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt
from docx.text.paragraph import Paragraph
from loguru import logger

from manyselves.capabilities.distribution_reporting.domain.taxonomy import REPORT_TAXONOMY
from manyselves.capabilities.distribution_reporting.runtime.rendering._ooxml import (
    detach,
    fld_char_run,
    get_or_add,
    instr_run,
    remove_children,
    set_pf,
    set_table_borders,
    shade_cell,
    text_run,
    xe,
)
from manyselves.capabilities.distribution_reporting.runtime.rendering.markdown_content import (
    clean_markdown_heading,
    is_bullet_line,
    is_numbered_list_line,
    is_report_title,
    is_table_line,
    normalize_heading_title,
)

try:
    from PIL import Image, ImageOps
except Exception:
    Image = ImageOps = None

DEFAULT_FILENAME = "配电安全专家咨询报告.docx"
TEMPLATE_PATH = Path(__file__).resolve().parents[4] / "templates" / "reporting" / "report_template.docx"

PHOTO_MAX_PIXELS = (900, 900)
PHOTO_JPEG_QUALITY = 68
PHOTO_CACHE_DIR = Path(tempfile.gettempdir()) / "pds_report_docx_photo_cache"

LABEL_STYLE_NAME = "小标"
TABLE_STYLE_NAME = "Table Grid"
TABLE_TEXT_STYLE_NAME = "表格2"
TABLE_BORDER_EIGHTH_POINTS = 4
TABLE_HEADER_FILL = "D4F4F1"
TABLE_LEFT_ALIGNED_HEADER_TOKENS = ("问题", "描述", "建议", "措施", "方案", "风险", "危害", "分析", "说明", "备注", "依据", "结论", "影响", "情况", "现状", "内容说明")
TABLE_SEPARATOR_STYLE_NAME = "表前行距"
LIST_LEFT_INDENT_TWIPS = 420
LIST_HANGING_INDENT_TWIPS = 240
TOC_FIELD_INSTRUCTION = ' TOC \\o "1-3" \\h \\z \\u '

_HEADINGS_BEFORE = [("1", "配电评估概述", 1), ("1.1", "评估背景", 2), ("1.2", "健康度总览", 2), ("1.3", "各区域执行摘要", 2), ("2", "评估内容描述", 1)]
_HEADINGS_AFTER = [("3", "结论与建议", 1), ("3.1", "风险/问题汇总与概览", 2), ("3.2", "改善行动速查表", 2), ("4", "专项问题分析", 1)]

INLINE_LABELS = (
    "现状描述", "现状分析", "问题描述", "评估结果", "评估发现", "证据限定", "判断", "判定",
    "原因分析", "风险等级", "资料来源", "方法论依据", "方法论核查要求", "核查方法", "判定依据",
    "风险分析", "风险与影响", "潜在风险", "整改建议", "建议", "后续建议", "参考标准", "相关标准", "依据", "结论",
)
EXPANDABLE_LABELS = ("方法论核查要求", "核查方法", "判定依据", "风险分析", "潜在风险", "整改建议", "建议", "后续建议")
_INLINE_LABELS_PAT = "|".join(re.escape(x) for x in INLINE_LABELS)
_EXPANDABLE_RE = re.compile(rf"^({'|'.join(re.escape(x) for x in EXPANDABLE_LABELS)})[:：]\s*(.+)$")
_EXACT_LABEL_RE = re.compile(rf"(?:【)?(?:{_INLINE_LABELS_PAT})(?:】)?")
_INLINE_LABEL_RE = re.compile(rf"^({_INLINE_LABELS_PAT})[:：]\s*(.*)$")
_TIME_GROUP_RE = re.compile(r"^【(立即执行|短期整改|中期规划|长期关注|优先补充|建议补充).+】$")
_INLINE_ANALYSIS_RE = re.compile(r"^【(根因|直接影响|恶化条件|建议|风险分析|结论|现状描述)】")
_PF_RESET_ATTRS = ("alignment", "left_indent", "right_indent", "first_line_indent", "space_before", "space_after", "line_spacing", "line_spacing_rule", "keep_with_next", "keep_together", "page_break_before")
_CONTENT_START_KEYS = {"配电评估概述", "1配电评估概述"}


def headings() -> list[tuple[str, str, int]]:
    """Report headings; chapter 2's come from the run's bound section tree."""
    modules = [h for m in REPORT_TAXONOMY.values() for h in ((m.id, m.title, 2), *((s.id, s.title, s.id.count(".") + 1) for s in m.sections.values()))]
    return [*_HEADINGS_BEFORE, *modules, *_HEADINGS_AFTER]


def heading_by_number() -> dict[str, tuple[str, int]]:
    return {num: (title, lvl) for num, title, lvl in headings()}


def heading_by_title() -> dict[str, tuple[str, str, int]]:
    return {normalize_heading_title(title): (num, title, lvl) for num, title, lvl in headings()}


def render_report_docx(report_text: str, filename: str | None = None, report_model: Any = None) -> tuple[str, bytes]:
    if report_model is not None:
        raise ValueError("structured-model prose generation is disabled; pass approved report prose only")
    output_filename = filename or DEFAULT_FILENAME
    if not output_filename.lower().endswith(".docx"):
        output_filename += ".docx"
    report_text = normalize_report_text(report_text)

    if TEMPLATE_PATH.exists():
        document = Document(TEMPLATE_PATH)
        configure_styles(document)
        replace_template_content(document, report_text)
        rebuild_toc_field(document)
        enforce_all_table_styles(document)
        compact_report_flow(document)
        drop_unreferenced_images(document)
    else:
        document = Document()
        add_report_content(document, report_text)
        enforce_all_table_styles(document)
        compact_report_flow(document)

    buffer = io.BytesIO()
    document.save(buffer)
    return output_filename, buffer.getvalue()


def replace_template_content(document: Document, report_text: str) -> None:
    start_index = find_content_start_paragraph_index(document)
    if start_index is None:
        add_report_content(document, report_text)
        return
    remove_body_tables_after_start(document, start_index)
    target_paragraphs = document.paragraphs[start_index:]
    for p in target_paragraphs:
        _clear_template_paragraph(p)
    write_report_into_paragraphs(document, target_paragraphs, report_text)


def find_content_start_paragraph_index(document: Document) -> int | None:
    for heading_only in (True, False):
        for i, p in enumerate(document.paragraphs):
            style_name = p.style.name if p.style is not None else ""
            if (not heading_only or style_name.startswith("Heading")) and normalize_heading_title(p.text) in _CONTENT_START_KEYS:
                return i
    return None


def configure_styles(document: Document) -> None:
    """Keep the template's text styles; only drop automatic heading numbers."""
    for name in ("Heading 1", "Heading 2", "Heading 3", "Heading 4"):
        if name in document.styles:
            remove_children(document.styles[name].element.get_or_add_pPr(), "w:numPr")
    ensure_preferred_table_paragraph_style(document)


def _clear_template_paragraph(paragraph) -> None:
    paragraph.clear()
    strip_template_breaks(paragraph)
    paragraph.style = "Normal"
    remove_children(paragraph._p.get_or_add_pPr(), "w:numPr")


def strip_template_breaks(paragraph) -> None:
    """Remove hidden template breaks that can leave blank pages in WPS/Word."""
    p = paragraph._p
    for node in list(p.iter()):
        if (node.tag == qn("w:br") and node.get(qn("w:type")) == "page") or node.tag == qn("w:lastRenderedPageBreak"):
            detach(node)
    remove_children(p.get_or_add_pPr(), "w:pageBreakBefore", "w:sectPr")


def reset_direct_paragraph_format(paragraph) -> None:
    """Remove direct formatting inherited from whatever template paragraph is reused."""
    strip_template_breaks(paragraph)
    remove_children(paragraph._p.get_or_add_pPr(), "w:tabs", "w:ind")
    for attr in _PF_RESET_ATTRS:
        setattr(paragraph.paragraph_format, attr, None)


def _reset_paragraph(paragraph, *, style: str = "Normal") -> None:
    paragraph.clear()
    remove_children(paragraph._p.get_or_add_pPr(), "w:numPr")
    reset_direct_paragraph_format(paragraph)
    paragraph.style = style


def write_report_into_paragraphs(document: Document, paragraphs: list, report_text: str) -> None:
    idx, table_buf, last_written = 0, [], None

    def next_paragraph():
        nonlocal idx
        if idx < len(paragraphs):
            p = paragraphs[idx]
        else:
            p = document.add_paragraph()
            paragraphs.append(p)
        idx += 1
        return p

    def flush_table() -> None:
        if table_buf:
            if last_written is not None:
                last_written.paragraph_format.keep_with_next = True
            write_markdown_table(document, next_paragraph(), table_buf)
            table_buf.clear()

    for raw in report_text.splitlines():
        line = raw.strip()
        if is_table_line(line):
            table_buf.append(line)
            continue
        flush_table()
        if not line or line in {"---", "***", "___"} or is_report_title(line):
            continue
        if written := write_line_or_expanded(next_paragraph, line):
            last_written = written[-1]
    flush_table()

    for p in paragraphs[idx:]:
        p_pr = p._p.pPr
        if p_pr is not None and p_pr.sectPr is not None:
            _clear_template_paragraph(p)
        else:
            detach(p._element)


def add_report_content(document: Document, report_text: str) -> None:
    configure_styles(document)
    write_report_into_paragraphs(document, [], report_text)


def write_line_or_expanded(next_paragraph, line: str) -> list:
    if expanded := split_labeled_numbered_line(line):
        label, items = expanded
        p = next_paragraph()
        write_label_paragraph(p, label)
        written = [p]
        for item in items:
            bp = next_paragraph()
            write_bullet_paragraph(bp, item)
            written.append(bp)
        return written
    p = next_paragraph()
    write_line_to_paragraph(p, line)
    return [p]


def split_labeled_numbered_line(line: str) -> tuple[str, list[str]] | None:
    m = _EXPANDABLE_RE.match(clean_inline_marks(line))
    if not m:
        return None
    label, body = m.group(1), m.group(2).strip()
    if not re.search(r"(?:^|[；;。:：]\s*)1[.．、]\s*", body) or not re.search(r"(?:^|[；;。:：]\s*)2[.．、]\s*", body):
        return None
    parts = [part.strip(" ；;。") for part in re.split(r"(?:^|[；;。:：]\s*)\d+[.．、]\s*", body) if part.strip(" ；;。")]
    return (f"{label}：", parts) if len(parts) >= 2 else None


def write_label_paragraph(paragraph, label: str) -> None:
    style = LABEL_STYLE_NAME if LABEL_STYLE_NAME in {s.name for s in paragraph.part.document.styles} else "Normal"
    _reset_paragraph(paragraph, style=style)
    paragraph.add_run(label).bold = True


def _write_list_paragraph(paragraph, text: str, *, num_id: int, clean_text) -> None:
    _reset_paragraph(paragraph)
    set_pf(paragraph.paragraph_format, left_indent=Cm(LIST_LEFT_INDENT_TWIPS / 567), first_line_indent=Cm(-LIST_HANGING_INDENT_TWIPS / 567))
    apply_list_numbering(paragraph, num_id)
    paragraph.add_run(clean_text(text))


def write_bullet_paragraph(paragraph, text: str) -> None:
    _write_list_paragraph(paragraph, text, num_id=_bullet_numbering_id(paragraph.part.document), clean_text=clean_bullet_item_text)


def write_numbered_paragraph(paragraph, text: str) -> None:
    m = re.match(r"^(\d+)\s*[.．、）)]\s+", clean_inline_marks(text))
    start = int(m.group(1)) if m else 1
    _write_list_paragraph(paragraph, text, num_id=_numbered_list_id(paragraph.part.document, start), clean_text=clean_numbered_item_text)


def write_line_to_paragraph(paragraph, line: str) -> None:
    if heading := parse_heading(line):
        number, title, level = heading
        _reset_paragraph(paragraph, style=f"Heading {level}")
        remove_children(paragraph._p.get_or_add_pPr(), "w:numPr")
        paragraph.paragraph_format.keep_with_next = True
        set_paragraph_outline_level(paragraph, level - 1)
        if level == 1 and number in {"1", "2", "3", "4"}:
            paragraph.paragraph_format.page_break_before = number != "1"
        paragraph.add_run(f"{number}. {title}").bold = True
        return

    _reset_paragraph(paragraph)
    display = re.sub(r"^>\s*", "", str(line).strip())
    if is_exact_label_line(display):
        write_label_paragraph(paragraph, normalized_label_text(display))
    elif re.match(r"^#{1,6}\s+", line.strip()):
        write_label_paragraph(paragraph, normalized_label_text(clean_markdown_heading(line)))
    elif is_time_group_heading_line(display):
        write_label_paragraph(paragraph, re.sub(r"^【\s*|\s*】$", "", clean_inline_marks(display)).strip().rstrip("：:") + "：")
    elif is_bullet_line(display):
        write_bullet_paragraph(paragraph, re.sub(r"^[-*•➢]\s*", "", display).strip())
    elif is_numbered_list_line(display):
        write_numbered_paragraph(paragraph, display)
    elif (bold_line := re.fullmatch(r"\*\*([^*]+)\*\*", display)) is not None:
        write_label_paragraph(paragraph, bold_line.group(1).strip())
    else:
        add_inline_formatted_runs(paragraph, clean_inline_marks(display))


def add_inline_formatted_runs(paragraph, line: str) -> None:
    m = re.match(r"^【([^】]{1,24})】[:：]?\s*(.*)$", line) or _INLINE_LABEL_RE.match(line)
    if not m:
        paragraph.add_run(line)
        return
    paragraph.add_run(f"{m.group(1)}：").bold = True
    if m.group(2):
        paragraph.add_run(m.group(2))


def normalized_label_text(line: str) -> str:
    clean = clean_inline_marks(clean_markdown_heading(re.sub(r"^>\s*", "", str(line).strip()))).rstrip("：:").strip()
    return re.sub(r"^【\s*|\s*】$", "", clean).strip() + "："


def is_exact_label_line(line: str) -> bool:
    clean = clean_inline_marks(clean_markdown_heading(re.sub(r"^>\s*", "", str(line).strip()))).rstrip("：:").strip()
    return bool(_EXACT_LABEL_RE.fullmatch(clean))


def is_time_group_heading_line(line: str) -> bool:
    return bool(_TIME_GROUP_RE.match(clean_inline_marks(line)))


def parse_heading(line: str) -> tuple[str, str, int] | None:
    if not re.match(r"^#{1,6}\s+", line.strip()):
        return None
    clean = clean_inline_marks(clean_markdown_heading(line))
    all_headings = headings()
    by_num = {num: (title, lvl) for num, title, lvl in all_headings}
    if m := re.match(r"^(\d+(?:\.\d+)+)(?:\.)?\s+(.+)$", clean):
        num = m.group(1)
        if num in by_num:
            return num, *by_num[num]
        if num.startswith("4."):
            return num, m.group(2).strip(), 2
    if top := re.match(r"^([1234])\.\s+(.+)$", clean):
        num = top.group(1)
        if (exp := by_num.get(num)) and normalize_heading_title(top.group(2)) == normalize_heading_title(exp[0]):
            return num, exp[0], exp[1]
    by_title = {normalize_heading_title(title): (num, title, lvl) for num, title, lvl in all_headings}
    return by_title.get(normalize_heading_title(re.sub(r"^\d+(?:\.\d+)*\.?\s*", "", clean).strip()))


def drop_unreferenced_images(document: Document) -> None:
    """Remove template images the generated body no longer shows."""
    part = document.part
    referenced = {str(v) for v in part.element.xpath("//@r:embed | //@r:link | //@r:id")}
    for r_id, rel in list(part.rels.items()):
        if rel.reltype == RT.IMAGE and r_id not in referenced:
            del part.rels[r_id]


def body_toc_entries(document: Document) -> list[tuple[str, str, int]]:
    """Numbered headings (level 1-3) the generated body actually contains."""
    content_start = find_content_start_paragraph_index(document)
    if content_start is None:
        return []
    entries: list[tuple[str, str, int]] = []
    for p in document.paragraphs[content_start:]:
        style_name = p.style.name if p.style is not None else ""
        if (sm := re.match(r"^Heading ([1-3])$", style_name)) and (hm := re.match(r"^(\d+(?:\.\d+)*)\.?\s*(.+?)\s*$", clean_inline_marks(p.text))):
            entries.append((hm.group(1), hm.group(2), int(sm.group(1))))
    return entries


def rebuild_toc_field(document: Document) -> None:
    """Rewrite the template TOC as one Word TOC field over this report's headings."""
    title_index = next((i for i, p in enumerate(document.paragraphs) if normalize_heading_title(p.text) == "目录"), -1)
    content_start = find_content_start_paragraph_index(document)
    region = document.paragraphs[title_index + 1 : content_start if content_start is not None else len(document.paragraphs)]
    toc_paragraphs = [p for p in region if p.style is not None and p.style.name.startswith("toc ") and normalize_heading_title(p.text)]
    for p in region:
        for node in list(p._element.iter(qn("w:fldChar"), qn("w:instrText"))):
            detach(node.getparent())
    if not toc_paragraphs:
        return
    prototypes: dict[int, Any] = {}
    for p in toc_paragraphs:
        if (lm := re.match(r"^toc ([1-9])$", p.style.name)) and p._p.pPr is not None:
            prototypes.setdefault(int(lm.group(1)), deepcopy(p._p.pPr))
    anchor = toc_paragraphs[0]._p
    for p in toc_paragraphs[1:]:
        detach(p._p)
    new_els = []
    for num, title, lvl in body_toc_entries(document):
        el = OxmlElement("w:p")
        proto = prototypes.get(lvl) if lvl in prototypes else (prototypes[min(prototypes)] if prototypes else None)
        if proto is not None:
            el.append(deepcopy(proto))
        el.append(text_run(f"{num}. {title}"))
        new_els.append(el)
    if not new_els:
        detach(anchor)
        return
    first_run = new_els[0].find(qn("w:r"))
    for r in (fld_char_run("begin"), instr_run(TOC_FIELD_INSTRUCTION), fld_char_run("separate")):
        first_run.addprevious(r)
    new_els[-1].append(fld_char_run("end"))
    prev = anchor
    for el in new_els:
        prev.addnext(el)
        prev = el
    detach(anchor)


def _next_numbering_id(numbering, tag: str, attr: str) -> int:
    vals = []
    for el in numbering.findall(qn(f"w:{tag}")):
        try:
            vals.append(int(el.get(qn(f"w:{attr}")) or 0))
        except (TypeError, ValueError):
            continue
    return max(vals, default=0) + 1


def _append_abstract_numbering(document: Document, kind: str) -> int:
    numbering, name = document.part.numbering_part.element, f"manyselves-{kind}"
    for ab in numbering.findall(qn("w:abstractNum")):
        if (nm := ab.find(qn("w:name"))) is not None and nm.get(qn("w:val")) == name:
            try:
                return int(ab.get(qn("w:abstractNumId")) or 0)
            except (TypeError, ValueError):
                continue
    ab_id = _next_numbering_id(numbering, "abstractNum", "abstractNumId")
    ab = xe("w:abstractNum", {"w:abstractNumId": str(ab_id)})
    xe("w:name", {"w:val": name}, ab)
    xe("w:multiLevelType", {"w:val": "singleLevel"}, ab)
    lvl = xe("w:lvl", {"w:ilvl": "0"}, ab)
    xe("w:start", {"w:val": "1"}, lvl)
    xe("w:numFmt", {"w:val": "bullet" if kind == "bullet" else "decimal"}, lvl)
    xe("w:lvlText", {"w:val": "•" if kind == "bullet" else "%1."}, lvl)
    xe("w:lvlJc", {"w:val": "left"}, lvl)
    p_pr = xe("w:pPr", parent=lvl)
    xe("w:tab", {"w:val": "num", "w:pos": str(LIST_LEFT_INDENT_TWIPS)}, xe("w:tabs", parent=p_pr))
    xe("w:ind", {"w:left": str(LIST_LEFT_INDENT_TWIPS), "w:hanging": str(LIST_HANGING_INDENT_TWIPS)}, p_pr)
    idx = next((i for i, ch in enumerate(numbering) if ch.tag == qn("w:num")), len(numbering))
    numbering.insert(idx, ab)
    return ab_id


def _append_numbering_instance(document: Document, abstract_num_id: int, *, start_override: int | None = None) -> int:
    numbering = document.part.numbering_part.element
    num_id = _next_numbering_id(numbering, "num", "numId")
    num = xe("w:num", {"w:numId": str(num_id)}, numbering)
    xe("w:abstractNumId", {"w:val": str(abstract_num_id)}, num)
    if start_override is not None:
        xe("w:startOverride", {"w:val": str(max(1, start_override))}, xe("w:lvlOverride", {"w:ilvl": "0"}, num))
    return num_id


def _bullet_numbering_id(document: Document) -> int:
    numbering = document.part.numbering_part.element
    ab_id = _append_abstract_numbering(document, "bullet")
    for num in numbering.findall(qn("w:num")):
        ref = num.find(qn("w:abstractNumId"))
        if ref is not None and ref.get(qn("w:val")) == str(ab_id) and num.find(qn("w:lvlOverride")) is None:
            try:
                return int(num.get(qn("w:numId")) or 0)
            except (TypeError, ValueError):
                continue
    return _append_numbering_instance(document, ab_id)


def _numbered_list_id(document: Document, start: int) -> int:
    return _append_numbering_instance(document, _append_abstract_numbering(document, "decimal"), start_override=start)


def apply_list_numbering(paragraph, num_id: int) -> None:
    p_pr = paragraph._p.get_or_add_pPr()
    remove_children(p_pr, "w:numPr")
    num_pr = xe("w:numPr", parent=p_pr)
    xe("w:ilvl", {"w:val": "0"}, num_pr)
    xe("w:numId", {"w:val": str(num_id)}, num_pr)


def set_paragraph_outline_level(paragraph, outline_level: int) -> None:
    p_pr = paragraph._p.get_or_add_pPr()
    outline = get_or_add(p_pr, "w:outlineLvl")
    outline.set(qn("w:val"), str(max(0, min(outline_level, 8))))


def find_preferred_table_paragraph_style(paragraph):
    try:
        styles = paragraph.part.document.styles
    except Exception:
        return None
    return next((s for s in styles if s.element.get(qn("w:type")) == "paragraph" and (s.style_id == "24" or s.name == TABLE_TEXT_STYLE_NAME)), None)


def ensure_preferred_table_paragraph_style(document: Document):
    """Use the template's 「表格2」; add the expert's 9 pt single-spaced one if absent."""
    if existing := next((s for s in document.styles if s.element.get(qn("w:type")) == "paragraph" and s.name == TABLE_TEXT_STYLE_NAME), None):
        return existing
    try:
        style = document.styles.add_style(TABLE_TEXT_STYLE_NAME, WD_STYLE_TYPE.PARAGRAPH)
    except Exception:
        return None
    style.font.size = Pt(9)
    set_pf(style.paragraph_format, line_spacing=1.0, space_before=Pt(0), space_after=Pt(0), first_line_indent=Pt(0))
    return style


def write_markdown_table(document: Document, anchor_paragraph, table_buffer: list[str]) -> None:
    rows = []
    for line in table_buffer:
        cells = [clean_inline_marks(c.strip()) for c in line.strip("|").split("|")]
        if not (cells and all(set(c) <= {"-", ":", " "} for c in cells)):
            rows.append(cells)
    if not rows:
        return
    _reset_paragraph(anchor_paragraph)
    cols = max(len(r) for r in rows)
    table = document.add_table(rows=len(rows), cols=cols)
    for r_i, row in enumerate(rows):
        for c_i in range(cols):
            val = clean_text(row[c_i] if c_i < len(row) else "")
            table.cell(r_i, c_i).text = (val or "字段") if r_i == 0 else val
    apply_report_table_format(table)
    detach(table._tbl)
    anchor_paragraph._p.addnext(table._tbl)
    detach(anchor_paragraph._p)


def apply_report_table_format(table) -> None:
    """Apply the one report table format: grid lines, plain header, autofit."""
    doc = table.part.document
    if style := next((s for s in doc.styles if s.element.get(qn("w:type")) == "table" and s.name == TABLE_STYLE_NAME), None):
        table.style = style
    set_table_borders(table, sz=TABLE_BORDER_EIGHTH_POINTS)
    tbl_pr = table._tbl.tblPr
    look = get_or_add(tbl_pr, "w:tblLook")
    for k, v in (("firstRow", "1"), ("lastRow", "0"), ("firstColumn", "0"), ("lastColumn", "0"), ("noHBand", "1"), ("noVBand", "1"), ("val", "0420")):
        look.set(qn(f"w:{k}"), v)
    remove_children(tbl_pr, "w:tblLayout", "w:tblCellMar")
    tbl_w = get_or_add(tbl_pr, "w:tblW")
    tbl_w.set(qn("w:w"), "0")
    tbl_w.set(qn("w:type"), "auto")
    for tc_pr in table._tbl.iter(qn("w:tcPr")):
        if (tc_w := tc_pr.find(qn("w:tcW"))) is not None and not tc_pr.getparent().xpath(".//w:drawing"):
            tc_w.set(qn("w:w"), "0")
            tc_w.set(qn("w:type"), "auto")
    table.autofit = True
    if not table.rows:
        return
    headers = [clean_text(cell.text) for cell in table.rows[0].cells]
    for r_i, row in enumerate(table.rows):
        for c_i, cell in enumerate(row.cells):
            remove_children(cell._tc.get_or_add_tcPr(), "w:shd", "w:tcMar")
            if r_i == 0:
                shade_cell(cell, TABLE_HEADER_FILL)
            header = headers[c_i] if c_i < len(headers) else ""
            left_aligned = any(tok in header for tok in TABLE_LEFT_ALIGNED_HEADER_TOKENS)
            for p in cell.paragraphs:
                try:
                    p.style = find_preferred_table_paragraph_style(p) or "Normal"
                except Exception:
                    pass
                reset_direct_paragraph_format(p)
                for run in p.runs:
                    run.font.size = None
                    run.bold = True if r_i == 0 else None
                if r_i == 0 or not left_aligned:
                    p.alignment = WD_ALIGN_PARAGRAPH.CENTER


def enforce_all_table_styles(document: Document) -> None:
    for table in document.tables:
        apply_report_table_format(table)
    style_names = {s.name for s in document.styles}
    sep_style = TABLE_SEPARATOR_STYLE_NAME if TABLE_SEPARATOR_STYLE_NAME in style_names else "Normal"
    for tbl in list(document.element.body.iterchildren(qn("w:tbl"))):
        if (nxt := tbl.getnext()) is not None and nxt.tag == qn("w:tbl"):
            spacer = Paragraph(OxmlElement("w:p"), document._body)
            tbl.addnext(spacer._p)
            spacer.style = sep_style


def compressed_photo_path(path: Path) -> Path:
    if Image is None or ImageOps is None:
        logger.warning("Pillow is unavailable; report photos are embedded uncompressed")
        return path
    try:
        stat = path.stat()
    except OSError:
        return path
    key = f"{path.resolve()}|{stat.st_size}|{int(stat.st_mtime)}|{PHOTO_MAX_PIXELS}|{PHOTO_JPEG_QUALITY}"
    cached = PHOTO_CACHE_DIR / f"{hashlib.sha1(key.encode('utf-8')).hexdigest()}.jpg"
    if cached.exists() and cached.stat().st_size > 0:
        return cached
    try:
        PHOTO_CACHE_DIR.mkdir(parents=True, exist_ok=True)
        with Image.open(path) as img:
            img = ImageOps.exif_transpose(img)
            img.thumbnail(PHOTO_MAX_PIXELS)
            if img.mode in {"RGBA", "LA"}:
                bg = Image.new("RGB", img.size, (255, 255, 255))
                bg.paste(img, mask=img.getchannel("A") if "A" in img.getbands() else None)
                img = bg
            elif img.mode != "RGB":
                img = img.convert("RGB")
            img.save(cached, format="JPEG", quality=PHOTO_JPEG_QUALITY, optimize=True)
    except Exception as exc:
        logger.warning("Report photo was not compressed and is embedded as-is: {}: {}", path.name, exc)
        return path
    return cached if cached.exists() and cached.stat().st_size > 0 else path


def photo_source(path: Path) -> str | io.BytesIO:
    """Return the photo to embed; uses a BytesIO stream when path has no extension."""
    source = compressed_photo_path(path)
    return str(source) if source.suffix else io.BytesIO(source.read_bytes())


def remove_body_tables_after_start(document: Document, start_paragraph_index: int) -> None:
    body = document._body._element
    start_body_index = list(body).index(document.paragraphs[start_paragraph_index]._element)
    for table in list(document.tables):
        if list(body).index(table._element) > start_body_index:
            detach(table._element)


def compact_report_flow(document: Document) -> None:
    """Remove pagination leftovers around generated analysis/advice blocks."""
    for p in document.paragraphs:
        text = clean_inline_marks(p.text)
        if not text or not (is_exact_label_line(text) or is_time_group_heading_line(text) or _INLINE_ANALYSIS_RE.match(text) or text.startswith(("•", "鈥?"))):
            continue
        strip_template_breaks(p)
        remove_children(p._p.get_or_add_pPr(), "w:numPr", "w:tabs")
        if is_bullet_line(text):
            write_bullet_paragraph(p, re.sub(r"^[-*•➢]\s*", "", text).strip())
        elif is_time_group_heading_line(text):
            write_label_paragraph(p, re.sub(r"^【\s*|\s*】$", "", text).strip().rstrip("：:") + "：")
        elif is_exact_label_line(text):
            write_label_paragraph(p, text)
        else:
            set_pf(p.paragraph_format, keep_with_next=False, keep_together=False, page_break_before=False)


def clean_inline_marks(line: Any) -> str:
    return "" if line is None else str(line).replace("**", "").replace("__", "").strip()


def clean_bullet_item_text(value: Any) -> str:
    text = re.sub(r"^[-*•➢]\s*", "", clean_inline_marks(value)).strip()
    return re.sub(r"^\d+\s*[.．、）)]\s+", "", text).strip()


def clean_numbered_item_text(value: Any) -> str:
    return re.sub(r"^\d+\s*[.．、）)]\s*", "", clean_inline_marks(value)).strip()


def clean_text(value: Any) -> str:
    return re.sub(r"\s+", " ", clean_inline_marks(value)).strip()


def normalize_report_text(report_text: str) -> str:
    """Strip only model reasoning blocks without rewriting approved prose."""
    return re.sub(r"<think>.*?</think>", "", report_text or "", flags=re.DOTALL | re.IGNORECASE).strip()
