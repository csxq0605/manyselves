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

Mechanism families (2026-11-29).  An event is now the rows of one family on
one meter that share their energy.  The 946b4f3 run grouped every overlapping
row on a meter into one event, so up to six lenses of a production line
became one event (16 of 51 held more than one), and the model took them apart
again: of the 35
cards it wrote on the 12 events that held more than one family, 34 held one
family only (a feature on the batch series counted with unit consumption: a
batch's run intensity is a unit consumption); the other one set the tariff
row (L6) beside the unit consumption as an alternative.  The families follow
what each lens compares (``lenses.LENSES``): power with no demand (L1, L5),
energy per unit of product (L2a, L2b, L3, L8 on the batch series), money by
the tariff (L6), the meter's own energy day by day (L2c, L4, L7, L8 on the
daily series: ``lenses.GENERIC``), books against meters (D1), and the person's
rules and the model's specs (R, M), whose mechanism is the spec's.  Rows of
two families on one meter that share energy stay two events; the shared kWh
is a fact beside both (``shares_with``), the totals count the cells once and
the report takes the kept carriers' shared kWh off once per pair, as before.
The families organise the judging, not the finding: no row is added, dropped
or graded by its family.
"""

from __future__ import annotations

from typing import Any

from .ledger import Ledger, systems
from .store import SiteData, read_json, write_json

EVENTS_FILE = "analysis/events.json"


def default_carrier(ledger: Ledger, rows: list[str]) -> str:
    by_id = ledger.by_id
    return min(rows, key=lambda row: (not by_id[row].in_union, -by_id[row].excess, row))


FAMILIES: dict[str, tuple[str, str]] = {
    "idle": ("停机与无需求用电", "没有生产需求时的功率：无需求用电（L1）、批内停机（L5）"),
    "unit": ("单耗", "按产量折算的电：加工单耗（L2a）、准备段（L2b）、同类对标（L3）、批次运行单耗序列上的特征（L8）"),
    "cost": ("费用结构", "落在高电价时段的电和多付的钱（L6），不进电量合计"),
    "day": ("日电量与特征", "本表按天的电：日电量（L2c）、异常日（L4）、本表前后台阶（L7）、日电量序列上的台阶、平台期和漂移（L8）"),
    "books": ("账实不符", "没登记批次、产线却在运行档的电（D1），数据问题，不进电量合计"),
    "spec": ("人定或模型提议的参照", "人确认的参照规则（R）和模型交的参照规格（M）：机制看规格"),
}
_FAMILY_BY_LENS = {"L1": "idle", "L5": "idle", "L2a": "unit", "L2b": "unit", "L3": "unit", "L6": "cost", "L2c": "day", "L4": "day", "L7": "day", "D1": "books"}


def family_of_lens(lens: str) -> str:
    """The family of a lens alone (a feature lens, L8, counted with the day's electricity: its series is not known here)."""

    return _FAMILY_BY_LENS.get(lens, "day" if lens == "L8" else "spec")


def family_of(candidate: Any) -> str:
    """The family of a row by what its lens compares; a feature row (L8) by the series it was found on."""

    if candidate.lens == "L8":
        return "unit" if candidate.details.get("series") == "batch" else "day"
    return _FAMILY_BY_LENS.get(candidate.lens, "spec")


def build_events(ledger: Ledger) -> list[dict[str, Any]]:
    """Every row with an excess in exactly one event, in the order of the families, the systems, their meters and the rows' size.

    Within a family, rows on one meter sharing at least P13 of the smaller one's excess are one event (the ledger's
    pairs, the ledger's share); every other row is an event of its own.
    """

    rows = [candidate for candidate in ledger.candidates if candidate.excess > 0]
    by_id = {row.id: row for row in rows}
    share = float(ledger.params.value("overlap_group_share"))
    parent = {row.id: row.id for row in rows}

    def find(item: str) -> str:
        while parent[item] != item:
            parent[item] = parent[parent[item]]
            item = parent[item]
        return item

    for row in rows:
        for entry in ledger.overlaps.get(row.id, []):
            other = by_id.get(entry["id"])
            if other is None or other.meter != row.meter or family_of(other) != family_of(row):
                continue
            if entry["kwh"] >= share * min(row.excess, other.excess):
                parent[find(row.id)] = find(other.id)
    found: dict[str, dict[str, Any]] = {}
    order: list[str] = []
    for family in FAMILIES:
        for system, meters in sorted(systems(ledger.grid).items()):
            for meter_id in meters:
                members = sorted((row for row in rows if row.meter == meter_id and family_of(row) == family), key=lambda row: (-row.excess, row.id))
                for row in members:
                    key = find(row.id)
                    if key not in found:
                        found[key] = {"family": family, "system": system, "meter": meter_id, "group": None, "rows": []}
                        order.append(key)
                    found[key]["rows"].append(row.id)
    width = max(2, len(str(len(order))))
    groups = 0
    events = []
    for number, key in enumerate(order, start=1):
        event = found[key]
        if len(event["rows"]) > 1:
            groups += 1
            event["group"] = f"G{groups}"
        events.append({"id": f"EV{number:0{width}d}", **event, "default_carrier": default_carrier(ledger, event["rows"])})
    return events


def shares_with(ledger: Ledger, events: list[dict[str, Any]], limit: int = 5) -> dict[str, list[dict[str, Any]]]:
    """For each row, the rows of other events on its meter it shares energy with: the row, its event and family, the kWh."""

    event_of = {row: event for event in events for row in event["rows"]}
    shared: dict[str, list[dict[str, Any]]] = {}
    for row, event in event_of.items():
        entries = [
            {"row": entry["id"], "event": event_of[entry["id"]]["id"], "family": FAMILIES[event_of[entry["id"]]["family"]][0], "kwh": entry["kwh"]}
            for entry in ledger.overlaps.get(row, [])
            if entry["id"] in event_of and event_of[entry["id"]]["id"] != event["id"]
        ]
        if entries:
            shared[row] = entries[:limit]
    return shared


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


__all__ = [
    "EVENTS_FILE",
    "FAMILIES",
    "build_events",
    "carrier_of",
    "default_carrier",
    "family_of",
    "family_of_lens",
    "load_events",
    "save_events",
    "shares_with",
]
