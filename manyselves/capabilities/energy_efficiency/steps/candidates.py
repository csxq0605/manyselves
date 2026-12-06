"""energy-candidates' program steps.

Each step calls its domain function on the run's directory (``legacy_files``),
so the files they write and the results they return stay as they were.  The
flow calls them as ``program.<step>``.
"""

from __future__ import annotations

from manyselves.packkit import Checked, Keyed, StepContext, step

from ..domain import caliber, foundation, manifest_draft, prepare
from ..domain.analysis import lens_step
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
from .diagnosis import _plain, workspace_of


@step(id="survey-energy-inputs", legacy_files=True)
def survey_energy_inputs(ctx: StepContext) -> SurveySet:
    """Survey a folder without a manifest for the drafter; no brief when the folder has one."""

    return manifest_draft.survey_brief(workspace_of(ctx), ctx.run_id)


@step(id="settle-manifest", legacy_files=True)
def settle_manifest(ctx: StepContext, checked: Checked[SiteManifest]) -> ManifestCheck:
    """Keep the corrected draft if it reads, else the first; stop the run if neither does."""

    if checked.draft is None:  # not sent back, or its correction round failed
        return manifest_draft.settle_manifest(workspace_of(ctx), ctx.run_id, _plain(checked.value), None)
    return manifest_draft.settle_manifest(workspace_of(ctx), ctx.run_id, _plain(checked.draft), _plain(checked.value))


@step(id="parse-energy-inputs", legacy_files=True)
def parse_energy_inputs(ctx: StepContext) -> StepSummary:
    """Read the meter data by the manifest."""

    return prepare.parse_inputs(workspace_of(ctx), ctx.run_id)


@step(id="profile-energy-data", legacy_files=True)
def profile_energy_data(ctx: StepContext) -> StepSummary:
    """Each meter's energy, average power and coverage over the period."""

    return prepare.profile_meters(workspace_of(ctx), ctx.run_id)


@step(id="caliber-facts", legacy_files=True)
def caliber_facts(ctx: StepContext) -> CaliberSet:
    """Measure how the data behaves: the facts the caliber drafter infers from."""

    return caliber.caliber_brief(workspace_of(ctx), ctx.run_id)


@step(id="settle-assumptions", legacy_files=True)
def settle_assumptions(ctx: StepContext, checked: Checked[AssumptionDraft]) -> AssumptionSummary:
    """Number the inferences and attributes that hold: the first answer with its correction merged in (``corrected_draft``)."""

    return caliber.settle_assumptions(workspace_of(ctx), ctx.run_id, _plain(checked.value), None)


@step(id="build-foundation", legacy_files=True)
def build_foundation(ctx: StepContext) -> StepSummary:
    """The company model, the foundation tables and the electricity grid."""

    return foundation.build_foundation(workspace_of(ctx), ctx.run_id)


@step(id="run-lenses", legacy_files=True)
def run_lenses(ctx: StepContext) -> LensSummary:
    """Every lens on every meter it applies to: the differences."""

    return lens_step(workspace_of(ctx), ctx.run_id)


@step(id="write-run-record", legacy_files=True)
def write_run_record(ctx: StepContext, assumption_errors: Keyed[str]) -> RecordSummary:
    """The run record (运行记录) and the preferences (分析偏好) a person checks before a diagnosis starts."""

    return write_record(workspace_of(ctx), ctx.run_id, assumption_errors)
