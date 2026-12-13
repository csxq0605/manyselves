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
    chief_chapter_3_actions,
    chief_chapter_3_overview,
    chief_chapter_4,
    revise_chief_facts,
)
from ..model_steps.ledger import review_joint
from ..roles import REPORT_CONSULTANT
from ..steps.chief import (
    apply_chief_chapter_3_fix,
    apply_chief_facts,
    apply_chief_fix,
    apply_joint_review,
    assemble_chief_chapter_3,
    check_chief_tables,
    chief_chapter_1_followup,
    plan_chief_chapter_3,
    plan_chief_facts,
    plan_chief_fix,
    plan_joint_review,
    settle_chief_recheck,
)
from ..types import (
    ChiefActionBatch,
    ChiefActionBatchInput,
    ChiefChapters,
    ChiefChecked,
    ChiefFix,
    ChiefFixInput,
    ChiefOutputs,
    FactPacket,
    GroundedFindings,
    JointDraft,
    JointReviewItem,
    TopicAnalysis,
)
from .ledger_items import joint_review, module_writing

# The chief's conversations are keyed by its owner id.
CHIEF = "chief"
# Chapter 1 reads the chief input already in the conversation.
FOLLOWUP = {"note": "依据同上：上文的总编资料、输入和你提交的第三章"}


def _chapter_3(final: Any, chief: Any) -> Any:
    kept3 = final.kept.chapter3

    def write() -> Any:
        plan3 = plan_chief_chapter_3(ledger=final, call_id="plan-chapter-3")

        def sharded() -> Any:
            parts = together(
                overview=lambda: chief_chapter_3_overview(plan3.overview_input, conversation=chief, call_id="chapter-3-overview"),
                actions=lambda: each(plan3.action_batches, chief_actions_batch, key="batch_id", concurrency=4, lead_seconds=15, on_error="fail", call_id="chapter-3-actions").results,
                call_id="chapter-3-parallel",
                concurrency=2,
            )
            assembled = assemble_chief_chapter_3(ledger=final, overview=parts.overview, batches=parts.actions, call_id="assemble-chapter-3")
            chk3 = check_chief_tables(ledger=final, chapter3=assembled, call_id="check-3")

            def fix3() -> Any:
                plan3_fix = plan_chief_fix(fact_check=chk3, chapter1=value({}), chapter3=assembled, prefix=value("T3-"), call_id="plan-fix-3")
                fixes3 = when(plan3_fix.sharded == True, then=lambda: each(plan3_fix.fix_items, chief_fix_one, key="fix_id", concurrency=4, on_error="fail", call_id="fix-3-shards").results, otherwise=lambda: chief_fix_one(plan3_fix.single, value("T3-chief")), call_id="route-fix-3")  # noqa: E712
                return apply_chief_chapter_3_fix(chapter3=assembled, fixes=fixes3, call_id="apply-fix-3")

            return when(chk3.blocking == True, then=fix3, otherwise=lambda: assembled, call_id="route-check-3")  # noqa: E712

        return when(plan3.sharded == True, then=sharded, otherwise=lambda: chief_chapter_3(final.chief_input, conversation=chief, call_id="chapter-3").value, call_id="route-sharded-3")  # noqa: E712

    return when(kept3.truthy(), then=lambda: kept3, otherwise=write, call_id="route-kept-3")


@flow(id="ledger-chief-actions-batch")
def chief_actions_batch(item: ChiefActionBatchInput, item_key: str) -> ChiefActionBatch:
    """Write one sharded chapter 3 action batch in a fresh conversation."""
    writer = conversation(REPORT_CONSULTANT, key="chief-actions", item_key=item_key)
    return chief_chapter_3_actions(item, conversation=writer, call_id="actions")


def _chapter_1(final: Any, chief: Any, chapter3: Any) -> Any:
    kept1 = final.kept.chapter1

    def write_followup() -> Any:
        followup = chief_chapter_1_followup(ledger=final, chapter3=chapter3, note=value(FOLLOWUP["note"]), call_id="chapter-1-followup")
        return chief_chapter_1(followup, conversation=chief, call_id="chapter-1")

    return cases(
        (kept1.truthy(), lambda: kept1),
        (final.kept.chapter3.truthy(), lambda: chief_chapter_1_alone(final.chief_input, conversation=chief, call_id="chapter-1-alone")),
        default=write_followup,
        call_id="route-1",
    )


