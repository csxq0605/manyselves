"""triage-writing-lessons's program steps: the existing triage functions (migration phase M).

Each step builds the request its YAML Tool took and calls the same
implementation (``runtime/lesson_triage.py``), bound to the section tree of
the report run it reads as before, so what is collected, checked and
written stays as it was.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Any

from manyselves.packkit import StepContext, step

from ..runtime.lesson_triage import LessonTriageTools
from ..runtime.run_taxonomy import bind_run_taxonomy
from ..types import Triage, TriageCheck, TriageContext, TriageRequest, TriageResult
from . import plain


@lru_cache(maxsize=16)
def _bound(workspace: Path) -> dict[str, Any]:
    # Triage reads the report run it is about.
    return bind_run_taxonomy(LessonTriageTools(workspace).implementations(), workspace)


def _call(ctx: StepContext, tool: str, value: dict[str, Any]) -> Any:
    return _bound(Path(ctx.legacy.workspace).resolve())[tool](plain(value))


@step(id="prepare-lesson-triage", legacy_files=True)
def prepare_lesson_triage(ctx: StepContext, request: TriageRequest) -> TriageContext:
    """Collect a finished run's reviewer and editor findings and its object names."""

    return _call(ctx, "prepare-lesson-triage", {"run_id": ctx.run_id, "request": request})


@step(id="check-lesson-triage", legacy_files=True)
def check_lesson_triage(ctx: StepContext, context: TriageContext, triage: Triage) -> TriageCheck:
    """Check every route and lesson draft of a triage by program."""

    return _call(ctx, "check-lesson-triage", {"context": context, "triage": triage})


@step(id="close-lesson-triage", legacy_files=True)
def close_lesson_triage(ctx: StepContext, context: TriageContext, checked: TriageCheck,
                        revision: Triage | None) -> TriageResult:
    """Write the routed findings and the lesson candidates that passed."""

    return _call(ctx, "close-lesson-triage", {"context": context, "checked": checked, "revision": revision})
