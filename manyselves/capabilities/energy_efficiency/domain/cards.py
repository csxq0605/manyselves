"""The event cards of a run: one entry per card the person decides on, built from the events and the settled judgments.

Every row with an excess ends in exactly one entry, whatever the model handed
in: a card's rows that belong to another event, or that an earlier card of the
same event already holds, are left out of it (and said); rows no card holds,
and events whose segment failed, become an entry of the program's with its
own carrier (``events.default_carrier``) and no model text.  An event split
into several cards gets a letter per card (EV03a, EV03b).

The order is the person's 2026-11-28 choice (Q7: the model's state groups in
``grading.STATE_ORDER``, rows in the totals before the others, the default
excess largest first) applied to the carrier of each entry, after one block
the program puts first (``first_look``): the entries the model suggests to
drop although the carrier is above the floors P36 and P37.  The model's
suggestion to drop is a suppression; ISA-18.2 keeps suppressed and shelved
alarms in view and gives the consequential ones a class that guards them
against being removed by mistake ("help prevent inadvertent deletion of, or
changes to, important alarms"), and the person said on 2026-11-28 the model
may "排除应该有的".  The block does not depend on the model's own page of
what to look at first (``attention``).
"""

from __future__ import annotations

import hashlib
import string
from collections import defaultdict
from typing import Any

from .events import carrier_of, default_carrier
from .grading import STATE_ORDER, checked_state, cited
from .ledger import Ledger
from .store import SiteData
from .submissions import GRADE_STATES, RELATIONS, EventJudgment, JudgmentSubmission

FIRST_LOOK = "先看"
REST = "其余"
FIRST_LOOK_RULE = (
    "程序把“模型建议不保留”的件都放在最前面（先看块），按载体默认参照下电量从大到小排，不看大小线、不依赖模型写的先关注页："
    "模型建议不保留等于把它压下去，压下去的要人先过目（ISA-18.2 对被搁置、压制的报警单独监视；用户 2026-11-28 担心模型“排除应该有的”）。"
    "2026-11-30 起不再只收不低于 P36、P37 的件：门槛只定位、排序（知识库 961、1732），排序按绝对影响（EveryMe decision_actions）。"
    "其余的件按机制状态组、进合计的在前、载体默认参照下电量从大到小排（用户 2026-11-28 定）。"
)


def card_code(run_id: str, card_id: str) -> str:
    return hashlib.sha1(f"{run_id}:event:{card_id}".encode()).hexdigest()[:6]


Card = tuple[str, dict[str, Any], dict[str, dict[str, Any]], list[str]]


def settled_cards(judge_results: dict[str, Any]) -> tuple[list[Card], dict[str, str]]:
    """(segment key, card, the receipts it may cite by id, the program's notes beside the card) for every card that reads, and the segments that do not."""

    cards: list[Card] = []
    unreadable: dict[str, str] = {}
    for key, result in sorted(judge_results.items()):
        try:
            submission = JudgmentSubmission.model_validate(result["submission"])
        except Exception as exc:  # a malformed settle is reported, not raised
            unreadable[key] = f"答复读不了：{exc}"[:300]
            continue
        check = result.get("check") or {}
        # Each event's cards cite the receipts of their own conversation (the reading's and the event's own calls).
        by_event = check.get("event_receipts") or {}

        def receipts_of(event: str, check: dict[str, Any] = check, by_event: dict[str, Any] = by_event) -> dict[str, dict[str, Any]]:
            listed = by_event.get(event, check.get("receipts", []))
            return {entry["receipt"]: entry for entry in listed if entry.get("receipt")}

        notes = check.get("card_notes") or []
        if len(notes) != len(submission.events):
            notes = [[] for _card in submission.events]
        cards += [(key, card.model_dump(mode="json"), receipts_of(card.event), list(found)) for card, found in zip(submission.events, notes, strict=True)]
    return cards, unreadable


