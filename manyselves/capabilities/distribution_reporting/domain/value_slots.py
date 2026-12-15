from __future__ import annotations

import re
from collections.abc import Iterable, Mapping, Sequence
from typing import Any

from manyselves.kits.grounding import format_value
from manyselves.kits.grounding import strip_slots as _strip_slots

VARIANTS = ("OK", "NG", "对象", "取值")
# Any suffix after the colon is recognised, so a slot written in a form the
# program does not know (〔V-0089:对象名〕) is still a slot: it is
# filled, checked and reported, never left raw in the report.
SLOT = re.compile(r"〔([VKS]-\d{4,})(?:[:：]([^〔〕\n]{1,80}))?〕")
_ID = r"[VKS]-\d{4,}"
COUNT = re.compile(rf"〔#[:：]({_ID}(?:\s*[,，、]\s*{_ID})*)〕")

_STATUS_TAIL = re.compile(r"(?:合格|正常|异常|(?<![A-Za-z])(?:OK|NG))\s*$")
_COUNTER_NOUNS = "个台条处项套份次组座面只件路点"


def _is_k_count_slot(slot: Mapping[str, Any]) -> bool:
    value = slot.get("value")
    return (not slot.get("unit") and str(slot.get("label", "")).endswith("_count")
            and type(value) in (int, float) and value % 1 == 0)


def _count_ids(match: re.Match[str]) -> list[str]:
    return re.findall(_ID, match.group(1))


def _format_count(number: str, before: str, after: str) -> str:
    """Set off a bare count after a status, omitting a count already stated in this clause."""
    tail = after.lstrip()
    if tail and tail[0] in _COUNTER_NOUNS + "%％倍":
        return number
    if not _STATUS_TAIL.search(before):
        return number
    clause = re.split(r"[，。；：、,;:\n]", before)[-1]
    if re.search(rf"(?<![A-Za-z\d.]){re.escape(number)}\s*[{_COUNTER_NOUNS}]", clause):
        return ""
    return f"（{number}项）"


def strip_slots(text: str) -> str:
    return _strip_slots(text, COUNT, SLOT)


EMPTY = "无"
UNRESOLVED = "（数值待核）"


def slot_table(items: Sequence[Any], calculations: Sequence[Any], lists: Mapping[str, Mapping[str, Any]]) -> dict[str, dict[str, Any]]:
    slots: dict[str, dict[str, Any]] = {}
    seen: dict[tuple[Any, ...], str] = {}

    def add_value(item: Any, quantity: str, label: str, value: float, unit: str) -> None:
        source = item.source
        key = (source.file_id, source.sheet, source.cell, quantity)
        if key in seen:
            slots[seen[key]]["evidence_ids"].append(item.id)
            return
        slot_id = f"V-{len(seen) + 1:04d}"
        seen[key] = slot_id
        slots[slot_id] = {"text": format_value(value, unit), "subject": item.subject, "label": label, "value": float(value), "unit": unit or "", "evidence_ids": [item.id]}

    for item in items:
        declared = False
        for measurement in item.measurements:
            if measurement.value is None:
                continue
            add_value(item, measurement.quantity, measurement.label or measurement.quantity, float(measurement.value), measurement.unit)
            declared = declared or (isinstance(item.value, (int, float)) and float(measurement.value) == float(item.value) and measurement.unit == item.unit)
        if not declared and isinstance(item.value, (int, float)) and not isinstance(item.value, bool) and item.unit:
            add_value(item, "value", item.checkpoint_field or item.fact.split("=", 1)[0], float(item.value), item.unit)
    for calc in calculations:
        slots[calc.id] = {
            "text": format_value(calc.value, calc.unit),
            "subject": calc.subject,
            "label": calc.quantity,
            "value": float(calc.value),
            "unit": calc.unit or "",
            "evidence_ids": list(calc.evidence_ids),
            # The operands, so a ratio or difference is read with its objects.
            **({"formula": calc.formula} if re.search(r"\d", calc.formula or "") else {}),
        }
    for list_id, spec in lists.items():
        if spec.get("kind") == "numeric":
            entries = spec.get("entries") or []
            text = "、".join(f"{entry['subject']} {format_value(entry['value'], spec.get('unit') or '')}" for entry in entries)
            distinct = sorted({float(entry["value"]) for entry in entries})
            slots[list_id] = {"text": text, "label": spec.get("name", ""), "evidence_ids": list(spec.get("evidence_ids") or ()), "取值": "、".join(format_value(v, spec.get("unit") or "") for v in distinct)}
        else:
            status = spec.get("status") or {}
            slots[list_id] = {
                "text": "；".join(f"{key} {'、'.join(subjects)}" for key, subjects in status.items() if subjects),
                "label": spec.get("name", ""),
                "evidence_ids": list(spec.get("evidence_ids") or ()),
                **{key: "、".join(subjects) or EMPTY for key, subjects in status.items()},
            }
    return slots


