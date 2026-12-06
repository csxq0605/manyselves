"""energy-candidates' model turns.  The flow calls them as ``turn.<task>``.

The drafters' turns are Python model steps (2026-12-03): a prompt file each,
and the program's check of an answer as the step's rules, sent back once in
the same conversation.
"""

from __future__ import annotations

from manyselves.packkit import model_step

from ..domain.caliber import corrected_draft
from ..roles import CALIBER_DRAFTER, MANIFEST_DRAFTER
from ..rules.candidates import CALIBER, MANIFEST
from ..types import AssumptionCorrection, AssumptionDraft, CaliberBrief, SiteManifest, SurveyBrief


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
