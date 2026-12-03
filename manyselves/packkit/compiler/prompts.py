"""Prompt files -> task objective and constraints, rules expanded and checked.

A prompt file::

    ---
    description: one line            (optional)
    ---
    # 目标
    The objective, one or more paragraphs.

    # 要求
    - one constraint per list item; a rule this sentence is checked by is
      named at its end: 〔DX-CLUE〕
    {{rules}}

``{{rules}}`` expands to one constraint per rule of the step; without it the
rules come after the last constraint.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

import yaml

from ..errors import PackDefinitionError, Site
from ..rules import RULE_ID, Rule, rules_text

RULE_REF = re.compile(r"〔([^〕]+)〕")
PROGRAM_SAYS = re.compile(r"程序(会|按|查)|退回")
PLACEHOLDER = "{{rules}}"


@dataclass(frozen=True)
class Prompt:
    description: str | None
    objective: str
    constraints: list[str]


def _frontmatter(text: str) -> tuple[dict, str, int]:
    lines = text.splitlines()
    if lines and lines[0].strip() == "---":
        for index, line in enumerate(lines[1:], start=1):
            if line.strip() == "---":
                data = yaml.safe_load("\n".join(lines[1:index])) or {}
                return (data if isinstance(data, dict) else {}), "\n".join(lines[index + 1 :]), index + 1
    return {}, text, 0


_WIDE = re.compile(r"[\u2e80-\u9fff\u3000-\u303f\uff00-\uffef]")


def _joined(first: str, rest: str) -> str:
    """A list item continued on the next line: Chinese runs on, other text takes a space."""

    if _WIDE.match(first[-1:]) or _WIDE.match(rest[:1]):
        return first + rest
    return f"{first} {rest}"


def read_prompt(path: Path, rules: tuple[Rule, ...], *, owner: str, site: Site) -> Prompt:
    if not path.is_file():
        raise PackDefinitionError("PK019", f"{owner} 的提示词文件不存在：{path.name}", site,
                                  "在包的 prompts/ 下写这个文件，至少要有 # 目标。")
    data, body, offset = _frontmatter(path.read_text(encoding="utf-8"))
    sections: dict[str, list[tuple[int, str]]] = {}
    current: str | None = None
    for number, line in enumerate(body.splitlines(), start=offset + 1):
        heading = re.match(r"^#\s+(.+?)\s*$", line)
        if heading:
            current = heading.group(1)
            sections.setdefault(current, [])
            continue
        if current is not None:
            sections[current].append((number, line))
        elif line.strip() == PLACEHOLDER:
            sections.setdefault("要求", []).append((number, line))
    if "目标" not in sections or not "".join(line for _n, line in sections["目标"]).strip():
        raise PackDefinitionError("PK019", f"{owner} 的提示词没有 # 目标", Site(str(path), 1))
    objective = "\n".join(line for _n, line in sections["目标"]).strip()
    allowed = {item.id for item in rules}
    for number, line in sections["目标"]:
        _check_refs(line, allowed, Site(str(path), number), owner, rules)
    items: list[tuple[int, str]] = []
    for number, line in sections.get("要求", []):
        if line.strip() == PLACEHOLDER:
            items.append((number, PLACEHOLDER))
        elif re.match(r"^\s*[-*]\s+", line):
            items.append((number, re.sub(r"^\s*[-*]\s+", "", line).strip()))
        elif line.strip() and items and items[-1][1] != PLACEHOLDER:
            items[-1] = (items[-1][0], _joined(items[-1][1], line.strip()))
    constraints: list[str] = []
    placed = False
    for number, text in items:
        if text == PLACEHOLDER:
            constraints.extend(rules_text(rules))
            placed = True
            continue
        refs = _check_refs(text, allowed, Site(str(path), number), owner, rules)
        if PROGRAM_SAYS.search(text) and not refs:
            raise PackDefinitionError(
                "PK009", "这一条说“程序会… / 退回”，但没有写由哪条规则执行。", Site(str(path), number),
                "在句末写〔规则编号〕；如果这句话已经没有规则在执行，就删掉“程序会…”。"
                + (f"本步骤的规则：{'、'.join(sorted(allowed))}" if allowed else "本步骤没有规则。"),
            )
        constraints.append(text)
    if not placed:
        constraints.extend(rules_text(rules))
    description = data.get("description")
    return Prompt(str(description).strip() if description else None, objective, constraints)


def _check_refs(text: str, allowed: set[str], site: Site, owner: str, rules: tuple[Rule, ...]) -> list[str]:
    refs = [ref for ref in RULE_REF.findall(text) if RULE_ID.match(ref)]
    for ref in refs:
        if ref not in allowed:
            raise PackDefinitionError(
                "PK008", f"提示词里的〔{ref}〕不是 {owner} 的规则", site,
                f"本步骤的规则：{'、'.join(sorted(allowed)) or '（没有）'}；要么在 rules= 里加上它，要么改掉编号。",
            )
    return refs


__all__ = ["Prompt", "read_prompt"]