def row_views(judge_results: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Row id → what the cards say of that row (relation, reference, step, scope), for the screening's S14 and the run record."""

    views: dict[str, dict[str, Any]] = {}
    cards, _unreadable = settled_cards(judge_results)
    for _key, card, _receipts, _notes in cards:
        for role in card["rows"]:
            views.setdefault(role["row"], {**role, "event": card["event"]})
    return views


def event_entries(
    site: SiteData,
    ledger: Ledger,
    events: list[dict[str, Any]],
    rows: dict[str, dict[str, Any]],
    judge_results: dict[str, Any],
    failed: dict[str, str],
    segments: dict[str, str],
) -> list[dict[str, Any]]:
    """One entry per card, in the default order (the first-look block, then Q7).

    ``rows``: the register's rows by id (their numbers, screening, tests); ``failed``: segment key → why it has no cards;
    ``segments``: event id → the key of the segment it was briefed in.
    """

    facts = {fact.id: fact for fact in site.facts() or []}
    cards, unreadable = settled_cards(judge_results)
    failed = {**failed, **unreadable}
    event_of = {row: event["id"] for event in events for row in event["rows"]}
    by_event: dict[str, list[Card]] = defaultdict(list)
    stray: list[str] = []
    for key, card, receipts, checked in cards:
        if card["event"] in {event["id"] for event in events}:
            by_event[card["event"]].append((key, card, receipts, checked))
        else:
            stray.append(card["event"])
    entries = []
    for event in events:
        taken: set[str] = set()
        made = []
        for key, card, receipts, checked in by_event.get(event["id"], []):
            notes = list(checked)
            roles = []
            for role in card["rows"]:
                if event_of.get(role["row"]) != event["id"]:
                    notes.append(f"卡里写了不属于这一件的行 {role['row']}，程序没收")
                elif role["row"] in taken:
                    notes.append(f"行 {role['row']} 已在前一张卡里，程序没再收")
                else:
                    roles.append(role)
                    taken.add(role["row"])
            if not roles:
                continue
            card = {**card, "rows": roles}
            made.append({"segment": key, "card": card, "receipts": receipts, "notes": notes})
        lacking = [row for row in event["rows"] if row not in taken]
        if lacking:
            segment = segments.get(event["id"])
            if made:
                why = "没写进任何一张卡的行，程序补成一件"
            elif segment in failed:
                why = f"这一段（{segment}）判断失败：{failed[segment]}"
            else:
                why = "这一件没有判断"
            made.append({"segment": segment, "card": None, "receipts": {}, "rows": lacking, "notes": [why]})
        for number, part in enumerate(made):
            suffix = string.ascii_lowercase[number] if len(made) > 1 and number < 26 else (str(number + 1) if len(made) > 1 else "")
            entries.append(_entry(site, ledger, event, f"{event['id']}{suffix}", part, rows, facts))
    for entry in entries:
        entry["stray_cards"] = []
    if stray and entries:
        entries[0]["stray_cards"] = sorted(set(stray))
    group = {state: number for number, state in enumerate(STATE_ORDER)}

    def order(entry: dict[str, Any]) -> tuple[Any, ...]:
        # The first-look block by size alone (absolute impact first); the rest by state group, totals, size.
        if entry["block"] == FIRST_LOOK:
            return (0, 0, False, -entry["excess_kwh"], entry["id"])
        return (1, group[entry["grade_check"]["model"] or "not_checked"], not entry["in_totals"], -entry["excess_kwh"], entry["id"])

    entries.sort(key=order)
    for number, entry in enumerate(entries, start=1):
        entry["display_order"] = number
    return entries


def _proposal(item_id: str, row: dict[str, Any]) -> dict[str, Any]:
    return {"item": item_id, "title": row["item_title"], "origin": row["origin"], **row["proposal"]}


def _entry(
    site: SiteData,
    ledger: Ledger,
    event: dict[str, Any],
    card_id: str,
    part: dict[str, Any],
    rows: dict[str, dict[str, Any]],
    facts: dict[str, Any],
) -> dict[str, Any]:
    card = part["card"]
    if card is not None:
        roles = card["rows"]
        carrier = carrier_of(card)
        if carrier not in {role["row"] for role in roles}:
            carrier = roles[0]["row"]
        members = [role["row"] for role in roles]
    else:
        members = part["rows"]
        carrier = default_carrier(ledger, members)
        roles = [{"row": row, "relation": "carrier" if row == carrier else None} for row in members]
    lead = rows[carrier]
    shared = {entry["id"]: entry["kwh"] for entry in lead.get("overlaps", [])}
    views = []
    for role in sorted(roles, key=lambda role: (role["row"] != carrier, -rows[role["row"]]["excess_kwh"], role["row"])):
        row = rows[role["row"]]
        views.append(
            {
                **{key: value for key, value in role.items() if key != "row"},
                "row": role["row"],
                "relation_label": RELATIONS.get(role.get("relation") or "", "未定（模型没写）"),
                "lens": row["lens"],
                "lens_name": row["lens_name"],
                "title": row["title"],
                "selection": row["selection"],
                "levels": row["levels"],
                "default_level": row["default_level"],
                "excess_kwh": row["excess_kwh"],
                "in_totals": row["in_totals"],
                "item": row["item"],
                "shared_with_carrier_kwh": None if role["row"] == carrier else shared.get(role["row"], 0.0),
                "screen": {key: row["screen"][key] for key in ("result", "rule", "reason")},
            }
        )
    tests = [entry for member in members for entry in [*rows[member].get("tests", []), *rows[member].get("proposal_tests", [])]]
    receipts = part["receipts"]
    grade_check = checked_state(ledger.by_id[carrier], card, lead["screen"], tests, receipts, facts, {rows[member]["lens"] for member in members})
    model = card is not None
    suggestion = card["suggestion"] if model else None
    block = FIRST_LOOK if suggestion == "drop" else REST
    items = list(dict.fromkeys(rows[member]["item"] for member in members if rows[member].get("item")))
    cited_receipts = [receipts[ref] for ref in dict.fromkeys(cited(EventJudgment.model_validate(card))) if ref in receipts] if model else []
    return {
        "id": card_id,
        "event": event["id"],
        "check_code": card_code(site.run_id, card_id),
        "segment": part["segment"],
        "system": event["system"],
        "meter": event["meter"],
        "name": lead["name"],
        "group": event["group"],
        "rows": views,
        "row_ids": members,
        "carrier": carrier,
        "carrier_by": "model" if model else "program",
        "lens": lead["lens"],
        "levels": lead["levels"],
        "default_level": lead["default_level"],
        "excess_kwh": lead["excess_kwh"],
        "in_totals": lead["in_totals"],
        "money": lead["money"],
        "screen": lead["screen"],
        "scalars": lead["scalars"],
        "items": items,
        "proposals": [_proposal(item_id, next(rows[member] for member in members if rows[member]["item"] == item_id)) for item_id in items],
        "card": card,
        "judged": model,
        "notes": part["notes"],
        "grade_check": grade_check,
        "state_group": GRADE_STATES[grade_check["model"] or "not_checked"],
        "suggestion": suggestion,
        "block": block,
        "receipts": cited_receipts,
        "segment_receipts": list(receipts.values()),
        "tests": tests,
    }


__all__ = ["FIRST_LOOK", "FIRST_LOOK_RULE", "REST", "Card", "card_code", "event_entries", "row_views", "settled_cards"]
