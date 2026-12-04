"""What the pack's program steps hand each other (migration phase M).

The domain functions still return dictionaries; these types name the
fields the flows read and keep the rest as they are (``extra="allow"``),
so what reaches the model is exactly what it was.  A result is kept as the
JSON its type dumps: declared fields first, then the others in their order.
So each type declares its fields in the order the domain function writes
them, up to the last one it names, and gives none a default: the stored
dictionary is the one the function returned.  What the model reads and
submits, and the requests and results people see (the entry forms and
render-existing's result), keep their YAML contracts (``LegacySchema``);
the contract ids below are the ones the YAML had.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict

from manyselves.packkit import LegacySchema

from .runtime.models.evidence_readiness import EvidenceReadinessRoute
from .runtime.models.photo_reading import PhotoReadingPlan, PhotoReadingSummary
from .runtime.render_existing import RenderExistingContext

# What the model reads and submits: the YAML contracts, word for word.
RolePacket = LegacySchema("template_role_packet")
RoleRevision = LegacySchema("template_role_revision")
RoleSubmission = LegacySchema("exemplar_submission")
TriagePacket = LegacySchema("lesson_triage_packet")
TriageRevision = LegacySchema("lesson_triage_revision")
Triage = LegacySchema("lesson_triage")

# The entry forms and render-existing's result: what people fill in and see, unchanged.
RenderRequest = LegacySchema("public_render_existing_input")
RenderResult = LegacySchema("render_existing_output")
ExtractionRequest = LegacySchema("template_extraction_input")
TriageRequest = LegacySchema("lesson_triage_input")

# full-report's front half: what the YAML above it passes and reads back, what the photo
# reader reads and submits, the decision people make and the readiness they see.
Preparation = LegacySchema("preparation_context")
Readiness = LegacySchema("evidence_readiness_output")
Decision = LegacySchema("evidence_decision_input")
PhotoItem = LegacySchema("photo_reading_input")
PhotoSubmission = LegacySchema("photo_reading_submission")
PhotoReading = LegacySchema("photo_reading")
# The YAML's own contract of a yes or no (``bool`` would generate one of the same id).
YesNo = LegacySchema("boolean")
Route = EvidenceReadinessRoute

# The judgment ledger's item flows: what each author, reviewer, writer and editor reads and submits.
ModuleBrief = LegacySchema("ledger_module_brief")
JudgmentSet = LegacySchema("ledger_judgment_set")
RelationInput = LegacySchema("ledger_relation_input")
RelationSet = LegacySchema("ledger_relation_set")
ReviewItem = LegacySchema("ledger_review_item")
ReviewFindings = LegacySchema("review-findings")
CrossBatch = LegacySchema("ledger_cross_batch")
CrossReview = LegacySchema("ledger_cross_review")
RevisionInput = LegacySchema("ledger_revision_input")
JudgmentRevision = LegacySchema("ledger_judgment_revision")
SectionBrief = LegacySchema("ledger_section_brief")
SectionText = LegacySchema("ledger_section_text")
SectionSet = LegacySchema("ledger_section_set")
EditItem = LegacySchema("ledger_edit_item")
JointReviewItem = LegacySchema("ledger_joint_review_item")
GroundedFindings = LegacySchema("ledger_grounded_findings")


class RenderContext(RenderExistingContext):
    """The frozen source and the materialized template a render reads."""

    __contract__ = "render_existing_context"


class PhotoPlan(PhotoReadingPlan):
    """The photos still to read in this run, split over the fixed lanes."""

    __contract__ = "photo_reading_plan"


class PhotoSummary(PhotoReadingSummary):
    """The run's photo readings, persisted, and what they found."""

    __contract__ = "photo_reading_summary"


class _Result(BaseModel):
    model_config = ConfigDict(extra="allow")


class ExtractionContext(_Result):
    """The frozen template and one packet per role to extract."""

    __contract__ = "template_extraction_context"
    run_id: str
    template_ref: str
    template_origin: str
    roles: list[dict[str, Any]]


class EntryCheck(_Result):
    """The program's acceptance of one role's entries, and what to send back."""

    __contract__ = "template_entry_check"
    role_id: str
    passed: bool
    revision_input: dict[str, Any]


class RoleResult(_Result):
    """One role's accepted and refused entries and its uncovered sections."""

    __contract__ = "template_role_result"
    role_id: str


class SkillCandidates(_Result):
    """The candidate role Skills, their diff against the published ones and per-role counts."""

    __contract__ = "template_skill_candidates"
    run_id: str


class TriageContext(_Result):
    """The findings packet and where the run's object names are kept."""

    __contract__ = "lesson_triage_context"
    run_id: str
    source_run_id: str
    reporting_run_id: Any
    packet: dict[str, Any]


class TriageCheck(_Result):
    """The program's check of a triage, and what to send back."""

    __contract__ = "lesson_triage_check"
    passed: bool
    revision_input: dict[str, Any]


class TriageResult(_Result):
    """Where the lesson candidates and the routed findings were written."""

    __contract__ = "lesson_triage_result"
    run_id: str


class Merged(_Result):
    """One owner's program and reviewer findings side by side, and what goes back to it."""

    __contract__ = "ledger_merged_findings"
    findings: dict[str, Any]
    foreign_findings: dict[str, Any]
    blocking: bool
    revise: bool
    revision_input: dict[str, Any]


class Recheck(_Result):
    """The program's row checks on what a revision changed, and whether they send the author back."""

    __contract__ = "ledger_recheck"
    blocking: bool
    revision_input: dict[str, Any]


class EditRecheck(_Result):
    """The program's checks on the sections a revision changed, and the faithfulness check to run on them."""

    __contract__ = "ledger_edit_recheck"
    findings: dict[str, Any]
    blocking: bool
    revision_input: dict[str, Any]
    reconciled: dict[str, Any]
    check_item: dict[str, Any]
    has_check: bool


class SettledRecheck(_Result):
    """The program's recheck and the faithfulness check of a revision, as one."""

    __contract__ = "ledger_settled_recheck"
    findings: dict[str, Any]
    blocking: bool
    revision_input: dict[str, Any]


class OwnerResult(_Result):
    """One owner's findings and its revision or revised sections."""

    __contract__ = "ledger_owner_result"
    owner: Any


__all__ = [
    "CrossBatch", "CrossReview", "Decision", "EditItem", "EditRecheck", "EntryCheck", "ExtractionContext",
    "ExtractionRequest", "GroundedFindings", "JointReviewItem", "JudgmentRevision", "JudgmentSet", "Merged",
    "ModuleBrief", "OwnerResult", "PhotoItem", "PhotoPlan", "PhotoReading", "PhotoSubmission", "PhotoSummary",
    "Preparation", "Readiness", "Recheck", "RelationInput", "RelationSet", "RenderContext", "RenderRequest",
    "RenderResult", "ReviewFindings", "ReviewItem", "RevisionInput", "RolePacket", "RoleResult", "RoleRevision",
    "RoleSubmission", "Route", "SectionBrief", "SectionSet", "SectionText", "SettledRecheck", "SkillCandidates",
    "Triage", "TriageCheck", "TriageContext", "TriagePacket", "TriageRequest", "TriageResult", "TriageRevision",
    "YesNo",
]
