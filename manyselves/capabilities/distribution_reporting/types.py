"""What the pack's program steps hand each other (migration phase M).

The domain functions still return dictionaries; these types name the
fields the flows read and keep the rest as they are (``extra="allow"``),
so what reaches the model is exactly what it was.  A result is kept as the
JSON its type dumps: declared fields first, then the others in their order.
So each type declares its fields in the order the domain function writes
them, up to the last one it names, and gives none a default: the stored
dictionary is the one the function returned.  What the model reads and
submits in the turns still written as YAML tasks, and the requests and
results people see (the entry forms and render-existing's result), keep
their YAML contracts (``LegacySchema``); the contract ids below are the
ones the YAML had.  The turns written as prompt files (stage R) read and
submit the types below ``_Result``, with the same ids and schemas.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict

from manyselves.packkit import LegacySchema
from manyselves.runtime.exemplar.extraction import ExemplarSubmission

from .domain.lesson_triage import LessonTriage
from .runtime.models.agentic import PhotoReadingSubmission
from .runtime.models.entrypoint import ReportingRunContext
from .runtime.models.evidence_readiness import EvidenceReadinessRoute
from .runtime.models.photo_reading import PhotoReadingInput, PhotoReadingPlan, PhotoReadingSummary
from .runtime.render_existing import RenderExistingContext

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

# The chief's chapters: what the chief and its fact checkers read and submit.
ChiefInput = LegacySchema("ledger_chief_input")
ChiefFollowup = LegacySchema("ledger_chief_followup")
ChiefChapter3 = LegacySchema("ledger_chief_chapter_3")
ChiefChapter1 = LegacySchema("ledger_chief_chapter_1")
ChiefCheck = LegacySchema("ledger_chief_check")
FactPacket = LegacySchema("ledger_chief_fact_packet")
ChiefFixInput = LegacySchema("ledger_chief_fix_input")
ChiefFix = LegacySchema("ledger_chief_fix")
TopicInput = LegacySchema("ledger_special_topic_input")
TopicAnalysis = LegacySchema("ledger_special_topic_analysis")

# full-report's public form and the report it delivers (what people fill in and get).
FullReportRequest = LegacySchema("public_full_report_input")
ReportOutput = LegacySchema("distribution_reporting_output")


class RenderContext(RenderExistingContext):
    """The frozen source and the materialized template a render reads."""

    __contract__ = "render_existing_context"


class RunContext(ReportingRunContext):
    """full-report's request, with the preparation each part of the front half adds."""

    __contract__ = "reporting_run_context"


class PhotoPlan(PhotoReadingPlan):
    """The photos still to read in this run, split over the fixed lanes."""

    __contract__ = "photo_reading_plan"


class PhotoSummary(PhotoReadingSummary):
    """The run's photo readings, persisted, and what they found."""

    __contract__ = "photo_reading_summary"


class _Result(BaseModel):
    model_config = ConfigDict(extra="allow")


# -- what the model reads and submits (stage R): the contract ids, schemas and data the YAML had ---------------
#
# A subclass of the domain model keeps its fields, its schema's title (``title``) and description (the
# domain model's docstring, or none), so the schema the model is shown is the same; a request the program
# builds declares the fields it always writes, in the order it writes them.


class RolePacket(_Result):
    """One role's template sections with located blocks and program-counted structure."""

    __contract__ = "template_role_packet"
    role_id: str
    title: str
    purpose: str
    uses: list[dict[str, Any]]
    unavailable: dict[str, Any]
    sections: list[dict[str, Any]]


class RoleSubmission(ExemplarSubmission):
    __contract__ = "exemplar_submission"
    model_config = ConfigDict(title="ExemplarSubmission")


class TriagePacket(_Result):
    """Review findings of one run, the writing roles and the adopted lessons."""

    __contract__ = "lesson_triage_packet"
    source_run_id: str
    findings: list[dict[str, Any]]
    roles: list[dict[str, Any]]
    adopted_lessons: list[dict[str, Any]]
    routes: str
    triggers: str


class Triage(LessonTriage):
    __contract__ = "lesson_triage"
    model_config = ConfigDict(title="LessonTriage")


class PhotoItem(PhotoReadingInput):
    __doc__ = PhotoReadingInput.__doc__
    __contract__ = "photo_reading_input"
    model_config = ConfigDict(title="PhotoReadingInput")


class PhotoSubmission(PhotoReadingSubmission):
    __doc__ = PhotoReadingSubmission.__doc__
    __contract__ = "photo_reading_submission"
    model_config = ConfigDict(title="PhotoReadingSubmission")


class ExtractionContext(_Result):
    """The frozen template and one packet per role to extract."""

    __contract__ = "template_extraction_context"
    run_id: str
    template_ref: str
    template_origin: str
    roles: list[dict[str, Any]]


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


class FactPlan(_Result):
    """Chapter 1 or 3 cut into small packets for the fact check."""

    __contract__ = "ledger_chief_fact_plan"
    fact_items: list[dict[str, Any]]


class FactChecks(_Result):
    """The fact check's findings and the program's on chapters 1 and 3, and the rows to fix first."""

    __contract__ = "ledger_chief_fact_checks"
    check: dict[str, Any]
    blocking: bool
    row_fix_items: list[dict[str, Any]]


class ChiefDraft(_Result):
    """Chapters 1 and 3 with the chief's fix put in place, and the changed units to check once."""

    __contract__ = "ledger_chief_draft"
    chapter1: Any
    chapter3: Any
    texts: dict[str, Any]
    declined: dict[str, Any]
    check_item: dict[str, Any]
    has_check: bool


