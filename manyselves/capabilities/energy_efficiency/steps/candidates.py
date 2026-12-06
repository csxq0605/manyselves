"""energy-candidates' program steps.

As for the diagnosis (``steps/diagnosis.py``): most steps build the request
their YAML Tool took and call the same implementation, so the files they
write and the results they return stay as they were.  The flow calls them
as ``program.<step>``.
"""

from __future__ import annotations

from manyselves.packkit import Checked, Keyed, StepContext, step

from ..domain.workbook import write_record
from ..types import (
    AssumptionDraft,
    AssumptionSummary,
    CaliberSet,
    LensSummary,
    ManifestCheck,
    RecordSummary,
    SiteManifest,
    StepSummary,
    SurveySet,
)
from .diagnosis import _call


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
def run_lenses(ctx: StepContext) -> LensSummary:
    """Every lens on every meter it applies to: the differences."""

    return _call(ctx, "run-lenses")


@step(id="write-run-record", legacy_files=True)
def write_run_record(ctx: StepContext, assumption_errors: Keyed[str]) -> RecordSummary:
    """The run record (运行记录) and the preferences (分析偏好) a person checks before a diagnosis starts."""

    return write_record(ctx.legacy.workspace, ctx.run_id, assumption_errors)
