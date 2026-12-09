from __future__ import annotations

import hashlib
import io
import json
import re
import tempfile
from contextvars import ContextVar
from copy import deepcopy
from pathlib import Path
from typing import Any

from docx import Document
from docx.enum.style import WD_STYLE_TYPE
from docx.enum.table import WD_CELL_VERTICAL_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt
from docx.text.paragraph import Paragraph
from loguru import logger

from manyselves.capabilities.distribution_reporting.domain.taxonomy import REPORT_TAXONOMY

try:
    from PIL import Image, ImageOps
except Exception:
    Image = None
    ImageOps = None


DEFAULT_FILENAME = "配电安全专家咨询报告.docx"
TEMPLATE_PATH = (
    Path(__file__).resolve().parents[4]
    / "templates"
    / "reporting"
    / "report_template.docx"
)

PHOTO_MAX_PIXELS = (900, 900)
PHOTO_JPEG_QUALITY = 68
PHOTO_INLINE_WIDTH_CM = 3.0
PHOTO_CELL_MAX_WIDTH_CM = 3.0
PHOTO_CELL_MAX_HEIGHT_CM = 3.0
MAX_REPORT_PHOTO_INSERTIONS = 24
PHOTO_CACHE_DIR = Path(tempfile.gettempdir()) / "pds_report_docx_photo_cache"
PHOTO_INSERTION_COUNT = 0

DEFAULT_REPORT_POLICY: dict[str, Any] = {
    "table_policy": {
        "missing_photo_text": "待补充照片",
        "broken_photo_ref_text": "图片引用缺失，待补充照片",
        "photo_width_cm": PHOTO_INLINE_WIDTH_CM,
        "photo_height_cm": 3.0,
        "show_only_problem_rows": False,
        "max_rows_per_table": 30,
    },
    "chapter_3_policy": {
        "top_risk_count": 3,
        "include_data_gap_analysis": True,
    },
    "suggestion_policy": {
        "group_by_time": True,
        "include_expected_effect": True,
    },
    "risk_policy": {
        "max_words": 0,
    },
    "conclusion_policy": {
        "max_words_per_item": 0,
    },
}
REPORT_POLICY_CONTEXT: ContextVar[dict[str, Any]] = ContextVar(
    "REPORT_POLICY_CONTEXT",
    default=DEFAULT_REPORT_POLICY,
)

# Body, heading and label text use the template's own styles (Normal,
# Heading 1-4, 小标) without size or spacing overrides.
LABEL_STYLE_NAME = "小标"
# Table format, measured from the expert report.  Every report table goes
# through apply_report_table_format, so this is the only place it is defined.
TABLE_STYLE_NAME = "Table Grid"
TABLE_TEXT_STYLE_NAME = "表格2"
TABLE_BORDER_EIGHTH_POINTS = 4  # 0.5 pt single black lines
TABLE_HEADER_FILL = "D4F4F1"
# Columns whose header names a description, judgment or measure are left
# aligned; short fields (position, cabinet, priority, value) are centered.
TABLE_LEFT_ALIGNED_HEADER_TOKENS = (
    "问题", "描述", "建议", "措施", "方案", "风险", "危害", "分析",
    "说明", "备注", "依据", "结论", "影响", "情况", "现状", "内容说明",
)
TABLE_SEPARATOR_STYLE_NAME = "表前行距"
LIST_LEFT_INDENT_TWIPS = 420
LIST_HANGING_INDENT_TWIPS = 240


_HEADINGS_BEFORE_MODULES: list[tuple[str, str, int]] = [
    ("1", "配电评估概述", 1),
    ("1.1", "评估背景", 2),
    ("1.2", "健康度总览", 2),
    ("1.3", "各区域执行摘要", 2),
    ("2", "评估内容描述", 1),
]
_HEADINGS_AFTER_MODULES: list[tuple[str, str, int]] = [
    ("3", "结论与建议", 1),
    ("3.1", "风险/问题汇总与概览", 2),
    ("3.2", "改善行动速查表", 2),
    ("4", "专项问题分析", 1),
]
def _heading_key(text: str) -> str:
    text = str(text).replace("**", "").replace("__", "").strip()
    text = re.sub(r"^#{1,6}\s*", "", text)
    text = re.sub(r"\s+", "", text)
    return re.sub(r"[。．.：:]+", "", text)


def headings() -> list[tuple[str, str, int]]:
    """Report headings; chapter 2's come from the run's bound section tree."""

    modules = [
        heading
        for module in REPORT_TAXONOMY.values()
        for heading in (
            (module.id, module.title, 2),
            *(
                (section.id, section.title, section.id.count(".") + 1)
                for section in module.sections.values()
            ),
        )
    ]
    return [*_HEADINGS_BEFORE_MODULES, *modules, *_HEADINGS_AFTER_MODULES]


def heading_by_number() -> dict[str, tuple[str, int]]:
    return {number: (title, level) for number, title, level in headings()}


def heading_by_title() -> dict[str, tuple[str, str, int]]:
    return {_heading_key(title): (number, title, level) for number, title, level in headings()}
INLINE_LABELS = (
    "现状描述",
    "现状分析",
    "问题描述",
    "评估结果",
    "评估发现",
    "证据限定",
    "判断",
    "判定",
    "原因分析",
    "风险等级",
    "资料来源",
    "方法论依据",
    "方法论核查要求",
    "核查方法",
    "判定依据",
    "风险分析",
    "风险与影响",
    "潜在风险",
    "整改建议",
    "建议",
    "后续建议",
    "参考标准",
    "相关标准",
    "依据",
    "结论",
)
EXPANDABLE_LABELS = (
    "方法论核查要求",
    "核查方法",
    "判定依据",
    "风险分析",
    "潜在风险",
    "整改建议",
    "建议",
    "后续建议",
)


def parse_json_object(value: Any) -> dict[str, Any]:
    if not value:
        return {}
    if isinstance(value, dict):
        return value
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return {}
        try:
            parsed = json.loads(text)
        except json.JSONDecodeError:
            return {}
        return parsed if isinstance(parsed, dict) else {}
    return {}


