"""What starting an entry does before a Run starts.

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

Executed again in place, the scope is written again from the frozen inputs
and the copy is made again from the source run as it is now; the person's
files stay frozen and the project folder is not read again.  Each version
of the Run notes which version of the source run it copied
(``sources.json``).
"""

from __future__ import annotations

from pydantic import ValidationError

from manyselves.packkit import BusinessError, StartContext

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


def start(ctx: StartContext,
          request: CandidatesRequest | DiagnosisRequest | DiagnosisReportRequest) -> None:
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
    """Refuse a source run the runtime recorded as not completed; a run made outside the runtime keeps no state."""

    status = ctx.run_status(run_id)
    if status not in (None, "completed"):
        raise ValueError(f"run {run_id} did not complete ({status}); its register is not final")

