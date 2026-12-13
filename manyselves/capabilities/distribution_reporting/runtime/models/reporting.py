"""Typed carriers owned by the distribution-reporting capability runtime."""
import re
from enum import StrEnum
from pathlib import Path
from typing import Any, Literal
from uuid import uuid4

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    field_serializer,
    field_validator,
    model_validator,
)

from manyselves.capabilities.distribution_reporting.domain.taxonomy import resolve_submodule

REPORT_MODULE_IDS = ("2.1", "2.2", "2.3", "2.4", "2.5")
REPORT_FINAL_SECTION_IDS = ("1.1", "1.2", "1.3", "2.1", "2.2", "2.3", "2.4", "2.5", "3.1", "3.2", "4")
REPORT_FINAL_AUDIT_SECTION_IDS = ("1.1", "1.2", "1.3", "3.1", "3.2", "4")
FINAL_SUMMARY_CONCLUSION_AUDIT_SECTION_IDS = ("1.1", "1.2", "1.3", "3.1", "3.2")
CHIEF_SECTION_RESULT_PART_IDS = {"1.1": "assessment_background", "1.2": "findings_overview", "1.3": "regional_executive_summary", "3.1": "risk_summary", "3.2": "improvement_action_plan", "4": "special_topic_analysis"}
CHIEF_RESULT_PART_IDS = tuple(CHIEF_SECTION_RESULT_PART_IDS.values())
CHAPTER1_SECTION_IDS = ("1.1", "1.2", "1.3")
CHAPTER3_SECTION_IDS = ("3.1", "3.2")
CHAPTER_STATIC_SECTION_IDS = {"1": CHAPTER1_SECTION_IDS, "3": CHAPTER3_SECTION_IDS}
CHAPTER_IDS = ("1", "3", "4")
ReportOperation = Literal["full_report", "render_existing"]
_RETIRED_REQUEST_FIELDS = ("revision", "source_module_refs", "baseline_run_id", "requested_changes", "impact_mode")
CostControlMode = Literal["observe", "warn", "pause_at_boundary"]

class ReportingModel(BaseModel):
    model_config = ConfigDict(extra="forbid")
    @staticmethod
    def _serialize_path(value: Path) -> str:
        return value.as_posix().replace("\\", "/")

class SpecialTopicSectionRequirement(ReportingModel):
    section_id: str = Field(pattern=r"^4\.[1-9][0-9]*$", description="Runtime-assigned sequential Chapter 4 subsection id.")
    title: str = Field(min_length=1, max_length=200, description="Exact visible subsection title parsed from the Inputs plan.")
    requirement: str = Field(min_length=1, max_length=20_000, description="User-authored brief writing requirement for this subsection.")
