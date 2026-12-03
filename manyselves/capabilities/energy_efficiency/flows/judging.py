"""S5 of energy-candidates: judging the computed rows, one segment of a mechanism family at a time.

The analyst reads a segment's rows once (with the read-only Tools when P54
allows: the segment's calls are the reading's to use) and plans its event
cards.  Each event's cards are then written in a conversation forked from
that reading, all at once, with an even share of the calls the reading left;
the step's rules check them as the segment's check would, kept to the event,
and send them back once in the same fork.  The program puts the cards
together in the brief's order, each with the receipts its conversation
made, checks them once more as a whole and keeps them.
"""

from __future__ import annotations

from manyselves.packkit import Conversation, conversation, each, flow, when

from ..model_steps import candidates as turn
from ..roles import LOSS_ANALYST
from ..steps import candidates as program
from ..types import CardRequest, JudgeBrief, SettledResult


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
    """One event's cards, checked by the rules and sent back once in the same fork."""

    checked = when(
        item.tools_on == True,  # noqa: E712
        then=lambda: turn.write_card_tools(item, conversation=conversation),
        otherwise=lambda: turn.write_card(item, conversation=conversation),
    )
    return program.settle_event(event=key, checked=checked)
