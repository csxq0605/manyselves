"""The card frame: what the structure already decides of each event's card, laid out before the model writes (2026-11-29).

In the 946b4f3 run the check sent 40 problems back.  32 were the program's own (ids it showed and then refused to
take, fixed in ``5c04cf0b`` and ``5450b95c``).  The other 8 were the model's, and all of a kind the structure can
lay out in advance:

- 6 events with no card.  In 生产工艺-5 the model wrote four cards on EV18, the five-row event, and none on the
  four one-row events after it (EV19–EV22); in 生产工艺-7, three on EV27 and none on EV29, EV30.
- 2 cards with a feature row (L8) that did not list control among the competing explanations.

The check already knew each of these before the model wrote; the brief did not lay it out per card.  A frame does,
with the same predicates the check uses, so the two cannot disagree:

- one frame per event, every row of the event in it;
- each row's lens, the reference labels it chooses from, the step's date and meter name to copy (L7, as
  ``step_change_problems`` checks them), whether it writes ``scope`` (a single window of the feature lens);
- the competing kinds a card with a feature row lists (``grading.FEATURE_KINDS``);
- beside each row, the rows of other events on its meter it shares energy with (another family's view of the
  same hours, ``events.shares_with``), as a fact;
- the ids the card may cite of its own: its rows, their items and the differences they adopted, and the tests on its rows (``T:row:cause``, the data
  check of a survey reading included); the ids every card may cite (events, survey rows, inferences, triggers,
  slices) are listed once for the brief, so the list a card cites from is closed.

The frame holds no judgment: relations, carrier, reference choice, causes, grade, suggestions are the model's, and
the check still sends every problem back.

Practice: a structured report template gives every required element its own field, so an omission shows as an
empty field rather than as nothing (radiology structured reporting, Schwartz et al., Radiology 2011;260:174–181:
structured reports were rated more complete than free text); a checklist read item by item removes the omissions
of a task whose steps are known (WHO surgical safety checklist, Haynes et al., NEJM 2009;360:491–499).
"""

from __future__ import annotations

from typing import Any

from .grading import FEATURE_KINDS
from .ledger import Ledger
from .screen import single_segment
from .submissions import COMPETING_KINDS


def row_tests(ledger: Ledger, rows: list[str] | set[str], results: list[dict[str, Any]] | None = None) -> set[str]:
    """The tests a card on these rows may cite (T:cause, T:row:cause): the rows' proposal causes with a test, and every
    result the brief or the check shows on them, the data check of a survey reading included.

    The 2026-11-28 run cited the reading check of a survey answer as T:row:cause nine times: the brief lists it among
    the row's tests (type reading), and the check refused it because the cause had no test of its own.
    """

    rows = set(rows)
    found: set[str] = set()
    for row in rows:
        candidate = ledger.by_id.get(row)
        item = ledger.items.get(candidate.item or "") if candidate else None
        for entry in (item["proposal"].get("causes", []) if item else []):
            if entry.get("test"):
                found |= {f"T:{entry.get('id')}", f"T:{row}:{entry.get('id')}"}
    for entry in results or []:
        if entry.get("candidate") in rows and entry.get("cause"):
            found |= {f"T:{entry['cause']}", f"T:{entry['candidate']}:{entry['cause']}"}
    return found


def competing_required(ledger: Ledger, rows: list[str]) -> list[str]:
    """The competing kinds a card on these rows lists: weather, service demand, control and metering when a row is of
    the feature lens (KB 1.3.1 is unknown on every object, ``features.ENVIRONMENT``)."""

    if any(ledger.by_id[row].lens == "L8" for row in rows if row in ledger.by_id):
        return list(FEATURE_KINDS)
    return []


def _row_frame(ledger: Ledger, row: str) -> dict[str, Any]:
    candidate = ledger.by_id[row]
    entry: dict[str, Any] = {
        "row": row,
        "lens": candidate.lens,
        "reference_choice": [level["label"] for level in candidate.levels] + ["other"],
    }
    if candidate.lens == "L7":
        names = [name for name in (ledger.grid.names.get(candidate.meter), ledger.grid.groups.get(candidate.meter)) if name]
        entry["step_change"] = {"date": candidate.details.get("date"), "meter_basis": names[0] if names else candidate.meter}
    if single_segment(candidate):
        entry["scope"] = True
    return entry


def card_frame(
    ledger: Ledger, event: dict[str, Any], results: list[dict[str, Any]], shares: dict[str, list[dict[str, Any]]] | None = None
) -> dict[str, Any]:
    """One event's frame: its rows as the card writes them, the competing kinds it lists, the ids of its own it cites.

    ``shares``: for a row, the rows of other events on its meter it shares energy with (``events.shares_with``), a
    fact beside the row; whether it is the same thing is the model's to say in ``related`` and the person's to decide.
    """

    rows = list(event["rows"])
    frame: dict[str, Any] = {"event": event["id"], "rows": [_row_frame(ledger, row) for row in rows]}
    for entry in frame["rows"]:
        if (shares or {}).get(entry["row"]):
            entry["shares_with"] = shares[entry["row"]]
    kinds = competing_required(ledger, rows)
    if kinds:
        frame["competing"] = [{"kind": kind, "label": COMPETING_KINDS[kind]} for kind in kinds]
    items = sorted({ledger.by_id[row].item for row in rows if ledger.by_id[row].item})
    # A row is the difference it was adopted from when the ids are the same; only the others are listed.
    differences = sorted({ref for item in items for ref in ledger.items.get(item, {}).get("proposal", {}).get("differences", [])} - set(rows))
    tests = sorted(ref for ref in row_tests(ledger, rows, results) if ref.count(":") == 2)
    frame["cite"] = {key: value for key, value in (("rows", rows), ("items", items), ("differences", differences), ("tests", tests)) if value}
    return frame


def shared_citable(
    ledger: Ledger, events: list[dict[str, Any]], fact_ids: list[str], assumption_ids: list[str], object_ids: list[str] | None = None
) -> dict[str, list[str]]:
    """The ids any card may cite, whatever its event: every event of the run, the survey rows, the inferences about the
    data, the objects' attributes from the survey, the triggers and the slices of the residual."""

    return {
        "events": [event["id"] for event in events],
        "survey": list(fact_ids),
        "assumptions": list(assumption_ids),
        **({"objects": list(object_ids)} if object_ids else {}),
        "triggers": [trigger["id"] for trigger in ledger.triggers],
        "slices": [entry["id"] for entry in ledger.slices],
    }


__all__ = ["card_frame", "competing_required", "row_tests", "shared_citable"]
