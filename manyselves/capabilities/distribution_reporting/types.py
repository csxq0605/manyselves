"""What the pack's steps, turns and forms hand each other, with the contract ids the YAML gave them.

The domain functions still return dictionaries; the types of what one
program step hands the next name the fields the flows read and keep the
rest as they are (``extra="allow"``): a result is kept as the JSON its type
dumps, declared fields first, then the others in their order, so each
declares its fields in the order the domain function writes them, up to
the last one it names, and gives none a default.  What a turn reads, the
report full-report publishes and the two forms written as JSON Schema
declare what their YAML contract required and typed, and are kept exactly
as the program built them (``_Given``): what reaches the model is what it
was.  The entry forms, the readiness decision and full-report's front half
are the domain models their YAML contracts named, with the same title and
description.  What the turns submit (below ``RolePacket``) keeps the YAML's
ids and schemas; the findings the YAML wrote as JSON Schema say the same in
pydantic's form.
"""

from __future__ import annotations

from collections.abc import Mapping
from copy import deepcopy
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, PrivateAttr, model_serializer, model_validator

from manyselves.runtime.exemplar.extraction import ExemplarSubmission

from .domain import judgment_ledger as ledger
from .domain.lesson_triage import LessonTriage
from .runtime.models import photo_reading as photo_models
from .runtime.models.agentic import PhotoReadingSubmission
from .runtime.models.entrypoint import (
    PublicFullReportRequest,
    PublicRenderExistingRequest,
    ReportingRunContext,
)
from .runtime.models.evidence_readiness import (
    EvidenceDecisionInput,
    EvidenceReadinessRoute,
    EvidenceReadinessState,
)
from .runtime.models.photo_reading import PhotoReadingInput, PhotoReadingPlan, PhotoReadingSummary
from .runtime.models.preparation import PreparationContext
from .runtime.render_existing import RenderExistingContext
from .runtime.rendering import contracts as rendering
from .runtime.run_taxonomy import run_taxonomy


class _Result(BaseModel):
    model_config = ConfigDict(extra="allow")


class _Given(_Result):
    """A dictionary the program builds, checked by its declared fields and kept exactly as it was built.

    What the YAML contract required and the types it named are declared; the
    dump is the dictionary given (the same keys in the same order, no default
    added), so the request a turn reads, the result a Run publishes and a form's
    value stay what they were.
    """

    # The keys given, in their order (none given: an empty request); None for one made in Python.
    _given: tuple[str, ...] | None = PrivateAttr(default=None)

    @model_validator(mode="wrap")
    @classmethod
    def _remember_keys(cls, value: Any, handler: Any) -> Any:
        model = handler(value)
        if isinstance(value, Mapping) and model is not value:
            model._given = tuple(value)
        return model

    @model_serializer(mode="wrap")
    def _as_given(self, handler: Any) -> Any:
        data = handler(self)
        if self._given is None:
            return data
        return {key: data[key] for key in self._given if key in data}


# -- the entry forms, render-existing's result, and full-report's front half -----------------------------------
#
# A subclass of the domain model the YAML contract named keeps its fields, its schema's title and its
# description, so the forms people fill in show the same schema.


class FullReportRequest(PublicFullReportRequest):
    __doc__ = PublicFullReportRequest.__doc__
    __contract__ = "public_full_report_input"
    model_config = ConfigDict(title="PublicFullReportRequest")


class RenderRequest(PublicRenderExistingRequest):
    __doc__ = PublicRenderExistingRequest.__doc__
    __contract__ = "public_render_existing_input"
    model_config = ConfigDict(title="PublicRenderExistingRequest")


class RenderResult(rendering.RenderResult):
    __doc__ = rendering.RenderResult.__doc__
    __contract__ = "render_existing_output"
    model_config = ConfigDict(title="RenderResult")


# The two forms the YAML wrote as JSON Schema show that schema, word for word.
_EXTRACTION_FORM: dict[str, Any] = {
    "type": "object",
    "properties": {"template_ref": {"type": "string"}, "roles": {"type": "array", "items": {"type": "string"}}},
}
_TRIAGE_FORM: dict[str, Any] = {
    "type": "object",
    "required": ["source_run_id"],
    "properties": {"source_run_id": {"type": "string"}, "notes_ref": {"type": "string"}},
}


class ExtractionRequest(_Given):
    """Which expert report to extract role Skills from (empty means Templates/ in the project) and, optionally, which roles"""

    __contract__ = "template_extraction_input"
    template_ref: str | None = None
    roles: list[str] | None = None

    @classmethod
    def __get_pydantic_json_schema__(cls, core_schema: Any, handler: Any) -> dict[str, Any]:
        return deepcopy(_EXTRACTION_FORM)


