"""S5 of energy-candidates: judging the computed rows, one segment of a mechanism family at a time (migration phase M).

The analyst reads a segment's rows once (with the read-only Tools when the
quota P54 allows) and plans its event cards.  Each event's cards are then
written in a conversation forked from that reading, all at once, checked by
the program and sent back once in the same fork, as an item of its own so
that a failed correction keeps the first cards.  The program puts the cards
together in the brief's order, checks them once more as a whole and keeps
them.
"""

from __future__ import annotations

from manyselves.packkit import Conversation, conversation, each, flow, value, when

from ..model_steps import candidates as turn
from ..roles import LOSS_ANALYST
from ..steps import candidates as program
from ..types import (
    CardRequest,
    JudgeBrief,
    JudgmentAttempt,
    JudgmentFixRequest,
    JudgmentSubmission,
    SettledResult,
)
from .correction import correct_once


@flow(id="judge-system")
def judge_system(item: JudgeBrief, key: str) -> SettledResult:
    """One segment: read once and plan the cards; every event written at once in a fork of the reading."""

    judging = conversation(LOSS_ANALYST, key="judge")
    plan = when(
        item.tools_on == True,  # noqa: E712 - the kernel's condition, not Python's truth
        then=lambda: turn.judge_system_tools(item, conversation=judging),
        otherwise=lambda: turn.judge_system(item, conversation=judging),
    )
    cards = program.card_requests(key=key, plan=plan, tools_on=item.tools_on)
    # Four events at a time; agents.defaults.max_concurrent_requests caps the requests in flight.
    events = each(cards.requests, judge_event, key="event", concurrency=4, fork_from=judging, fork_key="card")
    return program.assemble_judgment(key=key, results=events.results, errors=events.errors)


@flow(id="judge-event")
def judge_event(item: CardRequest, key: str, conversation: Conversation) -> SettledResult:
    """One event's cards, checked with the segment's check kept to this event, and sent back once in the same fork."""

    submission = when(
        item.tools_on == True,  # noqa: E712
        then=lambda: turn.write_card_tools(item, conversation=conversation),
        otherwise=lambda: turn.write_card(item, conversation=conversation),
    )
    check = program.check_event(key=item.key, event=key, submission=submission)
    corrected, errors = correct_once(
        check, {"run_id": item.run_id, "key": item.key, "fix": check.fix, "tools_on": item.tools_on}, correct_event,
        request_type=JudgmentFixRequest, attempt_type=JudgmentAttempt, conversation=conversation, first=submission,
        event=key,
    )
    return program.settle_judgment(key=item.key, first_submission=submission, first_check=check,
                                   corrected=corrected, correction_errors=errors)


@flow(id="correct-event")
def correct_event(item: JudgmentFixRequest, conversation: Conversation, first: JudgmentSubmission,
                  event: str) -> JudgmentAttempt:
    """One correction round in the event's fork, merged into its first answer, then the program's check of this event."""

    fixed = when(
        item.tools_on == True,  # noqa: E712
        then=lambda: turn.fix_judgment_tools(item, conversation=conversation),
        otherwise=lambda: turn.fix_judgment(item, conversation=conversation),
    )
    recheck = program.check_event(key=item.key, event=event, submission=fixed, first=first)
    return value({"submission": recheck.submission, "check": recheck}, type=JudgmentAttempt)
