"""The report consultant's turns in the judgment ledger's items: a prompt file each.

What a turn checks is done by the program steps of the item flows
(``flows/ledger_items.py``) and sent to a turn of its own to fix (revise the
judgments, revise the sections): it merges the reviewers', editors' or
checkers' findings, or reads the whole ledger, so it is not a rule of one
turn's answer.
"""

from __future__ import annotations

from manyselves.kernel.definitions import TaskImageInput
from manyselves.packkit import model_step

from ..roles import REPORT_CONSULTANT
from ..types import (
    CrossBatch,
    CrossReview,
    EditItem,
    GroundedFindings,
    JointReviewItem,
    JudgmentRevision,
    JudgmentSet,
    ModuleBrief,
    RelationInput,
    RelationSet,
    ReviewFindings,
    ReviewItem,
    RevisionInput,
    SectionBrief,
    SectionSet,
    SectionText,
)


@model_step(
    id="judge-module",
    agent=REPORT_CONSULTANT,
    prompt="prompts/judge-module.md",
    static_first=True,
    context_fields=["materials"],
    attention_budget_tokens=250000,
    recovery="typed-turn-recovery",
)
def judge_module(brief: ModuleBrief) -> JudgmentSet:
    """Judge one group's objects into ledger rows, from its materials."""


@model_step(
    id="relate-judgments",
    agent=REPORT_CONSULTANT,
    prompt="prompts/relate-judgments.md",
    context_fields=["relation_method", "facts"],
    needs_history=True,
    attention_budget_tokens=250000,
    recovery="typed-turn-recovery",
)
def relate_judgments(relation: RelationInput) -> RelationSet:
    """Relate the group's own rows to the other modules' flagged rows, in its judging conversation."""


@model_step(
    id="review-judgments",
    agent=REPORT_CONSULTANT,
    prompt="prompts/review-judgments.md",
    static_first=True,
    context_fields=["facts", "rules", "method"],
    image=TaskImageInput(list_field="photos", path_field="path", media_type_field="media_type"),
    attention_budget_tokens=200000,
    recovery="typed-turn-recovery",
)
def review_judgments(item: ReviewItem) -> ReviewFindings:
    """Review one module's rows from its review packet."""


@model_step(
    id="review-cross-module",
    agent=REPORT_CONSULTANT,
    prompt="prompts/review-cross-module.md",
    static_first=True,
    shared_fields=["map", "relation_method", "rows", "other_rows", "facts"],
    context_fields=["map", "relation_method", "rows", "other_rows", "facts"],
    attention_budget_tokens=280000,
    recovery="typed-turn-recovery",
)
def review_cross_module(batch: CrossBatch) -> CrossReview:
    """Check one slice of the cross-module relations and propose what the authors missed."""


@model_step(
    id="revise-judgments",
    agent=REPORT_CONSULTANT,
    prompt="prompts/revise-judgments.md",
    static_first=True,
    shared_fields=["materials"],
    context_fields=["materials"],
    attention_budget_tokens=250000,
    recovery="typed-turn-recovery",
)
def revise_judgments(revision: RevisionInput) -> JudgmentRevision:
    """Revise the group's rows on the findings sent back, in a conversation of its own that opens with the
    materials the group was judged from and carries its rows as they stand."""


@model_step(
    id="write-section",
    agent=REPORT_CONSULTANT,
    prompt="prompts/write-section.md",
    static_first=True,
    shared_fields=["pack"],
    context_fields=["pack"],
    needs_history=True,
    attention_budget_tokens=200000,
    recovery="typed-turn-recovery",
)
def write_section(brief: SectionBrief) -> SectionText:
    """Write one section from the group's material, in the writer's conversation."""


@model_step(
    id="edit-sections",
    agent=REPORT_CONSULTANT,
    prompt="prompts/edit-sections.md",
    static_first=True,
    shared_fields=["pack"],
    context_fields=["pack", "method"],
    attention_budget_tokens=200000,
    recovery="typed-turn-recovery",
)
def edit_sections(item: EditItem) -> GroundedFindings:
    """One editorial pass over an owner's sections."""


@model_step(
    id="revise-sections",
    agent=REPORT_CONSULTANT,
    prompt="prompts/revise-sections.md",
    needs_history=True,
    attention_budget_tokens=200000,
    recovery="typed-turn-recovery",
)
def revise_sections(revision: RevisionInput) -> SectionSet:
    """Revise the owner's sections once, in its writing conversation."""


@model_step(
    id="review-joint",
    agent=REPORT_CONSULTANT,
    prompt="prompts/review-joint.md",
    static_first=True,
    context_fields=["facts"],
    attention_budget_tokens=300000,
    recovery="typed-turn-recovery",
)
def review_joint(item: JointReviewItem) -> GroundedFindings:
    """Edit and fact-check sections against the ledger, in a fresh conversation."""