@flow(id="ledger-chief-draft")
def chief_draft(final: dict[str, Any]) -> ChiefChapters:
    """The chief merges actions and writes chapters 3 and 1 from the ledger, the program checking their tables;
    in a revision a chapter the program carried over is used as the base version left it."""
    chief = conversation(REPORT_CONSULTANT, key="writer", item_key=value(CHIEF))
    chapter3 = _chapter_3(final, chief)
    chapter1 = _chapter_1(final, chief, chapter3)
    check1 = check_chief_tables(ledger=final, chapter3=chapter3, chapter1=chapter1, call_id="check-1")
    return value({"chapter1": chapter1, "chapter3": chapter3, "check1": check1})


@flow(id="ledger-chief-fact-check")
def chief_fact_check(item: FactPacket, item_key: str) -> GroundedFindings:
    """One packet of chapters 1 and 3 checked for facts in a fresh conversation."""
    checker = conversation(REPORT_CONSULTANT, key="chief-fact-check", item_key=item_key)
    return check_chief_facts(item, conversation=checker, call_id="check")


@flow(id="ledger-chief-fix-one")
def chief_fix_one(item: ChiefFixInput, item_key: str) -> ChiefFix:
    """Fix one disjoint shard of chapters 1 and 3 in a fresh conversation."""
    fixer = conversation(REPORT_CONSULTANT, key="chief-fix", item_key=item_key)
    return revise_chief_facts(item, conversation=fixer, call_id="fix")


@flow(id="ledger-chief-recheck-one")
def chief_recheck_one(item: JointReviewItem, item_key: str) -> GroundedFindings:
    """Check one shard of changed chief units against the ledger in a fresh conversation."""
    checker = conversation(REPORT_CONSULTANT, key="chief-revision-check", item_key=item_key)
    return review_joint(item, conversation=checker, call_id="check")


@flow(id="ledger-chief")
def chief_checked(final: dict[str, Any], context: dict[str, Any]) -> ChiefChecked:
    """The chief writes chapters 3 and 1 from the ledger; chapter 3 is fact-checked in small packets while
    the chief writes chapter 1, and chapter 1 as soon as it is written, while the program checks their
    tables and text.  The one fix and chapter 4 follow in ledger-chief-finish."""
    chief = conversation(REPORT_CONSULTANT, key="writer", item_key=value(CHIEF))
    chapter3 = _chapter_3(final, chief)

    # Neither batch of packets reads the other.
    def chapter_one() -> Any:
        chapter1 = _chapter_1(final, chief, chapter3)
        check1 = check_chief_tables(ledger=final, chapter3=chapter3, chapter1=chapter1, call_id="check-1")
        # Chapter 1 is fact-checked as written; the program's findings on its tables join the fact check's.
        plan = plan_chief_facts(ledger=final, chapter3=chapter3, chapter1=chapter1, chapter=value("1"), call_id="plan-facts")
        checks = each(plan.fact_items, chief_fact_check, key="packet_id", concurrency=16, call_id="fact-check")
        return value({"chapter1": chapter1, "check1": check1, "packets": plan.fact_items, "results": checks.results})

    def facts_3() -> Any:
        plan = plan_chief_facts(ledger=final, chapter3=chapter3, chapter=value("3"), call_id="plan-facts-3")
        checks = each(plan.fact_items, chief_fact_check, key="packet_id", concurrency=16, call_id="fact-check-3")
        return value({"packets": plan.fact_items, "results": checks.results})

    drafted = together(chapter1=chapter_one, facts3=facts_3, call_id="chapter-1-and-facts-3", concurrency=2)
    one = drafted.chapter1
    checks = apply_chief_facts(packets=one.packets, results=one.results, chapter3_facts=drafted.facts3, ledger=final, chapter1=one.chapter1, chapter3=chapter3, check1=one.check1, call_id="apply-facts")
    return value({"chapter1": one.chapter1, "chapter3": chapter3, "fact_check": checks.check, "fact_blocking": checks.blocking, "row_fix_items": checks.row_fix_items})


