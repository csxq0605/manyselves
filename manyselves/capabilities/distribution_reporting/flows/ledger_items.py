"""The judgment ledger's item flows, as the YAML wrote them (migration phase M).

report-ledger runs each of these once per item of one of its maps, the
item under ``item`` and its key under ``item_key``; ledger-joint-draft and
ledger-rows-finish run module writing, the joint review and the section
revision the same way.  Each keeps its YAML workflow id
(``Pack.named_flows``): the run page names a map's items by it.
Each opens or resumes a conversation keyed by the item: a module's author
judges in one conversation and comes back to it to relate; every revision
of its rows (settling the review, fixing what the fact check found) starts
a conversation of its own from the materials it judged from and its rows as
they stand, so no request carries the judging, the relating and the
earlier rounds again; a writer writes in one and comes back to it to
revise; every review and edit starts a conversation of its own.  The action ids are the YAML's: the run page names the steps by them.
"""

from __future__ import annotations

from typing import Any

from manyselves.packkit import (
    Conversation,
    conversation,
    flow,
    in_order,
    resume_conversation,
    value,
    when,
)

from ..model_steps.ledger import (
    edit_sections,
    judge_module,
    relate_judgments,
    review_cross_module,
    review_joint,
    review_judgments,
    revise_judgments,
    revise_sections,
    write_section,
)
from ..roles import REPORT_CONSULTANT
from ..steps.ledger_items import (
    close_edit,
    close_review,
    hold_edit,
    merge_review_findings,
    recheck_edit,
    recheck_judgments,
    settle_recheck,
)
from ..types import (
    CrossBatch,
    CrossReview,
    EditItem,
    GroundedFindings,
    JointReviewItem,
    JudgmentRevision,
    JudgmentSet,
    ModuleBrief,
    OwnerResult,
    RelationInput,
    RelationSet,
    ReviewItem,
    RevisionInput,
    SectionBrief,
    SectionSet,
    SectionText,
)


@flow(id="ledger-module-judgment")
def module_judgment(item: ModuleBrief, item_key: str) -> JudgmentSet:
    """One module's author judges its objects in a conversation of its own, from its materials."""

    author = conversation(REPORT_CONSULTANT, key="author", item_key=item_key)
    return judge_module(item, conversation=author, call_id="judge")


@flow(id="ledger-module-relate")
def module_relate(item: RelationInput, item_key: str) -> RelationSet:
    """One author weighs the linker's proposals and relates its own rows to the other modules' flagged rows,
    in its judging conversation."""

    author = resume_conversation(REPORT_CONSULTANT, key="author", item_key=item_key)
    return relate_judgments(item, conversation=author, call_id="relate")


@flow(id="ledger-module-review")
def module_review(item: ReviewItem, item_key: str):  # the YAML gave its result no contract
    """The module lens - review one module's rows from its review packet in a conversation of its own."""

    reviewer = conversation(REPORT_CONSULTANT, key="review", item_key=item_key)
    return review_judgments(item, conversation=reviewer, call_id="review")


@flow(id="ledger-cross-review")
def cross_review(item: CrossBatch, item_key: str) -> CrossReview:
    """One slice of the cross-module review, in a conversation of its own that opens with the shared prefix."""

    reviewer = conversation(REPORT_CONSULTANT, key="cross-review", item_key=item_key)
    return review_cross_module(item, conversation=reviewer, call_id="review")


@flow(id="ledger-module-settle")
def module_settle(item: dict[str, Any], item_key: str) -> OwnerResult:
    """One judging group's review, the three lenses merged by row; the author revises only on blocking
    findings, the program checks the changed rows and the group's record coverage again, and sends them
    back while they still fail, at most twice.  Each round is a conversation of its own, from the materials
    the group was judged from and its rows as the earlier rounds left them."""

    merged = merge_review_findings(item=item, review=item.review, call_id="merge")

    def revise() -> Any:
        first = conversation(REPORT_CONSULTANT, key="revise", item_key=item_key)
        revision = revise_judgments(merged.revision_input, conversation=first, call_id="revise")
        # The program's row checks run again on the rows the revision changed.
        recheck = recheck_judgments(item=item, revision=revision, call_id="recheck")

        def again() -> Any:
            redo = conversation(REPORT_CONSULTANT, key="revise-again", item_key=item_key)
            second = revise_judgments(recheck.revision_input, conversation=redo, call_id="revise-again")
            # The second revision is checked the same way, on both revisions together:
            # a record either of them dropped goes back once more.
            recheck_again = recheck_judgments(item=item, revision=revision, second_revision=second,
                                              call_id="recheck-again")

            def last() -> Any:
                final = conversation(REPORT_CONSULTANT, key="revise-last", item_key=item_key)
                return revise_judgments(recheck_again.revision_input, conversation=final, call_id="revise-last")

            third = when(recheck_again.blocking == True,  # noqa: E712 - a condition the kernel evaluates
                         then=last,
                         otherwise=lambda: value(None, type=JudgmentRevision | None),
                         call_id="route-recheck-again")
            return value({"second": second, "third": third})

        later = when(recheck.blocking == True,  # noqa: E712
                     then=again,
                     otherwise=lambda: value({"second": None, "third": None}),
                     call_id="route-recheck")
        return value({"revision": revision, "second": later.second, "third": later.third})

    revised = when(merged.revise == True,  # noqa: E712
                   then=revise,
                   otherwise=lambda: value({"revision": None, "second": None, "third": None}),
                   call_id="route")
    return close_review(item=item, merged=merged, revision=revised.revision, second_revision=revised.second,
                        third_revision=revised.third, call_id="close")


