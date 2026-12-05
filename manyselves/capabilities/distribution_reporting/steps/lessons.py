"""triage-writing-lessons's program steps: the existing triage functions.

Each step builds the request its YAML Tool took and calls the same
implementation (``runtime/lesson_triage.py``), bound to the section tree of
the report run it reads as before, so what is collected, checked and
written stays as it was.  The check of a triage is the triage turn's rules
(``rules/methods.py``), which call it through ``triage_check``.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Any

from manyselves.packkit import Checked, StepContext, step

from ..runtime.lesson_triage import LessonTriageTools, lesson_root, reporting_run_id
from ..runtime.run_taxonomy import bind_run_taxonomy
from ..types import Triage, TriageContext, TriageRequest, TriageResult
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


def triage_check(workspace: Path, run_id: str, packet: dict[str, Any], triage: dict[str, Any]) -> dict[str, Any]:
    """The program's check of a triage, in the report run its packet reads (the rules read it).

    What passed, and what to send back: the items refused and why, and the
    findings not routed yet.
    """

    workspace = Path(workspace).resolve()
    source = str(packet["source_run_id"])
    context = {
        "run_id": run_id,
        "source_run_id": source,
        "reporting_run_id": reporting_run_id(workspace, source),
        "packet": packet,
        "terms_ref": f"{lesson_root(run_id)}/run-terms.json",
    }
    return _bound(workspace)["check-lesson-triage"](plain({"context": context, "triage": triage}))


@step(id="close-lesson-triage", legacy_files=True)
def close_lesson_triage(ctx: StepContext, context: TriageContext, checked: Checked[Triage]) -> TriageResult:
    """Write the routed findings and the lesson candidates that passed, from the triage its check gave."""

    return _call(ctx, "close-lesson-triage",
                 {"context": context, "triage": checked.value, "revised": checked.fixed})
