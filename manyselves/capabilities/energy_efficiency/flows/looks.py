"""S2 and S4 of energy-candidates: the analyst's looks at each system and at the residual (migration phase M).

S2: the analyst reads one system's differences once and hands in a plan of
its items (every difference accounted for, every trigger answered); the
program checks the plan and sends it back once.  The items are then written
a few per request, each in a fork of the reading, all at once, each checked
and sent back once in its own fork; the program puts the look together and
checks it once more as a whole.

S4: the residual rounds one after the other (the differences no item
explains); the analyst answers each, the program checks it, sends it back
once, computes the specs and measures what the round added.
"""

from __future__ import annotations

from typing import Any

from manyselves.packkit import Conversation, conversation, each, flow, value

from ..model_steps import candidates as turn
from ..roles import LOSS_ANALYST
from ..steps import candidates as program
from ..types import (
    ApplySummary,
    ItemsAttempt,
    ItemsFixRequest,
    ItemsRequest,
    LookAttempt,
    LookBrief,
    LookFixRequest,
    ResidualAttempt,
    ResidualBrief,
    ResidualFixRequest,
    SettledResult,
)
from .correction import correct_once


@flow(id="look-system")
def look_system(item: LookBrief, key: str) -> SettledResult:
    """One system: a plan of its items, checked and sent back once; the items written a few per request in forks."""

    reading = conversation(LOSS_ANALYST, key="look")
    plan = turn.look_system(item, conversation=reading)
    check = program.check_look_plan(key=key, submission=plan)
    # The plan is corrected before any item is written.
    corrected, errors = correct_once(
        check, {"run_id": item.run_id, "key": key, "check": check, "submission": plan}, correct_look,
        request_type=LookFixRequest, attempt_type=LookAttempt, conversation=reading,
    )
    plan_result = program.settle_look(key=key, first_submission=plan, first_check=check, corrected=corrected,
                                      correction_errors=errors)
    groups = program.item_requests(key=key, plan_result=plan_result)
    # All groups at once; agents.defaults.max_concurrent_requests caps the requests in flight.
    written = each(groups.requests, look_items, key="group", concurrency=8, fork_from=reading, fork_key="items",
                   plan_result=plan_result)
    return program.assemble_look(key=key, plan_result=plan_result, results=written.results, errors=written.errors)


@flow(id="correct-look")
def correct_look(item: LookFixRequest, conversation: Conversation) -> LookAttempt:
    """One correction round of the plan in the analyst's conversation, then the program's check of the plan."""

    fixed = turn.fix_look(item, conversation=conversation)
    return value({"submission": fixed, "check": program.check_look_plan(key=item.key, submission=fixed)},
                 type=LookAttempt)


@flow(id="look-items")
def look_items(item: ItemsRequest, key: str, conversation: Conversation, plan_result: SettledResult) -> SettledResult:
    """A few items of the plan, written in a fork of the reading, checked against the plan and sent back once there."""

    submission = turn.write_items(item, conversation=conversation)
    check = program.check_items(key=item.key, group=key, submission=submission, plan_result=plan_result)
    corrected, errors = correct_once(
        check, {"run_id": item.run_id, "key": item.key, "group": key, "check": check.fix}, correct_items,
        request_type=ItemsFixRequest, attempt_type=ItemsAttempt, conversation=conversation, plan_result=plan_result,
    )
    return program.settle_look(key=item.key, first_submission=submission, first_check=check, corrected=corrected,
                               correction_errors=errors)


@flow(id="correct-items")
def correct_items(item: ItemsFixRequest, conversation: Conversation, plan_result: SettledResult) -> ItemsAttempt:
    """One correction round of a few items in their fork, then the program's check against the plan."""

    fixed = turn.fix_items(item, conversation=conversation)
    recheck = program.check_items(key=item.key, group=item.group, submission=fixed, plan_result=plan_result)
    return value({"submission": fixed, "check": recheck}, type=ItemsAttempt)


@flow(id="residual-round")
def residual_round(item: dict[str, Any]) -> ApplySummary:
    """One residual round: the largest unexplained pieces (none once the rounds stopped), answered and computed."""

    brief = program.residual_brief(round=item["round"])
    answers = each(brief.briefs, look_residual, key="key", concurrency=1)
    return program.apply_residual(round=item["round"], results=answers.results, errors=answers.errors)


@flow(id="look-residual")
def look_residual(item: ResidualBrief, key: str) -> SettledResult:
    """The analyst answers one residual round; the program checks it, sends it back once and settles it."""

    answering = conversation(LOSS_ANALYST, key="residual")
    submission = turn.look_residual(item, conversation=answering)
    check = program.check_look(key=key, submission=submission)
    corrected, errors = correct_once(
        check, {"run_id": item.run_id, "key": key, "check": check, "submission": submission}, correct_residual,
        request_type=ResidualFixRequest, attempt_type=ResidualAttempt, conversation=answering,
    )
    return program.settle_look(key=key, first_submission=submission, first_check=check, corrected=corrected,
                               correction_errors=errors)


@flow(id="correct-residual")
def correct_residual(item: ResidualFixRequest, conversation: Conversation) -> ResidualAttempt:
    """One correction round of a residual answer, then the program's check."""

    fixed = turn.fix_residual(item, conversation=conversation)
    return value({"submission": fixed, "check": program.check_look(key=item.key, submission=fixed)},
                 type=ResidualAttempt)