class SpecialTopicPlan(ReportingModel):
    source_ref: Path = Field(description="Relative path of the one standalone Inputs Markdown source.")
    source_sha256: str = Field(pattern=r"^[0-9a-f]{64}$", description="Immutable SHA-256 of the source Markdown bytes.")
    sections: list[SpecialTopicSectionRequirement] = Field(min_length=1, max_length=30, description="Ordered dynamic Chapter 4 subsection titles and requirements.")
    @field_validator("source_ref", mode="before")
    @classmethod
    def source_must_be_an_inputs_markdown(cls, value: Any) -> Any:
        path = Path(value)
        if path.is_absolute() or not path.parts or path.parts[0] != "Inputs" or path.suffix.casefold() != ".md" or ".." in path.parts:
            raise ValueError("special-topic source must be a relative Markdown path under Inputs")
        return path.as_posix()
    @model_validator(mode="after")
    def section_ids_and_titles_are_unique_and_ordered(self) -> "SpecialTopicPlan":
        exp = [f"4.{i}" for i in range(1, len(self.sections) + 1)]
        if (act := [s.section_id for s in self.sections]) != exp:
            raise ValueError(f"special-topic section ids must be sequential in source order: expected={exp}, actual={act}")
        if len(set(s.title for s in self.sections)) != len(self.sections):
            raise ValueError("special-topic section titles must be unique")
        return self

    def validate_analysis(self, markdown: str, *, allow_chapter_heading: bool = False) -> None:
        parsed = [(len(m.group(1)), m.group(2).strip(), n) for n, line in enumerate(markdown.splitlines()) if (m := re.match(r"^(#{1,6})\s+(.+?)\s*$", line))]
        exp = [(3, f"{s.section_id} {s.title}") for s in self.sections]
        numbered, ch_hdgs = [], []
        for lvl, ttl, lno in parsed:
            m = re.match(r"^(4(?:\.\d+)+)\.?\s+(.+?)\s*$", ttl)
            if m:
                numbered.append((lvl, m.group(1), ttl, lno))
            elif re.match(r"^4\.?\s+", ttl):
                ch_hdgs.append((lvl, ttl, lno))
            elif re.match(r"^\d+(?:\.\d+)*\.?\s+", ttl):
                raise ValueError(f"special_topic_analysis contains a numbered heading outside Chapter 4: {ttl}")
        if ch_hdgs and not allow_chapter_heading:
            raise ValueError("special_topic_analysis must not contain its runtime-owned Chapter 4 heading")
        if len(ch_hdgs) > 1:
            raise ValueError("special_topic_analysis contains duplicate Chapter 4 headings")
        top = [(line, ttl, num) for line, section, ttl, num in numbered if section.count(".") == 1]
        if [(line, ttl) for line, ttl, _ in top] != exp:
            raise ValueError(f"special_topic_analysis headings must exactly match the Inputs plan: expected={exp}, actual={[(lvl, ttl) for lvl, ttl, _ in top]}")
        exp_ids = {s.section_id for s in self.sections}
        seen, ap = set(), None
        for lvl, sid, ttl, _ in numbered:
            pt = sid.split(".")
            if len(pt) == 2:
                ap = sid
                seen.add(sid)
                continue
            prnt = ".".join(pt[:2])
            if prnt not in exp_ids or ap != prnt or ".".join(pt[:-1]) not in seen:
                raise ValueError(f"special_topic_analysis nested heading is outside its planned parent: {ttl}")
            if lvl != len(pt) + 1:
                raise ValueError(f"special_topic_analysis nested heading has the wrong Markdown level: expected={len(pt) + 1}, actual={lvl}, heading={ttl}")
            if sid in seen:
                raise ValueError(f"special_topic_analysis contains duplicate nested heading id: {sid}")
            seen.add(sid)
        lines = markdown.splitlines()
        for idx, (_, t, start) in enumerate(top):
            end = top[idx + 1][2] if idx + 1 < len(top) else len(lines)
            if len(re.sub(r"\s+", "", "\n".join(lines[start + 1:end]).strip())) < 20:
                raise ValueError(f"special-topic section has no substantive body: {t}")


class SourceLocation(ReportingModel):
    file_id: str = Field(min_length=1)
    path: Path
    sheet: str | None = None
    cell: str | None = None
    page: int | None = Field(default=None, ge=1)
    row: int | None = Field(default=None, ge=1)
    column: str | None = None
    image_id: str | None = None

    @field_validator("path", mode="before")
    @classmethod
    def path_must_not_be_blank(cls, value: Any) -> Any:
        if not str(value).strip() or Path(value) == Path("."):
            raise ValueError("source path must not be blank")
        return value

    @field_serializer("path", when_used="json")
    def serialize_path(self, value: Path) -> str:
        return self._serialize_path(value)


SupplementScope = Literal["run", "module", "submodule", "claim", "final_section"]
SupplementStage = Literal["module_authoring", "module_review", "cross_review", "chief_edit", "final_review"]


