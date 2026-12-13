"""Single post-render validator for approved Markdown DOCX artifacts."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Iterator

from docx import Document
from docx.document import Document as DocumentObject
from docx.oxml.table import CT_Tbl
from docx.oxml.text.paragraph import CT_P
from docx.table import Table
from docx.text.paragraph import Paragraph

from .markdown_content import (
    UNRESOLVED_TOKEN_RE,
    markdown_content_expectations,
    semantic_content_text,
)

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