@flow(id="ledger-row-fix")
def row_fix(item: RevisionInput, item_key: str) -> JudgmentRevision:
    """One judging group's author fixes the rows the fact check found carrying an error, in a conversation
    of its own from the materials the group was judged from and its rows in the settled ledger."""

    author = conversation(REPORT_CONSULTANT, key="row-fix", item_key=item_key)
    return revise_judgments(item, conversation=author, call_id="revise")


@flow(id="ledger-module-writing")
def module_writing(item: dict[str, Any], item_key: str):  # the YAML gave its result no contract
    """A writer writes one group of sections in a conversation of its own, from the group's material; in a
    revision the sections the program carried over from the base version come first as they were and are
    not written again."""

    writer = conversation(REPORT_CONSULTANT, key="writer", item_key=item_key)
    # A revision's carried-over sections, with the base version's final text, come first.
    return in_order(item.sections, _write_one, conversation=writer, start=item.kept_sections,
                    call_id="each-section")


@flow(id="ledger-write-one-section", description="Write one section in the writer's conversation")
def _write_one(section: SectionBrief, conversation: Conversation) -> SectionText:
    return write_section(section, conversation=conversation, call_id="write")


@flow(id="ledger-edit-pass")
def edit_pass(item: EditItem, item_key: str) -> OwnerResult:
    """One editorial pass over an owner's sections; the findings wait for the fact check's row fixes,
    so the writer revises once."""

    editor = conversation(REPORT_CONSULTANT, key="edit", item_key=item_key)
    review = edit_sections(item, conversation=editor, call_id="edit")
    merged = merge_review_findings(item=item, review=review, call_id="merge")
    return hold_edit(item=item, merged=merged, call_id="hold")


@flow(id="ledger-joint-review")
def joint_review(item: JointReviewItem, item_key: str) -> GroundedFindings:
    """One writer's sections and the chapter 1 and 3 units on its rows, edited and fact-checked in one
    fresh conversation."""

    reviewer = conversation(REPORT_CONSULTANT, key="joint-review", item_key=item_key)
    return review_joint(item, conversation=reviewer, call_id="joint-review")


@flow(id="ledger-section-revise")
def section_revise(item: dict[str, Any], item_key: str) -> OwnerResult:
    """One writer revises once, on the editor's findings and the rows the fact check fixed, in its writing
    conversation; the program reconciles the findings and checks the revision, a fresh review checks the
    changed sections against the ledger, and a blocking finding of either sends the writer back once."""

    writer = resume_conversation(REPORT_CONSULTANT, key="writer", item_key=item_key)
    revision = revise_sections(item.revision_input, conversation=writer, call_id="revise")
    merged = value({"findings": item.findings})
    recheck = recheck_edit(item=item, merged=merged, revision=revision, call_id="recheck")

    # What the revision changed is checked against the ledger once, in a fresh
    # conversation, on the changed sections, their rows and records only.
    def check() -> Any:
        checker = conversation(REPORT_CONSULTANT, key="revision-check", item_key=item_key)
        return review_joint(recheck.check_item, conversation=checker, call_id="check")

    checked = when(recheck.has_check == True,  # noqa: E712
                   then=check,
                   otherwise=lambda: value(None, type=GroundedFindings | None),
                   call_id="check-route")
    settled = settle_recheck(recheck=recheck, check=checked, call_id="settle")
    again = when(settled.blocking == True,  # noqa: E712
                 then=lambda: revise_sections(settled.revision_input, conversation=writer, call_id="revise-again"),
                 otherwise=lambda: value(None, type=SectionSet | None),
                 call_id="recheck-route")
    return close_edit(item=item, merged=merged, revision=revision, recheck=settled, recheck_revision=again,
                      call_id="close")


# The item flows kept under their YAML workflow ids (``Pack.named_flows``).
LEDGER_ITEMS = (
    module_judgment,
    module_relate,
    module_review,
    cross_review,
    module_settle,
    row_fix,
    module_writing,
    edit_pass,
    joint_review,
    section_revise,
)