def slot_lines(slot_ids: Iterable[str], slots: Mapping[str, Mapping[str, Any]]) -> dict[str, str]:
    shown: dict[str, str] = {}
    for slot_id in dict.fromkeys(slot_ids):
        slot = slots.get(slot_id)
        if slot is None:
            continue
        subject = f"{slot['subject']}｜" if slot.get("subject") else ""
        formula = f"（{slot['formula']}）" if slot.get("formula") else ""
        shown[f"〔{slot_id}〕"] = f"{subject}{slot.get('label', '')}={slot['text']}{formula}"
    return shown


def slots_for_evidence(evidence_ids: Iterable[str], slots: Mapping[str, Mapping[str, Any]]) -> list[str]:
    wanted = set(evidence_ids)
    return [slot_id for slot_id, slot in slots.items() if wanted & set(slot.get("evidence_ids") or ())]


def _plain_name(text: str) -> str:
    return re.sub(r"\s+", "", str(text))


def names_own_object(slot: Mapping[str, Any], variant: str) -> bool:
    subject = slot.get("subject")
    if not subject or not variant.strip():
        return False
    parts = {_plain_name(part) for part in str(subject).split("/") if part.strip()}
    wanted = [_plain_name(part) for part in variant.split("/") if part.strip()]
    return _plain_name(variant) == _plain_name(subject) or (bool(wanted) and all(part in parts for part in wanted))


def variant_kind(slot: Mapping[str, Any], variant: str | None) -> str | None:
    if not variant:
        return ""
    if variant in VARIANTS:
        return variant
    if names_own_object(slot, variant):
        return "对象"
    return None


def _variant(slot: Mapping[str, Any], variant: str) -> str | None:
    kind = variant_kind(slot, variant)
    if kind == "对象":
        # A space keeps a cabinet number and its value apart ("D1701 186A").
        return f"{slot['subject']} {slot['text']}" if slot.get("subject") else None
    if kind is None:
        return None
    found = slot.get(kind)
    return None if found is None else str(found)


# A list slot written straight after a count ("共25项〔S-0001〕",
# "共〔K-0012〕项〔S-0001〕") is set off in brackets; elsewhere ("各柜〔S-…〕")
# it stands as written.
_SEPARATED = set("，。；：、,.;:（(【[“\"'「 \n\t|")


def _status_groups(slot: Mapping[str, Any]) -> list[tuple[str, str]]:
    return [(key, slot[key]) for key in slot if key not in {"text", "label", "evidence_ids", "取值", "subject", "unit", "value"} and isinstance(slot[key], str) and slot[key] and slot[key] != EMPTY]


def _list_text(slot: Mapping[str, Any], before: str = "") -> str:
    groups = _status_groups(slot)
    if not groups:
        return str(slot["text"])
    if len(groups) == 1:
        return groups[0][1]
    lead = before.rstrip(" ：:（(")
    named = [key for key, _objects in groups if lead.endswith(key)]
    if named:
        return str(slot[max(named, key=len)])
    return "；".join(f"{key}：{objects}" for key, objects in groups)


