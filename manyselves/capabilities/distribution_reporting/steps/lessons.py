from __future__ import annotations

from collections.abc import Callable
from functools import lru_cache
from pathlib import Path
from typing import Any

from manyselves.packkit import Checked, StepContext, step

from ..runtime.lesson_triage import LessonTriageTools, lesson_root, reporting_run_id
from ..runtime.run_taxonomy import with_run_taxonomy
from ..types import Triage, TriageContext, TriageRequest, TriageResult
from . import plain


@lru_cache(maxsize=16)
def _triage(workspace: Path) -> LessonTriageTools:
    return LessonTriageTools(workspace)
def _run(workspace: Path, method: Callable[[LessonTriageTools, dict[str, Any]], Any], value: dict[str, Any]) -> Any:
    triage = _triage(workspace)
    return with_run_taxonomy(lambda argument: method(triage, plain(argument)), workspace)(plain(value))
def _call(ctx: StepContext, method: Callable[[LessonTriageTools, dict[str, Any]], Any], value: dict[str, Any]) -> Any:
    return _run(Path(ctx.legacy.workspace).resolve(), method, value)
@step(id="prepare-lesson-triage", legacy_files=True)
def prepare_lesson_triage(ctx: StepContext, request: TriageRequest) -> TriageContext:
    """Collect a finished run's reviewer and editor findings and its object names."""
    return _call(ctx, LessonTriageTools.prepare, {"run_id": ctx.run_id, "request": request})
def triage_check(workspace: Path, run_id: str, packet: dict[str, Any], triage: dict[str, Any]) -> dict[str, Any]:
    workspace = Path(workspace).resolve()
    source = str(packet["source_run_id"])
    context = {
        "run_id": run_id,
        "source_run_id": source,
        "reporting_run_id": reporting_run_id(workspace, source),
        "packet": packet,
        "terms_ref": f"{lesson_root(run_id)}/run-terms.json",
    }
    return _run(workspace, LessonTriageTools.check, {"context": context, "triage": triage})
@step(id="close-lesson-triage", legacy_files=True)
def close_lesson_triage(ctx: StepContext, context: TriageContext, checked: Checked[Triage]) -> TriageResult:
    """Write the routed findings and the lesson candidates that passed, from the triage its check gave."""
    return _call(ctx, LessonTriageTools.close,
                 {"context": context, "triage": checked.value, "revised": checked.fixed})
