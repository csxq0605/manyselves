"""What the person should look at first: drafted by the model after every event was judged (2026-11-28 12:40).

The person asked the model to draft "要关注到人的注意力的核心".  Energy
information systems produce more findings than staff have time for (LBNL's
Smart Energy Analytics Campaign: "lack of staff time to review the EMIS
dashboards and reports"; fault alerts "need to filter and prioritize"), and
an energy audit hands over "ranked recommendations" (ISO 50002), so the
model reads every card (the program's digest of each: its numbers, the
model's own suggestion and the point to decide, the receipts) and writes the
few things to look at first, each naming its cards, why first and what the
person decides.  How many it writes is the model's call; nothing is padded.

The program only checks that each entry names cards of this run, and keeps
the ones that do; an entry naming none is listed as not taken, with why.  It
is one page beside the choice table and decides nothing: the program's own
first-look block (``cards.FIRST_LOOK``) does not depend on it.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .analysis import _context
from .cards import FIRST_LOOK_RULE, event_entries
from .preparation import ROLES
from .store import SiteData, read_json, write_json
from .submissions import EVIDENCE_LEVELS, GRADE_STATES, SUGGESTIONS, AttentionSubmission

ATTENTION_KEY = "ATTENTION"


def _digest(entry: dict[str, Any]) -> dict[str, Any]:
    card = entry["card"] or {}
    values = [level["excess_kwh"] for level in entry["levels"]]
    digest: dict[str, Any] = {
        "id": entry["id"],
        "meter": entry["meter"],
        "name": entry["name"],
        "rows": [f"{row['row']}（{row['lens']} {row['lens_name']}，{row['relation_label']}，默认 {row['excess_kwh']:,.0f} kWh）" for row in entry["rows"]],
        "carrier": entry["carrier"],
        "default_kwh": entry["excess_kwh"],
        "range_kwh": [min(values), max(values)] if values else None,
        "in_totals": entry["in_totals"],
        "screen": f"{entry['screen']['result']}（{entry['screen']['rule']}）",
        "block": entry["block"],
        "state": GRADE_STATES[entry["grade_check"]["model"] or "not_checked"],
        "checked": entry["grade_check"]["checked_label"],
        "receipts_ran": sum(1 for receipt in entry["receipts"] if receipt.get("state") == "ran"),
    }
    if not card:
        return {**digest, "judged": False, "notes": entry["notes"]}
    return {
        **digest,
        "judged": True,
        "title": card["title"],
        "sentence": card["sentence"],
        "suggestion": SUGGESTIONS[card["suggestion"]],
        "suggestion_reason": card["suggestion_reason"],
        "attention": card["attention"],
        "priority": card["priority"],
        "causes": [f"{cause['cause']}（{EVIDENCE_LEVELS[cause['level']]}）" for cause in card["causes"]],
        "competing_retained": [entry_["explanation"] for entry_ in card["grade"]["competing"] if entry_["status"] == "retained"],
        "site_questions": [f"{question['question']}（问{ROLES.get(question['ask_role'], question['ask_role'])}）" for question in card["site_questions"]],
        "related": card["related"],
    }


def attention_brief(workspace: Path, run_id: str, judge_results: dict[str, Any], judge_errors: dict[str, Any]) -> dict[str, Any]:
    """One brief over every card (none when nothing was judged)."""

    from .workbook import register_rows

    site = SiteData(workspace, run_id)
    ledger, rows, events, segments = register_rows(site, judge_results)
    failed = {key: str(error)[:300] for key, error in judge_errors.items()}
    entries = event_entries(site, ledger, events, rows, judge_results, failed, segments)
    if not any(entry["judged"] for entry in entries):
        return {"run_id": run_id, "briefs": []}
    brief = {
        "key": ATTENTION_KEY,
        "run_id": run_id,
        "kind": "attention",
        "cards": [_digest(entry) for entry in entries],
        "first_look_rule": FIRST_LOOK_RULE,
        **{key: value for key, value in _context(site).items() if key in ("task", "focus")},
    }
    write_json(site.path(f"analysis/briefs/{ATTENTION_KEY}.json"), brief)
    return {"run_id": run_id, "briefs": [brief]}


def settle_attention(workspace: Path, run_id: str, submission: dict[str, Any]) -> dict[str, Any]:
    """Keep the entries that name cards of this run; list the others with why (the register writes it)."""

    site = SiteData(workspace, run_id)
    brief = read_json(site.path(f"analysis/briefs/{ATTENTION_KEY}.json"))
    known = {card["id"] for card in brief["cards"]}
    parsed = AttentionSubmission.model_validate(submission)
    kept, refused = [], []
    for entry in parsed.entries:
        unknown = [ref for ref in entry.events if ref not in known]
        value = entry.model_dump(mode="json")
        if unknown:
            refused.append({**value, "why": f"{unknown} 不是这次的卡的编号"})
        else:
            kept.append(value)
    return {"key": parsed.key, "entries": kept, "refused": refused, "note": parsed.note}


__all__ = ["ATTENTION_KEY", "attention_brief", "settle_attention"]