def fill_slots(text: str, slots: Mapping[str, Mapping[str, Any]], *, unresolved: str | None = None) -> str:
    out: list[str] = []

    def value(match: re.Match[str]) -> str:
        slot = slots.get(match.group(1))
        if slot is None:
            return match.group(0) if unresolved is None else unresolved
        if match.group(2):
            filled = _variant(slot, match.group(2))
            if filled is None:
                return match.group(0) if unresolved is None else str(slot["text"])
            subject = slot.get("subject")
            if subject and variant_kind(slot, match.group(2)) == "对象":
                prefix = "".join(out)
                name = _plain_name(subject)
                label = _plain_name(slot.get("label") or "")
                # Only the slot's own field label may intervene. An earlier
                # mention can belong to a comparison with a different object.
                clause = _plain_name(re.split(r"[，。；：、,;:\n|]", prefix)[-1])
                if name and (_plain_name(prefix).endswith(name) or (label and clause == name + label)):
                    return ("" if prefix[-1:].isspace() else " ") + str(slot["text"])
            return filled
        if match.group(1).startswith("S-"):
            listed = _list_text(slot, text[: match.start()])
            clause = text[: match.start()]
            for n in range(len(clause) - 1, -1, -1):
                if clause[n] in _SEPARATED:
                    clause = clause[n + 1 :]
                    break
            return f"（{listed}）" if re.search(r"[0-9〕]", clause) else listed
        return str(slot["text"])

    def count(match: re.Match[str]) -> str:
        ids = _count_ids(match)
        if any(slot_id not in slots for slot_id in ids):
            return match.group(0) if unresolved is None else unresolved
        if any(sid.startswith("K-") for sid in ids):
            if not all(sid.startswith("K-") and _is_k_count_slot(slots[sid]) for sid in ids):
                return match.group(0) if unresolved is None else unresolved
            total = sum(int(slots[sid]["value"]) for sid in ids)
            filled = _format_count(str(total), text[:match.start()], text[match.end():])
        else:
            subjects = {_plain_name(slots[sid].get("subject") or sid) for sid in ids}
            filled = str(len(subjects))
        return " " + filled if filled.isdigit() and re.search(r"[A-Za-z0-9]$", text[:match.start()]) else filled

    text = COUNT.sub(count, text)
    position = 0
    for match in SLOT.finditer(text):
        if position < match.start():
            out.append(text[position : match.start()])
        filled = value(match)
        slot = slots.get(match.group(1))
        if slot and not match.group(2) and match.group(1).startswith("K-") and _is_k_count_slot(slot):
            filled = _format_count(filled, "".join(out), text[match.end():])
        if out and re.match(r"[0-9]", filled) and re.search(r"[A-Za-z0-9]$", out[-1]):
            out.append(" ")
        if filled:
            out.append(filled)
        position = match.end()
        unit = str((slot or {}).get("unit") or "")
        if unit and filled.endswith(unit) and text.startswith(unit, position):
            position += len(unit)
    out.append(text[position:])
    return "".join(out)


def slot_repairs(text: str, slots: Mapping[str, Mapping[str, Any]]) -> list[str]:
    repairs = []
    for match in SLOT.finditer(text):
        slot = slots.get(match.group(1))
        if slot is None:
            repairs.append(f"{match.group(0)} 不存在，成稿写成“{UNRESOLVED}”")
        elif match.group(2) and _variant(slot, match.group(2)) is None:
            repairs.append(f"{match.group(0)} 的写法不对，成稿只填了数值 {slot['text']}")
    repairs += [f"{match.group(0)} 里有不存在的占位符，成稿写成“{UNRESOLVED}”" for match in COUNT.finditer(text) if any(slot_id not in slots for slot_id in _count_ids(match))]
    return repairs


def slot_findings(text: str, slots: Mapping[str, Mapping[str, Any]]) -> list[str]:
    problems = []
    for match in SLOT.finditer(text):
        slot = slots.get(match.group(1))
        if slot is None:
            problems.append(f"占位符 {match.group(0)} 不存在")
        elif match.group(2) and _variant(slot, match.group(2)) is None:
            problems.append(f"占位符 {match.group(0)} 没有“{match.group(2)}”这种写法（冒号后只能是 OK、NG、对象、取值，或这一格自己的对象名）")
    for match in COUNT.finditer(text):
        ids = _count_ids(match)
        counts = [sid for sid in ids if sid.startswith("K-")]
        if any(sid not in slots for sid in ids):
            problems.append(f"计数占位符 {match.group(0)} 里有不存在的占位符")
        elif counts and len(counts) != len(ids):
            problems.append(f"计数占位符 {match.group(0)} 混用了 K- 求和与 V-/S- 对象计数")
        elif any(not _is_k_count_slot(slots[sid]) for sid in counts):
            problems.append(f"计数占位符 {match.group(0)} 含非整数计数格，只能对无单位的 _count 求和")
    return problems


