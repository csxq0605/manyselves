"""energy-candidates' program steps: the existing domain functions, through the existing adapters (migration phase M).

As for the diagnosis (``steps/diagnosis.py``): each step builds the request
its YAML Tool took and calls the same implementation, so the files it
writes and the results it returns stay as they were.  The flow calls them
as ``program.<step>``.
"""

from __future__ import annotations

from typing import Any

from manyselves.packkit import Keyed, StepContext, step

from ..types import (
    ApplySummary,
    AssumptionCorrection,
    AssumptionDraft,
    AssumptionSummary,
    AttentionResult,
    AttentionSet,
    AttentionSubmission,
    CaliberSet,
    CardSet,
    CheckResult,
    ItemSet,
    ItemsSubmission,
    JudgePlan,
    JudgeSet,
    JudgmentAttempt,
    JudgmentSubmission,
    LookPlan,
    LooksApplied,
    LookSet,
    ManifestCheck,
    RegisterSummary,
    ResidualSet,
    ResidualSubmission,
    SettledResult,
    SiteManifest,
    StepSummary,
    SurveySet,
)
from .diagnosis import _call, tools


def _call_unbound(ctx: StepContext, tool: str, **values: Any) -> Any:
    """A Tool whose request names no Run (the settles of an answer and its correction), called as its YAML was."""

    return tools(ctx.legacy.workspace)[tool](values)


@step(id="survey-energy-inputs", legacy_files=True)
def survey_energy_inputs(ctx: StepContext) -> SurveySet:
    """Survey a folder without a manifest for the drafter; no brief when the folder has one."""

    return _call(ctx, "survey-energy-inputs")


@step(id="check-manifest", legacy_files=True)
def check_manifest(ctx: StepContext, manifest: SiteManifest) -> ManifestCheck:
    """Read the folder with a drafted manifest and say what does not read."""

    return _call(ctx, "check-manifest", manifest=manifest)


@step(id="settle-manifest", legacy_files=True)
def settle_manifest(ctx: StepContext, first: SiteManifest, corrected: Keyed[SiteManifest]) -> ManifestCheck:
    """Keep the corrected draft if it reads, else the first; stop the run if neither does."""

    return _call(ctx, "settle-manifest", first=first, corrected=corrected)


@step(id="parse-energy-inputs", legacy_files=True)
def parse_energy_inputs(ctx: StepContext) -> StepSummary:
    """Read the meter data by the manifest."""

    return _call(ctx, "parse-energy-inputs")


@step(id="profile-energy-data", legacy_files=True)
def profile_energy_data(ctx: StepContext) -> StepSummary:
    """Each meter's energy, average power and coverage over the period."""

    return _call(ctx, "profile-energy-data")


@step(id="caliber-facts", legacy_files=True)
def caliber_facts(ctx: StepContext) -> CaliberSet:
    """Measure how the data behaves: the facts the caliber drafter infers from."""

    return _call(ctx, "caliber-facts")


@step(id="check-assumptions", legacy_files=True)
def check_assumptions(ctx: StepContext, draft: AssumptionDraft) -> CheckResult:
    """Check the drafted inferences and attributes against the facts and the survey."""

    return _call(ctx, "check-assumptions", draft=draft)


@step(id="settle-assumptions", legacy_files=True)
def settle_assumptions(ctx: StepContext, draft: AssumptionDraft, corrected: Keyed[AssumptionCorrection]) -> AssumptionSummary:
    """Number the inferences and attributes that hold, the correction's if there is one."""

    return _call(ctx, "settle-assumptions", draft=draft, corrected=corrected)


@step(id="build-foundation", legacy_files=True)
def build_foundation(ctx: StepContext) -> StepSummary:
    """The company model, the foundation tables and the electricity grid."""

    return _call(ctx, "build-foundation")


@step(id="run-lenses", legacy_files=True)
def run_lenses(ctx: StepContext) -> LookSet:
    """S1: every lens on every meter it applies to; one brief per system with all its differences."""

    return _call(ctx, "run-lenses")


@step(id="apply-looks", legacy_files=True)
def apply_looks(ctx: StepContext, results: Keyed[SettledResult], errors: Keyed[str]) -> LooksApplied:
    """S3: the accepted items computed over the whole period and screened; the residual rounds to run."""

    return _call(ctx, "apply-looks", results=results, errors=errors)


@step(id="judge-briefs", legacy_files=True)
def judge_briefs(ctx: StepContext) -> JudgeSet:
    """S5: one brief per segment of a mechanism family, its rows computed and its checks run."""

    return _call(ctx, "judge-briefs")


@step(id="attention-brief", legacy_files=True)
def attention_brief(ctx: StepContext, judge_results: Keyed[SettledResult], judge_errors: Keyed[str]) -> AttentionSet:
    """Every event card, for the analyst to say what a person should look at first."""

    return _call(ctx, "attention-brief", judge_results=judge_results, judge_errors=judge_errors)


