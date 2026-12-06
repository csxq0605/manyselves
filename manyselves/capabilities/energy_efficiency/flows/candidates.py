"""energy-candidates: the flow.

The program reads one site's meter data and, where the folder came without
a manifest, a drafter writes how to read it.  The program measures how the
data behaves and a drafter writes what it infers about what the data
measures.  The program builds the foundation tables, runs its lenses on the
electricity grid (the differences) and writes the run record (运行记录) and
the preferences (分析偏好) a person checks before a diagnosis starts.  The
diagnosis (``energy-diagnosis``) works from this run.

Each drafter's answer is checked by its model step's rules and sent back
once in the same conversation; a failed correction keeps the first answer.
"""

from __future__ import annotations

from manyselves.packkit import conversation, each, flow, publish

from ..model_steps import candidates as turn
from ..roles import CALIBER_DRAFTER, CANDIDATE_RECORD, MANIFEST_DRAFTER
from ..steps import candidates as program
from ..types import (
    AssumptionSummary,
    CaliberBrief,
    CandidatesRequest,
    ManifestCheck,
    RecordSummary,
    SurveyBrief,
)


@flow(id="energy-candidates")
def energy_candidates(request: CandidatesRequest) -> RecordSummary:
    """Read one site's meter data, compute the lenses' differences and write the run record a person checks."""

    survey = program.survey_energy_inputs()
    # Without a manifest that reads nothing after this can run: a failed draft fails the run.
    each(survey.briefs, draft_manifest, key="key", concurrency=1, on_error="fail")
    program.parse_energy_inputs()
    program.profile_energy_data()
    caliber = program.caliber_facts()
    assumptions = each(caliber.briefs, draft_assumptions, key="key", concurrency=1)
    program.build_foundation()
    program.run_lenses()
    record = program.write_run_record(assumption_errors=assumptions.errors)
    publish(CANDIDATE_RECORD, record, name="record")
    return record


@flow(id="draft-manifest")
def draft_manifest(item: SurveyBrief, key: str) -> ManifestCheck:
    """The drafter writes how to read the folder; the program reads with it, sends it back once and keeps a draft that reads."""

    drafting = conversation(MANIFEST_DRAFTER, key="manifest")
    checked = turn.draft_manifest(item, conversation=drafting)
    return program.settle_manifest(checked=checked)


@flow(id="draft-assumptions")
def draft_assumptions(item: CaliberBrief, key: str) -> AssumptionSummary:
    """The drafter infers what the data measures; the program checks it, sends the problems back once and numbers what holds."""

    drafting = conversation(CALIBER_DRAFTER, key="caliber")
    checked = turn.draft_assumptions(item, conversation=drafting)
    return program.settle_assumptions(checked=checked)
