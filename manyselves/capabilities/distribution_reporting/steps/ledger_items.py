"""The judgment ledger's item steps: the existing ledger functions (migration phase M).

Each step builds the value its YAML Tool took and calls the same
implementation (``runtime/ledger_tools.py``), bound as full-report's
binding binds it (the platform's knowledge base, the section tree of the
run each call serves): one owner's program and reviewer findings merged,
a revision's rows and sections checked again, the faithfulness check
settled with them, and each owner's review or edit closed or held for the
fact check's row fixes.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

from manyselves.packkit import StepContext, step

from ..runtime.ledger_tools import LedgerTools
from ..runtime.run_taxonomy import with_run_taxonomy
from ..types import (
    EditRecheck,
    GroundedFindings,
    JudgmentRevision,
    Merged,
    OwnerResult,
    Recheck,
    SectionSet,
    SettledRecheck,
)
from . import plain
from .run_files import CHECKED, COUNTS, GROUPS, LEDGER, REVISED, ROWS, SETTLED, TREE


def _call(ctx: StepContext, method: Callable[[LedgerTools, dict[str, Any]], Any], value: dict[str, Any]) -> Any:
    """``method`` of a ledger made for this call, on ``value`` as plain JSON, in the section tree the value's run carries.

    Made for this call: the ledger keeps a Run's instruction texts on its instance, and one kept for the whole
    process would carry them, and the code it was made with, into the Run's later versions.  Making it is cheap;
    nothing the model sees changes.
    """

    files = ctx.legacy
    workspace = Path(files.workspace).resolve()
    ledger = LedgerTools(workspace, global_knowledge_root=files.knowledge_root)
    return with_run_taxonomy(lambda argument: method(ledger, plain(argument)), workspace)(value)


@step(id="merge-review-findings", legacy_files=True, files=(*LEDGER, *COUNTS, *ROWS, *REVISED))
def merge_review_findings(ctx: StepContext, item: dict[str, Any], review: dict[str, Any] | None) -> Merged:
    """Combine program and reviewer findings for one owner."""

    return _call(ctx, LedgerTools.merge_findings, {"item": item, "review": review})


@step(id="recheck-judgments", legacy_files=True, files=(*LEDGER, *GROUPS, *REVISED))
def recheck_judgments(ctx: StepContext, item: dict[str, Any], revision: JudgmentRevision | None,
                      second_revision: JudgmentRevision | None = None) -> Recheck:
    """Run the program's row checks again on the rows a revision changed or added."""

    value = {"item": item, "revision": revision}
    if second_revision is not None:
        value["second_revision"] = second_revision
    return _call(ctx, LedgerTools.recheck_judgments, value)


@step(id="close-review", legacy_files=True, files=TREE)
def close_review(ctx: StepContext, item: dict[str, Any], merged: Merged, revision: JudgmentRevision | None,
                 second_revision: JudgmentRevision | None, third_revision: JudgmentRevision | None) -> OwnerResult:
    """Record one judging group's review findings and apply its revisions' patches."""

    return _call(ctx, LedgerTools.close_review, {"item": item, "merged": merged, "revision": revision,
                                       "second_revision": second_revision, "third_revision": third_revision})


@step(id="hold-edit", legacy_files=True, files=TREE)
def hold_edit(ctx: StepContext, item: dict[str, Any], merged: Merged) -> OwnerResult:
    """Keep one owner's edited sections and the editor's findings until the fact check's row fixes join them."""

    return _call(ctx, LedgerTools.hold_edit, {"item": item, "merged": merged})


@step(id="recheck-edit", legacy_files=True, files=(*CHECKED, *SETTLED))
def recheck_edit(ctx: StepContext, item: dict[str, Any], merged: dict[str, Any],
                 revision: SectionSet | None) -> EditRecheck:
    """Program checks on the sections a revision changed."""

    return _call(ctx, LedgerTools.recheck_edit, {"item": item, "merged": merged, "revision": revision})


@step(id="settle-recheck", legacy_files=True, files=CHECKED)
def settle_recheck(ctx: StepContext, recheck: EditRecheck, check: GroundedFindings | None) -> SettledRecheck:
    """The program's recheck and the faithfulness check of a revision, as one; either sends the writer back once."""

    return _call(ctx, LedgerTools.settle_recheck, {"recheck": recheck, "check": check})


@step(id="close-edit", legacy_files=True, files=TREE)
def close_edit(ctx: StepContext, item: dict[str, Any], merged: dict[str, Any], revision: SectionSet | None,
               recheck: SettledRecheck, recheck_revision: SectionSet | None) -> OwnerResult:
    """Apply one owner's revised sections."""

    return _call(ctx, LedgerTools.close_edit, {"item": item, "merged": merged, "revision": revision, "recheck": recheck,
                                     "recheck_revision": recheck_revision})
