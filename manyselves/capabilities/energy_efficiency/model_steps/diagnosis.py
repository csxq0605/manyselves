"""The diagnosis's model turns: the existing YAML tasks, word for word (migration phase M).

Each turn is its task as the model sees it now: the diagnostician's
instructions, the task's objective and constraints, its input and output
contracts and the read-only Tools (``energy-read-data`` and the others).
Only how the flow calls them is written here.
"""

from __future__ import annotations

from manyselves.packkit import LegacyTask, model_step

from ..types import (
    BaseRequest,
    Finding,
    FindingPatch,
    FixRequest,
    Noted,
    Patch,
    Plan,
    Question,
    RegisterDraft,
    Report,
    Review,
    ReviewRequest,
    ReviseRequest,
    WriteRequest,
)


@model_step(task=LegacyTask("read-diagnosis-base"))
def read_base(base: BaseRequest) -> Noted:
    """Read the base once; every later conversation forks from this reading."""


@model_step(task=LegacyTask("draft-diagnosis-assumptions"))
def draft_assumptions(request: BaseRequest) -> RegisterDraft:
    """Draft the assumptions the questions stand on."""


@model_step(task=LegacyTask("plan-diagnosis"))
def plan_diagnosis(request: BaseRequest) -> Plan:
    """Put the differences into business questions."""


@model_step(task=LegacyTask("investigate-question"))
def investigate(question: Question) -> Finding:
    """Investigate one question to a preferred conclusion, with the read-only Tools."""


@model_step(task=LegacyTask("revise-finding"))
def revise_finding(request: ReviseRequest) -> FindingPatch:
    """Correct a finding once, in the conversation that made it."""


@model_step(task=LegacyTask("write-diagnosis"))
def write_diagnosis(request: WriteRequest) -> Report:
    """Write the whole diagnosis."""


@model_step(task=LegacyTask("review-diagnosis"))
def review_diagnosis(request: ReviewRequest) -> Review:
    """Check the statements that change a decision, having seen the base and the questions only."""


@model_step(task=LegacyTask("fix-diagnosis"))
def fix_diagnosis(request: FixRequest) -> Patch:
    """Fix the diagnosis once, in the conversation that just read it."""