class ChiefRecheck(_Result):
    """The check of the chief's fix and the findings it left unanswered, and whether they send it back."""

    __contract__ = "ledger_chief_recheck"
    fact_check: dict[str, Any]
    blocking: bool


class JointPlan(_Result):
    """One joint review per writer: its sections and the chapter 1 and 3 units on its rows."""

    __contract__ = "ledger_joint_review_plan"
    review_items: list[dict[str, Any]]


class JointDraft(_Result):
    """The writers' edited sections and the chief's chapters with their fact check."""

    __contract__ = "ledger_joint_draft"
    writing: Any
    chief: Any


class ChiefChapters(_Result):
    """Chapters 3 and 1 as the chief wrote them, with the program's check of chapter 1's tables."""

    __contract__ = "ledger_chief_chapters"
    chapter1: Any
    chapter3: Any
    check1: Any


class ChiefChecked(_Result):
    """Chapters 1 and 3 with their fact check, and the rows the authors fix first."""

    __contract__ = "ledger_chief_checked"
    chapter1: Any
    chapter3: Any
    fact_check: Any
    fact_blocking: Any
    row_fix_items: Any


class ChiefOutputs(_Result):
    """The chief's chapters as delivered: 1 and 3 fixed once, and 4 when the inputs ask for it."""

    __contract__ = "ledger_chief_outputs"
    chapter1: Any
    chapter3: Any
    chapter4: Any
    texts: Any
    fact_check: Any
    declined: Any


class ReportingState(_Result):
    """What the judgment ledger starts from: the request and the prepared facts, tables and photos."""

    __contract__ = "reporting_tail_state"
    run_id: str


class LedgerContext(_Result):
    """What report-ledger works from: the modules, each judging group's materials, and how to review."""

    __contract__ = "ledger_context"
    run_id: str
    modules: Any
    judge_items: list[dict[str, Any]]
    groups: Any
    module_titles: Any
    special_topic_plan: Any
    special_topic_input: Any
    has_special_topic: bool
    chief_key: str
    review_mode: str


class BuiltLedger(_Result):
    """The ledger as judged, and what each author relates its rows to."""

    __contract__ = "ledger_built"
    run_id: str
    ledger: Any
    program_findings: Any
    dossiers: Any
    relate_items: list[dict[str, Any]]


class LedgerState(_Result):
    """The ledger with the authors' relations."""

    __contract__ = "ledger_state"
    run_id: str
    ledger: Any


class RelatePlan(_Result):
    """One relating turn per author."""

    __contract__ = "ledger_relate_plan"
    relate_items: list[dict[str, Any]]


class ReviewPlan(_Result):
    """The module lens's packets and the cross-module review's batches."""

    __contract__ = "ledger_review_plan"
    review_items: list[dict[str, Any]]
    cross_items: list[dict[str, Any]]


class SettleItems(_Result):
    """Each judging group's findings and proposals, for one revision."""

    __contract__ = "ledger_settle_items"
    settle_items: list[dict[str, Any]]


class FinalLedger(_Result):
    """The settled ledger, with the writers' groups and the chief's input planned from it."""

    __contract__ = "ledger_final"
    run_id: str
    ledger: Any
    unanswered_findings: Any
    writing_items: list[dict[str, Any]]


class EditItems(_Result):
    """One editorial pass per owner of the written sections."""

    __contract__ = "ledger_edit_items"
    edit_items: list[dict[str, Any]]


class RowFixPlan(_Result):
    """The ledger with the authors' row fixes, each writer's revision, and the chief's chapters to fix."""

    __contract__ = "ledger_row_fix_plan"
    ledger: dict[str, Any]
    changed_rows: list[str]
    section_revise_items: list[dict[str, Any]]
    chief: dict[str, Any]


class SectionFixMerge(_Result):
    """The edited sections by owner, with the writers' revisions in place."""

    __contract__ = "ledger_section_fix_merge"
    edits: dict[str, Any]


class RowsFinished(_Result):
    """The row fixes and the writers' revised sections."""

    __contract__ = "ledger_rows_finished"
    fixed: RowFixPlan
    merged: SectionFixMerge


__all__ = [
    "BuiltLedger", "ChiefChapter1", "ChiefChapter3", "ChiefChapters", "ChiefCheck", "ChiefChecked", "ChiefDraft",
    "ChiefFix", "ChiefFixInput", "ChiefFollowup", "ChiefInput", "ChiefOutputs", "ChiefRecheck", "CrossBatch",
    "CrossReview", "Decision", "EditItem", "EditItems", "EditRecheck", "ExtractionContext",
    "ExtractionRequest", "FactChecks", "FactPacket", "FactPlan", "FinalLedger", "FullReportRequest",
    "GroundedFindings", "JointDraft", "JointPlan", "JointReviewItem", "JudgmentRevision", "JudgmentSet",
    "LedgerContext", "LedgerState", "Merged", "ModuleBrief", "OwnerResult", "PhotoItem", "PhotoPlan",
    "PhotoReading", "PhotoSubmission", "PhotoSummary", "Preparation", "Readiness", "Recheck", "RelatePlan",
    "RelationInput", "RelationSet", "RenderContext", "RenderRequest", "RenderResult", "ReportOutput",
    "ReportingState", "ReviewFindings", "ReviewItem", "ReviewPlan", "RevisionInput", "RolePacket", "RoleResult",
    "RoleSubmission", "Route", "RowFixPlan", "RowsFinished", "RunContext", "SectionBrief",
    "SectionFixMerge", "SectionSet", "SectionText", "SettleItems", "SettledRecheck", "SkillCandidates",
    "TopicAnalysis", "TopicInput", "Triage", "TriageContext", "TriagePacket", "TriageRequest",
    "TriageResult", "YesNo",
]
