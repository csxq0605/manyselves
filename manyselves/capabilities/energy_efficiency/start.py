"""What starting an entry does before a Run starts: the branches of ``adapters/runtime.py`` moved as they were.

energy-candidates: a new start freezes the input folder and writes the
task's scope (the request's meters and period, merged with the folder's
task file); a folder with a manifest must read within that scope.

energy-diagnosis: a new start refuses a source run that did not complete,
copies the source run's computed base into this run (a run without
computed differences is refused) and freezes the register a person
changed, when one is given.

energy-diagnosis-report: a new start refuses a diagnosis that did not
complete, copies its draft into this run and freezes the person's marks and
rules, refusing while a difference has no choice.

energy-report: a new start refuses a candidates run that did not complete,
freezes its register and the person's marks and rules into this run, and
refuses while an item has no choice.

Executed again in place, the scope is written again from the frozen inputs
and the copy is made again from the source run as it is now, as
``rerun_input`` did; the person's files stay frozen and the project folder
is not read again.  energy-report's copy of the register is frozen too, and
is kept.  Each version of the Run notes which version of the source run it
copied (``sources.json``).
"""

from __future__ import annotations

from pydantic import ValidationError

from manyselves.packkit import BusinessError, StartContext

from .adapters.runtime import _freeze_register, _freeze_selection, _project_file, _source_completed
from .domain.diagnosis import copy_source
from .domain.diagnosis_formal import copy_draft, freeze_choices
from .domain.inputs import MANIFEST_NAME, InputFormatError, load_manifest
from .domain.preparation import load_task, merged_scope
from .domain.selection import SelectionError
from .domain.store import (
    FROZEN_INPUTS,
    RunDataError,
    freeze_inputs,
    narrowed,
    run_dir,
    write_task_scope,
)
from .types import CandidatesRequest, DiagnosisReportRequest, DiagnosisRequest, ReportRequest


def start(ctx: StartContext,
          request: CandidatesRequest | DiagnosisRequest | DiagnosisReportRequest | ReportRequest) -> None:
    try:
        if ctx.entry == "energy-candidates":
            _candidates(ctx, request)
        elif ctx.entry == "energy-diagnosis":
            _diagnosis(ctx, request)
        elif ctx.entry == "energy-diagnosis-report":
            _report(ctx, request)
        elif ctx.entry == "energy-report":
            _energy_report(ctx, request)
    except (ValidationError, InputFormatError, RunDataError, SelectionError, OSError, ValueError) as exc:
        raise BusinessError(str(exc)) from exc


def _candidates(ctx: StartContext, request: CandidatesRequest) -> None:
    frozen = run_dir(ctx.workspace, ctx.run_id) / FROZEN_INPUTS
    if not ctx.again:
        frozen = freeze_inputs(ctx.workspace, ctx.run_id, request.input_dir)
    scope = merged_scope(request.task_scope(), load_task(frozen))
    write_task_scope(ctx.workspace, ctx.run_id, scope)
    if not ctx.again and (frozen / MANIFEST_NAME).is_file():
        narrowed(load_manifest(frozen), scope)


def _diagnosis(ctx: StartContext, request: DiagnosisRequest) -> None:
    if not ctx.again:
        _source_completed(ctx.workspace, request.source_run_id)
    copy_source(ctx.workspace, request.source_run_id, ctx.run_id)
    ctx.use_run(request.source_run_id)
    if request.assumptions_file and not ctx.again:
        _freeze_register(ctx.workspace, ctx.run_id, request.assumptions_file)


def _report(ctx: StartContext, request: DiagnosisReportRequest) -> None:
    if ctx.again:
        copy_draft(ctx.workspace, request.source_run_id, ctx.run_id)
    else:
        _source_completed(ctx.workspace, request.source_run_id)
        freeze_choices(ctx.workspace, ctx.run_id, request, lambda name: _project_file(ctx.workspace, name))
    ctx.use_run(request.source_run_id)


def _energy_report(ctx: StartContext, request: ReportRequest) -> None:
    if not ctx.again:
        _freeze_selection(ctx.workspace, ctx.run_id, request)
    ctx.use_run(request.source_run_id, frozen=True)
