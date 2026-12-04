"""The chief's flows, as the YAML wrote them (migration phase M).

report-ledger (still YAML) runs them by their workflow ids: in the default
joint review, ledger-joint-draft writes the module sections while the
chief writes chapters 3 and 1 (ledger-chief-draft), then edits each
writer's sections and checks the facts of the chapter 1 and 3 units on its
rows in one pass; in the separate review, ledger-chief writes chapters 3
and 1 and fact-checks them in small packets (ledger-chief-fact-check), each
chapter as soon as it is written.  Either way ledger-chief-finish fixes
chapters 1 and 3 once, checks what the fix changed, and writes chapter 4.

The chief writes in one conversation (``writer``, keyed ``chief``) from the
first chapter to the fourth; its fix has a conversation of its own
(``chief-fix``), and every check starts one.  A revision's carried-over
chapters are used as the base version left them, and chapter 1 is written
on its own when chapter 3 was carried over and is not in the conversation.
The action ids are the YAML's.
"""

from __future__ import annotations

from typing import Any

from manyselves.packkit import (
    cases,
    conversation,
    each,
    flow,
    resume_conversation,
    together,
    value,
    when,
)

from ..model_steps.chief import (
    check_chief_facts,
    chief_chapter_1,
    chief_chapter_1_alone,
    chief_chapter_3,
    chief_chapter_4,
    revise_chief_actions,
    revise_chief_facts,
)
from ..model_steps.ledger import REPORT_CONSULTANT, review_joint
from ..steps.chief import (
    apply_chief_facts,
    apply_chief_fix,
    apply_joint_review,
    check_chief_tables,
    chief_fix_input,
    plan_chief_facts,
    plan_joint_review,
    settle_chief_recheck,
)
from ..types import (
    ChiefChapters,
    ChiefChecked,
    ChiefFix,
    ChiefFollowup,
    ChiefOutputs,
    FactPacket,
    GroundedFindings,
    JointDraft,
    TopicAnalysis,
)
from .ledger_items import joint_review, module_writing

# The chief's conversations are keyed by its owner id.
CHIEF = "chief"
# Chapter 1 reads the chief input already in the conversation.
FOLLOWUP = {"note": "依据同上：上文的总编资料、输入和你提交的第三章"}


def _chapter_3(final: Any, chief: Any) -> Any:
    """A revision's carried-over chapter 3, or chapter 3 written and sent back once on the program's table check."""

    kept3 = final.kept.chapter3

    def write() -> Any:
        chapter3 = chief_chapter_3(final.chief_input, conversation=chief, call_id="chapter-3")
        check3 = check_chief_tables(ledger=final, chapter3=chapter3, call_id="check-3")
        return when(check3.blocking == True,  # noqa: E712 - a condition the kernel evaluates
                    then=lambda: revise_chief_actions(check3, conversation=chief, call_id="revise-3"),
                    otherwise=lambda: chapter3,
                    call_id="route-3")

    return when(kept3.truthy(), then=lambda: kept3, otherwise=write, call_id="route-kept-3")


def _chapter_1(final: Any, chief: Any) -> Any:
    """Chapter 1 carried over; or written on its own, from the chief input, when chapter 3 was carried over
    and is not in the conversation; or written on from chapter 3."""

    kept1 = final.kept.chapter1
    return cases(
        (kept1.truthy(), lambda: kept1),
        (final.kept.chapter3.truthy(),
         lambda: chief_chapter_1_alone(final.chief_input, conversation=chief, call_id="chapter-1-alone")),
        default=lambda: chief_chapter_1(value(FOLLOWUP, type=ChiefFollowup), conversation=chief,
                                        call_id="chapter-1"),
        call_id="route-1",
    )