class TriageRequest(_Given):
    """The finished report run to triage, and optional review notes in the project"""

    __contract__ = "lesson_triage_input"
    source_run_id: str
    notes_ref: str | None = None

    @classmethod
    def __get_pydantic_json_schema__(cls, core_schema: Any, handler: Any) -> dict[str, Any]:
        return deepcopy(_TRIAGE_FORM)


class _InItsTree(BaseModel):
    """A value read in the section tree it carries (its ``report_taxonomy``): its evidence names chapter 2's
    sections, and a version executed again reads it before the Run's own tree is written."""

    @model_validator(mode="wrap")
    @classmethod
    def _in_its_tree(cls, value: Any, handler: Any) -> Any:
        with run_taxonomy(value):
            return handler(value)


class Preparation(_InItsTree, PreparationContext):
    __doc__ = PreparationContext.__doc__
    __contract__ = "preparation_context"
    model_config = ConfigDict(title="PreparationContext")


class Readiness(_InItsTree, EvidenceReadinessState):
    __doc__ = EvidenceReadinessState.__doc__
    __contract__ = "evidence_readiness_output"
    model_config = ConfigDict(title="EvidenceReadinessState")


class Decision(EvidenceDecisionInput):
    __doc__ = EvidenceDecisionInput.__doc__
    __contract__ = "evidence_decision_input"
    model_config = ConfigDict(title="EvidenceDecisionInput")


class PhotoReading(photo_models.PhotoReading):
    __doc__ = photo_models.PhotoReading.__doc__
    __contract__ = "photo_reading"
    model_config = ConfigDict(title="PhotoReading")


# A yes or no: ``bool`` is the contract ``boolean``, as the YAML's was.
YesNo = bool
Route = EvidenceReadinessRoute


# -- the judgment ledger's item flows: what each author, reviewer, writer and editor reads ---------------------
#
# The fields the YAML contract required, and those it named with a type, are declared; the request is
# given to the model as the program built it (``_Given``).  What they submit is typed further below.


class ModuleBrief(_Given):
    """One module's role, fixed submodules and own fact ids; a judge's brief also carries its materials"""

    __contract__ = "ledger_module_brief"
    module_id: Any
    title: Any
    role: Any
    submodules: Any
    evidence_ids: Any
    materials: str | None = None


class RelationInput(_Given):
    """Other modules' flagged rows, the rows on the same objects and at the same room, and the relation method, for one author"""

    __contract__ = "ledger_relation_input"
    module_id: str
    flagged_elsewhere: list[str]
    relation_method: str
    relation_names: list[str]
    related: dict[str, Any] | None = None
    group_id: str | None = None
    same_room: dict[str, Any] | None = Field(
        default=None,
        description="Row id of another module's flagged row at the same distribution room (the table's room column) "
                    "-> that row briefly")
    facts: str | None = Field(default=None,
                              description="The records the candidates cite (related rows, same-room rows), as recorded")


class ReviewPhoto(_Given):
    """An original image whose reading is in doubt, sent with the message."""

    photo_id: Any
    path: Any
    media_type: Any
    row_ids: Any


class ReviewItem(_Given):
    """One module's own rows with what each cites, the cases they rest on with every row and record of each, program checks and doubtful photos"""

    __contract__ = "ledger_review_item"
    module_id: Any
    program_findings: Any
    rows: list[Any]
    facts: str
    rules: str
    method: str
    cases: list[Any] | None = Field(
        default=None,
        description="Each case (one column of one table) the module's rows rest on, with all its rows and records.")
    case_rows: list[Any] | None = Field(default=None, description="Other modules' rows on those cases.")
    calculations: list[Any] | None = None
    program_checks: list[Any] | None = None
    photos: list[ReviewPhoto] | None = Field(
        default=None, description="Original images whose reading is in doubt, sent with the message in this order.")


class CrossBatch(_Given):
    """One slice of the cross-module review, with the scope's shared rows, records, map and relation method"""

    __contract__ = "ledger_cross_batch"
    batch_id: str
    rows: list[Any]
    facts: str
    map: str
    relation_method: str
    relations: list[Any]
    focus_rows: list[Any]
    scope_id: str | None = None
    scope: str | None = None
    relation_names: list[Any] | None = None
    other_rows: list[Any] | None = None


