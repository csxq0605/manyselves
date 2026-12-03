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
    CaliberBrief,
    ManifestFixRequest,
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
