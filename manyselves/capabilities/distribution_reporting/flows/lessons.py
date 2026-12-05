"""triage-writing-lessons: the program collects a finished report run's findings, the curator routes them.

The method curator routes the review findings and drafts general writing
lessons in one conversation; the triage's rules check every route and
draft and send it back once into the same conversation
(``triage-lessons--fix``), and the program writes the routes and the
lesson candidates that pass of the answer the check gave.
"""

from __future__ import annotations

from manyselves.packkit import conversation, flow

from ..model_steps.methods import triage_lessons
from ..roles import METHOD_CURATOR
from ..steps.lessons import close_lesson_triage, prepare_lesson_triage
from ..types import TriageRequest, TriageResult


@flow(id="triage-writing-lessons")
def triage_writing_lessons(request: TriageRequest) -> TriageResult:
    """Route a finished run's review findings and draft general writing lessons, checked by program."""

    context = prepare_lesson_triage(request)
    triaging = conversation(METHOD_CURATOR, key="lesson-triage")
    checked = triage_lessons(context.packet, conversation=triaging)
    return close_lesson_triage(context=context, checked=checked)
