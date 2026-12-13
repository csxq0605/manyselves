"""Shared Markdown structure used by the DOCX renderer and verifier."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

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
