"""energy-candidates' model turns.  The flow calls them as ``turn.<task>``.

The drafters' turns and the analyst's first-look page are Python model steps
(2026-12-03): a prompt file each, and the program's check of a draft as the
step's rules, sent back once in the same conversation.  The looks and the
judging are still the YAML tasks, word for word (migration phase M), until
they move too.
"""

from __future__ import annotations

from manyselves.packkit import LegacyTask, model_step

from ..domain.caliber import corrected_draft
from ..roles import CALIBER_DRAFTER, LOSS_ANALYST, MANIFEST_DRAFTER
from ..rules.candidates import CALIBER, MANIFEST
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
    JudgmentFixRequest,
    JudgmentSubmission,
    LookBrief,
    LookFixRequest,
    LookPlan,
    ResidualBrief,
    ResidualFixRequest,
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


@model_step(task=LegacyTask("judge-system"))
def judge_system(brief: JudgeBrief) -> JudgePlan:
    """S5: read one segment's computed rows once and plan its event cards."""


@model_step(task=LegacyTask("judge-system-tools"))
def judge_system_tools(brief: JudgeBrief) -> JudgePlan:
    """The same, with the read-only Tools under the segment's quota."""


@model_step(task=LegacyTask("write-card"))
def write_card(request: CardRequest) -> JudgmentSubmission:
    """Write one event's cards, in a fork of the segment's reading."""


@model_step(task=LegacyTask("write-card-tools"))
def write_card_tools(request: CardRequest) -> JudgmentSubmission:
    """The same, with the read-only Tools while the segment's quota lasts."""


@model_step(task=LegacyTask("fix-judgment"))
def fix_judgment(request: JudgmentFixRequest) -> JudgmentSubmission:
    """Correct one event's cards once, in their fork."""


@model_step(task=LegacyTask("fix-judgment-tools"))
def fix_judgment_tools(request: JudgmentFixRequest) -> JudgmentSubmission:
    """The same, with what is left of the segment's quota."""


@model_step(agent=LOSS_ANALYST, prompt="prompts/draft-attention.md", recovery="typed-turn-recovery")
def draft_attention(brief: AttentionBrief) -> AttentionSubmission:
    """Say what a person should look at first, from every event card."""


@model_step(task=LegacyTask("look-system"))
def look_system(brief: LookBrief) -> LookPlan:
    """S2: read one system's differences once and hand in a plan of its items."""


@model_step(task=LegacyTask("fix-look"))
def fix_look(request: LookFixRequest) -> LookPlan:
    """Correct the plan once, in the analyst's conversation."""


@model_step(task=LegacyTask("write-items"))
def write_items(request: ItemsRequest) -> ItemsSubmission:
    """Write a few items of the plan, in a fork of the system's reading."""


@model_step(task=LegacyTask("fix-items"))
def fix_items(request: ItemsFixRequest) -> ItemsSubmission:
    """Correct those items once, in their fork."""


@model_step(task=LegacyTask("look-residual"))
def look_residual(brief: ResidualBrief) -> ResidualSubmission:
    """S4: answer one residual round."""


@model_step(task=LegacyTask("fix-residual"))
def fix_residual(request: ResidualFixRequest) -> ResidualSubmission:
    """Correct the residual answer once, in the analyst's conversation."""
