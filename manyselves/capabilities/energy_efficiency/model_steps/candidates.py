"""energy-candidates' model turns: the existing YAML tasks, word for word (migration phase M).

Each turn is its task as the model sees it now (the agent's instructions,
the task, its contracts and Tools); only how the flow calls it is written
here.  The flow calls them as ``turn.<task>``.
"""

from __future__ import annotations

from manyselves.packkit import LegacyTask, model_step

from ..types import (
    AssumptionCorrection,
    AssumptionDraft,
    AssumptionFixRequest,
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
    ManifestFixRequest,
    ResidualBrief,
    ResidualFixRequest,
    ResidualSubmission,
    SiteManifest,
    SurveyBrief,
)


@model_step(task=LegacyTask("draft-manifest"))
def draft_manifest(brief: SurveyBrief) -> SiteManifest:
    """Write how to read a folder that came without a manifest."""


@model_step(task=LegacyTask("fix-manifest"))
def fix_manifest(request: ManifestFixRequest) -> SiteManifest:
    """Correct the drafted manifest once, in the drafter's conversation."""


@model_step(task=LegacyTask("draft-assumptions"))
def draft_assumptions(brief: CaliberBrief) -> AssumptionDraft:
    """Infer what the data measures from the program's facts; take the objects' attributes from the survey."""


@model_step(task=LegacyTask("fix-assumptions"))
def fix_assumptions(request: AssumptionFixRequest) -> AssumptionCorrection:
    """Correct the drafted inferences and attributes once, in the drafter's conversation."""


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


@model_step(task=LegacyTask("draft-attention"))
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
