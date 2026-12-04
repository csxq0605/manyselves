"""extract-template-skills: the flow, as the YAML wrote it (migration phase M).

The program freezes and outlines the expert report and builds one packet
per role.  Each role is extracted in a conversation of its own, checked by
the program and sent back once into the same conversation; the program
settles each role from its first answer or its revision, then renders the
candidate Skills with a comparison against the Skills in use.
"""

from __future__ import annotations

from manyselves.packkit import Conversation, conversation, each, flow, value, when

from ..model_steps.methods import METHOD_CURATOR, extract_template_role, revise_template_role
from ..steps.template_skills import (
    accept_template_entries,
    close_template_role,
    prepare_template_extraction,
    render_template_skills,
)
from ..types import ExtractionRequest, RolePacket, RoleResult, RoleSubmission, SkillCandidates


@flow(id="extract-template-skills")
def extract_template_skills(request: ExtractionRequest) -> SkillCandidates:
    """Extract each declared role's writing methods from the expert report and render candidate Skills."""

    context = prepare_template_extraction(request)
    extractions = each(context.roles, template_role_extraction, key="role_id", concurrency=4,
                       template_ref=context.template_ref)
    return render_template_skills(context=context, extractions=extractions.results, errors=extractions.errors)


@flow(id="template-role-extraction")
def template_role_extraction(item: RolePacket, key: str, template_ref: str) -> RoleResult:
    """One role's writing methods from its template sections, checked by program and corrected once."""

    del key  # the role's conversation is keyed by it
    role: Conversation = conversation(METHOD_CURATOR, key="template-role")
    submission = extract_template_role(item, conversation=role)
    accepted = accept_template_entries(item=item, submission=submission, template_ref=template_ref)
    revision = when(accepted.passed == True,  # noqa: E712 - a condition the kernel evaluates
                    then=lambda: value(None, type=RoleSubmission | None),
                    otherwise=lambda: revise_template_role(accepted.revision_input, conversation=role))
    return close_template_role(accepted=accepted, revision=revision, template_ref=template_ref)