@flow(id="ledger-joint-draft")
def joint_draft(final: dict[str, Any], context: dict[str, Any], writing_items: Any) -> JointDraft:
    """Write the module sections while the chief writes chapters 3 and 1; then one joint pass per writer edits
    its sections and checks the facts of the chapter 1 and 3 units on its rows."""
    drafted = together(
        writing=lambda: each(writing_items, module_writing, key="group_id", concurrency=16, on_error="fail", call_id="write-modules").results,
        chief=lambda: chief_draft(final, call_id="chief-draft"),
        call_id="draft",
        concurrency=2,
    )
    chief = drafted.chief
    plan = plan_joint_review(ledger=final, written=drafted.writing, chapter1=chief.chapter1, chapter3=chief.chapter3, call_id="plan-review")
    reviews = each(plan.review_items, joint_review, key="review_id", concurrency=16, call_id="review")
    return apply_joint_review(items=plan.review_items, results=reviews.results, ledger=final, chapter1=chief.chapter1, chapter3=chief.chapter3, check1=chief.check1, call_id="apply-review")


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
        plan = plan_chief_fix(fact_check=fact_check, chapter1=chapter1, chapter3=chapter3, call_id="plan-fix")
        fixes = when(
            plan.sharded == True,  # noqa: E712
            then=lambda: each(plan.fix_items, chief_fix_one, key="fix_id", concurrency=4, on_error="fail", call_id="chief-fix-shards").results,
            otherwise=lambda: chief_fix_one(plan.single, value(CHIEF)),
            call_id="route-fix",
        )
        return value({"sharded": plan.sharded, "fixes": fixes})

    chief_fix = when(
        checked.fact_blocking == True,  # noqa: E712
        then=fix,
        otherwise=lambda: value({"sharded": False, "fixes": None}),
        call_id="route-fact",
    )
    draft = apply_chief_fix(ledger=final, chapter1=chapter1, chapter3=chapter3, fixes=chief_fix.fixes, fact_check=fact_check, call_id="apply-fix")

    # What the fix changed is checked against the ledger once, in a fresh conversation, on the changed units,
    # their rows and records only.
    def check() -> Any:
        revision_check = when(draft.sharded_check == True, then=lambda: each(draft.check_items, chief_recheck_one, key="review_id", concurrency=6, on_error="fail", call_id="chief-recheck-shards").results, otherwise=lambda: chief_recheck_one(draft.check_item, value(CHIEF)), call_id="route-recheck")  # noqa: E712
        recheck = settle_chief_recheck(ledger=final, fact_check=fact_check, draft=draft, checks=revision_check, call_id="settle-check")

        def refix() -> Any:
            refix_plan = plan_chief_fix(fact_check=recheck.fact_check, chapter1=draft.chapter1, chapter3=draft.chapter3, prefix=value("R-"), call_id="plan-refix")

            def nonsharded_route() -> Any:
                def same_conv() -> Any:
                    fixer = resume_conversation(REPORT_CONSULTANT, key="chief-fix", item_key=value(CHIEF))
                    return revise_chief_facts(refix_plan.single, conversation=fixer, call_id="refix")

                return when(
                    chief_fix.sharded == True,  # noqa: E712
                    then=lambda: chief_fix_one(refix_plan.single, value("R-chief")),
                    otherwise=same_conv,
                    call_id="route-refix-conv",
                )

            chief_refix = when(
                refix_plan.sharded == True,  # noqa: E712
                then=lambda: each(refix_plan.fix_items, chief_fix_one, key="fix_id", concurrency=4, on_error="fail", call_id="chief-refix-shards").results,
                otherwise=nonsharded_route,
                call_id="route-refix",
            )
            return apply_chief_fix(ledger=final, chapter1=draft.chapter1, chapter3=draft.chapter3, fixes=chief_refix, earlier=draft, call_id="apply-refix")

        return when(
            recheck.blocking == True,  # noqa: E712
            then=refix,
            otherwise=lambda: draft,
            call_id="recheck-route",
        )

    settled = when(
        draft.has_check == True,  # noqa: E712
        then=check,
        otherwise=lambda: draft,
        call_id="check-route",
    )

    # A revision whose special topic reads as before keeps the base version's chapter 4.
    def topic() -> Any:
        kept4 = final.kept.chapter4
        return when(kept4.truthy(), then=lambda: kept4, otherwise=lambda: chief_chapter_4(context.special_topic_input, conversation=chief, call_id="chapter-4"), call_id="route-kept-4")

    chapter4 = when(
        context.has_special_topic == True,  # noqa: E712
        then=topic,
        otherwise=lambda: value(None, type=TopicAnalysis | None),
        call_id="route-4",
    )
    return value({"chapter1": settled.chapter1, "chapter3": settled.chapter3, "chapter4": chapter4, "texts": settled.texts, "fact_check": fact_check, "declined": settled.declined})


# The chief's flows, kept under their YAML ids: report-ledger runs ledger-joint-draft, ledger-chief and
# ledger-chief-finish by them, and the run page names the fact check's packets by ledger-chief-fact-check.
CHIEF_FLOWS = (chief_draft, chief_actions_batch, chief_fact_check, chief_fix_one, chief_recheck_one, chief_checked, joint_draft, chief_finish)
