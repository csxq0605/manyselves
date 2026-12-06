"""report-ledger's program steps: the existing ledger functions (migration phase M).

Each step builds the value its YAML Tool took and calls the same
implementation (``runtime/ledger_tools.py``, ``runtime/ledger_stage_tools.py``),
bound as the ledger's item steps are (``steps.ledger_items``): the run's
material prepared for the judges, the ledger built from their judgments
and related, the reviews planned and gathered, the ledger settled and its
story lines drawn, the written sections checked for the editor, the
authors' row fixes carried to every section and unit resting on them, the
writers' revisions merged, and the report composed and delivered.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from manyselves.packkit import StepContext, step

from ..runtime.ledger_tools import LedgerTools
from ..types import (
    BuiltLedger,
    EditItems,
    FinalLedger,
    LedgerContext,
    LedgerState,
    RelatePlan,
    ReportOutput,
    ReviewPlan,
    RowFixPlan,
    SectionFixMerge,
    SettleItems,
)
from .ledger_items import _call
from .run_files import BASE, CHECKED, COUNTS, GAPS, GROUPS, HINTS, LEDGER, MATERIAL, TREE


@step(id="prepare-ledger-context", legacy_files=True, files=(*MATERIAL, "ledgers/sources.json", "sources", *BASE))
def prepare_ledger_context(ctx: StepContext, state: dict[str, Any], revision: Any) -> LedgerContext:
    """The modules, each judging group's materials and how to review, from the run's prepared facts; in a
    revision, what the base version keeps."""

    # The ledger keeps its files under the state's run, and its steps name them in the Run's own directory.
    if state.get("run_id") != Path(ctx.legacy.run_dir).name:
        raise ValueError(f"台账的状态属于运行 {state.get('run_id')}，不是本运行 {Path(ctx.legacy.run_dir).name}："
                         "台账的文件放在本运行的目录里，步骤按那里的文件重放")
    return _call(ctx, LedgerTools.prepare_context, {"state": state, "revision": revision})


@step(id="build-judgment-ledger", legacy_files=True, files=(*LEDGER, "ledger/relation-candidates.json"))
def build_judgment_ledger(ctx: StepContext, context: dict[str, Any], judgments: Any) -> BuiltLedger:
    """The judges' rows into one ledger, with the program's findings on them."""

    return _call(ctx, LedgerTools.build_ledger, {"context": context, "judgments": judgments})


@step(id="plan-judgment-relate", legacy_files=True, files=(*LEDGER, *GROUPS))
def plan_judgment_relate(ctx: StepContext, context: dict[str, Any], ledger: dict[str, Any],
                         own_items: Any) -> RelatePlan:
    """One relating turn per author: its rows, the rows on its objects and the same room's flagged rows."""

    return _call(ctx, LedgerTools.plan_relate, {"context": context, "ledger": ledger, "own_items": own_items})


@step(id="apply-judgment-relations", legacy_files=True, files=(*LEDGER, *GROUPS))
def apply_judgment_relations(ctx: StepContext, context: dict[str, Any], ledger: dict[str, Any],
                             own: Any) -> LedgerState:
    """The authors' relations into the ledger."""

    return _call(ctx, LedgerTools.apply_relations, {"context": context, "ledger": ledger, "own": own})


@step(id="plan-judgment-review", legacy_files=True, files=LEDGER)
def plan_judgment_review(ctx: StepContext, context: dict[str, Any], ledger: dict[str, Any]) -> ReviewPlan:
    """Each module's rows with the cases they rest on, and the cross-module review's batches."""

    return _call(ctx, LedgerTools.plan_review, {"context": context, "ledger": ledger})


@step(id="gather-judgment-reviews", legacy_files=True, files=(*LEDGER, *GROUPS))
def gather_judgment_reviews(ctx: StepContext, plan: dict[str, Any], ledger: dict[str, Any], module_reviews: Any,
                            cross_reviews: Any) -> SettleItems:
    """The findings merged by row and the proposals that stand, per judging group."""

    return _call(ctx, LedgerTools.gather_reviews, {"plan": plan, "ledger": ledger, "module_reviews": module_reviews,
                                                  "cross_reviews": cross_reviews})


@step(id="finalize-judgment-ledger", legacy_files=True,
      files=(*LEDGER, "ledger/relations-r1.json", "ledger/cross-proposals.json", "ledger/same-room.json",
             "ledger/review-lens-findings.json", "gaps", *BASE))
def finalize_judgment_ledger(ctx: StepContext, context: dict[str, Any], ledger: dict[str, Any],
                             reviews: Any) -> FinalLedger:
    """The settled ledger, with the writers' groups and the chief's input."""

    return _call(ctx, LedgerTools.finalize_ledger, {"context": context, "ledger": ledger, "reviews": reviews})


@step(id="apply-story-lines", legacy_files=True, files=(*LEDGER, *BASE))
def apply_story_lines(ctx: StepContext, ledger: dict[str, Any]) -> FinalLedger:
    """The story lines joined from the relations that hold, and the writing and the chief's input with them."""

    return _call(ctx, LedgerTools.apply_story, {"ledger": ledger})


@step(id="check-report", legacy_files=True, files=(*CHECKED, *GAPS))
def check_report(ctx: StepContext, ledger: dict[str, Any], written: Any) -> EditItems:
    """The written sections checked by the program, one editorial pass per owner."""

    return _call(ctx, LedgerTools.check_report, {"ledger": ledger, "written": written})


@step(id="apply-row-fixes", legacy_files=True, files=(*LEDGER, *COUNTS, *GAPS, *BASE))
def apply_row_fixes(ctx: StepContext, ledger: dict[str, Any], fixes: Any, edits: Any, checked: Any) -> RowFixPlan:
    """The authors' row fixes carried to every section and unit resting on them."""

    return _call(ctx, LedgerTools.apply_row_fixes, {"ledger": ledger, "fixes": fixes, "edits": edits, "checked": checked})


@step(id="merge-section-fixes", legacy_files=True, files=TREE)
def merge_section_fixes(ctx: StepContext, edits: Any, fixes: Any) -> SectionFixMerge:
    """The writers' revisions into the edited sections."""

    return _call(ctx, LedgerTools.merge_section_fixes, {"edits": edits, "fixes": fixes})


@step(id="compose-report", legacy_files=True,
      files=(*LEDGER, *COUNTS, *HINTS, "ledger/same-room.json", "gaps", "ledgers/sources.json", "sources"))
def compose_report(ctx: StepContext, state: dict[str, Any], ledger: dict[str, Any], chief: Any, edits: Any,
                   reviews: Any) -> ReportOutput:
    """The report composed from the ledger and the chapters, rendered and delivered."""

    return _call(ctx, LedgerTools.compose_report, {"state": state, "ledger": ledger, "chief": chief, "edits": edits,
                                         "reviews": reviews})
