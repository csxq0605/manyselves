"""extract-template-skills: the program freezes and outlines the expert report, the curator extracts each role.

The program builds one packet per role.  Each role is extracted in a
conversation of its own; the extraction's rules check the entries and send
them back once into the same conversation (``extract-template-role--fix``).
The program keeps what passes of the answer the check gave, then renders
the candidate Skills with a comparison against the Skills in use.
"""

from __future__ import annotations

from manyselves.packkit import Conversation, conversation, each, flow

from ..model_steps.methods import extract_template_role
from ..roles import METHOD_CURATOR
from ..steps.template_skills import (
    close_template_role,
    prepare_template_extraction,
    render_template_skills,
)
from ..types import ExtractionRequest, RolePacket, RoleResult, SkillCandidates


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
    checked = extract_template_role(item, conversation=role)
    return close_template_role(role_id=item.role_id, checked=checked, template_ref=template_ref)
