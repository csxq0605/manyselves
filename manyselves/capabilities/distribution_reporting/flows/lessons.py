"""triage-writing-lessons: the flow, as the YAML wrote it (migration phase M).

The program collects a finished report run's review findings; the method
curator routes them and drafts general writing lessons in one
conversation, the program checks every route and draft and sends the
triage back once into the same conversation, and writes the routes and
the lesson candidates that passed.
"""

from __future__ import annotations

from manyselves.packkit import conversation, flow, value, when

from ..model_steps.methods import METHOD_CURATOR, revise_lessons, triage_lessons
from ..steps.lessons import check_lesson_triage, close_lesson_triage, prepare_lesson_triage
from ..types import Triage, TriageRequest, TriageResult


@flow(id="triage-writing-lessons")
def triage_writing_lessons(request: TriageRequest) -> TriageResult:
    """Route a finished run's review findings and draft general writing lessons, checked by program."""

    context = prepare_lesson_triage(request)
    triaging = conversation(METHOD_CURATOR, key="lesson-triage")
    triage = triage_lessons(context.packet, conversation=triaging)
    checked = check_lesson_triage(context=context, triage=triage)
    revision = when(checked.passed == True,  # noqa: E712 - a condition the kernel evaluates
                    then=lambda: value(None, type=Triage | None),
                    otherwise=lambda: revise_lessons(checked.revision_input, conversation=triaging))
    return close_lesson_triage(context=context, checked=checked, revision=revision)
