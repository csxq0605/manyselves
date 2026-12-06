"""The formal report's program steps: the existing domain functions, reading and writing the run's directory as before."""

from __future__ import annotations

from manyselves.packkit import Checked, Keyed, StepContext, step

from ..domain.diagnosis_formal import choose_step, formal_step
from ..types import ChoiceSet, DiagnosisReportRequest, Rewritten, SectionRewrite, Summary
from .diagnosis import _plain, workspace_of


@step(id="diagnosis-choose", legacy_files=True)
def diagnosis_choose(ctx: StepContext, request: DiagnosisReportRequest) -> ChoiceSet:
    """Read what a person chose, refuse while a difference has no choice, and list the sections to be written again."""

    return choose_step(workspace_of(ctx), ctx.run_id, _plain(request))


@step(id="diagnosis-rewritten")
def diagnosis_rewritten(key: str, checked: Checked[SectionRewrite]) -> Rewritten:
    """Keep one section as its check settled it: the correction when there was one."""

    return Rewritten(key=key, rewrite=checked.value.model_dump(mode="json"))


@step(id="diagnosis-formal", legacy_files=True)
def diagnosis_formal(ctx: StepContext, choice: ChoiceSet, rewrites: Keyed[Rewritten], rewrite_errors: Keyed[str]) -> Summary:
    """Assemble and print the formal report from what a person chose."""

    return formal_step(workspace_of(ctx), ctx.run_id, _plain(choice), _plain(rewrites), dict(rewrite_errors))