@flow(id="ledger-chief-draft")
def chief_draft(final: dict[str, Any]) -> ChiefChapters:
    """The chief merges actions and writes chapters 3 and 1 from the ledger, the program checking their tables;
    in a revision a chapter the program carried over is used as the base version left it."""

    chief = conversation(REPORT_CONSULTANT, key="writer", item_key=value(CHIEF))
    chapter3 = _chapter_3(final, chief)
    chapter1 = _chapter_1(final, chief)
    check1 = check_chief_tables(ledger=final, chapter3=chapter3, chapter1=chapter1, call_id="check-1")
    return value({"chapter1": chapter1, "chapter3": chapter3, "check1": check1})


@flow(id="ledger-chief-fact-check")
def chief_fact_check(item: FactPacket, item_key: str) -> GroundedFindings:
    """One packet of chapters 1 and 3 checked for facts in a fresh conversation."""

    checker = conversation(REPORT_CONSULTANT, key="chief-fact-check", item_key=item_key)
    return check_chief_facts(item, conversation=checker, call_id="check")


@flow(id="ledger-chief")
def chief_checked(final: dict[str, Any], context: dict[str, Any]) -> ChiefChecked:
    """The chief writes chapters 3 and 1 from the ledger; chapter 3 is fact-checked in small packets while
    the chief writes chapter 1, and chapter 1 as soon as it is written, while the program checks their
    tables and text.  The one fix and chapter 4 follow in ledger-chief-finish."""

    chief = conversation(REPORT_CONSULTANT, key="writer", item_key=value(CHIEF))
    chapter3 = _chapter_3(final, chief)

    # Neither batch of packets reads the other.
    def chapter_one() -> Any:
        chapter1 = _chapter_1(final, chief)
        check1 = check_chief_tables(ledger=final, chapter3=chapter3, chapter1=chapter1, call_id="check-1")
        # Chapter 1 is fact-checked as written; the program's findings on its tables join the fact check's.
        plan = plan_chief_facts(ledger=final, chapter3=chapter3, chapter1=chapter1, chapter=value("1"),
                                call_id="plan-facts")
        checks = each(plan.fact_items, chief_fact_check, key="packet_id", concurrency=32, lead_seconds=30,
                      call_id="fact-check")
        return value({"chapter1": chapter1, "check1": check1, "packets": plan.fact_items,
                      "results": checks.results})

    def facts_3() -> Any:
        plan = plan_chief_facts(ledger=final, chapter3=chapter3, chapter=value("3"), call_id="plan-facts-3")
        checks = each(plan.fact_items, chief_fact_check, key="packet_id", concurrency=32, lead_seconds=30,
                      call_id="fact-check-3")
        return value({"packets": plan.fact_items, "results": checks.results})

    drafted = together(chapter1=chapter_one, facts3=facts_3, call_id="chapter-1-and-facts-3", concurrency=2)
    one = drafted.chapter1
    checks = apply_chief_facts(packets=one.packets, results=one.results, chapter3_facts=drafted.facts3,
                               ledger=final, chapter1=one.chapter1, chapter3=chapter3, check1=one.check1,
                               call_id="apply-facts")
    return value({"chapter1": one.chapter1, "chapter3": chapter3, "fact_check": checks.check,
                  "fact_blocking": checks.blocking, "row_fix_items": checks.row_fix_items})


@flow(id="ledger-joint-draft")
def joint_draft(final: dict[str, Any], context: dict[str, Any], writing_items: Any) -> JointDraft:
    """Write the module sections while the chief writes chapters 3 and 1; then one joint pass per writer edits
    its sections and checks the facts of the chapter 1 and 3 units on its rows."""

    drafted = together(
        writing=lambda: each(writing_items, module_writing, key="group_id", concurrency=8, lead_seconds=30,
                             on_error="fail", call_id="write-modules").results,
        chief=lambda: chief_draft(final, call_id="chief-draft"),
        call_id="draft",
        concurrency=2,
    )
    chief = drafted.chief
    plan = plan_joint_review(ledger=final, written=drafted.writing, chapter1=chief.chapter1,
                             chapter3=chief.chapter3, call_id="plan-review")
    reviews = each(plan.review_items, joint_review, key="review_id", concurrency=32, lead_seconds=30,
                   call_id="review")
    return apply_joint_review(items=plan.review_items, results=reviews.results, ledger=final,
                              chapter1=chief.chapter1, chapter3=chief.chapter3, check1=chief.check1,
                              call_id="apply-review")


