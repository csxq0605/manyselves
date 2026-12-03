"""energy-diagnosis: the flow, as the YAML wrote it (migration phase M).

The base is read once; everything after forks from that reading.  The
assumptions are drafted in it, unless a person's changed register was
given.  In question mode the differences are put into business questions
and each is investigated in its own fork of the plan, checked by the
program and sent back once into the same fork; a question that fails is
named to the writer.  One writer writes it all; the program reads its
numbers back, a reader who saw only the reading (and the plan) checks the
statements that change a decision, and the writer fixes both once in the
reader's conversation.  The program makes the choice book.
"""

from __future__ import annotations

from typing import Any

from manyselves.packkit import Conversation, conversation, each, flow, fork, publish, value, when

from ..model_steps.diagnosis import (
    draft_assumptions,
    fix_diagnosis,
    investigate,
    plan_diagnosis,
    read_base,
    review_diagnosis,
    revise_finding,
    write_diagnosis,
)
from ..roles import DIAGNOSIS, DIAGNOSTICIAN
from ..steps.diagnosis import (
    diagnosis_assume,
    diagnosis_base,
    diagnosis_check,
    diagnosis_finding_check,
    diagnosis_fix_request,
    diagnosis_found,
    diagnosis_plan,
    diagnosis_settle,
    diagnosis_write_request,
)
from ..types import DiagnosisRequest, KeptFinding, Question, RegisterDraft, Summary


@flow(id="energy-diagnosis")
def energy_diagnosis(request: DiagnosisRequest) -> Summary:
    """Write a whole diagnosis from a finished run's differences, for a person to choose from."""

    base = diagnosis_base(request)
    reading = conversation(DIAGNOSTICIAN, key="diagnosis-base")
    read_base(base.request, conversation=reading)
    draft = when(base.register_from == "person",
                 then=lambda: value(None, type=RegisterDraft | None),
                 otherwise=lambda: draft_assumptions(base.assume_request, conversation=reading))
    register = diagnosis_assume(draft)
    shared, plan, findings, errors = when(
        base.mode == "direct",
        then=lambda: (reading, value(None), value({}), value({})),
        otherwise=lambda: _questions(reading, register.plan_request),
    )
    write = diagnosis_write_request(plan=plan, findings=findings, errors=errors)
    draft_text = write_diagnosis(write.request, conversation=fork(shared, key="diagnosis-write"))
    check = diagnosis_check(draft=draft_text, written=write.request)
    reader = fork(shared, key="diagnosis-review")
    reviews = each(check.review_requests, review_diagnosis, key="key", concurrency=1, conversation=reader)
    fix = diagnosis_fix_request(check=check, reviews=reviews.results, review_errors=reviews.errors)
    patches = each(fix.requests, fix_diagnosis, key="key", concurrency=1, conversation=reader)
    summary = diagnosis_settle(draft=draft_text, check=check, fix=fix, patches=patches.results,
                               patch_errors=patches.errors, written=write.request)
    publish(DIAGNOSIS, summary, name="diagnosis")
    return summary


def _questions(reading: Any, plan_request: Any) -> tuple[Any, Any, Any, Any]:
    """The plan in a fork of the reading; every question investigated at once in a fork of the plan."""

    planning = fork(reading, key="diagnosis-plan")
    plan = diagnosis_plan(plan_diagnosis(plan_request, conversation=planning))
    found = each(plan.questions, investigate_question, key="key", concurrency=8,
                 fork_from=planning, fork_key="diagnosis-ask")
    return planning, plan, found.results, found.errors


@flow(id="investigate-question")
def investigate_question(item: Question, key: str, conversation: Conversation) -> KeptFinding:
    """One question investigated with the read-only Tools, checked, and sent back once into the same fork."""

    finding = investigate(item, conversation=conversation)
    check = diagnosis_finding_check(key=key, finding=finding)
    # At most one revision, as its own item, so that its failure keeps the first answer.
    revised = each(check.requests, revise_finding, key="key", concurrency=1, conversation=conversation)
    return diagnosis_found(key=key, finding=finding, patches=revised.results, patch_errors=revised.errors)
