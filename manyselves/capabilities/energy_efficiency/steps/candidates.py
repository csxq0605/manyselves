"""energy-candidates' program steps: the existing domain functions, through the existing adapters (migration phase M).

As for the diagnosis (``steps/diagnosis.py``): each step builds the request
its YAML Tool took and calls the same implementation, so the files it
writes and the results it returns stay as they were.  The flow calls them
as ``program.<step>``.
"""

from __future__ import annotations

from typing import Any

from manyselves.packkit import Checked, JournalEntry, Keyed, StepContext, step

from ..domain.analysis import assemble_judgment as assemble_cards
from ..domain.analysis import card_requests as requests_of
from ..domain.analysis import settle_checked
from ..domain.desk import as_desk_receipt
from ..types import (
    ApplySummary,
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
from .diagnosis import _call, _within, tools


def _call_unbound(ctx: StepContext, tool: str, **values: Any) -> Any:
    """A Tool whose request names no Run (the settles of an answer and its correction), called as its YAML was."""

    return tools(ctx.legacy.workspace)[tool](values)


@step(id="survey-energy-inputs", legacy_files=True)
def survey_energy_inputs(ctx: StepContext) -> SurveySet:
    """Survey a folder without a manifest for the drafter; no brief when the folder has one."""

    return _call(ctx, "survey-energy-inputs")


@step(id="settle-manifest", legacy_files=True)
def settle_manifest(ctx: StepContext, checked: Checked[SiteManifest]) -> ManifestCheck:
    """Keep the corrected draft if it reads, else the first; stop the run if neither does."""

    if checked.draft is None:  # not sent back, or its correction round failed
        return _call(ctx, "settle-manifest", first=checked.value, corrected={})
    return _call(ctx, "settle-manifest", first=checked.draft, corrected={"correction": checked.value})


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


@step(id="settle-assumptions", legacy_files=True)
def settle_assumptions(ctx: StepContext, checked: Checked[AssumptionDraft]) -> AssumptionSummary:
    """Number the inferences and attributes that hold: the first answer with its correction merged in (``corrected_draft``)."""

    return _call(ctx, "settle-assumptions", draft=checked.value, corrected={})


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


# S5, judging.  A segment's reading makes its calls in the segment's scope; each event's conversation makes its own in
# the event's scope, below it.
def _counted(entry: JournalEntry) -> bool:
    """A call that counts against a turn's budget, as the runtime counts it (``TurnJournal``)."""

    return entry.state in {"ok", "failed"} or (entry.state == "rejected" and not entry.free)


def _scope_of(entry: JournalEntry) -> str:
    return str(getattr(entry, "scope", "") or "")


@step(id="card-requests", legacy_files=True)
def card_requests(ctx: StepContext, key: str, plan: JudgePlan, tools_on: bool) -> CardSet:
    """One request per event of the segment, in the brief's order: its frame, the plan's entry and its share of the calls the reading left."""

    used = sum(1 for entry in ctx.journal() if _scope_of(entry) == ctx.scope and _counted(entry)) if tools_on else 0
    return CardSet.model_validate(requests_of(ctx.legacy.workspace, ctx.run_id, key, plan.model_dump(mode="json"), tools_on, used))


@step(id="settle-event")
def settle_event(ctx: StepContext, event: str, checked: Checked[JudgmentSubmission]) -> SettledResult:
    """One event's cards as their check settled them, with the receipts of the calls made in this event's conversation."""

    receipts = [{**as_desk_receipt(entry), "event": event} for entry in ctx.journal() if _within(entry, ctx.scope)]
    notes = [f"退回修改的那一轮失败了，保留第一次的答复：{checked.fix_error[:200]}"] if checked.fix_error else []
    return SettledResult(submission=checked.value.model_dump(mode="json"), check={"receipts": receipts},
                         corrected=checked.fixed, notes=notes)


@step(id="assemble-judgment", legacy_files=True)
def assemble_judgment(ctx: StepContext, key: str, results: Keyed[SettledResult], errors: Keyed[str]) -> SettledResult:
    """Put a segment's cards together in the brief's order, check them once more as a whole and keep them.

    Each card is checked on the receipts its conversation could cite: the reading's (numbered R1, R2… in the
    segment's conversation) and its event's own, numbered on from the reading's in the event's fork.
    """

    reading = [as_desk_receipt(entry) for entry in ctx.journal() if _scope_of(entry) == ctx.scope]
    found = {event: result.model_dump(mode="json") for event, result in results.items()}
    receipts = {event: [*reading, *result["check"].get("receipts", [])] for event, result in found.items()}
    return SettledResult.model_validate(assemble_cards(ctx.legacy.workspace, ctx.run_id, key, found, dict(errors),
                                                       reading, event_receipts=receipts))


@step(id="settle-attention", legacy_files=True)
def settle_attention(ctx: StepContext, submission: AttentionSubmission) -> AttentionResult:
    """Keep the entries that name cards of this run."""

    return _call(ctx, "settle-attention", submission=submission)


# S2 and S4, the looks and the residual rounds.
@step(id="settle-look-plan")
def settle_look_plan(checked: Checked[LookPlan]) -> SettledResult:
    """A system's plan as its check settled it: the corrected plan when the round returned one, with the problems left."""

    return SettledResult.model_validate(_settled(checked))


def _settled(checked: Checked[Any]) -> dict[str, Any]:
    value = checked.value.model_dump(mode="json") if hasattr(checked.value, "model_dump") else checked.value
    return settle_checked(value, [problem.model_dump(mode="json") for problem in checked.problems], checked.fixed, checked.fix_error)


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


@step(id="settle-residual")
def settle_residual(checked: Checked[ResidualSubmission]) -> SettledResult:
    """A residual round as its check settled it: the corrected answer when the round returned one, with the problems left."""

    return SettledResult.model_validate(_settled(checked))


@step(id="apply-residual", legacy_files=True)
def apply_residual(ctx: StepContext, round: int, results: Keyed[SettledResult],  # noqa: A002
                   errors: Keyed[str]) -> ApplySummary:
    """Compute a round's specs and measure what it added; stop the next round when it added too little."""

    return _call(ctx, "apply-residual", round=round, results=results, errors=errors)
