from __future__ import annotations

import json
from typing import Any

MAX_REPAIRS = 4


def _previous(text: str, position: int) -> int:

    index = position - 1
    while index >= 0 and text[index].isspace():
        index -= 1
    return index


def _next(text: str, position: int) -> int:
    index = position
    while index < len(text) and text[index].isspace():
        index += 1
    return index


def _repair_once(text: str, error: json.JSONDecodeError) -> tuple[str, str] | None:
    at = _next(text, error.pos)
    if at >= len(text):
        return None
    found = text[at]
    before = _previous(text, at)
    after_comma = before >= 0 and text[before] == ","
    if error.msg.startswith("Expecting property name enclosed in double quotes"):
        if after_comma and found == "}":
            return text[:before] + text[before + 1 :], "comma before }"
        if after_comma and found == ",":
            return text[:at] + text[at + 1 :], "doubled comma"
        if after_comma and found == "{":
            # An object left open before the next one in the list starts.
            return text[:before] + "}" + text[before:], "unclosed object before {"
        return None
    if error.msg.startswith("Expecting value") and after_comma and found in "]}":
        return text[:before] + text[before + 1 :], f"comma before {found}"
    return None


def repair_tool_json(text: str) -> tuple[Any, list[str]] | None:

    repairs: list[str] = []
    for _ in range(MAX_REPAIRS + 1):
        try:
            return json.loads(text, strict=False), repairs
        except json.JSONDecodeError as error:
            repaired = _repair_once(text, error)
            if repaired is None:
                return None
            text, what = repaired
            repairs.append(f"{what} at {error.pos}")
    return None


__all__ = ["repair_tool_json"]
