"""energy-candidates' model turns.  The flow calls them as ``turn.<task>``.

The drafters', the looks' and the first-look page's turns are Python model
steps (2026-12-03): a prompt file each, and the program's check of an answer
as the step's rules, sent back once in the same conversation.  A few items
of a plan are checked against the whole plan, which their request does not
carry: that check stays a program step of the flow, its correction a model
step of its own.  The judging too: a segment read once (with the read-only
Tools when P54 allows), then each event's cards in a fork of that reading,
checked by the rules and sent back once in the same fork.  The turns with
Tools are steps of their own, the same prompt with one line more, so that
P54 = 0 shows the model no Tools at all.
"""

from __future__ import annotations

from manyselves.packkit import model_step

from ..domain.caliber import corrected_draft
from ..roles import CALIBER_DRAFTER, LOSS_ANALYST, MANIFEST_DRAFTER
from ..rules.candidates import CALIBER, CARD, LOOK_PLAN, MANIFEST, RESIDUAL
from ..tools import meter_reading, registered_test
from ..types import (
    AssumptionCorrection,
    AssumptionDraft,
    AttentionBrief,
    AttentionSubmission,
    CaliberBrief,
    CardRequest,
    ItemsFixRequest,
    ItemsRequest,
    ItemsSubmission,
    JudgeBrief,
    JudgePlan,
    JudgmentSubmission,
    LookBrief,
    LookPlan,
    ResidualBrief,
    ResidualSubmission,
    SiteManifest,
    SurveyBrief,
)


@model_step(
    agent=MANIFEST_DRAFTER,
    prompt="prompts/draft-manifest.md",
    rules=MANIFEST,
    fix_rounds=1,
    fix_prompt="prompts/draft-manifest--fix.md",
    keep_draft=False,  # the correction when there is one; the program keeps whichever of the two reads (settle_manifest)
    recovery="typed-turn-recovery",
)
def draft_manifest(brief: SurveyBrief) -> SiteManifest:
    """Write how to read a folder that came without a manifest; the program's trial read sends it back once."""


@model_step(
    agent=CALIBER_DRAFTER,
    prompt="prompts/draft-assumptions.md",
    rules=CALIBER,
    fix_rounds=1,
    fix_prompt="prompts/draft-assumptions--fix.md",
    fix_output=AssumptionCorrection,
    apply_fix=corrected_draft,
    keep_draft=False,  # the first answer with the corrected entries in their places, as before
    context_fields=("facts_text",),
    recovery="typed-turn-recovery",
)
def draft_assumptions(brief: CaliberBrief) -> AssumptionDraft:
    """Infer what the data measures from the program's facts; take the objects' attributes from the survey."""


# What every segment shares comes first and the same in every request, then the family's table, then the segment's rows.
_SHARED = ("facts", "assumptions", "objects", "task", "focus", "kb", "kb_competing", "grading", "card", "screen_rules",
           "roles", "test_types", "axes", "timezone", "citable")
_JUDGE = dict(agent=LOSS_ANALYST, static_first=True, shared_fields=_SHARED, context_fields=(*_SHARED, "family"),
              recovery="typed-turn-recovery")
_PROBES = [meter_reading, registered_test]


@model_step(prompt="prompts/judge-system.md", **_JUDGE)
def judge_system(brief: JudgeBrief) -> JudgePlan:
    """S5: read one segment's computed rows once and plan its event cards."""


@model_step(prompt="prompts/judge-system-tools.md", tools=_PROBES, tool_budget="tool_calls", **_JUDGE)
def judge_system_tools(brief: JudgeBrief) -> JudgePlan:
    """The same, with the read-only Tools: the segment's calls (P54 per event) are the reading's to use."""


@model_step(
    agent=LOSS_ANALYST,
    prompt="prompts/write-card.md",
    static_first=True,
    rules=CARD,
    fix_rounds=1,
    fix_prompt="prompts/write-card--fix.md",
    keep_draft=False,  # the corrected cards when the round returned them, as before
    recovery="typed-turn-recovery",
)
def write_card(request: CardRequest) -> JudgmentSubmission:
    """Write one event's cards, in a fork of the segment's reading; the program's check sends them back once in the same fork."""


@model_step(
    agent=LOSS_ANALYST,
    prompt="prompts/write-card-tools.md",
    static_first=True,
    tools=_PROBES,
    tool_budget="tool_calls",
    fix_tool_budget=0,  # the correction round has what this event's share left
    rules=CARD,
    fix_rounds=1,
    fix_prompt="prompts/write-card-tools--fix.md",
    keep_draft=False,
    recovery="typed-turn-recovery",
)
def write_card_tools(request: CardRequest) -> JudgmentSubmission:
    """The same, with the read-only Tools within this event's share of what the reading left."""


@model_step(agent=LOSS_ANALYST, prompt="prompts/draft-attention.md", recovery="typed-turn-recovery")
def draft_attention(brief: AttentionBrief) -> AttentionSubmission:
    """Say what a person should look at first, from every event card."""


@model_step(
    agent=LOSS_ANALYST,
    prompt="prompts/look-system.md",
    rules=LOOK_PLAN,
    fix_rounds=1,
    fix_prompt="prompts/look-system--fix.md",
    keep_draft=False,  # the corrected plan when the round returned one, as before
    recovery="typed-turn-recovery",
)
def look_system(brief: LookBrief) -> LookPlan:
    """S2: read one system's differences once and hand in a plan of its items, corrected once before any item is written."""


@model_step(agent=LOSS_ANALYST, prompt="prompts/write-items.md", static_first=True, recovery="typed-turn-recovery")
def write_items(request: ItemsRequest) -> ItemsSubmission:
    """Write a few items of the plan, in a fork of the system's reading."""


@model_step(agent=LOSS_ANALYST, prompt="prompts/fix-items.md", needs_history=True, recovery="typed-turn-recovery")
def fix_items(request: ItemsFixRequest) -> ItemsSubmission:
    """Correct those items once, in their fork."""


@model_step(
    agent=LOSS_ANALYST,
    prompt="prompts/look-residual.md",
    rules=RESIDUAL,
    fix_rounds=1,
    fix_prompt="prompts/look-residual--fix.md",
    keep_draft=False,
    recovery="typed-turn-recovery",
)
def look_residual(brief: ResidualBrief) -> ResidualSubmission:
    """S4: answer one residual round, corrected once in the analyst's conversation."""
