"""Candidate events: the rows that share their energy on one meter, the unit a person decides on (2026-11-28).

Two lenses that see the same cells are one thing seen twice, not two
opportunities (KB 4.7.1: "两个分析方法命中同一批或同一窗口，不意味着两个独立
机会").  The program groups the rows with an excess the way the ledger
already groups them by overlap (P13: two rows on one meter that share at
least that share of the smaller one), every other row an event of its own;
an event never spans meters (meters may nest, their amounts are not added).

The grouping is only the program's candidate: the model says how each row
relates to the event and which one carries its amount (KB 4.7.1), and splits
an event that holds independent things into several cards (the program adds
a letter to the event's id: EV03a, EV03b).  The person decides on each card.

The program's own carrier, used only when no card was handed in (a failed
segment), is the largest row in the totals: the row whose energy is not
counted on another basis (cost upper bound, books against meters).
"""

from __future__ import annotations

from typing import Any

from .ledger import Ledger, systems
from .store import SiteData, read_json, write_json

EVENTS_FILE = "analysis/events.json"


def default_carrier(ledger: Ledger, rows: list[str]) -> str:
    by_id = ledger.by_id
    return min(rows, key=lambda row: (not by_id[row].in_union, -by_id[row].excess, row))


def build_events(ledger: Ledger) -> list[dict[str, Any]]:
    """Every row with an excess in exactly one event, in the order of the systems, their meters and the rows' size."""

    rows = [candidate for candidate in ledger.candidates if candidate.excess > 0]
    found: dict[str, dict[str, Any]] = {}
    order: list[str] = []
    for system, meters in sorted(systems(ledger.grid).items()):
        for meter_id in meters:
            members = sorted((row for row in rows if row.meter == meter_id), key=lambda row: (-row.excess, row.id))
            for row in members:
                group = ledger.overlap_group.get(row.id)
                key = group or row.id
                if key not in found:
                    found[key] = {"system": system, "meter": meter_id, "group": group, "rows": []}
                    order.append(key)
                found[key]["rows"].append(row.id)
    width = max(2, len(str(len(order))))
    return [
        {"id": f"EV{number:0{width}d}", **found[key], "default_carrier": default_carrier(ledger, found[key]["rows"])}
        for number, key in enumerate(order, start=1)
    ]


def save_events(site: SiteData, events: list[dict[str, Any]]) -> None:
    write_json(site.path(EVENTS_FILE), {"events": events})


def load_events(site: SiteData, ledger: Ledger | None = None) -> list[dict[str, Any]]:
    """The events the judging was briefed on; built afresh when the run has none yet (and a ledger is given)."""

    path = site.path(EVENTS_FILE)
    if path.is_file():
        return read_json(path)["events"]
    return build_events(ledger) if ledger is not None else []


def carrier_of(card: Any) -> str:
    """The row a card names as the event's carrier (the first row when the card names none)."""

    roles = card["rows"] if isinstance(card, dict) else [role.model_dump() for role in card.rows]
    return next((role["row"] for role in roles if role["relation"] == "carrier"), roles[0]["row"])


__all__ = ["EVENTS_FILE", "build_events", "carrier_of", "default_carrier", "load_events", "save_events"]
