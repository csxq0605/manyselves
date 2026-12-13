from __future__ import annotations

from pydantic import ValidationError

from manyselves.runtime.durable import BusinessError, StartContext

from .domain.diagnosis import copy_source
from .domain.diagnosis_assume import PERSON_REGISTER, register_from_book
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
from .types import CandidatesRequest, DiagnosisReportRequest, DiagnosisRequest


def start(ctx: StartContext, request: CandidatesRequest | DiagnosisRequest | DiagnosisReportRequest) -> None:
    try:
        if ctx.entry == "energy-candidates":
            _candidates(ctx, request)
        elif ctx.entry == "energy-diagnosis":
            _diagnosis(ctx, request)
        elif ctx.entry == "energy-diagnosis-report":
            _report(ctx, request)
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
        _completed(ctx, request.source_run_id)
    copy_source(ctx.workspace, request.source_run_id, ctx.run_id)
    ctx.use_run(request.source_run_id)
    if request.assumptions_file and not ctx.again:
        # The register a person changed; a book without one, or one that does not read, refuses the start.
        if not register_from_book(ctx.project_file(request.assumptions_file))["assumptions"]:
            raise ValueError(f"{request.assumptions_file} 的假设表没有一条假设")
        ctx.freeze(request.assumptions_file, into=PERSON_REGISTER)


def _report(ctx: StartContext, request: DiagnosisReportRequest) -> None:
    if ctx.again:
        copy_draft(ctx.workspace, request.source_run_id, ctx.run_id)
    else:
        _completed(ctx, request.source_run_id)
        freeze_choices(ctx.workspace, ctx.run_id, request, ctx.project_file)
    ctx.use_run(request.source_run_id)


def _completed(ctx: StartContext, run_id: str) -> None:

    status = ctx.run_status(run_id)
    if status not in (None, "completed"):
        raise ValueError(f"run {run_id} did not complete ({status}); its register is not final")
