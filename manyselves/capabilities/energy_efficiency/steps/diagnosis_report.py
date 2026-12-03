"""The formal report's program steps: the existing domain functions, through the existing adapters (migration phase M).

As for the diagnosis (``steps/diagnosis.py``): each step builds the request
its YAML Tool took and calls the same implementation.
"""

from __future__ import annotations

from manyselves.packkit import Keyed, StepContext, step

from ..types import (
    ChoiceSet,
    DiagnosisReportRequest,
    RewriteCheck,
    Rewritten,
    SectionRewrite,
    Summary,
)
from .diagnosis import _call


@step(id="diagnosis-choose", legacy_files=True)
def diagnosis_choose(ctx: StepContext, request: DiagnosisReportRequest) -> ChoiceSet:
    """Read what a person chose, refuse while a difference has no choice, and list the sections to be written again."""

    return _call(ctx, "diagnosis-choose", request=request.model_dump(mode="json"))


@step(id="diagnosis-rewrite-check", legacy_files=True)
def diagnosis_rewrite_check(ctx: StepContext, key: str, rewrite: SectionRewrite) -> RewriteCheck:
    """Check one section written again against what a person chose."""

    return _call(ctx, "diagnosis-rewrite-check", key=key, rewrite=rewrite)


@step(id="diagnosis-rewritten", legacy_files=True)
def diagnosis_rewritten(ctx: StepContext, key: str, rewrite: SectionRewrite, patches: Keyed[SectionRewrite]) -> Rewritten:
    """Keep one section as it was handed in last."""

    return _call(ctx, "diagnosis-rewritten", key=key, rewrite=rewrite, patches=patches)


@step(id="diagnosis-formal", legacy_files=True)
def diagnosis_formal(ctx: StepContext, choice: ChoiceSet, rewrites: Keyed[Rewritten], rewrite_errors: Keyed[str]) -> Summary:
    """Assemble and print the formal report from what a person chose."""

    return _call(ctx, "diagnosis-formal", choice=choice, rewrites=rewrites, rewrite_errors=rewrite_errors)