def empty_status_hints(text: str, slots: Mapping[str, Mapping[str, Any]]) -> list[str]:
    return [
        f"{match.group(0)} 这一检查项没有 {match.group(2)} 对象，成稿会写成“{EMPTY}”，请确认句子仍通顺"
        for match in SLOT.finditer(text)
        if match.group(2) in {"OK", "NG"} and (slot := slots.get(match.group(1))) is not None and slot.get(match.group(2)) == EMPTY
    ]


def _units(slots: Mapping[str, Mapping[str, Any]]) -> list[str]:
    units = {str(slot.get("unit")) for slot_id, slot in slots.items() if slot_id.startswith("V-") and slot.get("unit")}
    return sorted(units, key=len, reverse=True)


def value_hints(text: str, slots: Mapping[str, Mapping[str, Any]]) -> list[str]:
    units = _units(slots)
    if not units:
        return []
    by_subject: dict[str, dict[str, set[float]]] = {}
    for slot_id, slot in slots.items():
        if slot_id.startswith("V-") and slot.get("subject") and "value" in slot:
            by_subject.setdefault(str(slot["subject"]), {}).setdefault(str(slot.get("unit") or ""), set()).add(round(float(slot["value"]), 6))
    number = re.compile(r"(?<![\d.])(\d+(?:\.\d+)?)\s*(" + "|".join(re.escape(u) for u in units) + ")")
    hints = []
    for sentence in _SENTENCE.findall(strip_slots(text)):
        named = _named(sentence, by_subject)
        if len(named) != 1:
            continue
        (subject,) = named
        own = by_subject[subject]
        for match in number.finditer(sentence):
            value, unit = round(float(match.group(1)), 6), match.group(2)
            if value in own.get(unit, set()):
                continue
            others = [s for s, values in by_subject.items() if s != subject and value in values.get(unit, set())]
            if others:
                mine = "、".join(f"{v:g}{unit}" for v in sorted(own.get(unit, set()))) or "无此列数值"
                hints.append(f"{subject} 旁写的 {match.group(0)} 是 {others[0]} 的值（{subject} 记录为 {mine}）")
    return hints


def _named(sentence: str, subjects: Iterable[str]) -> set[str]:
    plain = re.sub(r"\s+", "", sentence)
    named = set()
    for subject in subjects:
        parts = [re.sub(r"\s+", "", part) for part in str(subject).split("/") if part.strip()]
        if parts and all(part in plain for part in parts):
            named.add(subject)
    return named


_SENTENCE = re.compile(r"[^。；;\n]+")
_QUOTE = re.compile(r"「([^「」]+)」")


def mispaired_slots(text: str, slots: Mapping[str, Mapping[str, Any]]) -> list[str]:
    subjects = {str(slot["subject"]) for slot in slots.values() if slot.get("subject")}
    problems = []
    for sentence in _SENTENCE.findall(text):
        named = _named(sentence, subjects)
        if len(named) != 1:
            continue
        (subject,) = named
        for match in SLOT.finditer(sentence):
            slot = slots.get(match.group(1))
            if slot and match.group(1).startswith("V-") and variant_kind(slot, match.group(2)) != "对象" and slot.get("subject") and slot["subject"] != subject and slot["subject"] not in sentence:
                problems.append(f"{subject} 旁写的 {match.group(0)} 是 {slot['subject']} 的值")
    return problems


def quote_findings(text: str, sources: Iterable[str]) -> list[str]:
    pool = [" ".join(str(source).split()) for source in sources]
    return [f"「{quoted}」" for quoted in _QUOTE.findall(text) if not any(" ".join(quoted.split()) in source for source in pool)]


def object_names(subjects: Iterable[str]) -> list[str]:
    names: list[str] = []
    for subject in subjects:
        parts = [part.strip() for part in str(subject).split("/") if part.strip()]
        names.extend([str(subject), *parts])
    return list(dict.fromkeys(names))


__all__ = [
    "COUNT",
    "EMPTY",
    "SLOT",
    "UNRESOLVED",
    "VARIANTS",
    "empty_status_hints",
    "value_hints",
    "strip_slots",
    "fill_slots",
    "format_value",
    "mispaired_slots",
    "object_names",
    "quote_findings",
    "slot_findings",
    "names_own_object",
    "slot_lines",
    "slot_repairs",
    "slot_table",
    "variant_kind",
    "slots_for_evidence",
]
