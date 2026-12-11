from __future__ import annotations

from manyselves.packkit import model_step

from ..roles import REPORT_CONSULTANT
from ..rules.chief import CHIEF_TABLES
from ..steps.run_files import CHECKED
from ..types import (
    ChiefActionBatch,
    ChiefActionBatchInput,
    ChiefChapter1,
    ChiefChapter3,
    ChiefChapter3Overview,
    ChiefFix,
    ChiefFixInput,
    ChiefFollowup,
    ChiefInput,
    FactPacket,
    GroundedFindings,
    TopicAnalysis,
    TopicInput,
)


@model_step(
    id="chief-chapter-3",
    agent=REPORT_CONSULTANT,
    prompt="prompts/chief-chapter-3.md",
    context_fields=["assignment", "skill", "map"],
    attention_budget_tokens=200000,
    recovery="typed-turn-recovery",
    rules=CHIEF_TABLES,
    files=CHECKED,  # what the rule's check reads (steps.chief.chapter_3_check)
    fix_rounds=1,
    fix_prompt="prompts/chief-chapter-3--fix.md",
    keep_draft=False,  # the correction when there is one, as before
    reasoning_effort="low",
)
def chief_chapter_3(chief_input: ChiefInput) -> ChiefChapter3:
    """Merge the actions and write chapter 3 from the ledger; the program's check of its tables sends it back once."""


@model_step(id="chief-chapter-3-overview", agent=REPORT_CONSULTANT, prompt="prompts/chief-chapter-3-overview.md", context_fields=["assignment", "skill", "map"], reasoning_effort="low", attention_budget_tokens=200000, recovery="typed-turn-recovery")
def chief_chapter_3_overview(chief_input: ChiefInput) -> ChiefChapter3Overview:
    """Write chapter 3's overview and cross findings before parallel action batches."""


@model_step(id="chief-chapter-3-actions", agent=REPORT_CONSULTANT, prompt="prompts/chief-chapter-3-actions.md", static_first=True, shared_fields=["assignment", "skill", "map", "rows"], context_fields=["assignment", "skill", "map", "rows"], reasoning_effort="low", attention_budget_tokens=200000, recovery="typed-turn-recovery")
def chief_chapter_3_actions(batch: ChiefActionBatchInput) -> ChiefActionBatch:
    """Write the action rows for one program-formed batch."""


@model_step(id="chief-chapter-1", agent=REPORT_CONSULTANT, prompt="prompts/chief-chapter-1.md", needs_history=True, reasoning_effort="low", attention_budget_tokens=200000, recovery="typed-turn-recovery")
def chief_chapter_1(followup: ChiefFollowup) -> ChiefChapter1:
    """Write chapter 1 on from chapter 3, in the chief's conversation."""


@model_step(id="chief-chapter-1-alone", agent=REPORT_CONSULTANT, prompt="prompts/chief-chapter-1-alone.md", context_fields=["assignment", "skill", "map"], reasoning_effort="low", attention_budget_tokens=200000, recovery="typed-turn-recovery")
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
    reasoning_effort="low",
)
def check_chief_facts(packet: FactPacket) -> GroundedFindings:
    """Check one packet of chapters 1 and 3 for facts."""


@model_step(id="revise-chief-facts", agent=REPORT_CONSULTANT, prompt="prompts/revise-chief-facts.md", reasoning_effort="low", attention_budget_tokens=200000, recovery="typed-turn-recovery")
def revise_chief_facts(fix_input: ChiefFixInput) -> ChiefFix:
    """Fix chapters 1 and 3 on the fact check, only the parts it points at."""


@model_step(id="chief-chapter-4", agent=REPORT_CONSULTANT, prompt="prompts/chief-chapter-4.md", needs_history=True, reasoning_effort="low", recovery="typed-turn-recovery")
def chief_chapter_4(topic: TopicInput) -> TopicAnalysis:
    """Write the special-topic chapter the inputs asked for, in the chief's conversation."""
