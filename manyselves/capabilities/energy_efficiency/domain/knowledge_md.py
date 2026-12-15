from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field

from .diagnosis_assume import knowledge

NOTE = "知识库仅为参考底线，不完整；若现场数据或物理机理超出知识库范围，请按证据自主判断。"


class KnowledgeLookup(BaseModel):
    mode: Literal["toc", "search", "section"] = "search"
    query: str = Field(default="", description="search: 关键词；section: 章节标题（前缀匹配）；toc: 留空")


def _parse_md(path: Path) -> list[tuple[int, str, str]]:
    text = path.read_text(encoding="utf-8-sig")
    headings = list(re.finditer(r"^(#{1,6})[ \t]+(.+)$", text, re.MULTILINE))
    sections = []
    intro = text[:headings[0].start()].strip() if headings else text.strip()
    if intro:
        sections.append((0, path.stem, intro))
    for i, heading in enumerate(headings):
        end = headings[i + 1].start() if i + 1 < len(headings) else len(text)
        sections.append((len(heading[1]), heading[2].strip(), text[heading.end():end].strip()))
    return sections


def _terms(query: str) -> list[str]:
    return [t for t in re.split(r"[，, ]+", query.lower()) if t]


def _yaml_lookup(request: KnowledgeLookup) -> dict[str, Any]:
    entries = knowledge()
    if request.mode == "toc":
        return {"mode": "toc", "entries": [{"id": e["id"], "topic": e["topic"]} for e in entries]}
    terms = _terms(request.query)
    if request.mode == "section":
        q = request.query.lower()
        matches = [e for e in entries if q in e["id"].lower() or q in e["topic"].lower()]
        if matches:
            return {"mode": "section", "entries": matches[:5]}
        return {"mode": "section", "error": f"没有找到 {request.query!r}"}
    results = [e for e in entries if terms and any(t in (e["topic"] + " " + e["text"]).lower() for t in terms)]
    return {"mode": "search", "query": request.query, "results": results[:10]}


def lookup_knowledge(
    request: KnowledgeLookup,
    project_root: Path | None = None,
    global_root: Path | None = None,
    *,
    max_chars: int = 6000,
) -> dict[str, Any]:
    files = []
    for root in (project_root, global_root):
        if root is None:
            continue
        root = Path(root).resolve()
        files.extend(path for path in sorted(root.rglob("*.md"))
                     if path.is_file() and path.resolve().is_relative_to(root))
    if not files:
        return {**_yaml_lookup(request), "note": NOTE}

    response = {"mode": request.mode, "note": NOTE}
    entries = []
    terms = _terms(request.query)
    query = request.query.strip().lower()
    for md in dict.fromkeys(files):
        try:
            sections = _parse_md(md)
        except (OSError, UnicodeError):
            response.setdefault("unreadable", []).append(md.name)
            continue
        for level, heading, body in sections:
            if request.mode == "toc":
                entries.append({"file": md.name, "level": level, "heading": heading})
            elif request.mode == "section":
                if query in heading.lower():
                    marker = "…（已截断）"
                    if len(body) > max_chars:
                        body = body[:max(0, max_chars - len(marker))] + marker[:max_chars]
                    return {**response, "file": md.name, "heading": heading, "body": body}
            else:
                combined = (heading + " " + body).lower()
                if any(term in combined for term in terms):
                    entries.append({"file": md.name, "heading": heading, "excerpt": body[:300]})
                    if len(entries) == 10:
                        return {**response, "query": request.query, "results": entries}
    if request.mode == "toc":
        return {**response, "entries": entries}
    if request.mode == "section":
        return {**response, "error": f"没有找到标题包含 {request.query!r} 的章节"}
    return {**response, "query": request.query, "results": entries}
