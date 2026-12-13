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
from .runtime.models.preparation import PreparationContext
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


class FullReportRequest(PublicFullReportRequest):
    __doc__ = PublicFullReportRequest.__doc__
    revision: dict[str, Any] | None = None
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
_EXTRACTION_FORM: dict[str, Any] = {"type": "object", "properties": {"template_ref": {"type": "string"}, "roles": {"type": "array", "items": {"type": "string"}}}}
_TRIAGE_FORM: dict[str, Any] = {"type": "object", "required": ["source_run_id"], "properties": {"source_run_id": {"type": "string"}, "notes_ref": {"type": "string"}}}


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


class ReportArtifact(_Given):
    kind: str = Field(min_length=1)
    path: str = Field(min_length=1)
    module_id: str | None = None


# The result's schema as the YAML wrote it, word for word: the application shows the report by it.
_REPORT_OUTPUT: dict[str, Any] = {
    "type": "object",
    "required": ["run_id"],
    "additionalProperties": True,
    "properties": {
        "run_id": {"type": "string", "minLength": 1},
        "delivery_completion_ref": {"type": "string", "minLength": 1},
        "delivery_status": {"type": "string", "minLength": 1},
        "output_artifacts": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["kind", "path"],
                "additionalProperties": True,
                "properties": {"kind": {"type": "string", "minLength": 1}, "path": {"type": "string", "minLength": 1}, "module_id": {"type": ["string", "null"]}},
            },
        },
    },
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


class RunContext(ReportingRunContext):
    """full-report's request, with the preparation each part of the front half adds."""

    __contract__ = "reporting_run_context"


class RoleSubmission(ExemplarSubmission):
    __contract__ = "exemplar_submission"
    model_config = ConfigDict(title="ExemplarSubmission")


class Triage(LessonTriage):
    __contract__ = "lesson_triage"
    model_config = ConfigDict(title="LessonTriage")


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


class ChiefChapter3Overview(ledger.ChiefChapter3Overview):
    __contract__ = "ledger_chief_chapter_3_overview"
    model_config = ConfigDict(title="ChiefChapter3Overview")


class ChiefActionBatch(ledger.ChiefActionBatch):
    __contract__ = "ledger_chief_action_batch"
    model_config = ConfigDict(title="ChiefActionBatch")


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
    grounds: list[str] = Field(description="意见所依据的材料编号（判断行 J-…、原始记录 E-…、数值或计数 V-/K-/S-…），只填所给材料里有的")
    rows_also: list[str] = Field(default_factory=list, description="所引判断行自己的 finding、hazard 或 action 里也写了同样错误说法的行编号（J-…）；只有判断行本身也错时才填")


class GroundedFindings(BaseModel):
    __contract__ = "ledger_grounded_findings"
    model_config = ConfigDict(extra="forbid")
    findings: dict[str, GroundedFinding] = Field(description="Unit or section id to one finding about it")


class SkillCandidates(_Result):
    """The candidate role Skills, their diff against the published ones and per-role counts."""

    __contract__ = "template_skill_candidates"
    run_id: str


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


__all__ = [
    "ChiefActionBatch",
    "ChiefChapter1",
    "ChiefChapter3",
    "ChiefChapter3Overview",
    "ChiefFix",
    "CrossReview",
    "Decision",
    "ExtractionRequest",
    "FullReportRequest",
    "GroundedFinding",
    "GroundedFindings",
    "JudgmentRevision",
    "JudgmentSet",
    "Merged",
    "PhotoReading",
    "PhotoSubmission",
    "Preparation",
    "Readiness",
    "RelationSet",
    "RenderRequest",
    "RenderResult",
    "ReportArtifact",
    "ReportOutput",
    "ReviewFinding",
    "ReviewFindings",
    "RoleSubmission",
    "Route",
    "RunContext",
    "SectionSet",
    "SectionText",
    "SkillCandidates",
    "TopicAnalysis",
    "Triage",
    "TriageRequest",
    "TriageResult",
    "YesNo",
]
