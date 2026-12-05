"""The method curator's turns: a prompt file each, and the program's check of an answer as the step's rules.

A role's extraction and a triage are checked by the program and sent back
once into the same conversation (``<step>--fix``); the step gives the
correction when there is one, as before, and the flow's closing step keeps
what of it passes.
"""

from __future__ import annotations

from manyselves.packkit import model_step

from ..rules.methods import LESSON_TRIAGE, TEMPLATE_ROLE
from ..types import RolePacket, RoleSubmission, Triage, TriagePacket

# The agent stays the YAML one (agents/method-curator.md) until D6d.
METHOD_CURATOR = "method-curator"


@model_step(
    id="extract-template-role",
    agent=METHOD_CURATOR,
    prompt="prompts/extract-template-role.md",
    rules=TEMPLATE_ROLE,
    fix_rounds=1,
    fix_prompt="prompts/extract-template-role--fix.md",
    keep_draft=False,  # the correction when there is one, as before (close-template-role keeps what passes)
    recovery="typed-turn-recovery",
)
def extract_template_role(packet: RolePacket) -> RoleSubmission:
    """Extract one role's writing methods from its template sections; the program's check sends them back once."""


@model_step(
    id="triage-lessons",
    agent=METHOD_CURATOR,
    prompt="prompts/triage-lessons.md",
    rules=LESSON_TRIAGE,
    fix_rounds=1,
    fix_prompt="prompts/triage-lessons--fix.md",
    keep_draft=False,  # the correction when there is one, as before (close-lesson-triage keeps what passes)
    recovery="typed-turn-recovery",
)
def triage_lessons(packet: TriagePacket) -> Triage:
    """Route a finished run's review findings and draft general writing lessons; the program's check sends them back once."""
