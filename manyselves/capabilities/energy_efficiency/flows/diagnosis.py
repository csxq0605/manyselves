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
    synthesize_diagnosis,
    write_diagnosis,
    write_diagnosis_section,
)
from ..roles import DIAGNOSIS, DIAGNOSTICIAN
from ..steps.diagnosis import (
    REVIEW_CONVERSATION,
    diagnosis_assemble,
    diagnosis_assume,
    diagnosis_base,
    diagnosis_check,
    diagnosis_fix_request,
    diagnosis_found,
    diagnosis_plan,
    diagnosis_settle,
    diagnosis_synth_request,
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
    draft = when(base.register_from == "person", then=lambda: value(None, type=RegisterDraft | None), otherwise=lambda: draft_diagnosis_assumptions(base.assume_request, conversation=reading))
    register = diagnosis_assume(draft)
    shared, plan, findings, errors = when(base.mode == "direct", then=lambda: (reading, value(None), value({}), value({})), otherwise=lambda: _questions(reading, register.plan_request))
    write = diagnosis_write_request(plan=plan, findings=findings, errors=errors)
    draft_text = when(write.sharded == True, then=lambda: _write_sharded(shared, write), otherwise=lambda: write_diagnosis(write.request, conversation=fork(shared, key="diagnosis-write")))  # noqa: E712
    check = diagnosis_check(draft=draft_text, written=write.request)
    reviews = each(check.review_requests, review_diagnosis, key="key", concurrency=6, fork_from=shared, fork_key=REVIEW_CONVERSATION)
    fix = diagnosis_fix_request(check=check, draft=draft_text, reviews=reviews.results, review_errors=reviews.errors)
    patches = each(fix.requests, fix_diagnosis, key="key", concurrency=8, fork_from=shared, fork_key="diagnosis-fix")
    summary = diagnosis_settle(draft=draft_text, check=check, fix=fix, patches=patches.results, patch_errors=patches.errors, written=write.request)
    publish(DIAGNOSIS, summary, name="diagnosis")
    return summary


def _questions(reading: Any, plan_request: Any) -> tuple[Any, Any, Any, Any]:

    planning = fork(reading, key="diagnosis-plan")
    plan = diagnosis_plan(plan_diagnosis(plan_request, conversation=planning))
    found = each(plan.questions, investigate, key="key", concurrency=16, fork_from=planning, fork_key="diagnosis-ask")
    return planning, plan, found.results, found.errors


def _write_sharded(shared: Any, write: Any) -> Any:
    sections = each(write.section_requests, write_diagnosis_section, key="key", concurrency=16, fork_from=shared, fork_key="diagnosis-write-section")
    synth_request = diagnosis_synth_request(written=write, sections=sections.results, section_errors=sections.errors)
    synthesis = synthesize_diagnosis(synth_request.request, conversation=fork(shared, key="diagnosis-synthesize"))
    return diagnosis_assemble(written=write, sections=sections.results, section_errors=sections.errors, synthesis=synthesis)


@flow(id="investigate-question")
def investigate(item: QuestionBrief, key: str, conversation: Conversation) -> KeptFinding:
    """One question investigated with the read-only Tools in its own fork; its rules send it back once into the same fork."""

    checked = investigate_question(item, conversation=conversation)
    return diagnosis_found(key=key, checked=checked)
