"""What starting the diagnosis and its formal report does before a Run starts: the branches of ``adapters/runtime.py`` moved as they were.

energy-diagnosis: a new start refuses a source run that did not complete,
copies the source run's computed base into this run (a run without
computed differences is refused) and freezes the register a person
changed, when one is given.

energy-diagnosis-report: a new start refuses a diagnosis that did not
complete, copies its draft into this run and freezes the person's marks and
rules, refusing while a difference has no choice.

Executed again in place, the copy is made again from the source run as it
is now, as ``rerun_input`` did; the person's files stay frozen and the
project folder is not read again.  Each version of the Run notes which
version of the source run it copied (``sources.json``).
"""

from __future__ import annotations

from pydantic import ValidationError

from manyselves.packkit import BusinessError, StartContext

from .adapters.runtime import _freeze_register, _project_file, _source_completed
from .domain.diagnosis import copy_source
from .domain.diagnosis_formal import copy_draft, freeze_choices
from .domain.inputs import InputFormatError
from .domain.selection import SelectionError
from .domain.store import RunDataError
from .types import DiagnosisReportRequest, DiagnosisRequest


def start(ctx: StartContext, request: DiagnosisRequest | DiagnosisReportRequest) -> None:
    try:
        if ctx.entry == "energy-diagnosis":
            _diagnosis(ctx, request)
        elif ctx.entry == "energy-diagnosis-report":
            _report(ctx, request)
    except (ValidationError, InputFormatError, RunDataError, SelectionError, OSError, ValueError) as exc:
        raise BusinessError(str(exc)) from exc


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
