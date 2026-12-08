"""Lists and objects sent as their JSON text, read back where the contract says so.

A model given a tool that declares only "an object" sometimes fills a list
field with the list's JSON text (``"items": "[{...}]"``) instead of the list
itself, and sends it the same way again when corrected.  The contract says
what each position holds, so a string is read as JSON when, and only when,
that is certain from the schema alone:

- the schema at that position does not allow a string, and does allow an
  array or an object (``$ref`` and ``Optional`` are followed; a position whose
  type the schema leaves open, such as ``Any``, is not touched);
- the text parses as JSON, and gives a list where an array is allowed or an
  object where an object is allowed.

Anything else stays as submitted and is reported by validation as before.
Positions are followed through declared properties, map values and list
items, so items that are each sent as text, inside a list sent as text, are
read back too.  The parsed value still goes through the whole contract.

Text that does not read as JSON (cut off at the output limit, a bracket of
the wrong kind, an expression written into it) is described by
``unread_json_text`` instead: where reading stopped and why, and, for a list,
the items read whole before that point and the ids of the items begun after
it.  Nothing in it is repaired or guessed: the items before the break are
JSON as written, and the rest is asked for again.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any

from .relocation import _resolve

_MAX_DEPTH = 32
_KIND = {list: "array", dict: "object"}


def _types(schema: Any, root: dict[str, Any], depth: int = 0) -> set[str] | None:
    """The JSON types a position allows, or None when the schema leaves it open."""

    schema = _resolve(schema, root) if isinstance(schema, dict) else None
    if not isinstance(schema, dict) or depth > _MAX_DEPTH:
        return None
    declared = schema.get("type")
    if isinstance(declared, str):
        return {declared}
    if isinstance(declared, list) and declared and all(isinstance(t, str) for t in declared):
        return set(declared)
    for key in ("anyOf", "oneOf"):
        branches = schema.get(key)
        if isinstance(branches, list) and branches:
            found: set[str] = set()
            for branch in branches:
                allowed = _types(branch, root, depth + 1)
                if allowed is None:
                    return None
                found |= allowed
            return found
    return None


def _follow(schema: Any, root: dict[str, Any], kind: str, depth: int) -> dict[str, Any] | None:
    """The one schema a value of JSON type ``kind`` is checked against here."""

    schema = _resolve(schema, root) if isinstance(schema, dict) else None
    if not isinstance(schema, dict) or depth > _MAX_DEPTH:
        return None
    for key in ("anyOf", "oneOf"):
        branches = schema.get(key)
        if isinstance(branches, list) and branches:
            fitting = [
                b for b in branches if kind in (_types(b, root, depth + 1) or set())
            ]
            if len(fitting) != 1:
                return None
            return _follow(fitting[0], root, kind, depth + 1)
    allowed = _types(schema, root, depth)
    if allowed is not None and kind not in allowed:
        return None
    return schema


def _parsed(text: str, allowed: set[str]) -> Any:
    """The JSON value of ``text`` when it is a list or object the position allows."""

    stripped = text.strip()
    if stripped[:1] not in ("[", "{"):
        return None
    try:
        value = json.loads(stripped, strict=False)
    except (ValueError, RecursionError):
        return None
    return value if _KIND.get(type(value)) in allowed else None


def _label(path: tuple[Any, ...]) -> str:
    parts: list[str] = []
    for part in path:
        parts.append(f"[{part}]" if isinstance(part, int) else ("." if parts else "") + part)
    return "".join(parts) or "(根)"


def _walk(
    value: Any,
    schema: Any,
    root: dict[str, Any],
    path: tuple[Any, ...],
    read: list[str],
    depth: int,
) -> Any:
    if depth > _MAX_DEPTH:
        return value
    if isinstance(value, str):
        allowed = _types(schema, root)
        if not allowed or "string" in allowed or not allowed & {"array", "object"}:
            return value
        parsed = _parsed(value, allowed)
        if parsed is None:
            return value
        read.append(_label(path))
        value = parsed
    if isinstance(value, dict):
        followed = _follow(schema, root, "object", depth)
        if followed is None:
            return value
        declared = followed.get("properties")
        declared = declared if isinstance(declared, dict) else {}
        extra = followed.get("additionalProperties")
        result: dict[str, Any] = {}
        for key, item in value.items():
            sub = declared.get(key) if key in declared else extra
            result[key] = (
                _walk(item, sub, root, (*path, key), read, depth + 1)
                if isinstance(sub, dict) else item
            )
        return result
    if isinstance(value, list):
        followed = _follow(schema, root, "array", depth)
        if followed is None:
            return value
        prefix = followed.get("prefixItems")
        items = followed.get("items")
        out: list[Any] = []
        for index, item in enumerate(value):
            if isinstance(prefix, list) and index < len(prefix):
                sub = prefix[index]
            else:
                sub = items
            out.append(
                _walk(item, sub, root, (*path, index), read, depth + 1)
                if isinstance(sub, dict) else item
            )
        return out
    return value


def read_json_text(value: Any, schema: dict[str, Any]) -> tuple[Any, list[str]]:
    """The value with lists and objects sent as JSON text read back, and where.

    Each entry of the second element is the location of one string that was
    read back.  The value itself is returned, not a copy, when there is none.
    """

    read: list[str] = []
    result = _walk(value, schema, schema, (), read, 0)
    return (result, read) if read else (value, [])


@dataclass(frozen=True)
class UnreadText:
    """A list or object sent as JSON text that does not read, and what of it does.

    ``at`` is where reading stopped, in characters from the start of the
    stripped text; ``cut`` says the text ends there before it is closed (the
    output was most likely cut off).  For a list, ``items`` are the items read
    whole before the break, and ``rest_ids`` the ids of the items begun at or
    after it, in order: ``None`` when ids cannot be told apart from the text
    (the items declare no ``id``, or something inside them does too).  For an
    object both are ``None``.
    """

    length: int
    at: int
    reason: str
    cut: bool
    around: str
    items: list[Any] | None = None
    rest_ids: list[str] | None = None

    @property
    def kept_ids(self) -> list[str]:
        return [item["id"] for item in self.items or [] if _has_id(item)]


_ID = re.compile(r'"id"\s*:\s*"((?:[^"\\\n]|\\.){1,120})"')
_REASONS = {
    "Expecting ',' delimiter": "这里应当是逗号或收口的括号",
    "Expecting ':' delimiter": "这里应当是冒号",
    "Expecting value": "这里应当是一个值",
    "Expecting property name enclosed in double quotes": "这里应当是带双引号的键名",
    "Extra data": "前面已经收口，后面还有文字",
    "Invalid control character at": "这里有不能出现在字符串里的控制字符",
    "Invalid \\escape": "这里的反斜杠转义不对",
    "Unterminated": "文字到这里就结束了，还没有收口",
}


def _has_id(item: Any) -> bool:
    return isinstance(item, dict) and isinstance(item.get("id"), str)


def _reason(message: str) -> str:
    for start, said in _REASONS.items():
        if message.startswith(start):
            return f"{said}（{message.split(':')[0]}）"
    return message


def _wrong_closer(text: str, at: int) -> str | None:
    """Said when reading stopped at a closing bracket of the other kind than the one open."""

    if at >= len(text) or text[at] not in "]}":
        return None
    stack: list[str] = []
    in_string = escaped = False
    for ch in text[:at]:
        if in_string:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_string = False
        elif ch == '"':
            in_string = True
        elif ch in "[{":
            stack.append(ch)
        elif ch in "]}" and stack:
            stack.pop()
    if not stack:
        return None
    expected = "]" if stack[-1] == "[" else "}"
    if expected == text[at]:
        return None
    return f"这里该用 {expected} 收口（前面开着的是 {stack[-1]}），写成了 {text[at]}"


def _skip(text: str, index: int) -> int:
    while index < len(text) and text[index].isspace():
        index += 1
    return index


def _around(text: str, at: int) -> str:
    return text[max(0, at - 80):at] + "⟦此处⟧" + text[at:at + 80]


def _ids_tell_items(item: Any, root: dict[str, Any]) -> bool:
    """Whether every ``"id"`` key in a list's text is an item's own id.

    True when the item schema declares ``id`` and nothing inside an item can
    hold a key of that name.
    """

    item = _resolve(item, root) if isinstance(item, dict) else None
    if not isinstance(item, dict) or "id" not in (item.get("properties") or {}):
        return False
    seen: set[int] = set()

    def inside(schema: Any, depth: int) -> bool:
        schema = _resolve(schema, root) if isinstance(schema, dict) else None
        if not isinstance(schema, dict) or id(schema) in seen or depth > _MAX_DEPTH:
            return False
        seen.add(id(schema))
        properties = schema.get("properties") or {}
        if depth and "id" in properties:
            return True
        extra = schema.get("additionalProperties")
        if isinstance(extra, dict) and not properties and _types(extra, root) is None:
            return True  # a free-form map could hold one
        subs = [*properties.values(), schema.get("items"), extra, *(schema.get("prefixItems") or [])]
        for key in ("anyOf", "oneOf", "allOf"):
            subs.extend(schema.get(key) or [])
        return any(inside(sub, depth + 1) for sub in subs if isinstance(sub, dict))

    return not inside(item, 0)


def _unread_list(text: str, item: Any, root: dict[str, Any]) -> UnreadText:
    decoder = json.JSONDecoder(strict=False)
    items: list[Any] = []
    index = _skip(text, 1)
    start = index
    message = "Expecting value"
    while True:
        start = index
        if index >= len(text):
            message = "Unterminated list"
            break
        if text[index] == "]":
            message = "Extra data"
            index = _skip(text, index + 1)
            start = index
            break
        try:
            value, index = decoder.raw_decode(text, index)
        except json.JSONDecodeError as exc:
            message, index = exc.msg, exc.pos
            break
        except RecursionError:
            message = "nested too deeply"
            break
        items.append(value)
        index = _skip(text, index)
        if index < len(text) and text[index] == ",":
            index = _skip(text, index + 1)
            continue
        if index < len(text) and text[index] == "]":
            continue
        message = "Expecting ',' delimiter"
        start = index
        break
    cut = message.startswith("Unterminated") or _skip(text, index) >= len(text)
    at = len(text) if cut else index
    reason = (None if cut else _wrong_closer(text, at)) or _reason(message)
    rest_ids: list[str] | None = None
    if _ids_tell_items(item, root):
        kept = {value["id"] for value in items if _has_id(value)}
        rest_ids = []
        for found in _ID.finditer(text, start):
            name = found.group(1)
            if name not in kept and name not in rest_ids:
                rest_ids.append(name)
    return UnreadText(
        length=len(text), at=at, reason=reason, cut=cut,
        around=_around(text, at), items=items, rest_ids=rest_ids,
    )


def _unread_object(text: str) -> UnreadText:
    try:
        json.loads(text, strict=False)
        message, at = "Expecting value", 0
    except json.JSONDecodeError as exc:
        message, at = exc.msg, exc.pos
    except RecursionError:
        message, at = "nested too deeply", 0
    cut = message.startswith("Unterminated") or _skip(text, at) >= len(text)
    at = len(text) if cut else at
    reason = (None if cut else _wrong_closer(text, at)) or _reason(message)
    return UnreadText(length=len(text), at=at, reason=reason, cut=cut, around=_around(text, at))


def unread_json_text(submission: Any, schema: dict[str, Any]) -> dict[str, UnreadText]:
    """The top-level fields sent as JSON text that does not read, by field.

    Only a field whose schema does not allow a string, and does allow a list
    or an object, is looked at, and only text that starts as one.  Text that
    reads is ``read_json_text``'s, and is not here.
    """

    if not isinstance(submission, dict):
        return {}
    top = _resolve(schema, schema)
    declared = top.get("properties") if isinstance(top.get("properties"), dict) else {}
    found: dict[str, UnreadText] = {}
    for field, value in submission.items():
        if not isinstance(value, str) or field not in declared:
            continue
        allowed = _types(declared[field], schema)
        if not allowed or "string" in allowed or not allowed & {"array", "object"}:
            continue
        text = value.strip()
        if text[:1] not in ("[", "{") or _parsed(text, allowed) is not None:
            continue
        listed = _follow(declared[field], schema, "array", 0) if text[0] == "[" else None
        found[field] = (
            _unread_list(text, listed.get("items"), schema)
            if listed is not None
            else _unread_object(text)
        )
    return found


__all__ = ["UnreadText", "read_json_text", "unread_json_text"]