class UserSupplement(ReportingModel):
    id: str = Field(default_factory=lambda: f"US-{uuid4().hex[:10]}", pattern=r"^US-[A-Za-z0-9._-]+$", description="Stable current-run supplement id used by supersedes.")
    content: str = Field(min_length=1, description="Exact user-confirmed fact or instruction without inferred additions.")
    scope: SupplementScope = Field(default="run", description="Run-wide or explicitly targeted applicability boundary.")
    target_ids: list[str] = Field(default_factory=list, description="Required module, submodule, Claim, or final-section ids outside run scope.")
    stages: list[SupplementStage] = Field(default_factory=lambda: ["module_authoring", "module_review", "cross_review", "chief_edit", "final_review"], description="Only workflow stages allowed to consume this supplement.")
    supersedes: list[str] = Field(default_factory=list, description="Earlier supplement ids replaced by this one while preserving audit history.")

    @field_validator("content")
    @classmethod
    def content_is_trimmed(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("supplement content must not be blank")
        return value

    @model_validator(mode="after")
    def scope_and_targets_match(self) -> "UserSupplement":
        for items, name in [(self.target_ids, "target_ids"), (self.stages, "stages"), (self.supersedes, "supersedes ids")]:
            if len(items) != len(set(items)):
                raise ValueError(f"supplement {name} must be unique")
        if self.id in self.supersedes:
            raise ValueError("a supplement cannot supersede itself")
        if (self.scope == "run") != (not self.target_ids):
            raise ValueError("run-scoped supplement must not declare target_ids" if self.scope == "run" else f"{self.scope}-scoped supplement requires target_ids")
        if self.scope == "module" and (unknown := sorted(set(self.target_ids) - set(REPORT_MODULE_IDS))):
            raise ValueError(f"supplement module targets are invalid: {unknown}")
        if self.scope == "submodule":
            for tid in self.target_ids:
                resolve_submodule(tid)
        if self.scope == "claim" and any(not tid.startswith("C-") for tid in self.target_ids):
            raise ValueError("claim-scoped supplement targets must use C-* ids")
        if self.scope == "final_section" and (unknown := sorted(set(self.target_ids) - set(REPORT_FINAL_SECTION_IDS))):
            raise ValueError(f"supplement final-section targets are invalid: {unknown}")
        return self


class RevisionChange(ReportingModel):
    target: str = Field(min_length=1)
    instruction: str = Field(min_length=1)
    scope: Literal["text", "judgment"] = "judgment"


class ReportRevision(ReportingModel):
    base_version: int = Field(ge=1)
    instruction: str = Field(min_length=1)
    changes: list[RevisionChange] = Field(default_factory=list)
    new_inputs: bool = Field(default=False, description="Re-read the project's current input files instead of the base version's.")

    @model_validator(mode="after")
    def asks_for_something(self) -> "ReportRevision":
        if not self.changes and not self.new_inputs:
            raise ValueError("a revision needs changes or new inputs")
        return self


class ReportRequest(ReportingModel):
    operation: ReportOperation = "full_report"
    instruction: str = Field(min_length=1)
    target_modules: list[str] = Field(default_factory=lambda: list(REPORT_MODULE_IDS))
    source_markdown_ref: Path | None = None
    output_filename: str | None = None
    execution_requirements: list[str] = Field(default_factory=list)
    user_supplements: list[UserSupplement] = Field(default_factory=list, description="Scoped, stage-bound, superseding current-run user inputs.")
    missing_evidence_policy: Literal["ask", "block", "skip", "draft"] = "draft"
    cost_control_mode: CostControlMode = "observe"
    max_provider_attempts: int = Field(default=600, ge=1, le=1000)
    max_total_tokens: int = Field(default=30_000_000, ge=1_000)
    preparation_mode: Literal["serial", "deterministic_workers"] = "deterministic_workers"
    preparation_concurrency: int = Field(default=5, ge=1, le=16)

    @model_validator(mode="before")
    @classmethod
    def drop_retired_fields(cls, value: Any) -> Any:
        if isinstance(value, dict) and any(key in value for key in _RETIRED_REQUEST_FIELDS):
            value = {k: v for k, v in value.items() if k not in _RETIRED_REQUEST_FIELDS}
        return value

    @field_validator("target_modules")
    @classmethod
    def target_modules_are_fixed(cls, values: list[str]) -> list[str]:
        if unknown := sorted(set(values) - set(REPORT_MODULE_IDS)):
            raise ValueError(f"module ids must be within 2.1-2.5; got {unknown}")
        if len(values) != len(set(values)):
            raise ValueError("target module ids must be unique")
        return values

    @model_validator(mode="after")
    def operation_inputs_are_complete(self) -> "ReportRequest":
        sup_ids = [item.id for item in self.user_supplements]
        if len(sup_ids) != len(set(sup_ids)):
            raise ValueError("user supplement ids must be unique")
        if unknown := sorted({s for item in self.user_supplements for s in item.supersedes} - set(sup_ids)):
            raise ValueError(f"supplements supersede unknown ids: {unknown}")
        if self.operation == "full_report" and set(self.target_modules) != set(REPORT_MODULE_IDS):
            raise ValueError("full_report requires exactly modules 2.1-2.5")
        if self.operation == "render_existing" and self.source_markdown_ref is None:
            raise ValueError("render_existing requires source_markdown_ref")
        if self.operation != "render_existing" and self.source_markdown_ref is not None:
            raise ValueError("source_markdown_ref is only valid for render_existing")
        if self.source_markdown_ref:
            if self.source_markdown_ref.is_absolute() or ".." in self.source_markdown_ref.parts:
                raise ValueError("source_markdown_ref must stay inside the project workspace")
            if self.source_markdown_ref.suffix.casefold() not in {".md", ".markdown"}:
                raise ValueError("source_markdown_ref must be a Markdown file")
        if self.output_filename:
            output = Path(self.output_filename)
            if output.name != self.output_filename or output.suffix.casefold() != ".docx":
                raise ValueError("output_filename must be one DOCX filename")
        return self


EvidenceDecisionAction = Literal["supplement", "draft", "skip", "stop"]


class PhotoAsset(ReportingModel):
    id: str = Field(min_length=1)
    path: Path
    sha256: str = Field(min_length=1)
    media_type: str = Field(min_length=1)
    source_member: str = Field(min_length=1)
    source_image_id: str | None = Field(default=None, description="Original workbook DISPIMG/OOXML image key retained for provenance.")
    source_sheet: str | None = Field(default=None, description="Sheet holding the image.")
    source_cell: str | None = Field(default=None, description="Cell holding the image.")
    primary_evidence_id: str | None = Field(default=None, description="Explicit EvidenceItem owner used for photo caption and placement when one source image is associated with multiple evidence facts.")

    @field_serializer("path", when_used="json")
    def serialize_path(self, value: Path) -> str:
        return self._serialize_path(value)


class EvidenceMeasurement(ReportingModel):
    quantity: str = Field(min_length=1)
    value: float | None
    unit: str
    label: str | None = Field(default=None, description="The input table's header label of this quantity's column")
    source_cell: str | None = None
    derived_from: list[str] = Field(default_factory=list)
    missing_reason: str | None = None


class EvidenceItem(ReportingModel):
    id: str = Field(min_length=1)
    subject: str = Field(min_length=1)
    place: str | None = Field(default=None, description="The site the record belongs to (the table's room column); none for project-level records")
    fact: str = Field(min_length=1)
    source: SourceLocation
    value: str | float | int | None = None
    unit: str | None = None
    measurements: list[EvidenceMeasurement] = Field(default_factory=list)
    observed_at: str | None = None
    confidence: float = Field(default=1.0, ge=0.0, le=1.0)
    needs_confirmation: bool = False
    module_id: str | None = None
    submodule_id: str | None = None
    photo_refs: list[str] = Field(default_factory=list)
    summary_entry: bool = Field(default=False, description="A row of a summary sheet: the subject names the entry, not an observed object")
    program_note: str | None = Field(default=None, description="程序整理这条记录时加的说明（例如缺数时不能计算什么、还要核对什么）；不是原记录的内容，不能写成记录里注明的话")
    checkpoint_field: str | None = Field(default=None, description="The input table's header label of this record's checkpoint")
    knowledge_units: list[str] = Field(default_factory=list, description="Knowledge units the knowledge base's own field index names for this field")
    knowledge_note: str | None = Field(default=None, description="What the knowledge base's field index says about a field it leaves unassigned")

    @model_validator(mode="after")
    def submodule_matches_module(self) -> "EvidenceItem":
        if self.submodule_id:
            submodule = resolve_submodule(self.submodule_id)
            if not self.module_id:
                raise ValueError("module_id is required when submodule_id is set")
            if submodule.module_id != self.module_id:
                raise ValueError(f"submodule {self.submodule_id} does not belong to module {self.module_id}")
        return self


EvidenceItems = list[EvidenceItem]


class CoverageStatus(StrEnum):
    READY = "ready"
    PENDING = "pending"
    BLOCKED = "blocked"


class SubmoduleCoverageEntry(ReportingModel):
    submodule_id: str
    status: CoverageStatus
    evidence_ids: list[str] = Field(default_factory=list)
    gaps: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def submodule_is_fixed(self) -> "SubmoduleCoverageEntry":
        resolve_submodule(self.submodule_id)
        return self


class CoverageEntry(ReportingModel):
    module_id: str
    status: CoverageStatus
    evidence_ids: list[str] = Field(default_factory=list)
    gaps: list[str] = Field(default_factory=list)
    submodules: dict[str, SubmoduleCoverageEntry] = Field(default_factory=dict)

    @model_validator(mode="after")
    def submodules_belong_to_module(self) -> "CoverageEntry":
        mismatched = []
        for k, e in self.submodules.items():
            d = resolve_submodule(k)
            if e.submodule_id != k or d.module_id != self.module_id:
                mismatched.append(k)
        if mismatched:
            raise ValueError(f"coverage submodules do not belong to module {self.module_id}: {mismatched}")
        return self


class CoverageMatrix(ReportingModel):
    entries: dict[str, CoverageEntry]

    @model_validator(mode="after")
    def entries_use_fixed_taxonomy(self) -> "CoverageMatrix":
        unknown = sorted(set(self.entries) - set(REPORT_MODULE_IDS))
        mismatched = [k for k, e in self.entries.items() if e.module_id != k]
        if unknown or mismatched:
            raise ValueError(f"coverage keys must use fixed module ids 2.1-2.5; unknown={unknown}, mismatched={mismatched}")
        return self


class OutputArtifact(ReportingModel):
    kind: Literal["module", "review", "report", "run", "skill"]
    path: Path
    module_id: str | None = None

    @field_serializer("path", when_used="json")
    def serialize_logical_path(self, value: Path) -> str:
        return value.as_posix()


OutputArtifacts = list[OutputArtifact]
