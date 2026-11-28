"""Decide which events go into the report: a person's marks, then the person's rules; nothing else.

A person decides on events (2026-11-28): one line per event card in the choice
table (选择表.xlsx, sheet 选择表; 取舍: 保留 / 不保留 / 需补资料), with the
reference or the carrier the person picks, a reason and a business priority;
the verifier's name and date are written once, on the first sheet.  Rules
are written by a person in a YAML file and may only read the numbers the
program computed on the carrier row (``scalars``), a few structural fields,
and the model's suggested choice as one value (``suggestion``; never the
model's text) and the block (先看 / 其余).  A rule may take the model's
suggestion (``follow_suggestion``): it is still the person's rule, and the
report says so.  A mark wins over a rule.  The screening and the model's
grading decide nothing: a card that neither a mark nor a rule decided is
unchosen, and the report is not assembled until every card is chosen
(``require_chosen``).

A rule file is checked when it is loaded: a condition must use an operator
that fits its field and a value of the field's type, so a mistyped rule is
refused instead of quietly matching nothing.  A number the program could not
compute is empty; only ``is_null`` / ``not_null`` match an empty number.

A mark is matched to its card by 编号 and 核对码 together: a marks file from
another run, or with lines edited out of place, is refused.
"""

from __future__ import annotations

import zipfile
from pathlib import Path
from typing import Any, Literal

import openpyxl
import pandas as pd
import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

from .cards import FIRST_LOOK, REST
from .choices import CARD_HEADER, CHOICE_SHEET, GUIDE_SHEET, VERIFIED_ON, VERIFIER
from .lenses import LENSES
from .screen import RULES as SCREEN_RULES
from .submissions import SUGGESTIONS
from .workbook import (
    CHOICE_HEADER,
    CODE_HEADER,
    LABEL_DECISIONS,
    LEVEL_HEADER,
    NOTE_HEADER,
    PRIORITY_HEADER,
)

Decision = Literal["keep", "drop", "needs_data", "follow_suggestion"]
NUMBER_FIELDS = {"excess_kwh", "conservative_kwh", "liberal_kwh", "share_of_meter", "meter_kwh", "hours", "money", "overlap_kwh", "data_coverage", "half_ratio", "largest_day_share"}
TEXT_FIELDS = {"lens", "system", "source", "screen", "screen_rule", "suggestion", "block"}
LIST_FIELDS = {"meter_ids"}
STRUCTURAL_FIELDS = TEXT_FIELDS | LIST_FIELDS
RULE_FIELDS = NUMBER_FIELDS | STRUCTURAL_FIELDS
SOURCES = {"program", "rule", "model"}
SCREEN_RESULTS = {"有效", "无效", "待定"}
_NULL_OPS = {"is_null", "not_null"}
_OPS_BY_KIND = {
    "number": {"eq", "ne", "gt", "gte", "lt", "lte", "in", "not_in"} | _NULL_OPS,
    "text": {"eq", "ne", "in", "not_in"} | _NULL_OPS,
    "list": {"contains", "not_contains"},
}


def _kind(field: str) -> str:
    if field in NUMBER_FIELDS:
        return "number"
    return "list" if field in LIST_FIELDS else "text"


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


class SelectionError(ValueError):
    pass


