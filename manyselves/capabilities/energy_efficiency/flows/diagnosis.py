"""energy-diagnosis: the base read once, everything after forks from that reading.

The assumptions are drafted in it, unless a person's changed register was
given.  In question mode the differences are put into business questions
and each is investigated in its own fork of the plan, checked by the rules
of ``investigate_question`` and sent back once into the same fork; a
question that fails is named to the writer.  One writer writes it all; the
program reads its numbers back, a reader who saw only the reading (and the
plan) checks the statements that change a decision, and the writer fixes
both once in a fresh fork of the reading and plan.  The program makes the
choice book.
"""

from __future__ import annotations

from typing import Any

from manyselves.packkit import Conversation, conversation, each, flow, fork, publish, value, when

from ..model_steps.diagnosis import (
    draft_diagnosis_assumptions,
    fix_diagnosis,
    investigate_question,
    plan_diagnosis,
    read_diagnosis_base,
    review_diagnosis,
    write_diagnosis,
)
from ..roles import DIAGNOSIS, DIAGNOSTICIAN
from ..steps.diagnosis import (
    REVIEW_CONVERSATION,
    diagnosis_assume,
    diagnosis_base,
    diagnosis_check,
    diagnosis_fix_request,
    diagnosis_found,
    diagnosis_plan,
    diagnosis_settle,
    diagnosis_write_request,
)
from ..steps.site import snapshot_site
from ..types import DiagnosisRequest, KeptFinding, QuestionBrief, RegisterDraft, Summary


@flow(id="energy-diagnosis")
def energy_diagnosis(request: DiagnosisRequest) -> Summary:
    """Write a whole diagnosis from a finished run's differences, for a person to choose from."""

    base = diagnosis_base(request)
    snapshot_site()  # what the Tools read
    reading = conversation(DIAGNOSTICIAN, key="diagnosis-base")
    read_diagnosis_base(base.request, conversation=reading)
    draft = when(base.register_from == "person",
                 then=lambda: value(None, type=RegisterDraft | None),
                 otherwise=lambda: draft_diagnosis_assumptions(base.assume_request, conversation=reading))
    register = diagnosis_assume(draft)
    shared, plan, findings, errors = when(
        base.mode == "direct",
        then=lambda: (reading, value(None), value({}), value({})),
        otherwise=lambda: _questions(reading, register.plan_request),
    )
    write = diagnosis_write_request(plan=plan, findings=findings, errors=errors)
    draft_text = write_diagnosis(write.request, conversation=fork(shared, key="diagnosis-write"))
    check = diagnosis_check(draft=draft_text, written=write.request)
    reader = fork(shared, key=REVIEW_CONVERSATION)
    reviews = each(check.review_requests, review_diagnosis, key="key", concurrency=1, conversation=reader)
    fix = diagnosis_fix_request(check=check, draft=draft_text, reviews=reviews.results, review_errors=reviews.errors)
    fixer = fork(shared, key="diagnosis-fix")
    patches = each(fix.requests, fix_diagnosis, key="key", concurrency=1, conversation=fixer)
    summary = diagnosis_settle(draft=draft_text, check=check, fix=fix, patches=patches.results,
                               patch_errors=patches.errors, written=write.request)
    publish(DIAGNOSIS, summary, name="diagnosis")
    return summary


def _questions(reading: Any, plan_request: Any) -> tuple[Any, Any, Any, Any]:
    """The plan in a fork of the reading; every question investigated at once in a fork of the plan."""

    planning = fork(reading, key="diagnosis-plan")
    plan = diagnosis_plan(plan_diagnosis(plan_request, conversation=planning))
    found = each(plan.questions, investigate, key="key", concurrency=8,
                 fork_from=planning, fork_key="diagnosis-ask")
    return planning, plan, found.results, found.errors


@flow(id="investigate-question")
def investigate(item: QuestionBrief, key: str, conversation: Conversation) -> KeptFinding:
    """One question investigated with the read-only Tools in its own fork; its rules send it back once into the same fork."""

    checked = investigate_question(item, conversation=conversation)
    return diagnosis_found(key=key, checked=checked)
