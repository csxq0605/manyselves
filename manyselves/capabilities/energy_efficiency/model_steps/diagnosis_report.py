"""The formal report's model turn: one section written again under what a person chose, checked and corrected once."""

from __future__ import annotations

from manyselves.packkit import model_step

from ..roles import DIAGNOSTICIAN
from ..rules.diagnosis_report import REWRITE
from ..types import RewriteRequest, SectionRewrite


@model_step(
    agent=DIAGNOSTICIAN,
    prompt="prompts/rewrite-diagnosis-section.md",
    rules=REWRITE,
    fix_rounds=1,
    fix_prompt="prompts/rewrite-diagnosis-section--fix.md",
    keep_draft=False,  # the section as it was handed in last, as before
    recovery="typed-turn-recovery",
)
def rewrite_diagnosis_section(request: RewriteRequest) -> SectionRewrite:
    """Write one section again under what a person chose; corrected once in the same conversation."""