class RevisionInput(_Given):
    """Blocking and minor findings an owner must answer; a judging group's also carries the materials it judged from, its rows as they stand and the other modules' rows they relate to"""

    __contract__ = "ledger_revision_input"
    findings: dict[str, Any]
    minor: dict[str, Any]
    materials: str | None = None
    rows: list[Any] | None = None
    related_rows: dict[str, Any] | None = None


class SectionBrief(_Given):
    """One submodule and its settled judgment rows"""

    __contract__ = "ledger_section_brief"
    submodule_id: Any
    title: Any
    rows: Any


class EditItem(_Given):
    """One owner's finished sections and their program findings"""

    __contract__ = "ledger_edit_item"
    owner: Any
    sections: Any
    program_findings: Any


class JointReviewItem(_Given):
    """A writer's sections and program findings, and the chapter 1 and 3 units resting on its rows with their rows, records, values and counts"""

    __contract__ = "ledger_joint_review_item"
    review_id: Any


# -- the chief's chapters: what the chief and its fact checkers read, and the program's check of its tables ----


class ChiefInput(_Given):
    """What the chief reads in its own conversation, every flagged row briefly and the action rows to merge"""

    __contract__ = "ledger_chief_input"
    map: Any
    skill: Any
    assignment: Any
    rows: Any
    module_counts: Any
    action_row_ids: Any
    module_titles: Any


class ChiefFollowup(_Given):
    """A next chief task that reads what is already in the conversation"""

    __contract__ = "ledger_chief_followup"
    note: str


class ChiefCheck(_Given):
    """Program check findings on the chief's tables"""

    __contract__ = "ledger_chief_check"
    findings: Any
    blocking: Any


class FactPacket(_Given):
    """A few units of chapters 1 and 3 with the rows they cite or name, those rows' records, and the values and counts they need"""

    __contract__ = "ledger_chief_fact_packet"
    packet_id: Any
    units: Any
    rows: Any
    facts: Any
    values: Any


class ChiefFixInput(_Given):
    """The findings on chapters 1 and 3 with the rows and records they cite, and only the pieces of the chapters they point at, by place id"""

    __contract__ = "ledger_chief_fix_input"
    findings: dict[str, Any] = Field(
        description="Location -> problem, severity, suggestion, grounds (the cited rows and records as recorded), "
                    "same_elsewhere")
    blocking: bool
    units: dict[str, Any] = Field(
        description="Place id (1.1-段n, 1.2-段n, 1.3-段n, 3.1-汇总-n, 3.1-详述-module-n) -> the current text, only the "
                    "pieces pointed at")
    health: list[Any] | None = Field(default=None, description="The 1.2 health rows pointed at, as they stand")
    key_risks: dict[str, Any] | None = Field(default=None,
                                             description="Place id (1.2-重点风险-n) -> the key risk as it stands")
    phases: dict[str, Any] | None = Field(default=None, description="Place id (1.2-阶段-n) -> the phase as it stands")
    cross_findings: dict[str, Any] | None = Field(
        default=None, description="Place id (3.1-综合-n) -> the cross finding as it stands")
    actions: list[Any] | None = Field(default=None, description="The 3.2 action groups pointed at, as they stand")


class TopicInput(_Given):
    """The chapter 4 plan from the inputs"""

    __contract__ = "ledger_special_topic_input"
    plan: Any


# -- the report full-report delivers ----------------------------------------------------------------------------


class ReportArtifact(_Given):
    kind: str = Field(min_length=1)
    path: str = Field(min_length=1)
    module_id: str | None = None


# The result's schema as the YAML wrote it, word for word: the application shows the report by it.
_REPORT_OUTPUT: dict[str, Any] = {
    "type": "object",
    "required": ["run_id"],
    "properties": {
        "run_id": {"type": "string", "minLength": 1},
        "delivery_completion_ref": {"type": "string", "minLength": 1},
        "delivery_status": {"type": "string", "minLength": 1},
        "output_artifacts": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["kind", "path"],
                "properties": {
                    "kind": {"type": "string", "minLength": 1},
                    "path": {"type": "string", "minLength": 1},
                    "module_id": {"type": ["string", "null"]},
                },
                "additionalProperties": True,
            },
        },
    },
    "additionalProperties": True,
}


class ReportOutput(_Given):
    """Typed top-level output carried by partial and completed Reporting runs"""

    __contract__ = "distribution_reporting_output"
    run_id: str = Field(min_length=1)
    delivery_completion_ref: str | None = Field(default=None, min_length=1)
    delivery_status: str | None = Field(default=None, min_length=1)
    output_artifacts: list[ReportArtifact] | None = None

    @classmethod
    def __get_pydantic_json_schema__(cls, core_schema: Any, handler: Any) -> dict[str, Any]:
        return deepcopy(_REPORT_OUTPUT)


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