def deep_merge_policy(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    merged = dict(base)
    for key, value in (override or {}).items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = deep_merge_policy(merged[key], value)
        else:
            merged[key] = value
    return merged


def build_effective_report_policy(
    active_skill_pack_json: Any = None,
    session_policy_patch_json: Any = None,
    effective_report_policy_json: Any = None,
) -> dict[str, Any]:
    explicit_policy = parse_json_object(effective_report_policy_json)
    if explicit_policy:
        return deep_merge_policy(DEFAULT_REPORT_POLICY, explicit_policy)

    active_pack = parse_json_object(active_skill_pack_json)
    active_policy = parse_json_object(active_pack.get("report_policy") or active_pack.get("report_policy_json"))
    if not active_policy and "report_policy" in active_pack:
        active_policy = active_pack["report_policy"] if isinstance(active_pack["report_policy"], dict) else {}
    session_patch = parse_json_object(session_policy_patch_json)

    policy = deep_merge_policy(DEFAULT_REPORT_POLICY, active_policy)
    return deep_merge_policy(policy, session_patch)


def current_report_policy() -> dict[str, Any]:
    return REPORT_POLICY_CONTEXT.get()


def policy_section(name: str) -> dict[str, Any]:
    value = current_report_policy().get(name) or {}
    return value if isinstance(value, dict) else {}


def policy_float(section: str, key: str, default: float) -> float:
    value = policy_section(section).get(key, default)
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def missing_photo_text() -> str:
    return clean_text(policy_section("table_policy").get("missing_photo_text")) or "待补充照片"


def broken_photo_ref_text() -> str:
    return clean_text(policy_section("table_policy").get("broken_photo_ref_text")) or "图片引用缺失，待补充照片"


def render_report_docx(
    report_text: str,
    filename: str | None = None,
    report_model: Any = None,
    active_skill_pack_json: Any = None,
    session_policy_patch_json: Any = None,
    effective_report_policy_json: Any = None,
    section_reasoning_result_json: Any = None,
) -> tuple[str, bytes]:
    if report_model is not None:
        raise ValueError(
            "structured-model prose generation is disabled; pass approved report prose only"
        )
    del section_reasoning_result_json
    reset_photo_insertion_count()
    policy = build_effective_report_policy(
        active_skill_pack_json=active_skill_pack_json,
        session_policy_patch_json=session_policy_patch_json,
        effective_report_policy_json=effective_report_policy_json,
    )
    token = REPORT_POLICY_CONTEXT.set(policy)
    output_filename = filename or DEFAULT_FILENAME
    try:
        if not output_filename.lower().endswith(".docx"):
            output_filename += ".docx"

        model: dict[str, Any] = {"_effective_report_policy": policy}
        report_text = normalize_report_text(report_text)

        if TEMPLATE_PATH.exists():
            document = Document(TEMPLATE_PATH)
            configure_styles(document)
            replace_template_content(document, report_text, model)
            rebuild_toc_field(document)
            enforce_all_table_styles(document)
            compact_report_flow(document)
            drop_unreferenced_images(document)
        else:
            document = Document()
            configure_styles(document)
            add_report_content(document, report_text, model)
            enforce_all_table_styles(document)
            compact_report_flow(document)

        enforce_cjk_font_mapping(document)

        buffer = io.BytesIO()
        document.save(buffer)
        return output_filename, buffer.getvalue()
    finally:
        REPORT_POLICY_CONTEXT.reset(token)


def replace_template_content(document: Document, report_text: str, model: dict[str, Any] | None = None) -> None:
    start_index = find_content_start_paragraph_index(document)
    if start_index is None:
        add_report_content(document, report_text, model)
        return

    # Template tables are fixed in the original DOCX body. Once generated text
    # length changes, those tables drift under the wrong headings. Remove them
    # and insert generated Markdown tables inline so table position follows the
    # corresponding KU section.
    remove_body_tables_after_start(document, start_index)
    target_paragraphs = document.paragraphs[start_index:]
    for paragraph in target_paragraphs:
        paragraph.clear()
        strip_template_breaks(paragraph)
        paragraph.style = "Normal"
        remove_paragraph_numbering(paragraph)

    write_report_into_paragraphs(document, target_paragraphs, report_text, model)


def find_content_start_paragraph_index(document: Document) -> int | None:
    for index, paragraph in enumerate(document.paragraphs):
        text = normalize_heading_title(paragraph.text)
        style_name = paragraph.style.name if paragraph.style is not None else ""
        if style_name.startswith("Heading") and text in {"配电评估概述", "1配电评估概述"}:
            return index
    for index, paragraph in enumerate(document.paragraphs):
        text = normalize_heading_title(paragraph.text)
        if text in {"配电评估概述", "1配电评估概述"}:
            return index
    return None


def configure_styles(document: Document) -> None:
    """Keep the template's text styles; only drop automatic heading numbers.

    Headings carry their number in the text ("2.1. ..."), so the template's
    outline numbering would print it twice.
    """
    for style_name in ("Heading 1", "Heading 2", "Heading 3", "Heading 4"):
        if style_name in document.styles:
            remove_style_numbering(document.styles[style_name])
    ensure_preferred_table_paragraph_style(document)


def enforce_cjk_font_mapping(document: Document) -> None:
    """Preserve the template's per-role East Asian font mappings.

    Generated runs inherit their paragraph styles, so a global rewrite is both
    unnecessary and destructive: it previously flattened the template's
    Songti/YaHei/Heiti hierarchy into one font across body, headings, tables,
    headers, and footers.
    """

    return None


def remove_style_numbering(style) -> None:
    """Prevent template Heading styles from adding automatic outline numbers."""
    p_pr = style.element.get_or_add_pPr()
    num_pr = p_pr.find(qn("w:numPr"))
    if num_pr is not None:
        p_pr.remove(num_pr)


def strip_template_breaks(paragraph) -> None:
    """Remove hidden template breaks that can leave blank pages in WPS/Word."""
    p = paragraph._p
    for node in list(p.iter()):
        parent = node.getparent()
        if parent is None:
            continue
        if node.tag == qn("w:br") and node.get(qn("w:type")) == "page":
            parent.remove(node)
        elif node.tag == qn("w:lastRenderedPageBreak"):
            parent.remove(node)

    p_pr = p.get_or_add_pPr()
    for tag in ("w:pageBreakBefore", "w:sectPr"):
        child = p_pr.find(qn(tag))
        if child is not None:
            p_pr.remove(child)


def remove_paragraph_tabs(paragraph) -> None:
    """Clear inherited tab stops that can make advice bullets drift in WPS/Word."""
    p_pr = paragraph._p.get_or_add_pPr()
    tabs = p_pr.find(qn("w:tabs"))
    if tabs is not None:
        p_pr.remove(tabs)


def remove_paragraph_indentation(paragraph) -> None:
    """Clear all inherited indentation, including WPS character-based indents."""
    p_pr = paragraph._p.get_or_add_pPr()
    ind = p_pr.find(qn("w:ind"))
    if ind is not None:
        p_pr.remove(ind)


def write_report_into_paragraphs(
    document: Document,
    paragraphs: list,
    report_text: str,
    model: dict[str, Any] | None = None,
) -> None:
    paragraph_index = 0
    table_buffer: list[str] = []
    last_written_paragraph = None

    def next_paragraph():
        nonlocal paragraph_index
        if paragraph_index < len(paragraphs):
            paragraph = paragraphs[paragraph_index]
            paragraph_index += 1
            return paragraph
        paragraph = document.add_paragraph()
        paragraphs.append(paragraph)
        paragraph_index += 1
        return paragraph

    for raw_line in report_text.splitlines():
        line = raw_line.strip()
        if is_table_line(line):
            table_buffer.append(line)
            continue
        # A table ends at its first non-table line, a blank line included, so
        # two tables apart in the Markdown stay two tables in Word.
        if table_buffer:
            if last_written_paragraph is not None:
                format_table_title_paragraph(last_written_paragraph)
            write_markdown_table(document, next_paragraph(), table_buffer, model)
            table_buffer.clear()
        if not line or line in {"---", "***", "___"}:
            continue
        if is_report_title(line):
            continue

        written = write_line_or_expanded(next_paragraph, line)
        if written:
            last_written_paragraph = written[-1]

    if table_buffer:
        if last_written_paragraph is not None:
            format_table_title_paragraph(last_written_paragraph)
        write_markdown_table(document, next_paragraph(), table_buffer, model)

    remove_unused_template_paragraphs(paragraphs[paragraph_index:])


def write_line_or_expanded(next_paragraph, line: str) -> list:
    expanded = split_labeled_numbered_line(line)
    if expanded:
        label, items = expanded
        written = []
        paragraph = next_paragraph()
        write_label_paragraph(paragraph, label)
        written.append(paragraph)
        for item in items:
            paragraph = next_paragraph()
            write_bullet_paragraph(paragraph, item)
            written.append(paragraph)
        return written
    paragraph = next_paragraph()
    write_line_to_paragraph(paragraph, line)
    return [paragraph]


def split_labeled_numbered_line(line: str) -> tuple[str, list[str]] | None:
    clean = clean_inline_marks(line)
    labels = "|".join(re.escape(label) for label in EXPANDABLE_LABELS)
    match = re.match(rf"^({labels})[:：]\s*(.+)$", clean)
    if not match:
        return None
    label, body = match.group(1), match.group(2).strip()
    if not re.search(r"(?:^|[；;。:：]\s*)1[.．、]\s*", body) or not re.search(r"(?:^|[；;。:：]\s*)2[.．、]\s*", body):
        return None
    parts = [
        part.strip(" ；;。")
        for part in re.split(r"(?:^|[；;。:：]\s*)\d+[.．、]\s*", body)
        if part.strip(" ；;。")
    ]
    return (f"{label}：", parts) if len(parts) >= 2 else None


def label_style_name(paragraph) -> str:
    styles = {style.name for style in paragraph.part.document.styles}
    return LABEL_STYLE_NAME if LABEL_STYLE_NAME in styles else "Normal"


def write_label_paragraph(paragraph, label: str) -> None:
    paragraph.clear()
    strip_template_breaks(paragraph)
    remove_paragraph_numbering(paragraph)
    reset_direct_paragraph_format(paragraph)
    paragraph.style = label_style_name(paragraph)
    run = paragraph.add_run(label)
    run.bold = True


def write_bullet_paragraph(paragraph, text: str) -> None:
    paragraph.clear()
    strip_template_breaks(paragraph)
    remove_paragraph_numbering(paragraph)
    remove_paragraph_tabs(paragraph)
    reset_direct_paragraph_format(paragraph)
    paragraph.style = "Normal"
    pf = paragraph.paragraph_format
    pf.left_indent = Cm(LIST_LEFT_INDENT_TWIPS / 567)
    pf.first_line_indent = Cm(-LIST_HANGING_INDENT_TWIPS / 567)
    apply_list_numbering(
        paragraph,
        _bullet_numbering_id(paragraph.part.document),
    )
    paragraph.add_run(clean_bullet_item_text(text))


def write_numbered_paragraph(paragraph, text: str) -> None:
    paragraph.clear()
    strip_template_breaks(paragraph)
    remove_paragraph_numbering(paragraph)
    remove_paragraph_tabs(paragraph)
    reset_direct_paragraph_format(paragraph)
    paragraph.style = "Normal"
    pf = paragraph.paragraph_format
    pf.left_indent = Cm(LIST_LEFT_INDENT_TWIPS / 567)
    pf.first_line_indent = Cm(-LIST_HANGING_INDENT_TWIPS / 567)
    apply_list_numbering(
        paragraph,
        _numbered_list_id(
            paragraph.part.document,
            numbered_list_start(text),
        ),
    )
    paragraph.add_run(clean_numbered_item_text(text))


def write_line_to_paragraph(paragraph, line: str) -> None:
    heading = parse_heading(line)
    paragraph.clear()
    strip_template_breaks(paragraph)
    remove_paragraph_numbering(paragraph)
    reset_direct_paragraph_format(paragraph)
    if heading:
        number, title, level = heading
        paragraph.style = f"Heading {level}"
        remove_paragraph_numbering(paragraph)
        apply_heading_format(paragraph, level)
        set_paragraph_outline_level(paragraph, level - 1)
        remove_paragraph_numbering(paragraph)
        if level == 1 and number in {"1", "2", "3", "4"}:
            paragraph.paragraph_format.page_break_before = number != "1"
        run = paragraph.add_run(f"{number}. {title}")
        run.bold = True
        return

    paragraph.style = "Normal"
    display_line = clean_block_markup(line)
    if is_exact_label_line(display_line):
        write_label_paragraph(paragraph, normalized_label_text(display_line))
        return
    if re.match(r"^#{1,6}\s+", line.strip()):
        write_markdown_subheading_paragraph(paragraph, clean_markdown_heading(line))
        return
    if is_time_group_heading_line(display_line):
        write_time_group_heading_paragraph(paragraph, clean_inline_marks(display_line))
        return
    if is_bullet_line(display_line):
        display_line = re.sub(r"^[-*•➢]\s*", "", display_line).strip()
        write_bullet_paragraph(paragraph, display_line)
        return
    if is_numbered_list_line(display_line):
        write_numbered_paragraph(paragraph, display_line)
        return
    bold_line = re.fullmatch(r"\*\*([^*]+)\*\*", display_line)
    if bold_line is not None:
        # A line that is bold as a whole is a group label, such as the
        # priority groups of the action table.
        write_label_paragraph(paragraph, bold_line.group(1).strip())
        return
    apply_body_format(paragraph, display_line)
    add_inline_formatted_runs(paragraph, clean_inline_marks(display_line))


def add_inline_formatted_runs(paragraph, line: str) -> None:
    labels = "|".join(re.escape(label) for label in INLINE_LABELS)
    match = re.match(r"^【([^】]{1,24})】[:：]?\s*(.*)$", line)
    if not match:
        match = re.match(rf"^({labels})[:：]\s*(.*)$", line)
    if not match:
        paragraph.add_run(line)
        return
    label, body = match.group(1), match.group(2)
    label_run = paragraph.add_run(f"{label}：")
    label_run.bold = True
    if body:
        paragraph.add_run(body)


def clean_block_markup(line: str) -> str:
    """Remove Markdown-only block markers before Word formatting."""

    return re.sub(r"^>\s*", "", str(line).strip())


def normalized_label_text(line: str) -> str:
    """Return one consistent, bracket-free label for the expert report style."""

    clean = clean_inline_marks(clean_markdown_heading(clean_block_markup(line)))
    clean = clean.rstrip("：:").strip()
    clean = re.sub(r"^【\s*|\s*】$", "", clean).strip()
    return clean + "："


def write_markdown_subheading_paragraph(paragraph, text: str) -> None:
    """Render non-taxonomy Markdown headings as the template's small label role."""

    paragraph.clear()
    strip_template_breaks(paragraph)
    remove_paragraph_numbering(paragraph)
    reset_direct_paragraph_format(paragraph)
    paragraph.style = label_style_name(paragraph)
    run = paragraph.add_run(normalized_label_text(text))
    run.bold = True


def reset_direct_paragraph_format(paragraph) -> None:
    """Remove direct formatting inherited from whatever template paragraph is reused."""
    strip_template_breaks(paragraph)
    remove_paragraph_tabs(paragraph)
    remove_paragraph_indentation(paragraph)
    pf = paragraph.paragraph_format
    pf.alignment = None
    pf.left_indent = None
    pf.right_indent = None
    pf.first_line_indent = None
    pf.space_before = None
    pf.space_after = None
    pf.line_spacing = None
    pf.line_spacing_rule = None
    pf.keep_with_next = None
    pf.keep_together = None
    pf.page_break_before = None


def apply_heading_format(paragraph, level: int) -> None:
    """Headings take size, spacing and fonts from the template style."""
    paragraph.paragraph_format.keep_with_next = True


def apply_body_format(paragraph, line: str) -> None:
    """Body text takes indent and line spacing from the template Normal style."""
    return None


def write_time_group_heading_paragraph(paragraph, text: str) -> None:
    paragraph.clear()
    strip_template_breaks(paragraph)
    remove_paragraph_numbering(paragraph)
    reset_direct_paragraph_format(paragraph)
    paragraph.style = label_style_name(paragraph)
    display = re.sub(r"^【\s*|\s*】$", "", text).strip().rstrip("：:") + "："
    run = paragraph.add_run(display)
    run.bold = True


def is_inline_analysis_line(line: str) -> bool:
    clean = clean_inline_marks(line)
    return bool(re.match(r"^【(根因|直接影响|恶化条件|建议|风险分析|结论|现状描述)】", clean))


def is_exact_label_line(line: str) -> bool:
    clean = clean_inline_marks(clean_markdown_heading(clean_block_markup(line)))
    clean = clean.rstrip("：:").strip()
    labels = "|".join(re.escape(label) for label in INLINE_LABELS)
    return bool(re.fullmatch(rf"(?:【)?(?:{labels})(?:】)?", clean))


def is_time_group_heading_line(line: str) -> bool:
    return bool(re.match(
        r"^【(立即执行|短期整改|中期规划|长期关注|优先补充|建议补充).+】$",
        clean_inline_marks(line),
    ))


def parse_heading(line: str) -> tuple[str, str, int] | None:
    # Only explicit Markdown headings own the report taxonomy.  Chief-editor
    # prose may contain local numbered labels such as ``**1.1 负荷均衡调整**``;
    # treating those body lines as canonical headings silently replaces their
    # approved titles when the local number collides with a report heading.
    if not re.match(r"^#{1,6}\s+", line.strip()):
        return None
    clean = clean_inline_marks(clean_markdown_heading(line))
    # Only treat real report headings as headings. Lines such as
    # "1)评估所见..." or "1、..." are body numbered lists and must not be
    # mapped to chapter "1. 配电评估概述".
    match = re.match(r"^(\d+(?:\.\d+)+)(?:\.)?\s+(.+)$", clean)
    if match:
        number = match.group(1)
        if number in heading_by_number():
            title, level = heading_by_number()[number]
            return number, title, level
        if number.startswith("4."):
            return number, match.group(2).strip(), 2
    top_level_match = re.match(r"^([1234])\.\s+(.+)$", clean)
    if top_level_match:
        number = top_level_match.group(1)
        expected = heading_by_number().get(number)
        if expected and normalize_heading_title(top_level_match.group(2)) == normalize_heading_title(expected[0]):
            return number, expected[0], expected[1]
    normalized = normalize_heading_title(strip_number_prefix(clean))
    by_title = heading_by_title().get(normalized)
    return by_title


def remove_unused_template_paragraphs(paragraphs: list) -> None:
    for paragraph in paragraphs:
        if paragraph_has_section_properties(paragraph):
            paragraph.clear()
            strip_template_breaks(paragraph)
            paragraph.style = "Normal"
            remove_paragraph_numbering(paragraph)
            continue
        element = paragraph._element
        parent = element.getparent()
        if parent is not None:
            parent.remove(element)


def drop_unreferenced_images(document: Document) -> None:
    """Remove template images the generated body no longer shows.

    The body is rewritten from the template, but the template's image
    relationships stay on the document part, and the package keeps every
    part a relationship points to.
    """

    from docx.opc.constants import RELATIONSHIP_TYPE as RT

    part = document.part
    referenced = {
        str(value)
        for value in part.element.xpath("//@r:embed | //@r:link | //@r:id")
    }
    for r_id, relationship in list(part.rels.items()):
        if relationship.reltype == RT.IMAGE and r_id not in referenced:
            del part.rels[r_id]


def body_toc_entries(document: Document) -> list[tuple[str, str, int]]:
    """Numbered headings (level 1-3) the generated body actually contains."""

    content_start = find_content_start_paragraph_index(document)
    if content_start is None:
        return []
    entries: list[tuple[str, str, int]] = []
    for paragraph in document.paragraphs[content_start:]:
        style_name = paragraph.style.name if paragraph.style is not None else ""
        match = re.match(r"^Heading ([1-3])$", style_name)
        if match is None:
            continue
        heading = re.match(r"^(\d+(?:\.\d+)*)\.?\s*(.+?)\s*$", clean_inline_marks(paragraph.text))
        if heading is None:
            continue
        entries.append((heading.group(1), heading.group(2), int(match.group(1))))
    return entries


def _remove_field_runs(paragraph) -> None:
    """Drop field markers and instructions so no field is left half-open."""

    element = paragraph._element
    for node in list(element.iter(qn("w:fldChar"), qn("w:instrText"))):
        run = node.getparent()
        if run is not None and run.getparent() is not None:
            run.getparent().remove(run)


def _field_char_run(kind: str):
    run = OxmlElement("w:r")
    char = OxmlElement("w:fldChar")
    char.set(qn("w:fldCharType"), kind)
    run.append(char)
    return run


def _instruction_run(text: str):
    run = OxmlElement("w:r")
    instruction = OxmlElement("w:instrText")
    instruction.set(qn("xml:space"), "preserve")
    instruction.text = text
    run.append(instruction)
    return run


def _text_run(text: str):
    run = OxmlElement("w:r")
    node = OxmlElement("w:t")
    node.set(qn("xml:space"), "preserve")
    node.text = text
    run.append(node)
    return run


TOC_FIELD_INSTRUCTION = ' TOC \\o "1-3" \\h \\z \\u '


def rebuild_toc_field(document: Document) -> None:
    """Rewrite the template TOC as one Word TOC field over this report's headings.

    The field result is pre-filled with the headings the body has, in the
    template's toc 1/2/3 paragraph formats, so the TOC reads correctly on
    open.  Page numbers are not pre-filled (they belong to the exemplar);
    they appear when the reader updates the field once in Word.  The
    document does not ask to refresh fields on open.
    """
    title_index = next(
        (
            index
            for index, paragraph in enumerate(document.paragraphs)
            if normalize_heading_title(paragraph.text) == "目录"
        ),
        -1,
    )
    content_start = find_content_start_paragraph_index(document)
    region_end = content_start if content_start is not None else len(document.paragraphs)
    region = document.paragraphs[title_index + 1:region_end]
    toc_paragraphs = [
        paragraph
        for paragraph in region
        if paragraph.style is not None
        and paragraph.style.name.startswith("toc ")
        and normalize_heading_title(paragraph.text)
    ]
    for paragraph in region:
        _remove_field_runs(paragraph)
    if not toc_paragraphs:
        return
    prototypes: dict[int, Any] = {}
    for paragraph in toc_paragraphs:
        level_match = re.match(r"^toc ([1-9])$", paragraph.style.name)
        if level_match is not None and paragraph._p.pPr is not None:
            prototypes.setdefault(int(level_match.group(1)), deepcopy(paragraph._p.pPr))
    anchor = toc_paragraphs[0]._p
    for paragraph in toc_paragraphs:
        element = paragraph._p
        if element is anchor:
            continue
        element.getparent().remove(element)
    entries = body_toc_entries(document)
    new_elements = []
    for number, title, level in entries:
        element = OxmlElement("w:p")
        prototype = prototypes.get(level)
        if prototype is None and prototypes:
            prototype = prototypes[min(prototypes)]
        if prototype is not None:
            element.append(deepcopy(prototype))
        element.append(_text_run(f"{number}. {title}"))
        new_elements.append(element)
    if not new_elements:
        anchor.getparent().remove(anchor)
        return
    first, last = new_elements[0], new_elements[-1]
    first_text = first.find(qn("w:r"))
    first_text.addprevious(_field_char_run("begin"))
    first_text.addprevious(_instruction_run(TOC_FIELD_INSTRUCTION))
    first_text.addprevious(_field_char_run("separate"))
    last.append(_field_char_run("end"))
    previous = anchor
    for element in new_elements:
        previous.addnext(element)
        previous = element
    anchor.getparent().remove(anchor)


def paragraph_has_section_properties(paragraph) -> bool:
    p_pr = paragraph._p.pPr
    return p_pr is not None and p_pr.sectPr is not None


def remove_paragraph_numbering(paragraph) -> None:
    p_pr = paragraph._p.get_or_add_pPr()
    num_pr = p_pr.find(qn("w:numPr"))
    if num_pr is not None:
        p_pr.remove(num_pr)


def _next_numbering_id(numbering, element_name: str, attribute_name: str) -> int:
    values: list[int] = []
    for element in numbering.findall(qn(f"w:{element_name}")):
        raw = element.get(qn(f"w:{attribute_name}"))
        try:
            values.append(int(raw or 0))
        except (TypeError, ValueError):
            continue
    return max(values, default=0) + 1


def _append_abstract_numbering(document: Document, kind: str) -> int:
    numbering = document.part.numbering_part.element
    numbering_name = f"manyselves-{kind}"
    for abstract_num in numbering.findall(qn("w:abstractNum")):
        name = abstract_num.find(qn("w:name"))
        if name is None or name.get(qn("w:val")) != numbering_name:
            continue
        try:
            return int(abstract_num.get(qn("w:abstractNumId")) or 0)
        except (TypeError, ValueError):
            continue

    abstract_num_id = _next_numbering_id(numbering, "abstractNum", "abstractNumId")
    abstract_num = OxmlElement("w:abstractNum")
    abstract_num.set(qn("w:abstractNumId"), str(abstract_num_id))
    name = OxmlElement("w:name")
    name.set(qn("w:val"), numbering_name)
    abstract_num.append(name)
    multi_level_type = OxmlElement("w:multiLevelType")
    multi_level_type.set(qn("w:val"), "singleLevel")
    abstract_num.append(multi_level_type)

    level = OxmlElement("w:lvl")
    level.set(qn("w:ilvl"), "0")
    start = OxmlElement("w:start")
    start.set(qn("w:val"), "1")
    level.append(start)
    num_fmt = OxmlElement("w:numFmt")
    num_fmt.set(qn("w:val"), "bullet" if kind == "bullet" else "decimal")
    level.append(num_fmt)
    level_text = OxmlElement("w:lvlText")
    level_text.set(qn("w:val"), "•" if kind == "bullet" else "%1.")
    level.append(level_text)
    level_justification = OxmlElement("w:lvlJc")
    level_justification.set(qn("w:val"), "left")
    level.append(level_justification)
    p_pr = OxmlElement("w:pPr")
    tabs = OxmlElement("w:tabs")
    tab = OxmlElement("w:tab")
    tab.set(qn("w:val"), "num")
    tab.set(qn("w:pos"), str(LIST_LEFT_INDENT_TWIPS))
    tabs.append(tab)
    p_pr.append(tabs)
    indentation = OxmlElement("w:ind")
    indentation.set(qn("w:left"), str(LIST_LEFT_INDENT_TWIPS))
    indentation.set(qn("w:hanging"), str(LIST_HANGING_INDENT_TWIPS))
    p_pr.append(indentation)
    level.append(p_pr)
    abstract_num.append(level)

    first_num_index = next(
        (
            index
            for index, child in enumerate(numbering)
            if child.tag == qn("w:num")
        ),
        len(numbering),
    )
    numbering.insert(first_num_index, abstract_num)
    return abstract_num_id


def _append_numbering_instance(
    document: Document,
    abstract_num_id: int,
    *,
    start_override: int | None = None,
) -> int:
    numbering = document.part.numbering_part.element
    num_id = _next_numbering_id(numbering, "num", "numId")
    num = OxmlElement("w:num")
    num.set(qn("w:numId"), str(num_id))
    abstract_num_id_element = OxmlElement("w:abstractNumId")
    abstract_num_id_element.set(qn("w:val"), str(abstract_num_id))
    num.append(abstract_num_id_element)
    if start_override is not None:
        level_override = OxmlElement("w:lvlOverride")
        level_override.set(qn("w:ilvl"), "0")
        start_override_element = OxmlElement("w:startOverride")
        start_override_element.set(qn("w:val"), str(max(1, start_override)))
        level_override.append(start_override_element)
        num.append(level_override)
    numbering.append(num)
    return num_id


def _bullet_numbering_id(document: Document) -> int:
    numbering = document.part.numbering_part.element
    abstract_num_id = _append_abstract_numbering(document, "bullet")
    for num in numbering.findall(qn("w:num")):
        abstract_ref = num.find(qn("w:abstractNumId"))
        if (
            abstract_ref is not None
            and abstract_ref.get(qn("w:val")) == str(abstract_num_id)
            and num.find(qn("w:lvlOverride")) is None
        ):
            try:
                return int(num.get(qn("w:numId")) or 0)
            except (TypeError, ValueError):
                continue
    num_id = _append_numbering_instance(document, abstract_num_id)
    return num_id


def _numbered_list_id(document: Document, start: int) -> int:
    abstract_num_id = _append_abstract_numbering(document, "decimal")
    return _append_numbering_instance(
        document,
        abstract_num_id,
        start_override=start,
    )


def apply_list_numbering(paragraph, num_id: int) -> None:
    p_pr = paragraph._p.get_or_add_pPr()
    existing = p_pr.find(qn("w:numPr"))
    if existing is not None:
        p_pr.remove(existing)
    num_pr = OxmlElement("w:numPr")
    ilvl = OxmlElement("w:ilvl")
    ilvl.set(qn("w:val"), "0")
    num_id_element = OxmlElement("w:numId")
    num_id_element.set(qn("w:val"), str(num_id))
    num_pr.append(ilvl)
    num_pr.append(num_id_element)
    p_pr.append(num_pr)


def set_paragraph_outline_level(paragraph, outline_level: int) -> None:
    p_pr = paragraph._p.get_or_add_pPr()
    outline = p_pr.find(qn("w:outlineLvl"))
    if outline is None:
        outline = OxmlElement("w:outlineLvl")
        p_pr.append(outline)
    outline.set(qn("w:val"), str(max(0, min(outline_level, 8))))


def format_table_cell_paragraph(paragraph, header: bool = False) -> None:
    """Table text uses the template's 「表格2」 style with no direct formatting."""
    try:
        paragraph.style = find_preferred_table_paragraph_style(paragraph) or "Normal"
    except Exception:
        pass
    reset_direct_paragraph_format(paragraph)
    for run in paragraph.runs:
        run.font.size = None
        run.bold = True if header else None


def find_preferred_table_paragraph_style(paragraph):
    try:
        styles = paragraph.part.document.styles
    except Exception:
        return None
    for style in styles:
        if style.element.get(qn("w:type")) != "paragraph":
            continue
        if style.style_id == "24" or style.name == "表格2":
            return style
    return None


def ensure_preferred_table_paragraph_style(document: Document):
    """Use the template's 「表格2」; add the expert's 9 pt single-spaced one if absent."""
    for style in document.styles:
        if style.element.get(qn("w:type")) == "paragraph" and style.name == TABLE_TEXT_STYLE_NAME:
            return style
    try:
        style = document.styles.add_style(TABLE_TEXT_STYLE_NAME, WD_STYLE_TYPE.PARAGRAPH)
    except Exception:
        return None
    style.font.size = Pt(9)
    pf = style.paragraph_format
    pf.line_spacing = 1.0
    pf.space_before = Pt(0)
    pf.space_after = Pt(0)
    pf.first_line_indent = Pt(0)
    return style


def format_table_title_paragraph(paragraph) -> None:
    """Keep the line introducing a table on the same page as the table."""
    paragraph.paragraph_format.keep_with_next = True


def write_markdown_table(
    document: Document,
    anchor_paragraph,
    table_buffer: list[str],
    model: dict[str, Any] | None = None,
) -> None:
    rows: list[list[str]] = []
    for line in table_buffer:
        cells = [clean_inline_marks(cell.strip()) for cell in line.strip("|").split("|")]
        if cells and all(set(cell) <= {"-", ":", " "} for cell in cells):
            continue
        rows.append(cells)
    if not rows:
        return
    # Every row of the Markdown is written: the Word file and the Markdown
    # deliver the same text.

    anchor_paragraph.clear()
    anchor_paragraph.style = "Normal"
    reset_direct_paragraph_format(anchor_paragraph)
    column_count = max(len(row) for row in rows)
    table = document.add_table(rows=len(rows), cols=column_count)

    for row_index, row in enumerate(rows):
        for col_index in range(column_count):
            header = rows[0][col_index] if rows and col_index < len(rows[0]) else ""
            value = normalize_table_cell_value(row[col_index] if col_index < len(row) else "", header, row_index == 0)
            cell = table.cell(row_index, col_index)
            photo_payload = photo_payload_from_table_cell(value, model)
            if photo_payload:
                write_photo_cell(cell, photo_payload)
            else:
                cell.text = str(value)
    apply_report_table_format(table)

    table_element = table._tbl
    table_element.getparent().remove(table_element)
    anchor_p = anchor_paragraph._p
    anchor_p.addnext(table_element)
    remove_paragraph_element(anchor_p)


def is_left_aligned_column(header: str) -> bool:
    text = clean_text(header)
    return any(token in text for token in TABLE_LEFT_ALIGNED_HEADER_TOKENS)


def set_table_borders(table) -> None:
    tbl_pr = table._tbl.tblPr
    borders = tbl_pr.find(qn("w:tblBorders"))
    if borders is not None:
        tbl_pr.remove(borders)
    borders = OxmlElement("w:tblBorders")
    for edge in ("top", "left", "bottom", "right", "insideH", "insideV"):
        node = OxmlElement(f"w:{edge}")
        node.set(qn("w:val"), "single")
        node.set(qn("w:sz"), str(TABLE_BORDER_EIGHTH_POINTS))
        node.set(qn("w:space"), "0")
        node.set(qn("w:color"), "000000")
        borders.append(node)
    tbl_pr.append(borders)


def set_table_look_without_banding(table) -> None:
    tbl_pr = table._tbl.tblPr
    look = tbl_pr.find(qn("w:tblLook"))
    if look is None:
        look = OxmlElement("w:tblLook")
        tbl_pr.append(look)
    for key, value in {
        "firstRow": "1", "lastRow": "0", "firstColumn": "0",
        "lastColumn": "0", "noHBand": "1", "noVBand": "1",
    }.items():
        look.set(qn(f"w:{key}"), value)
    look.set(qn("w:val"), "0420")


def set_autofit_table_layout(table) -> None:
    """Let Word size columns from their content, as the expert tables do."""
    tbl_pr = table._tbl.tblPr
    layout = tbl_pr.find(qn("w:tblLayout"))
    if layout is not None:
        tbl_pr.remove(layout)
    tbl_w = tbl_pr.find(qn("w:tblW"))
    if tbl_w is None:
        tbl_w = OxmlElement("w:tblW")
        tbl_pr.append(tbl_w)
    tbl_w.set(qn("w:w"), "0")
    tbl_w.set(qn("w:type"), "auto")
    for tc_pr in table._tbl.iter(qn("w:tcPr")):
        tc_w = tc_pr.find(qn("w:tcW"))
        if tc_w is not None and not tc_pr.getparent().xpath(".//w:drawing"):
            tc_w.set(qn("w:w"), "0")
            tc_w.set(qn("w:type"), "auto")


def apply_report_table_format(table) -> None:
    """Apply the one report table format: grid lines, plain header, autofit."""
    document = table.part.document
    style = next(
        (
            item
            for item in document.styles
            if item.element.get(qn("w:type")) == "table" and item.name == TABLE_STYLE_NAME
        ),
        None,
    )
    if style is not None:
        table.style = style
    set_table_borders(table)
    set_table_look_without_banding(table)
    set_autofit_table_layout(table)
    table.autofit = True
    tc_mar = table._tbl.tblPr.find(qn("w:tblCellMar"))
    if tc_mar is not None:
        table._tbl.tblPr.remove(tc_mar)
    if not table.rows:
        return
    headers = [clean_text(cell.text) for cell in table.rows[0].cells]
    for row_index, row in enumerate(table.rows):
        for col_index, cell in enumerate(row.cells):
            cell.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.CENTER
            tc_pr = cell._tc.get_or_add_tcPr()
            for tag in ("w:shd", "w:tcMar"):
                node = tc_pr.find(qn(tag))
                if node is not None:
                    tc_pr.remove(node)
            if row_index == 0:
                shade_cell(cell, TABLE_HEADER_FILL)
            if cell_has_drawing(cell):
                for paragraph in cell.paragraphs:
                    format_photo_cell_paragraph(paragraph)
                continue
            header = headers[col_index] if col_index < len(headers) else ""
            for paragraph in cell.paragraphs:
                format_table_cell_paragraph(paragraph, header=row_index == 0)
                if row_index == 0 or not is_left_aligned_column(header):
                    paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER


def separate_adjacent_tables(document: Document) -> None:
    """Word joins two tables that touch; put one 「表前行距」 line between them."""
    body = document.element.body
    style_names = {style.name for style in document.styles}
    for table in list(body.iterchildren(qn("w:tbl"))):
        following = table.getnext()
        if following is None or following.tag != qn("w:tbl"):
            continue
        spacer = Paragraph(OxmlElement("w:p"), document._body)
        table.addnext(spacer._p)
        spacer.style = (
            TABLE_SEPARATOR_STYLE_NAME if TABLE_SEPARATOR_STYLE_NAME in style_names else "Normal"
        )


def remove_paragraph_element(paragraph_element) -> None:
    parent = paragraph_element.getparent()
    if parent is not None:
        parent.remove(paragraph_element)


def enforce_all_table_styles(document: Document) -> None:
    for table in document.tables:
        apply_report_table_format(table)
    separate_adjacent_tables(document)


def normalize_table_cell_value(value: Any, header: Any = "", is_header: bool = False) -> str:
    text = clean_text(value)
    if is_header:
        return text or "字段"
    # An empty cell stays empty: the renderer does not write content the
    # approved text does not have.
    return text


def photo_payload_from_table_cell(value: Any, model: dict[str, Any] | None) -> dict[str, Any] | None:
    text = clean_text(value)
    match = re.fullmatch(r"\[\[PHOTO_REFS:([A-Za-z0-9_,\-\s]+)\]\]", text)
    if not match:
        return None
    refs = [item.strip() for item in match.group(1).split(",") if item.strip()]
    return {
        "photo_refs": refs,
        "photo_status": "matched" if refs else "missing_photo",
        "photo_manifest": (model or {}).get("photo_manifest") or [],
    }


def reset_photo_insertion_count() -> None:
    global PHOTO_INSERTION_COUNT
    PHOTO_INSERTION_COUNT = 0


def can_insert_report_photo() -> bool:
    return PHOTO_INSERTION_COUNT < MAX_REPORT_PHOTO_INSERTIONS


def mark_report_photo_inserted() -> None:
    global PHOTO_INSERTION_COUNT
    PHOTO_INSERTION_COUNT += 1


def compressed_photo_path(path: Path) -> Path:
    if Image is None or ImageOps is None:
        logger.warning("Pillow is unavailable; report photos are embedded uncompressed")
        return path
    try:
        stat = path.stat()
    except OSError:
        return path

    cache_key = "|".join(
        [
            str(path.resolve()),
            str(stat.st_size),
            str(int(stat.st_mtime)),
            str(PHOTO_MAX_PIXELS),
            str(PHOTO_JPEG_QUALITY),
        ]
    )
    digest = hashlib.sha1(cache_key.encode("utf-8")).hexdigest()
    cached = PHOTO_CACHE_DIR / f"{digest}.jpg"
    if cached.exists() and cached.stat().st_size > 0:
        return cached

    try:
        PHOTO_CACHE_DIR.mkdir(parents=True, exist_ok=True)
        with Image.open(path) as image:
            image = ImageOps.exif_transpose(image)
            image.thumbnail(PHOTO_MAX_PIXELS)
            if image.mode in {"RGBA", "LA"}:
                background = Image.new("RGB", image.size, (255, 255, 255))
                alpha = image.getchannel("A") if "A" in image.getbands() else None
                background.paste(image, mask=alpha)
                image = background
            elif image.mode != "RGB":
                image = image.convert("RGB")
            image.save(cached, format="JPEG", quality=PHOTO_JPEG_QUALITY, optimize=True)
    except Exception as exc:
        logger.warning("Report photo was not compressed and is embedded as-is: {}: {}", path.name, exc)
        return path
    return cached if cached.exists() and cached.stat().st_size > 0 else path


def photo_source(path: Path) -> str | io.BytesIO:
    """The photo to embed, always under a part name with its real extension.

    Photos extracted from workbooks are often stored without an extension.
    python-docx names the image part after the file's extension, so such a
    file would become ``image7.``, which Word rejects.  A stream makes
    python-docx name the part from the detected image format instead.
    """

    source = compressed_photo_path(path)
    if source.suffix:
        return str(source)
    return io.BytesIO(source.read_bytes())


def write_photo_cell(cell, payload: dict[str, Any]) -> None:
    refs = payload.get("photo_refs") or []
    manifest = {
        item.get("photo_id"): item
        for item in (payload.get("photo_manifest") or [])
        if isinstance(item, dict) and item.get("photo_id")
    }
    cell.text = ""
    paragraph = cell.paragraphs[0] if cell.paragraphs else cell.add_paragraph()
    format_photo_cell_paragraph(paragraph, clear=True)
    cell.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.CENTER
    set_cell_margins(cell, top=40, start=40, bottom=40, end=40)
    inserted = False
    for ref in refs[:1]:
        if not can_insert_report_photo():
            paragraph.add_run("图片数量较多，详见原始资料")
            break
        item = manifest.get(ref)
        path = Path(str(item.get("local_path") or "")) if item else None
        if not path or not path.exists():
            continue
        run = paragraph.add_run()
        try:
            width_cm = policy_float("table_policy", "photo_width_cm", PHOTO_INLINE_WIDTH_CM)
            height_cm = policy_float("table_policy", "photo_height_cm", 0)
            cell_width = cell_width_cm(cell)
            if cell_width:
                width_cm = min(width_cm, max(cell_width - 0.2, 0.8))
            run.add_picture(
                photo_source(path),
                **photo_fit_dimensions(path, width_cm, height_cm),
            )
            inserted = True
            mark_report_photo_inserted()
        except Exception:
            continue
    if inserted:
        return
    status = clean_text(payload.get("photo_status") or "")
    if status == "missing_media":
        paragraph.add_run(broken_photo_ref_text())
    else:
        paragraph.add_run(missing_photo_text())


def format_photo_cell_paragraph(paragraph, clear: bool = False) -> None:
    if clear:
        paragraph.clear()
    strip_template_breaks(paragraph)
    remove_paragraph_numbering(paragraph)
    remove_paragraph_tabs(paragraph)
    remove_paragraph_indentation(paragraph)
    try:
        document = paragraph.part.document
        paragraph.style = ensure_preferred_table_paragraph_style(document) or find_preferred_table_paragraph_style(paragraph) or "Normal"
    except Exception:
        try:
            paragraph.style = "Normal"
        except Exception:
            pass
    paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
    pf = paragraph.paragraph_format
    pf.left_indent = None
    pf.right_indent = None
    pf.first_line_indent = None
    pf.space_before = Pt(0)
    pf.space_after = Pt(0)
    pf.line_spacing = 1
    pf.keep_with_next = False
    pf.keep_together = False
    pf.page_break_before = False


def photo_fit_dimensions(path: Path, width_cm: float, height_cm: float) -> dict[str, Any]:
    width_cm = min(max(float(width_cm or PHOTO_INLINE_WIDTH_CM), 0.1), PHOTO_CELL_MAX_WIDTH_CM)
    height_cm = min(max(float(height_cm or width_cm), 0.1), PHOTO_CELL_MAX_HEIGHT_CM)
    if Image is None:
        return {"width": Cm(width_cm)}
    try:
        with Image.open(path) as image:
            image = ImageOps.exif_transpose(image) if ImageOps is not None else image
            pixel_width, pixel_height = image.size
    except Exception:
        return {"width": Cm(width_cm)}
    if pixel_width <= 0 or pixel_height <= 0:
        return {"width": Cm(width_cm)}
    aspect = pixel_width / pixel_height
    box_aspect = width_cm / height_cm
    if aspect >= box_aspect:
        return {"width": Cm(width_cm)}
    return {"height": Cm(height_cm)}


def cell_width_cm(cell) -> float:
    tc_pr = cell._tc.tcPr
    if tc_pr is None:
        return 0.0
    tc_w = tc_pr.find(qn("w:tcW"))
    if tc_w is None:
        return 0.0
    try:
        value = int(tc_w.get(qn("w:w")) or 0)
    except (TypeError, ValueError):
        return 0.0
    if value <= 0:
        return 0.0
    return value / 567.0


def cell_has_drawing(cell) -> bool:
    return bool(cell._tc.xpath(".//w:drawing"))


def set_cell_margins(cell, top: int = 80, start: int = 80, bottom: int = 80, end: int = 80) -> None:
    tc_pr = cell._tc.get_or_add_tcPr()
    tc_mar = tc_pr.find(qn("w:tcMar"))
    if tc_mar is None:
        tc_mar = OxmlElement("w:tcMar")
        tc_pr.append(tc_mar)
    for key, value in {"top": top, "left": start, "bottom": bottom, "right": end}.items():
        node = tc_mar.find(qn(f"w:{key}"))
        if node is None:
            node = OxmlElement(f"w:{key}")
            tc_mar.append(node)
        node.set(qn("w:w"), str(value))
        node.set(qn("w:type"), "dxa")


def shade_cell(cell, fill: str) -> None:
    tc_pr = cell._tc.get_or_add_tcPr()
    shd = tc_pr.find(qn("w:shd"))
    if shd is None:
        shd = OxmlElement("w:shd")
        tc_pr.append(shd)
    shd.set(qn("w:fill"), fill)


def remove_body_tables_after_start(document: Document, start_paragraph_index: int) -> None:
    body = document._body._element
    start_element = document.paragraphs[start_paragraph_index]._element
    start_body_index = list(body).index(start_element)
    for table in list(document.tables):
        if list(body).index(table._element) > start_body_index:
            table._element.getparent().remove(table._element)


def compact_report_flow(document: Document) -> None:
    """Remove pagination leftovers around generated analysis/advice blocks."""
    for paragraph in document.paragraphs:
        text = clean_inline_marks(paragraph.text)
        if not text:
            continue
        if not is_flow_sensitive_paragraph(text):
            continue
        strip_template_breaks(paragraph)
        remove_paragraph_numbering(paragraph)
        remove_paragraph_tabs(paragraph)
        if is_bullet_line(text):
            body = re.sub(r"^[-*•➢]\s*", "", text).strip()
            write_bullet_paragraph(paragraph, body)
            continue
        if is_time_group_heading_line(text):
            write_time_group_heading_paragraph(paragraph, text)
            continue
        if is_exact_label_line(text):
            write_label_paragraph(paragraph, text)
            continue
        pf = paragraph.paragraph_format
        pf.keep_with_next = False
        pf.keep_together = False
        pf.page_break_before = False


def is_flow_sensitive_paragraph(text: str) -> bool:
    return (
        is_exact_label_line(text)
        or is_time_group_heading_line(text)
        or is_inline_analysis_line(text)
        or text.startswith("•")
        or text.startswith("鈥?")
    )


def add_report_content(document: Document, report_text: str, model: dict[str, Any] | None = None) -> None:
    configure_styles(document)
    table_buffer: list[str] = []
    for raw_line in report_text.splitlines():
        line = raw_line.strip()
        if is_table_line(line):
            table_buffer.append(line)
            continue
        if table_buffer:
            write_markdown_table(document, document.add_paragraph(), table_buffer, model)
            table_buffer.clear()
        if not line or is_report_title(line):
            continue
        paragraph = document.add_paragraph()
        write_line_to_paragraph(paragraph, line)
    if table_buffer:
        write_markdown_table(document, document.add_paragraph(), table_buffer, model)


def is_table_line(line: str) -> bool:
    return "|" in line and line.count("|") >= 2


def is_bullet_line(line: str) -> bool:
    return bool(re.match(r"^[-*•➢]\s+", line))


def is_numbered_list_line(line: str) -> bool:
    return bool(re.match(r"^\d+\s*[.．、）)]\s+", clean_inline_marks(line)))


def numbered_list_start(line: str) -> int:
    match = re.match(r"^(\d+)\s*[.．、）)]\s+", clean_inline_marks(line))
    return int(match.group(1)) if match else 1


def clean_numbered_item_text(value: Any) -> str:
    text = clean_inline_marks(value)
    return re.sub(r"^\d+\s*[.．、）)]\s*", "", text).strip()


def is_report_title(line: str) -> bool:
    clean = normalize_heading_title(clean_markdown_heading(line)).removesuffix("（草稿）")
    if clean in {"配电安全专家咨询报告", "配电安全评估报告", "配电系统安全评估报告"}:
        return True
    return bool(re.match(r"^#\s+.+报告(?:（草稿）)?\s*$", str(line).strip()))


def clean_markdown_heading(line: str) -> str:
    return re.sub(r"^#{1,6}\s*", "", line).strip()


def clean_inline_marks(line: Any) -> str:
    if line is None:
        return ""
    return str(line).replace("**", "").replace("__", "").strip()


def clean_bullet_item_text(value: Any) -> str:
    text = clean_inline_marks(value)
    text = re.sub(r"^[-*•➢]\s*", "", text).strip()
    # Only remove a real numbered-list marker.  Requiring whitespace after the
    # delimiter preserves dotted section references such as ``2.2.2.1节`` at
    # the start of a bullet instead of corrupting them to ``2.2.1节``.
    text = re.sub(r"^\d+\s*[.．、）)]\s+", "", text).strip()
    return text


def clean_text(value: Any) -> str:
    text = clean_inline_marks(value)
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def normalize_heading_title(text: str) -> str:
    text = clean_inline_marks(text)
    text = re.sub(r"^#{1,6}\s*", "", text)
    text = re.sub(r"\s+", "", text)
    return re.sub(r"[。．.：:]+", "", text)


def strip_number_prefix(text: str) -> str:
    return re.sub(r"^\d+(?:\.\d+)*\.?\s*", "", text).strip()


def normalize_report_text(report_text: str) -> str:
    """Normalize layout syntax without rewriting approved report prose.

    Manyselves only calls this vendored renderer with ``report_model=None`` and
    already-approved Markdown.  The former V3 hygiene override removed S2/S4
    provenance and whole positive-advice blocks at render time.  That made the
    DOCX disagree with the Chief Editor artifact and correctly tripped the
    protected-prose check.  Evidence cleanup belongs before approval, never in
    the deterministic renderer.  The legacy normalizer also cut the text at
    the first "报告编制说明"/"如有疑问"/"资料缺失…声明" line, which silently
    rendered a shorter DOCX than the delivered Markdown; only model reasoning
    blocks are removed here.
    """

    return re.sub(
        r"<think>.*?</think>", "", report_text or "", flags=re.DOTALL | re.IGNORECASE
    ).strip()

