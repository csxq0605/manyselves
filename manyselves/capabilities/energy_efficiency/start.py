"""What starting energy-diagnosis does before its Run starts: the branch of ``adapters/runtime.py`` moved as it was.

A new start refuses a source run that did not complete, copies the source
run's computed base into this run (a run without computed differences is
refused) and freezes the register a person changed, when one is given.
Executed again in place, the copy is made again from the source run as it
is now, as ``rerun_input`` did; the person's register stays frozen and the
project folder is not read again.
"""

from __future__ import annotations

from pydantic import ValidationError

from manyselves.packkit import BusinessError, StartContext

from .adapters.runtime import _freeze_register, _source_completed
from .domain.diagnosis import copy_source
from .domain.inputs import InputFormatError
from .domain.store import RunDataError
from .types import DiagnosisRequest


def start(ctx: StartContext, request: DiagnosisRequest) -> None:
    if ctx.entry != "energy-diagnosis":
        return
    try:
        if not ctx.again:
            _source_completed(ctx.workspace, request.source_run_id)
        copy_source(ctx.workspace, request.source_run_id, ctx.run_id)
        if request.assumptions_file and not ctx.again:
            _freeze_register(ctx.workspace, ctx.run_id, request.assumptions_file)
    except (ValidationError, InputFormatError, RunDataError, OSError, ValueError) as exc:
        raise BusinessError(str(exc)) from exc