@step(id="register-candidates", legacy_files=True)
def register_candidates(ctx: StepContext, judge_results: Keyed[SettledResult], judge_errors: Keyed[str],
                        assumption_errors: Keyed[str], attention_results: Keyed[AttentionResult],
                        attention_errors: Keyed[str]) -> RegisterSummary:
    """S6 and S7: screen the rows by the preference rules; write the choice table, the cards and the run record."""

    return _call(ctx, "register-candidates", judge_results=judge_results, judge_errors=judge_errors,
                 assumption_errors=assumption_errors, attention_results=attention_results,
                 attention_errors=attention_errors)


# S5, judging.
@step(id="card-requests", legacy_files=True)
def card_requests(ctx: StepContext, key: str, plan: JudgePlan, tools_on: bool) -> CardSet:
    """One request per event of the segment, in the brief's order: the event's frame and the plan's entry for it."""

    return _call(ctx, "card-requests", key=key, plan=plan, tools_on=tools_on)


@step(id="check-event", legacy_files=True)
def check_event(ctx: StepContext, key: str, event: str, submission: JudgmentSubmission,
                first: JudgmentSubmission | None = None) -> CheckResult:
    """Check one event's cards with the segment's check kept to this event; a correction is merged into the first."""

    return _call(ctx, "check-event", key=key, event=event, submission=submission, first=first)


@step(id="settle-judgment", legacy_files=True)
def settle_judgment(ctx: StepContext, key: str, first_submission: JudgmentSubmission, first_check: CheckResult,
                    corrected: Keyed[JudgmentAttempt], correction_errors: Keyed[str]) -> SettledResult:
    """Keep the corrected cards when their check is no worse, else the first."""

    return _call_unbound(ctx, "settle-judgment", key=key, first_submission=first_submission, first_check=first_check,
                 corrected=corrected, correction_errors=correction_errors)


@step(id="assemble-judgment", legacy_files=True)
def assemble_judgment(ctx: StepContext, key: str, results: Keyed[SettledResult], errors: Keyed[str]) -> SettledResult:
    """Put a segment's cards together in the brief's order, check them once more as a whole and keep them."""

    return _call(ctx, "assemble-judgment", key=key, results=results, errors=errors)


@step(id="settle-attention", legacy_files=True)
def settle_attention(ctx: StepContext, submission: AttentionSubmission) -> AttentionResult:
    """Keep the entries that name cards of this run."""

    return _call(ctx, "settle-attention", submission=submission)


# S2 and S4, the looks and the residual rounds.
@step(id="check-look-plan", legacy_files=True)
def check_look_plan(ctx: StepContext, key: str, submission: LookPlan) -> CheckResult:
    """Check a system's plan: every difference accounted for, every trigger answered."""

    return _call(ctx, "check-look-plan", key=key, submission=submission)


@step(id="settle-look", legacy_files=True)
def settle_look(ctx: StepContext, key: str, first_submission: Any, first_check: CheckResult, corrected: Keyed[Any],
                correction_errors: Keyed[str]) -> SettledResult:
    """Keep the corrected answer when the correction round returned one; otherwise the first."""

    return _call_unbound(ctx, "settle-look", key=key, first_submission=first_submission, first_check=first_check,
                         corrected=corrected, correction_errors=correction_errors)


@step(id="item-requests", legacy_files=True)
def item_requests(ctx: StepContext, key: str, plan_result: SettledResult) -> ItemSet:
    """One request per few items of the plan, the same family together, in the plan's order."""

    return _call(ctx, "item-requests", key=key, plan_result=plan_result)


@step(id="check-items", legacy_files=True)
def check_items(ctx: StepContext, key: str, group: str, submission: ItemsSubmission,
                plan_result: SettledResult) -> CheckResult:
    """Check a few items against the plan."""

    return _call(ctx, "check-items", key=key, group=group, submission=submission, plan_result=plan_result)


@step(id="assemble-look", legacy_files=True)
def assemble_look(ctx: StepContext, key: str, plan_result: SettledResult, results: Keyed[SettledResult],
                  errors: Keyed[str]) -> SettledResult:
    """Put a system's look together and check it once more as a whole."""

    return _call(ctx, "assemble-look", key=key, plan_result=plan_result, results=results, errors=errors)


@step(id="residual-brief", legacy_files=True)
def residual_brief(ctx: StepContext, round: int) -> ResidualSet:  # noqa: A002 - the YAML's name
    """S4: brief the largest unexplained pieces of a round (none once the rounds stopped)."""

    return _call(ctx, "residual-brief", round=round)


@step(id="check-look", legacy_files=True)
def check_look(ctx: StepContext, key: str, submission: ResidualSubmission) -> CheckResult:
    """Check a residual answer against the run's data."""

    return _call(ctx, "check-look", key=key, submission=submission)


@step(id="apply-residual", legacy_files=True)
def apply_residual(ctx: StepContext, round: int, results: Keyed[SettledResult],  # noqa: A002
                   errors: Keyed[str]) -> ApplySummary:
    """Compute a round's specs and measure what it added; stop the next round when it added too little."""

    return _call(ctx, "apply-residual", round=round, results=results, errors=errors)
