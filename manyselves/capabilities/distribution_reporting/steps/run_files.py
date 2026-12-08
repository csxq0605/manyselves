"""The Run files full-report's program steps read, named on each step (``@step(files=...)``).

A step that names its files is replayed by their content instead of by its
place in the Run.  Each name below is a file, or a folder and all of it,
relative to the Run's directory; ``{base}/`` is the version a revision is
based on.  A function that reads a file only when it is there reads its
absence too, so the names cover what the code may read, not only what one
Run read: the groups follow the functions that read them
(``Work/runs/{run_id}/...`` in ``runtime/``), and G4 checks on the gates'
chains that a step reads nothing it does not name.

Not named: the Run's frozen inputs (``input-snapshot.json``,
``frozen-project/``, in every step's key), and the indexes named by the
digest of what they index (``indexes/evidence/<sha>.json``, the knowledge
snapshots), whose name fixes what they hold.
"""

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
