from __future__ import annotations

# Chapter 2's section tree, which every call is bound to (``run_taxonomy``).
TREE = ("preparation/report-taxonomy.json",)
# The prepared facts, the photo readings, the Run's knowledge snapshot and the knowledge routing.
MATERIAL = (
    *TREE,
    "preparation/evidence.jsonl",
    "preparation/photo-readings.json",
    "context-manifests/knowledge-sources.json",
    "indexes/knowledge/current.json",
    "knowledge-routing.json",
)
# The ledger's files, by the function that reads them (``runtime/ledger_tools.py``, ``ledger_stage_tools.py``).
REFERENCE = ("ledger/reference-values.json",)  # _reference
COUNTS = ("ledger/ledger-counts.json",)  # _slots
GROUPS = ("ledger/groups.json",)  # _groups_file
ROWS = ("ledger/judgments.json",)  # _final_rows
SETTLED = ("ledger/judgments-settled.json",)  # _settled_rows
GAPS = ("ledger/gap-entries.json",)  # _gap_entries
# What a judging group's author revises from, in a conversation of its own (_revision_material): the materials it
# judged from, and the ledger before the review for the other modules' rows its rows relate to.
JUDGED_FROM = ("ledger/judge-materials-*.md",)
REVISED = (*JUDGED_FROM, "ledger/judgments-r1.json")
# The hints the checks keep, one file per step (_record_hints), read only by the delivery (_check_hints); a Run
# begun before they were kept by step has its first ones in one file.
HINTS = ("ledger/check-hints", "ledger/check-hints.json")
# The version a revision is based on: its ledger, the chief's results and its state (``runtime/report_revision.py``).
BASE = ("{base}/ledger", "{base}/agent-results", "{base}/runtime-state.json")
LEDGER = (*MATERIAL, *REFERENCE)
CHECKED = (*LEDGER, *COUNTS, *ROWS)
__all__ = ["BASE", "CHECKED", "COUNTS", "GAPS", "GROUPS", "HINTS", "JUDGED_FROM", "LEDGER", "MATERIAL", "REFERENCE",
           "REVISED", "ROWS", "SETTLED", "TREE"]
