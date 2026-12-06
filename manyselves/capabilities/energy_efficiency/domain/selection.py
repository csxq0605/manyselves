"""What a person's choice table shares: its sheets and colours, the verifier, and the checked rule conditions.

The diagnosis's choice table (``diagnosis_choice``) builds on these.  A rule
is written by a person and may only read the fields its table names
(``Condition.KINDS``), with the words a text field takes (``Condition.WORDS``).
A rule file is checked when it is loaded: a condition must use an operator
that fits its field and a value of the field's type, so a mistyped rule is
refused instead of quietly matching nothing.  A number the program could not
compute is empty; only ``is_null`` / ``not_null`` match an empty number.
"""

from __future__ import annotations

import zipfile
from pathlib import Path
from typing import Any, ClassVar, Literal

import openpyxl
from pydantic import BaseModel, ConfigDict, field_validator, model_validator

# The sheets of a choice table and their colours: the person's columns, the program's and the model's.
GUIDE_SHEET = "怎么用"
CHOICE_SHEET = "选择表"
RULES_SHEET = "人定规则"
VERIFIER = "核实人"
VERIFIED_ON = "核实日期"
GRAY, BLUE, YELLOW, PINK = "EDEDED", "DCE8F7", "FFF3C4", "F9DEDC"
_NULL_OPS = {"is_null", "not_null"}
_OPS_BY_KIND = {
    "number": {"eq", "ne", "gt", "gte", "lt", "lte", "in", "not_in"} | _NULL_OPS,
    "text": {"eq", "ne", "in", "not_in"} | _NULL_OPS,
    "list": {"contains", "not_contains"},
}


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


class SelectionError(ValueError):
    pass


class Condition(BaseModel):
    """One condition of a rule; a table's rules subclass it with their own fields (``KINDS``) and words (``WORDS``)."""

    model_config = ConfigDict(extra="forbid")
    KINDS: ClassVar[dict[str, str]] = {}
    WORDS: ClassVar[dict[str, set[str]]] = {}

    field: str
    op: Literal[
        "eq", "ne", "gt", "gte", "lt", "lte", "in", "not_in", "contains", "not_contains", "is_null", "not_null"
    ]
    value: Any = None

    @field_validator("field")
    @classmethod
    def program_field(cls, value: str) -> str:
        if value not in cls.KINDS:
            raise ValueError(f"rules may only read program fields; {value!r} is not one of {sorted(cls.KINDS)}")
        return value

    @model_validator(mode="after")
    def fits_field(self) -> Condition:
        kind = self.KINDS[self.field]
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
            if self.field in self.WORDS and value not in self.WORDS[self.field]:
                raise ValueError(f"{self.field} is one of {sorted(self.WORDS[self.field])}; {value!r} is not")
        return self


def holds(condition: Condition, actual: Any) -> bool:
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


def verifier_of(path: Path) -> dict[str, str]:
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


__all__ = [
    "Condition",
    "SelectionError",
    "holds",
    "verifier_of",
]