@flow(id="ledger-chief-finish")
def chief_finish(final: dict[str, Any], context: dict[str, Any], checked: dict[str, Any]) -> ChiefOutputs:
    """Chapters 1 and 3 are fixed in one turn of a conversation of its own, on the fact check and the program's
    findings with only the parts they point at; the changed units are checked against the ledger once, and a
    blocking finding, or a blocking finding left unanswered, sends the chief back once; the chief then writes
    chapter 4."""

    chief = resume_conversation(REPORT_CONSULTANT, key="writer", item_key=value(CHIEF))
    chapter1, chapter3, fact_check = checked.chapter1, checked.chapter3, checked.fact_check

    # The findings with the rows and records they cite, and only the parts of the chapters they point at;
    # the answer holds only what changes.
    def fix() -> Any:
        fix_input = chief_fix_input(fact_check=fact_check, chapter1=chapter1, chapter3=chapter3,
                                    call_id="fix-input")
        fixer = conversation(REPORT_CONSULTANT, key="chief-fix", item_key=value(CHIEF))
        return revise_chief_facts(fix_input, conversation=fixer, call_id="fix")

    chief_fix = when(checked.fact_blocking == True,  # noqa: E712
                     then=fix,
                     otherwise=lambda: value(None, type=ChiefFix | None),
                     call_id="route-fact")
    draft = apply_chief_fix(ledger=final, chapter1=chapter1, chapter3=chapter3, fix=chief_fix,
                            fact_check=fact_check, call_id="apply-fix")

    # What the fix changed is checked against the ledger once, in a fresh conversation, on the changed units,
    # their rows and records only.
    def check() -> Any:
        checker = conversation(REPORT_CONSULTANT, key="chief-revision-check", item_key=value(CHIEF))
        revision_check = review_joint(draft.check_item, conversation=checker, call_id="check")
        recheck = settle_chief_recheck(ledger=final, fact_check=fact_check, draft=draft, check=revision_check,
                                       call_id="settle-check")

        def refix() -> Any:
            refix_input = chief_fix_input(fact_check=recheck.fact_check, chapter1=draft.chapter1,
                                          chapter3=draft.chapter3, call_id="refix-input")
            fixer = resume_conversation(REPORT_CONSULTANT, key="chief-fix", item_key=value(CHIEF))
            chief_refix = revise_chief_facts(refix_input, conversation=fixer, call_id="refix")
            return apply_chief_fix(ledger=final, chapter1=draft.chapter1, chapter3=draft.chapter3,
                                   fix=chief_refix, earlier=draft, call_id="apply-refix")

        return when(recheck.blocking == True, then=refix, otherwise=lambda: draft,  # noqa: E712
                    call_id="recheck-route")

    settled = when(draft.has_check == True, then=check, otherwise=lambda: draft,  # noqa: E712
                   call_id="check-route")

    # A revision whose special topic reads as before keeps the base version's chapter 4.
    def topic() -> Any:
        kept4 = final.kept.chapter4
        return when(kept4.truthy(),
                    then=lambda: kept4,
                    otherwise=lambda: chief_chapter_4(context.special_topic_input, conversation=chief,
                                                      call_id="chapter-4"),
                    call_id="route-kept-4")

    chapter4 = when(context.has_special_topic == True,  # noqa: E712
                    then=topic,
                    otherwise=lambda: value(None, type=TopicAnalysis | None),
                    call_id="route-4")
    return value({"chapter1": settled.chapter1, "chapter3": settled.chapter3, "chapter4": chapter4,
                  "texts": settled.texts, "fact_check": fact_check, "declined": settled.declined})


# The chief's flows, kept under their YAML ids: report-ledger runs ledger-joint-draft, ledger-chief and
# ledger-chief-finish by them, and the run page names the fact check's packets by ledger-chief-fact-check.
CHIEF_FLOWS = (chief_draft, chief_fact_check, chief_checked, joint_draft, chief_finish)
