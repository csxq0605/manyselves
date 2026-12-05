"""report-ledger and its writers' last revision, as the YAML wrote them (migration phase M).

full-report (still YAML) runs report-ledger by its workflow id, with the
reporting state and, in a revision, what the revision changes.  Each
module's author judges its objects and relates its rows right after; two
reviews read the ledger at once, each module's rows with the cases they
rest on and the cross-module relations; each author settles both in one
revision; the program settles the ledger and draws its story lines.  The
sections and the chief's chapters are then written, edited and
fact-checked (``review_mode`` "joint", the default, in one pass after both
drafts; "separate" each beside the other draft), the authors fix the rows
the fact check found carrying an error, and the chief's one fix runs beside
each writer's one revision (ledger-rows-finish) before the report is
composed.  The action ids are the YAML's: the run page names the stages by
them.
"""

from __future__ import annotations

from typing import Any

from manyselves.packkit import each, flow, together, value, when

from ..steps.report_ledger import (
    apply_judgment_relations,
    apply_row_fixes,
    apply_story_lines,
    build_judgment_ledger,
    check_report,
    compose_report,
    finalize_judgment_ledger,
    gather_judgment_reviews,
    merge_section_fixes,
    plan_judgment_relate,
    plan_judgment_review,
    prepare_ledger_context,
)
from ..types import ReportingState, ReportOutput, RowFixPlan, RowsFinished
from .chief import chief_checked, chief_finish, joint_draft
from .ledger_items import (
    cross_review,
    edit_pass,
    module_judgment,
    module_relate,
    module_review,
    module_settle,
    module_writing,
    row_fix,
    section_revise,
)


@flow(id="ledger-rows-finish")
def rows_finish(edits: Any, row_fixed: RowFixPlan) -> RowsFinished:
    """Each writer revises once on the editor's findings and the sections resting on the rows the authors
    fixed; a flow of its own so it runs beside the chief's fix."""

    revisions = each(row_fixed.section_revise_items, section_revise, key="owner", concurrency=8, on_error="fail",
                     call_id="revise-sections")
    merged = merge_section_fixes(edits=edits, fixes=revisions.results, call_id="merge-section-revisions")
    return value({"fixed": row_fixed, "merged": merged}, type=RowsFinished)


@flow(id="report-ledger")
def report_ledger(state: ReportingState, revision: Any) -> ReportOutput:
    """Judge into a ledger, each author relating its rows right after; review each module's rows with the
    cases they rest on and the cross-module relations at once; settle findings and proposals per group in one
    revision; write once; edit and fact-check the same draft, the chief fixing once and each writer revising
    once."""

    context = prepare_ledger_context(state=state, revision=revision, call_id="prepare")
    # Each judge reads its own module's records, the other modules' records on the same objects and the
    # project-level records, in a conversation of its own.
    judgments = each(context.judge_items, module_judgment, key="group_id", concurrency=8, lead_seconds=30,
                     on_error="fail", call_id="judge-modules")
    built = build_judgment_ledger(context=context, judgments=judgments.results, call_id="build-ledger")
    # Each author relates its rows right after judging, in its judging conversation, to the rows on its
    # objects and the same room's flagged rows.
    relate_plan = plan_judgment_relate(context=context, ledger=built, own_items=built.relate_items,
                                       call_id="plan-relate")
    relations = each(relate_plan.relate_items, module_relate, key="group_id", concurrency=8, on_error="fail",
                     call_id="relate-groups")
    ledger = apply_judgment_relations(context=context, ledger=built, own=relations.results,
                                      call_id="apply-relations")

    # Two reviews at once: each module's rows with what they cite and the cases they rest on, and the
    # cross-module review, which checks the relations and proposes the ones the authors missed.
    review_plan = plan_judgment_review(context=context, ledger=ledger, call_id="plan-review")
    lenses = together(
        modules=lambda: each(review_plan.review_items, module_review, key="module_id", concurrency=5,
                             lead_seconds=30, on_error="fail", call_id="review-modules").results,
        cross=lambda: each(review_plan.cross_items, cross_review, key="batch_id", concurrency=12,
                           lead_seconds=30, on_error="fail", call_id="review-cross").results,
        call_id="review-lenses",
        concurrency=2,
    )
    # The findings merged by row, and the proposals that stand, go to the authors: each settles both in one
    # revision.
    gathered = gather_judgment_reviews(plan=review_plan, ledger=ledger, module_reviews=lenses.modules,
                                       cross_reviews=lenses.cross, call_id="gather-reviews")
    reviews = each(gathered.settle_items, module_settle, key="group_id", concurrency=5, on_error="fail",
                   call_id="settle-modules")
    settled = finalize_judgment_ledger(context=context, ledger=ledger, reviews=reviews.results,
                                       call_id="finalize-ledger")
    # The story lines are settled before any prose, so each section carries its end of a line and the chief
    # starts from the same lines.
    final = apply_story_lines(ledger=settled, call_id="apply-story")

    # "separate" keeps the editor and the fact check apart, each running beside the other draft: module
    # sections are checked and edited while the chief writes, the chief's chapters fact-checked inside
    # ledger-chief.
    def separate() -> Any:
        def writing() -> Any:
            written = each(final.writing_items, module_writing, key="group_id", concurrency=8, lead_seconds=30,
                           on_error="fail", call_id="write-modules")
            checked = check_report(ledger=final, written=written.results, call_id="check-report")
            return each(checked.edit_items, edit_pass, key="owner", concurrency=8, lead_seconds=30,
                        on_error="fail", call_id="edit-pass").results

        return together(writing=writing, chief=lambda: chief_checked(final, context, call_id="chief-summary"),
                        call_id="draft", concurrency=2)

    # "joint" (the default) edits each writer's sections and checks the facts of the chapter 1 and 3 units on
    # its rows in one pass, after both drafts.  Either gives the same drafts to what follows.
    drafts = when(context.review_mode == "separate",
                  then=separate,
                  otherwise=lambda: joint_draft(final, context, final.writing_items, call_id="joint-draft"),
                  call_id="choose-review")
    edits, chief = drafts.writing, drafts.chief

    # The authors first fix the rows that carry the errors the review found, each with its rows on the same
    # case; the program carries each fixed row to every section and unit resting on it.  Then the chief
    # fixes chapters 1 and 3 once while each writer revises once.
    row_fixes = each(chief.row_fix_items, row_fix, key="group_id", concurrency=5, on_error="fail",
                     call_id="fix-rows")
    row_fixed = apply_row_fixes(ledger=final, fixes=row_fixes.results, edits=edits, checked=chief,
                                call_id="apply-row-fixes")
    finished = together(
        chief=lambda: chief_finish(final, context, row_fixed.chief, call_id="chief-finish"),
        rows=lambda: rows_finish(edits, row_fixed, call_id="rows-finish"),
        call_id="finish-draft",
        concurrency=2,
    )
    rows = finished.rows
    return compose_report(state=state, ledger=rows.fixed.ledger, chief=finished.chief, edits=rows.merged.edits,
                          reviews=reviews.results, call_id="compose")
