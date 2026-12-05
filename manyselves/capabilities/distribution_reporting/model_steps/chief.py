"""The chief's turns and its fact checkers'.

The chief's turns are still their YAML tasks, word for word (migration
phase M): the report consultant's instructions, the task's objective and
constraints, and its input and output contracts.  The fact check is a
prompt file, as the ledger's turns are: it submits their findings.  The
check of the chief's fix is the joint review's turn
(``model_steps.ledger.review_joint``).
"""

from __future__ import annotations

from manyselves.packkit import LegacyTask, model_step

from ..types import (
    ChiefChapter1,
    ChiefChapter3,
    ChiefCheck,
    ChiefFix,
    ChiefFixInput,
    ChiefFollowup,
    ChiefInput,
    FactPacket,
    GroundedFindings,
    TopicAnalysis,
    TopicInput,
)
from .ledger import REPORT_CONSULTANT


@model_step(task=LegacyTask("chief-chapter-3"))
def chief_chapter_3(chief_input: ChiefInput) -> ChiefChapter3:
    """Merge the actions and write chapter 3 from the ledger."""


@model_step(task=LegacyTask("revise-chief-actions"))
def revise_chief_actions(check: ChiefCheck) -> ChiefChapter3:
    """Correct chapter 3 on the program's check of its tables, in the chief's conversation."""


@model_step(task=LegacyTask("chief-chapter-1"))
def chief_chapter_1(followup: ChiefFollowup) -> ChiefChapter1:
    """Write chapter 1 on from chapter 3, in the chief's conversation."""


@model_step(task=LegacyTask("chief-chapter-1-alone"))
def chief_chapter_1_alone(chief_input: ChiefInput) -> ChiefChapter1:
    """Write chapter 1 from the chief input, when chapter 3 was carried over and is not in the conversation."""


@model_step(
    id="check-chief-facts",
    agent=REPORT_CONSULTANT,
    prompt="prompts/check-chief-facts.md",
    static_first=True,
    shared_fields=["map", "story_lines"],
    context_fields=["map", "story_lines"],
    attention_budget_tokens=200000,
    recovery="typed-turn-recovery",
)
def check_chief_facts(packet: FactPacket) -> GroundedFindings:
    """Check one packet of chapters 1 and 3 for facts."""


@model_step(task=LegacyTask("revise-chief-facts"))
def revise_chief_facts(fix_input: ChiefFixInput) -> ChiefFix:
    """Fix chapters 1 and 3 on the fact check, only the parts it points at."""


@model_step(task=LegacyTask("chief-chapter-4"))
def chief_chapter_4(topic: TopicInput) -> TopicAnalysis:
    """Write the special-topic chapter the inputs asked for, in the chief's conversation."""