class JudgmentSet(ledger.JudgmentSet):
    __contract__ = "ledger_judgment_set"
    model_config = ConfigDict(title="JudgmentSet")


class RelationSet(ledger.RelationSet):
    __doc__ = ledger.RelationSet.__doc__
    __contract__ = "ledger_relation_set"
    model_config = ConfigDict(title="RelationSet")


class CrossReview(ledger.CrossReview):
    __doc__ = ledger.CrossReview.__doc__
    __contract__ = "ledger_cross_review"
    model_config = ConfigDict(title="CrossReview")


class JudgmentRevision(ledger.JudgmentRevision):
    __doc__ = ledger.JudgmentRevision.__doc__
    __contract__ = "ledger_judgment_revision"
    model_config = ConfigDict(title="JudgmentRevision")


class SectionText(ledger.SectionText):
    __contract__ = "ledger_section_text"
    model_config = ConfigDict(title="SectionText")


class SectionSet(ledger.SectionSet):
    __contract__ = "ledger_section_set"
    model_config = ConfigDict(title="SectionSet")


class ChiefChapter3(ledger.ChiefChapter3):
    __contract__ = "ledger_chief_chapter_3"
    model_config = ConfigDict(title="ChiefChapter3")


class ChiefChapter1(ledger.ChiefChapter1):
    __contract__ = "ledger_chief_chapter_1"
    model_config = ConfigDict(title="ChiefChapter1")


class ChiefFix(ledger.ChiefFix):
    __doc__ = ledger.ChiefFix.__doc__
    __contract__ = "ledger_chief_fix"
    model_config = ConfigDict(title="ChiefFix")


class TopicAnalysis(ledger.SpecialTopicAnalysis):
    __contract__ = "ledger_special_topic_analysis"
    model_config = ConfigDict(title="SpecialTopicAnalysis")


# A reviewer's, an editor's and a checker's findings were JSON Schema contracts; as types they ask for the
# same fields with the same limits and descriptions (the schema the model is shown is pydantic's: titles,
# and the finding under $defs).  The module review's was the library's ``review-findings``, an id a pack's
# type cannot take, so it is the pack's ``ledger_review_findings``.


class ReviewFinding(BaseModel):
    model_config = ConfigDict(extra="forbid")

    problem: str = Field(min_length=1)
    severity: Literal["blocking", "minor"]
    suggestion: str


class ReviewFindings(BaseModel):
    __contract__ = "ledger_review_findings"
    model_config = ConfigDict(extra="forbid")

    findings: dict[str, ReviewFinding] = Field(description="Record key to one finding about that record")


class GroundedFinding(ReviewFinding):
    grounds: list[str] = Field(
        description="意见所依据的材料编号（判断行 J-…、原始记录 E-…、数值或计数 V-/K-/S-…），只填所给材料里有的")
    rows_also: list[str] = Field(
        default_factory=list,
        description="所引判断行自己的 finding、hazard 或 action 里也写了同样错误说法的行编号（J-…）；只有判断行本身也错时才填")


class GroundedFindings(BaseModel):
    __contract__ = "ledger_grounded_findings"
    model_config = ConfigDict(extra="forbid")

    findings: dict[str, GroundedFinding] = Field(description="Unit or section id to one finding about it")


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
    "GroundedFinding", "GroundedFindings", "JointDraft", "JointPlan", "JointReviewItem", "JudgmentRevision", "JudgmentSet",
    "LedgerContext", "LedgerState", "Merged", "ModuleBrief", "OwnerResult", "PhotoItem", "PhotoPlan",
    "PhotoReading", "PhotoSubmission", "PhotoSummary", "Preparation", "Readiness", "Recheck", "RelatePlan",
    "RelationInput", "RelationSet", "RenderContext", "RenderRequest", "RenderResult", "ReportOutput",
    "ReportingState", "ReviewFinding", "ReviewFindings", "ReviewItem", "ReviewPlan", "RevisionInput", "RolePacket", "RoleResult",
    "RoleSubmission", "Route", "RowFixPlan", "RowsFinished", "RunContext", "SectionBrief",
    "SectionFixMerge", "SectionSet", "SectionText", "SettleItems", "SettledRecheck", "SkillCandidates",
    "TopicAnalysis", "TopicInput", "Triage", "TriageContext", "TriagePacket", "TriageRequest",
    "TriageResult", "YesNo",
]
