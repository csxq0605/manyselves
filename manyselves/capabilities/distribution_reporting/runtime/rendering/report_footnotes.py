"""Citation footnotes shared by the delivered Markdown and DOCX."""

from __future__ import annotations

import re

from manyselves.capabilities.distribution_reporting.domain.claim_ledger import ClaimLedger

CITATION_TOKEN = re.compile(r"\[\[CITE:(\d+)\]\]")
FOOTNOTE_REFERENCE = re.compile(r"\[\^(\d+)\]")
_FOOTNOTE_DEFINITION = re.compile(r"^\[\^(\d+)\]:\s*(.*)$")
_CITATION_ONLY_LINE = re.compile(r"^(?:\s*\[\[CITE:\d+\]\])+\s*$")


def citation_footnote_texts(ledger: ClaimLedger) -> dict[int, str]:
    sources = {src.id: src for src in ledger.sources}

    def clean(v: object) -> str:
        return re.sub(r"\s+", " ", str(v or "")).strip()
    return {
        entry.marker: "；".join(f"{s.id} {clean(s.title)}（{clean(s.locator)}）" if (s := sources.get(sid)) else sid for sid in entry.source_ids)
        for entry in ledger.build_citation_plan().entries
    }


def markdown_with_footnotes(markdown: str, footnote_texts: dict[int, str]) -> str:
    if not CITATION_TOKEN.search(markdown):
        return markdown
    lines: list[str] = []
    for line in markdown.splitlines():
        if _CITATION_ONLY_LINE.match(line):
            refs = CITATION_TOKEN.sub(r"[^\1]", line.strip()).replace(" ", "")
            prev = next((i for i in range(len(lines) - 1, -1, -1) if lines[i].strip()), None)
            if prev is not None and not (lines[prev].strip().startswith(("#", "|")) or lines[prev].strip().endswith("|")):
                del lines[prev + 1 :]
                lines[prev] = lines[prev].rstrip() + refs
            else:
                lines.append(refs)
        else:
            lines.append(CITATION_TOKEN.sub(r"[^\1]", line))
    body = "\n".join(lines).rstrip()
    order: dict[int, int] = {}
    for number in FOOTNOTE_REFERENCE.findall(body):
        order.setdefault(int(number), len(order) + 1)
    body = FOOTNOTE_REFERENCE.sub(lambda m: f"[^{order[int(m.group(1))]}]", body)
    defs = [f"[^{pos}]: {footnote_texts.get(marker) or f'来源{marker}'}" for marker, pos in order.items()]
    return body + "\n\n" + "\n".join(defs) + "\n"


def split_footnote_definitions(markdown: str) -> tuple[str, dict[int, str]]:
    body, defs = [], {}
    for line in markdown.splitlines():
        if m := _FOOTNOTE_DEFINITION.match(line.strip()):
            defs[int(m.group(1))] = m.group(2).strip()
        else:
            body.append(line)
    return "\n".join(body).rstrip() + "\n", defs


__all__ = ["CITATION_TOKEN", "FOOTNOTE_REFERENCE", "citation_footnote_texts", "markdown_with_footnotes", "split_footnote_definitions"]