class Condition(BaseModel):
    model_config = ConfigDict(extra="forbid")

    field: str
    op: Literal[
        "eq", "ne", "gt", "gte", "lt", "lte", "in", "not_in", "contains", "not_contains", "is_null", "not_null"
    ]
    value: Any = None

    @field_validator("field")
    @classmethod
    def program_field(cls, value: str) -> str:
        if value not in RULE_FIELDS:
            raise ValueError(
                f"rules may only read program fields; {value!r} is not one of {sorted(RULE_FIELDS)}"
            )
        return value

    @model_validator(mode="after")
    def fits_field(self) -> Condition:
        kind = _kind(self.field)
        if self.op not in _OPS_BY_KIND[kind]:
            raise ValueError(
                f"{self.field} cannot use {self.op}; it takes {sorted(_OPS_BY_KIND[kind])}"
            )
        if self.op in _NULL_OPS:
            if self.value is not None:
                raise ValueError(f"{self.op} takes no value")
            return self
        if kind == "list":
            if not isinstance(self.value, str) or not self.value:
                raise ValueError(f"{self.field} {self.op} needs one meter id")
            return self
        values = self.value if self.op in {"in", "not_in"} else [self.value]
        if self.op in {"in", "not_in"} and (not isinstance(self.value, list) or not self.value):
            raise ValueError(f"{self.op} needs a non-empty list")
        for value in values:
            if kind == "number" and not _is_number(value):
                raise ValueError(f"{self.field} is a number; {value!r} is not")
            if kind == "text" and not isinstance(value, str):
                raise ValueError(f"{self.field} is text; {value!r} is not")
            if self.field == "source" and value not in SOURCES:
                raise ValueError(f"source is one of {sorted(SOURCES)}; {value!r} is not")
            if self.field == "lens" and value not in LENSES:
                raise ValueError(f"lens is one of {sorted(LENSES)}; {value!r} is not")
            if self.field == "screen" and value not in SCREEN_RESULTS:
                raise ValueError(f"screen is one of {sorted(SCREEN_RESULTS)}; {value!r} is not")
            if self.field == "screen_rule" and value not in SCREEN_RULES:
                raise ValueError(f"screen_rule is one of {sorted(SCREEN_RULES)}; {value!r} is not")
            if self.field == "suggestion" and value not in SUGGESTIONS:
                raise ValueError(f"suggestion is one of {sorted(SUGGESTIONS)}; {value!r} is not")
            if self.field == "block" and value not in (FIRST_LOOK, REST):
                raise ValueError(f"block is {FIRST_LOOK} or {REST}; {value!r} is not")
        return self


class Rule(BaseModel):
    model_config = ConfigDict(extra="forbid")

    when: list[Condition] = Field(min_length=1)
    decision: Decision
    note: str = ""


