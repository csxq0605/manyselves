"""The report consultant's turns in the judgment ledger's items: the existing YAML tasks, word for word.

Each turn is its task as the model sees it now (migration phase M): the
report consultant's instructions, the task's objective and constraints,
and its input and output contracts.  Only how the flows call them is
written here.
"""

from __future__ import annotations

from manyselves.packkit import LegacyTask, model_step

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

# The agent stays the YAML one (agents/report-consultant.md) in migration phase M.
REPORT_CONSULTANT = "report-consultant"


@model_step(task=LegacyTask("judge-module"))
def judge_module(brief: ModuleBrief) -> JudgmentSet:
    """Judge one group's objects into ledger rows, from its materials."""


@model_step(task=LegacyTask("relate-judgments"))
def relate_judgments(relation: RelationInput) -> RelationSet:
    """Relate the group's own rows to the other modules' flagged rows, in its judging conversation."""


@model_step(task=LegacyTask("review-judgments"))
def review_judgments(item: ReviewItem) -> ReviewFindings:
    """Review one module's rows from its review packet."""


@model_step(task=LegacyTask("review-cross-module"))
def review_cross_module(batch: CrossBatch) -> CrossReview:
    """Check one slice of the cross-module relations and propose what the authors missed."""


@model_step(task=LegacyTask("revise-judgments"))
def revise_judgments(revision: RevisionInput) -> JudgmentRevision:
    """Revise the group's rows on the findings sent back, in its judging conversation."""


@model_step(task=LegacyTask("write-section"))
def write_section(brief: SectionBrief) -> SectionText:
    """Write one section from the group's material, in the writer's conversation."""


@model_step(task=LegacyTask("edit-sections"))
def edit_sections(item: EditItem) -> GroundedFindings:
    """One editorial pass over an owner's sections."""


@model_step(task=LegacyTask("revise-sections"))
def revise_sections(revision: RevisionInput) -> SectionSet:
    """Revise the owner's sections once, in its writing conversation."""


@model_step(task=LegacyTask("review-joint"))
def review_joint(item: JointReviewItem) -> GroundedFindings:
    """Edit and fact-check sections against the ledger, in a fresh conversation."""
