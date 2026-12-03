"""energy-candidates: the flow, as the YAML wrote it (migration phase M).

The program reads one site's meter data and, where the folder came without
a manifest, a drafter writes how to read it.  The program measures how the
data behaves and a drafter writes what it infers about what the data
measures.  The program builds the foundation tables and runs its lenses on
the electricity grid (the differences); the analyst proposes the loss items
one system at a time, then in residual rounds; the program computes every
item over the whole period; the analyst judges the rows of each segment and
drafts what a person should look at first; the program screens the rows by
the preference rules and writes the workbook (台账).

Each drafter's answer is checked by the program and sent back once in the
same conversation, as an item of its own, so that a failed correction keeps
the first answer.
"""

from __future__ import annotations

from manyselves.packkit import LegacyFlow, conversation, each, flow, publish

from ..model_steps import candidates as turn
from ..roles import CALIBER_DRAFTER, CANDIDATE_REGISTER, LOSS_ANALYST, MANIFEST_DRAFTER
from ..steps import candidates as program
from ..types import (
    AssumptionCorrection,
    AssumptionFixRequest,
    AssumptionSummary,
    AttentionBrief,
    AttentionResult,
    CaliberBrief,
    CandidatesRequest,
    ManifestCheck,
    ManifestFixRequest,
    RegisterSummary,
    SiteManifest,
    SurveyBrief,
)
from .correction import correct_once
from .judging import judge_system

# Still YAML in this commit, run by their ids: the looks and the residual rounds.
LOOK_SYSTEM = LegacyFlow("look-system", key="item_key")
RESIDUAL_ROUND = LegacyFlow("residual-round", key="item_key")


@flow(id="energy-candidates")
def energy_candidates(request: CandidatesRequest) -> RegisterSummary:
    """Find the loss items of one site's meter data and write the workbook a person chooses from."""

    survey = program.survey_energy_inputs()
    # Without a manifest that reads nothing after this can run: a failed draft fails the run.
    each(survey.briefs, draft_manifest, key="key", concurrency=1, on_error="fail")
    program.parse_energy_inputs()
    program.profile_energy_data()
    caliber = program.caliber_facts()
    assumptions = each(caliber.briefs, draft_assumptions, key="key", concurrency=1)
    program.build_foundation()
    lenses = program.run_lenses()
    looks = each(lenses.briefs, LOOK_SYSTEM, key="key", concurrency=4)
    applied = program.apply_looks(results=looks.results, errors=looks.errors)
    each(applied.rounds, RESIDUAL_ROUND, key="key", concurrency=1)
    segments = program.judge_briefs()
    # Every segment at once; agents.defaults.max_concurrent_requests caps the requests in flight.
    judged = each(segments.briefs, judge_system, key="key", concurrency=12)
    pages = program.attention_brief(judge_results=judged.results, judge_errors=judged.errors)
    attention = each(pages.briefs, draft_attention, key="key", concurrency=1)
    register = program.register_candidates(
        judge_results=judged.results, judge_errors=judged.errors, assumption_errors=assumptions.errors,
        attention_results=attention.results, attention_errors=attention.errors,
    )
    publish(CANDIDATE_REGISTER, register, name="register")
    return register


@flow(id="draft-manifest")
def draft_manifest(item: SurveyBrief, key: str) -> ManifestCheck:
    """The drafter writes how to read the folder; the program reads with it, sends it back once and keeps a draft that reads."""

    drafting = conversation(MANIFEST_DRAFTER, key="manifest")
    manifest = turn.draft_manifest(item, conversation=drafting)
    check = program.check_manifest(manifest=manifest)
    corrected, _errors = correct_once(check, {"check": check, "manifest": manifest}, turn.fix_manifest,
                                      request_type=ManifestFixRequest, attempt_type=SiteManifest, conversation=drafting)
    return program.settle_manifest(first=manifest, corrected=corrected)


@flow(id="draft-assumptions")
def draft_assumptions(item: CaliberBrief, key: str) -> AssumptionSummary:
    """The drafter infers what the data measures; the program checks it, sends the problems back once and numbers what holds."""

    drafting = conversation(CALIBER_DRAFTER, key="caliber")
    draft = turn.draft_assumptions(item, conversation=drafting)
    check = program.check_assumptions(draft=draft)
    corrected, _errors = correct_once(check, {"run_id": item.run_id, "issues": check.issues}, turn.fix_assumptions,
                                      request_type=AssumptionFixRequest, attempt_type=AssumptionCorrection,
                                      conversation=drafting)
    return program.settle_assumptions(draft=draft, corrected=corrected)


@flow(id="draft-attention")
def draft_attention(item: AttentionBrief, key: str) -> AttentionResult:
    """The analyst drafts what a person should look at first; the program keeps the entries that name cards of this run."""

    drafting = conversation(LOSS_ANALYST, key="attention")
    return program.settle_attention(submission=turn.draft_attention(item, conversation=drafting))
