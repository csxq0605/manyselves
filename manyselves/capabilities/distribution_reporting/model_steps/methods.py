"""The method curator's turns: the existing YAML tasks, word for word (migration phase M).

Each turn is its task as the model sees it now: the method curator's
instructions, the task's objective and constraints, and its input and output
contracts.  Only how the flows call them is written here.
"""

from __future__ import annotations

from manyselves.packkit import LegacyTask, model_step

from ..types import RolePacket, RoleRevision, RoleSubmission, Triage, TriagePacket, TriageRevision

# The agent stays the YAML one (agents/method-curator.md) in migration phase M.
METHOD_CURATOR = "method-curator"


@model_step(task=LegacyTask("extract-template-role"))
def extract_template_role(packet: RolePacket) -> RoleSubmission:
    """Extract one role's writing methods from its template sections."""


@model_step(task=LegacyTask("revise-template-role"))
def revise_template_role(revision: RoleRevision) -> RoleSubmission:
    """Correct one role's entries once, in the conversation that extracted them."""


@model_step(task=LegacyTask("triage-lessons"))
def triage_lessons(packet: TriagePacket) -> Triage:
    """Route a finished run's review findings and draft general writing lessons."""


@model_step(task=LegacyTask("revise-lessons"))
def revise_lessons(revision: TriageRevision) -> Triage:
    """Correct the triage once, in the conversation that made it."""