class RuleSet(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rules: list[Rule] = Field(min_length=1)


def load_rules(path: Path) -> RuleSet:
    try:
        data = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
        return RuleSet.model_validate(data)
    except (OSError, yaml.YAMLError, UnicodeDecodeError, ValidationError) as exc:
        raise SelectionError(f"rules file is not valid: {exc}") from exc


def _field_value(entry: dict[str, Any], name: str, rows: dict[str, dict[str, Any]]) -> Any:
    """A field of a card, read on its carrier row where it is the row's."""

    if name == "screen":
        return entry["screen"]["result"]
    if name == "screen_rule":
        return entry["screen"]["rule"]
    if name == "meter_ids":
        return [entry["meter"]]
    if name == "source":
        return rows.get(entry["carrier"], {}).get("source")
    if name in STRUCTURAL_FIELDS:
        return entry.get(name)
    return entry["scalars"].get(name)


def _holds(condition: Condition, actual: Any) -> bool:
    op, expected = condition.op, condition.value
    if op == "is_null":
        return actual is None
    if op == "not_null":
        return actual is not None
    if op == "contains":
        return expected in (actual or [])
    if op == "not_contains":
        return expected not in (actual or [])
    if actual is None:
        return False
    if op == "in":
        return actual in expected
    if op == "not_in":
        return actual not in expected
    if op == "eq":
        return actual == expected
    if op == "ne":
        return actual != expected
    if op == "gt":
        return actual > expected
    if op == "gte":
        return actual >= expected
    if op == "lt":
        return actual < expected
    return actual <= expected


def _verifier(path: Path) -> dict[str, str]:
    """The verifier's name and date, written once in column B beside their labels on the first sheet."""

    try:
        book = openpyxl.load_workbook(path, read_only=True, data_only=True)
    except (OSError, ValueError, KeyError, zipfile.BadZipFile) as exc:
        raise SelectionError(f"marks file cannot be read (save the marked choice table as .xlsx): {exc}") from exc
    found: dict[str, str] = {}
    if GUIDE_SHEET in book.sheetnames:
        for row in book[GUIDE_SHEET].iter_rows(values_only=True):
            label = str(row[0] or "").strip() if row else ""
            if label in (VERIFIER, VERIFIED_ON) and len(row) > 1 and row[1] not in (None, ""):
                found["verifier" if label == VERIFIER else "verified_on"] = str(row[1]).strip()
    book.close()
    return found


def read_marks(path: Path, codes: dict[str, str]) -> dict[str, Any]:
    """Read 编号 / 核对码 / 取舍 / 理由 / 选定参照或载体 / 业务优先级 from the marked choice table (.xlsx) or a .csv with those columns.

    ``codes`` maps each card id of the register to its check code.  Every line that names a card must carry that
    card's code.  Returns ``{"marks": card id → mark, "verifier": …, "verified_on": …}``.
    """

    path = Path(path)
    suffix = path.suffix.casefold()
    if suffix not in {".csv", ".xlsx", ".xlsm"}:
        raise SelectionError(f"marks file must be the choice table's .xlsx or a .csv, not {suffix or 'a file without a suffix'}")
    signed: dict[str, str] = {}
    try:
        if suffix == ".csv":
            frame, first = pd.read_csv(path, dtype=str, encoding="utf-8-sig", keep_default_na=False), 2
        else:
            frame, first = pd.read_excel(path, sheet_name=CHOICE_SHEET, dtype=str).fillna(""), 2
            signed = _verifier(path)
    except UnicodeDecodeError as exc:
        raise SelectionError("marks file is not UTF-8 text; mark the choice table's .xlsx directly, or save the CSV as UTF-8") from exc
    except (OSError, ValueError, KeyError, ImportError, SyntaxError, zipfile.BadZipFile) as exc:
        raise SelectionError(f"marks file cannot be read (save the marked choice table as .xlsx): {exc}") from exc
    frame.columns = [str(column).strip() for column in frame.columns]
    for column in (CARD_HEADER, CODE_HEADER, CHOICE_HEADER):
        if column not in frame.columns:
            raise SelectionError(f"marks file has no column {column}")
    marks: dict[str, dict[str, Any]] = {}
    problems = []
    for position, row in frame.iterrows():
        line = position + first
        card_id = str(row[CARD_HEADER]).strip()
        code = str(row[CODE_HEADER]).strip()
        label = str(row[CHOICE_HEADER]).strip()
        note = str(row.get(NOTE_HEADER, "") or "").strip()
        level = str(row.get(LEVEL_HEADER, "") or "").strip()
        priority = str(row.get(PRIORITY_HEADER, "") or "").strip()
        filled = {"priority": priority} if priority else {}
        if not card_id and not label:
            continue
        if card_id not in codes:
            problems.append(f"第 {line} 行的编号 {card_id!r} 不在选择表里")
            continue
        if code != codes[card_id]:
            problems.append(f"第 {line} 行编号 {card_id} 的核对码是 {code!r}，选择表里这一件是 {codes[card_id]!r}（标记文件可能来自另一次运行，或编号被改过）")
            continue
        if not label:
            if level or filled:
                marks[card_id] = {"decision": None, "note": note, "level": level, **filled}
            continue
        if label not in LABEL_DECISIONS:
            problems.append(f"第 {line} 行的取舍 {label!r} 不是 保留/不保留/需补资料")
            continue
        if card_id in marks and marks[card_id]["decision"] is not None:
            problems.append(f"编号 {card_id} 标了不止一次")
            continue
        marks[card_id] = {"decision": LABEL_DECISIONS[label], "note": note, "level": level, **filled}
    if problems:
        raise SelectionError("marks file has problems: " + "；".join(problems))
    return {"marks": marks, **signed}


def _pick(entry: dict[str, Any], text: str, rows: dict[str, dict[str, Any]]) -> tuple[dict[str, str], str | None]:
    """The carrier and reference a person wrote (a level, a row of the card, or "row：level"), or why it does not read."""

    members = entry["row_ids"]
    row, level = entry["carrier"], text
    for separator in ("：", ":"):
        if separator in text:
            row, level = (part.strip() for part in text.split(separator, 1))
            break
    else:
        if text in members:
            row, level = text, ""
    if row not in members:
        return {}, f"{entry['id']} 选定的载体 {row!r} 不是这一件的行（{members}），按模型建议的载体和默认参照写"
    labels = [item["label"] for item in rows[row]["levels"]]
    if level and level not in labels:
        return {}, f"{entry['id']} 选定的参照 {level!r} 不在 {row} 的参照档 {labels} 里，按默认参照写"
    picked = {"carrier": row} if row != entry["carrier"] else {}
    if level:
        picked["level"] = level
    return picked, None


def select(register: dict[str, Any], marks: dict[str, Any] | None, rules: RuleSet | None) -> dict[str, Any]:
    rows = {item["id"]: item for item in register["items"]}
    decisions = []
    warnings: list[str] = []
    unchosen: list[str] = []
    by_card = (marks or {}).get("marks", {})
    for entry in register["events"]:
        decision: dict[str, Any] = {"card_id": entry["id"], "decision": "unselected", "by": None, "note": ""}
        mark = by_card.get(entry["id"])
        if mark is not None and mark.get("priority"):
            decision["priority"] = mark["priority"]
        if mark is not None and mark.get("level"):
            picked, problem = _pick(entry, mark["level"], rows)
            decision.update(picked)
            if problem:
                warnings.append(problem)
        if mark is not None and mark["decision"] is not None:
            decision.update({"decision": mark["decision"], "by": "person", "note": mark["note"]})
        elif rules is not None:
            for number, rule in enumerate(rules.rules, start=1):
                if not all(_holds(condition, _field_value(entry, condition.field, rows)) for condition in rule.when):
                    continue
                if rule.decision == "follow_suggestion":
                    if not entry.get("suggestion"):
                        warnings.append(f"规则 {number} 要采纳模型建议，{entry['id']} 没有模型建议，不按这条定")
                        continue
                    decision.update({"decision": entry["suggestion"], "by": f"rule {number}", "note": rule.note, "followed_suggestion": True})
                else:
                    decision.update({"decision": rule.decision, "by": f"rule {number}", "note": rule.note})
                break
        if decision["decision"] == "unselected":
            unchosen.append(entry["id"])
        decisions.append(decision)
    counts: dict[str, int] = {"keep": 0, "drop": 0, "needs_data": 0, "unselected": 0}
    for decision in decisions:
        counts[decision["decision"]] += 1
    warnings += _unmatched_values(register, rules)
    if marks is not None and not any(mark["decision"] for mark in by_card.values()):
        warnings.insert(0, "标记文件里没有一件填了取舍，只按规则文件处理")
    return {
        "source_run_id": register["run_id"],
        "decisions": decisions,
        "counts": counts,
        "unchosen": unchosen,
        "warnings": warnings,
        "verifier": (marks or {}).get("verifier", ""),
        "verified_on": (marks or {}).get("verified_on", ""),
    }


def require_chosen(selection: dict[str, Any]) -> None:
    """Refuse to assemble the report while a card has no person's choice (no mark, no rule)."""

    unchosen = selection.get("unchosen") or []
    if unchosen:
        shown = "、".join(unchosen[:10]) + ("…" if len(unchosen) > 10 else "")
        raise SelectionError(
            f"还有 {len(unchosen)} 件没有人选（{shown}）：正式报告要在人选完以后由程序组装。"
            "在选择表（选择表.xlsx 的“选择表”页）的“取舍”栏填 保留、不保留或需补资料，或在规则文件里写规则覆盖它们，再出报告；人选之前只有选择表和证据卡"
        )


def _unmatched_values(register: dict[str, Any], rules: RuleSet | None) -> list[str]:
    """Rule values naming a meter or system that no item of this register has.

    A rules file may be kept for several sites, so this is said, not refused.
    """

    if rules is None:
        return []
    seen = {
        "system": {entry.get("system") for entry in register["events"]},
        "meter_ids": {entry["meter"] for entry in register["events"]},
    }
    warnings = []
    for number, rule in enumerate(rules.rules, start=1):
        for condition in rule.when:
            if condition.field not in seen or condition.value is None:
                continue
            values = condition.value if isinstance(condition.value, list) else [condition.value]
            missing = [value for value in values if value not in seen[condition.field]]
            if missing:
                warnings.append(f"规则 {number} 的 {condition.field} 写了 {missing}，这份选择表里没有这样的件")
    return warnings


__all__ = ["RuleSet", "SelectionError", "load_rules", "read_marks", "require_chosen", "select"]
