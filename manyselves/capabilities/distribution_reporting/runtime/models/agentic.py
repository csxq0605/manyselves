"""Agent task, submission, and result contracts owned by distribution reporting."""

import re
from enum import StrEnum
from typing import Annotated, Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, model_validator

from manyselves.capabilities.distribution_reporting.domain.taxonomy import (
    REPORT_TAXONOMY,
    compose_module_markdown,
    resolve_submodule,
)

from .reporting import SpecialTopicPlan


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SourceKind(StrEnum):
    PROJECT_EVIDENCE = "project_evidence"
    LOCAL_REFERENCE = "local_reference"
    WEB = "web"


SOURCE_PREFIX = {SourceKind.PROJECT_EVIDENCE: "E-", SourceKind.LOCAL_REFERENCE: "R-", SourceKind.WEB: "W-"}
_NUMBERED_MARKDOWN_HEADING = re.compile(r"^#{1,6}\s+\d+(?:\.\d+)*\.?\s+")
_MODULE_IDS = Literal["2.1", "2.2", "2.3", "2.4", "2.5"]
_MODULE_SET = {"2.1", "2.2", "2.3", "2.4", "2.5"}


def numbered_markdown_headings(narrative: str) -> tuple[str, ...]:
    return tuple(line.strip() for line in narrative.splitlines() if _NUMBERED_MARKDOWN_HEADING.match(line.strip()))


def strip_numbered_markdown_headings(narrative: str) -> str:
    lines = [line for line in narrative.splitlines() if not _NUMBERED_MARKDOWN_HEADING.match(line.strip())]
    return "\n".join(lines).strip() if len(lines) < len(narrative.splitlines()) else narrative


def extra_numbered_submodule_headings(submodule_id: str, narrative: str) -> tuple[str, ...]:
    lines = narrative.splitlines()
    first = next((i for i, line in enumerate(lines) if line.strip()), None)
    return tuple(line.strip() for i, line in enumerate(lines) if _NUMBERED_MARKDOWN_HEADING.match(line.strip()) and not (i == first and re.match(rf"^#{{1,6}}\s+{re.escape(submodule_id)}(?:\.|\s|$)", line.strip())))


class TaskEnvelope(StrictModel):
    task_id: str = Field(min_length=1)
    task_attempt_id: str = Field(default_factory=lambda: f"attempt-{uuid4().hex}", min_length=1, description="Identity of one workflow dispatch/requeue. Provider retries, tool follow-ups, and submission corrections retain this value.")
    run_id: str = Field(min_length=1)
    agent_id: str = Field(min_length=1)
    objective: str = Field(min_length=1)
    input_refs: list[str] = Field(default_factory=list)
    constraints: list[str] = Field(default_factory=list)
    allowed_outputs: list[str] = Field(default_factory=list)
    allowed_tools: list[str] = Field(default_factory=list)
    revision: int = Field(default=0, ge=0)
    prior_result_ref: str | None = None
    context_summary_refs: list[str] = Field(default_factory=list)
    inline_context: str | None = Field(default=None, max_length=100_000)
    artifact_delivery_modes: dict[str, Literal["inline", "reference", "hash_retained"]] = Field(default_factory=dict, description="One delivery mode per declared artifact. Inline artifacts are embedded in the task and cannot be reopened; reference artifacts are readable; hash_retained artifacts identify immutable prior state whose full finding/response contract and current content hashes are carried by the inline input; correctness must not depend on process-local conversation memory.")
    target_submodule_ids: list[str] = Field(default_factory=list)
    input_contract_kind: Literal["module_authoring_input", "module_review_input", "cross_review_input", "cross_owner_input", "final_review_input", "aggregate_final_review_input", "module_revision_input", "chief_revision_input", "chief_editor_input", "chief_chapter_input", "aggregate_editor_input", "chief_chapter_lane_input", "final_chapter_lane_input", "workflow_exception_input"] | None = Field(default=None, description="Semantic contract for the primary structured input artifact. When present, input_contract_ref must identify the artifact that validates against it.")
    input_contract_ref: str | None = Field(default=None, description="Artifact ref containing the structured input named by input_contract_kind.")

    @model_validator(mode="after")
    def targets_use_fixed_taxonomy(self) -> "TaskEnvelope":
        if self.agent_id.startswith("module-"):
            m_id = self.agent_id.removeprefix("module-").removesuffix("-specialist")
            if any(resolve_submodule(s).module_id != m_id for s in self.target_submodule_ids):
                for s in self.target_submodule_ids:
                    if resolve_submodule(s).module_id != m_id:
                        raise ValueError(f"target submodule {s} does not belong to module {m_id}")
        if bool(self.input_contract_kind) != bool(self.input_contract_ref):
            raise ValueError("input_contract_kind and input_contract_ref must be provided together")
        if self.input_contract_ref and self.input_contract_ref not in self.input_refs:
            raise ValueError("input_contract_ref must also appear in input_refs")
        decl = {*self.input_refs, *self.context_summary_refs, *([self.prior_result_ref] if self.prior_result_ref else [])}
        if set(self.artifact_delivery_modes) - decl:
            raise ValueError(f"artifact delivery modes reference undeclared artifacts: {sorted(set(self.artifact_delivery_modes) - decl)}")
        m = dict(self.artifact_delivery_modes)
        for ref in self.input_refs:
            m.setdefault(ref, "inline" if ref == self.input_contract_ref else "reference")
        for ref in self.context_summary_refs:
            m.setdefault(ref, "reference")
        if self.prior_result_ref:
            m.setdefault(self.prior_result_ref, "reference")
        if self.input_contract_ref and m[self.input_contract_ref] != "inline":
            raise ValueError("input contract is embedded and must use inline delivery")
        self.artifact_delivery_modes = m
        return self


class SourceRecord(StrictModel):
    id: str = Field(min_length=3)
    kind: SourceKind
    title: str = Field(min_length=1)
    locator: str = Field(min_length=1)
    publisher: str | None = None
    published_at: str | None = None
    accessed_at: str | None = None
    scope_note: str | None = None
    content_sha256: str | None = None

    @model_validator(mode="after")
    def id_matches_kind(self) -> "SourceRecord":
        if not self.id.startswith(SOURCE_PREFIX[self.kind]):
            raise ValueError("source id prefix does not match kind")
        return self


class ClaimRecord(StrictModel):
    id: str = Field(pattern=r"^C-")
    origin: Literal["unspecified", "runtime_part_binding"] = Field(default="unspecified", description="runtime_part_binding denotes whole-part citation bookkeeping, not a separately authored semantic judgment.")
    module_id: _MODULE_IDS
    submodule_id: str = Field(min_length=1)
    text: str = Field(min_length=1)
    claim_type: Literal["project_fact", "technical_interpretation", "risk_judgment", "recommendation"]
    source_ids: list[str] = Field(default_factory=list)
    confidence: Annotated[float, Field(ge=0.0, le=1.0)] = 1.0
    footnote_required: bool = True
    unresolved: bool = False

    @model_validator(mode="after")
    def project_fact_uses_evidence(self) -> "ClaimRecord":
        if resolve_submodule(self.submodule_id).module_id != self.module_id:
            raise ValueError(f"submodule {self.submodule_id} does not belong to module {self.module_id}")
        if self.claim_type == "project_fact" and not any(source_id.startswith("E-") for source_id in self.source_ids):
            raise ValueError("project_fact requires at least one E-* source")
        return self


class RevisionResponse(StrictModel):
    finding_id: str = Field(min_length=1, description="Stable finding identifier copied exactly from the assigned review input. Do not invent, rename, or omit an assigned finding id.")
    action: Literal["implemented", "disputed", "needs_input"] = Field(description="implemented means the submitted revision addresses the finding; disputed means the author believes no content change is appropriate and explains why; needs_input means a concrete external fact or user decision is required.")
    summary: str = Field(min_length=20, description="Concise author explanation of the actual change, the reason for disagreement, or the exact missing input. This is not a reviewer closure decision.")
    changed_target_ids: list[str] = Field(default_factory=list, description="Fixed submodule or final-report section ids actually changed for this finding. Use an empty list only for disputed or needs_input responses.")

    @model_validator(mode="after")
    def implemented_responses_name_changed_targets(self) -> "RevisionResponse":
        impl = self.action == "implemented"
        if impl and not self.changed_target_ids:
            raise ValueError("implemented revision response requires at least one changed target id")
        if not impl and self.changed_target_ids:
            raise ValueError("only implemented revision responses may declare changed target ids")
        return self


class AssessmentRuleBasis(StrictModel):
    source_id: str = Field(description="Registered R-*, W-* or E-* source containing the rule.")
    locator: str = Field(min_length=1, description="Version and precise clause/section within the source.")
    verification: Literal["verified", "unverified", "superseded", "not_applicable"] = Field(description="Author-declared status; verified requires a status source and checked_at.")
    status_source_id: str | None = Field(default=None, description="Registered source supporting the version/status check, when available.")
    checked_at: str | None = Field(default=None, description="Actual status-check date, not the report generation date.")
    applicability: str = Field(min_length=1, description="Object, quantity/unit, operating conditions and limits; explicitly identify missing conditions.")


class ObservationAssessment(StrictModel):
    evidence_ids: list[str] = Field(min_length=1, description="Exact E-* observations judged together; group only when disposition, reasoning and anchors are the same. Each E-* id keeps its own object, location and time.")
    scope: str = Field(default="", description="Only conditions not already in the cited E-* records (operating state, time window, limits); object, location and time are read from those records. Never merge objects merely because their names match.")
    disposition: Literal["concern", "no_concern", "undetermined", "not_applicable"] = Field(description="Author judgment for these observations; source OK/NG alone is not a verified judgment.")
    basis: str = Field(default="", description="Only reasoning the prose at narrative_anchor does not state: missing observation, missing condition, unverified rule, inapplicability, or a quantity/unit comparison. Do not restate the E-* fact or the prose.")
    rules: list[AssessmentRuleBasis] = Field(default_factory=list, description="Rules actually considered, with their applicability/status; [] means no rule was selected, not that none exists.")
    narrative_anchor: str = Field(default="", description="Short exact substring locating this judgment in the submitted prose, such as the object name or measured value as written; the prose carries no E-*/P-* ids. Empty means it is not expressed there.")
    action_anchor: str = Field(default="", description="Short exact substring locating the action or verification step in the same prose; empty means no action is expressed there.")
    no_action_reason: str = Field(default="", description="Reason no action is needed or why action must be deferred; not a substitute for a missing necessary action.")


class PartAssessment(StrictModel):
    expected_evidence_ids: list[str] | None = Field(default=None, description="Runtime-enumerated observations in the frozen section scope; null means the snapshot was unavailable.")
    records: list[ObservationAssessment] | None = Field(default=None, description="Explicit author assessments; null means not supplied (including older saved drafts).")
    rule_source_refs: dict[str, str] = Field(default_factory=dict, description="Runtime-owned complete source-content refs for the selected rules and their status evidence; never model-authored excerpts.")


class ModuleSubmission(StrictModel):
    kind: Literal["module_submission"] = "module_submission"
    module_id: _MODULE_IDS
    submodule_narratives: dict[str, str]
    claims: list[ClaimRecord]
    source_ids: list[str]
    unresolved_questions: list[str]
    revision: int = Field(ge=0)
    revision_responses: list[RevisionResponse] = Field(default_factory=list)
    assessments: dict[str, PartAssessment] = Field(default_factory=dict)

    @model_validator(mode="after")
    def uses_exact_fixed_submodules(self) -> "ModuleSubmission":
        expected = set(REPORT_TAXONOMY[self.module_id].submodules)
        if set(self.assessments) - expected:
            raise ValueError("module assessments must belong to its fixed submodules")
        actual = set(self.submodule_narratives)
        if actual != expected:
            raise ValueError(f"module submission requires exact fixed submodules; missing={sorted(expected - actual)}; extra={sorted(actual - expected)}")
        if any(not narrative.strip() for narrative in self.submodule_narratives.values()):
            raise ValueError("submodule narratives cannot be empty")
        for submodule_id, narrative in self.submodule_narratives.items():
            extra = extra_numbered_submodule_headings(submodule_id, narrative)
            if extra:
                raise ValueError(f"submodule {submodule_id} body contains an extra numbered heading: {extra[0]}")
        wrong_claims = [c.id for c in self.claims if c.module_id != self.module_id]
        if wrong_claims:
            raise ValueError(f"claims do not belong to module {self.module_id}: {wrong_claims}")
        undeclared = sorted({s for c in self.claims for s in c.source_ids} - set(self.source_ids))
        if undeclared:
            raise ValueError(f"module source_ids must include every Claim source; missing={undeclared}")
        claim_by_id = {c.id: c for c in self.claims}
        if len(claim_by_id) != len(self.claims):
            raise ValueError("module claims contain duplicate ids")
        marker_pattern = re.compile(r"\[\[CLAIM:(C-[^\]\s]+)\]\]")
        marker_locations = {}
        for submodule_id, narrative in self.submodule_narratives.items():
            for claim_id in marker_pattern.findall(narrative):
                marker_locations.setdefault(claim_id, []).append(submodule_id)
        unknown = sorted(set(marker_locations) - set(claim_by_id))
        if unknown:
            raise ValueError(f"module narratives contain unknown Claim markers: {unknown}")
        for claim in self.claims:
            locs = marker_locations.get(claim.id, [])
            if claim.footnote_required and claim.source_ids and locs != [claim.submodule_id]:
                raise ValueError(f"Claim {claim.id} marker must occur exactly once in submodule {claim.submodule_id}; got {locs}")
            if not (claim.footnote_required and claim.source_ids) and locs:
                raise ValueError(f"Claim {claim.id} does not require a citation marker")
        return self

    @property
    def markdown(self) -> str:
        return compose_module_markdown(self.module_id, self.submodule_narratives)


TEMPLATE_SKILL_TRANSFER_CATEGORIES = frozenset({"analysis_method", "synthesis_method", "visual_method", "quality_check"})
TEMPLATE_SKILL_EXCLUSION_CATEGORIES = frozenset({"domain_knowledge", "domain_standard_or_threshold", "project_fact_or_number", "customer_identity", "project_finding_or_risk", "project_conclusion_or_recommendation", "evidence_or_claim_identifier"})
_TRANSFER_TYPES = Literal["analysis_method", "synthesis_method", "visual_method", "quality_check"]
_EXCLUSION_TYPES = Literal["domain_knowledge", "domain_standard_or_threshold", "project_fact_or_number", "customer_identity", "project_finding_or_risk", "project_conclusion_or_recommendation", "evidence_or_claim_identifier"]


class TemplateSkillBoundaryManifest(StrictModel):
    policy_version: Literal[1] = Field(default=1, description="Version of the enforced reusable-guidance policy. Allowed methods include fact-free worked examples and output skeletons inside the Skill.")
    transferred_categories: list[_TRANSFER_TYPES] = Field(min_length=4, description="Exact reusable method categories transferred into the Template Skill; each category may and should carry fact-free positive, negative, or structural examples.")
    excluded_categories: list[_EXCLUSION_TYPES] = Field(min_length=7, description="Exact non-method categories excluded from every Template Skill file.")
    boundary_statement: str = Field(min_length=80, max_length=1_500, description="Concise declaration that only reusable method was transferred and every excluded category must be sourced from Module Skill, Knowledge, or Evidence.")

    @model_validator(mode="after")
    def exact_boundary_categories(self) -> "TemplateSkillBoundaryManifest":
        if set(self.transferred_categories) != TEMPLATE_SKILL_TRANSFER_CATEGORIES:
            raise ValueError("template Skill must transfer exactly the four reusable guidance categories")
        if set(self.excluded_categories) != TEMPLATE_SKILL_EXCLUSION_CATEGORIES:
            raise ValueError("template Skill must exclude every non-method content category")
        return self


class ReportObservationLink(StrictModel):
    evidence_ids: list[str] = Field(min_length=1, description="E-* observations represented by this passage; one passage may retain several separately identified objects.")
    section_id: str = Field(min_length=1, description="Exact final section ID containing the passage.")
    narrative_anchor: str = Field(default="", description="Short exact substring locating the observation/judgment in this final section; empty means not expressed.")
    action_anchor: str = Field(default="", description="Short exact substring locating the action, verification step or explicit justified deferral in this final section; empty means not expressed.")


class PhotoTranscribedItem(StrictModel):
    label: str = Field(min_length=1, max_length=40, description="What was copied, e.g. screen reading, nameplate, form column or row.")
    text: str = Field(max_length=200, description="The characters as shown, unchanged.")
    legible: bool = Field(description="False when the characters cannot be read with certainty.")
    after_photo_date: bool = Field(default=False, description="A dated entry (row/cell of a dated record) later than the photo's own date.")


class PhotoQuantityReading(StrictModel):
    quantity: str = Field(min_length=1, description="The quantity key from quantities.")
    value: float | None = Field(default=None, description="The number shown; null when not legible.")
    unit: str = Field(default="", max_length=20, description="The unit shown, as written.")
    legible: bool = Field(description="False when the number cannot be read with certainty.")


class PhotoReadingSubmission(StrictModel):
    kind: Literal["photo_reading_submission"] = "photo_reading_submission"
    visible: str = Field(min_length=1, max_length=300, description="Only what is visible in the photo: object, part, condition.")
    transcription: list[PhotoTranscribedItem] = Field(default_factory=list, max_length=40, description="Screen characters, nameplates and form entries copied as shown; blank form entries are copied as empty text.")
    photo_date: str | None = Field(default=None, max_length=40, description="Date or time printed on the photo (watermark or screen), as written.")
    readings: list[PhotoQuantityReading] = Field(default_factory=list, max_length=40, description="Each quantity from quantities that the photo shows, read off the photo.")
    needs_review: bool = Field(description="True when a person should look at the photo (unclear, unsafe-looking).")


class TableSubmission(StrictModel):
    title: str = Field(min_length=1)
    headers: list[str] = Field(min_length=1)
    rows: list[list[str]] = Field(default_factory=list)
    source_ids: list[str] = Field(min_length=1)
    claim_ids: list[str] = Field(min_length=1)

    @model_validator(mode="after")
    def rows_match_headers(self) -> "TableSubmission":
        invalid = [index for index, row in enumerate(self.rows) if len(row) != len(self.headers)]
        if invalid:
            raise ValueError(f"table rows do not match header width: {invalid}")
        return self


class EditedReportSubmission(StrictModel):
    kind: Literal["edited_report_submission"] = "edited_report_submission"
    title: str = Field(min_length=1)
    assessment_background: str = Field(min_length=1)
    findings_overview: str = Field(min_length=1)
    regional_executive_summary: str = Field(min_length=1)
    module_narratives: dict[_MODULE_IDS, str]
    risk_summary: str = Field(min_length=1)
    improvement_action_plan: str = Field(min_length=1)
    special_topic_plan: SpecialTopicPlan | None = Field(default=None, description="Runtime-owned immutable Chapter 4 headings and requirements from Inputs.")
    special_topic_analysis: str | None = Field(default=None, min_length=1)
    protected_claim_ids: list[str] = Field(default_factory=list)
    tables: list[TableSubmission] = Field(default_factory=list)
    photo_ids: list[str] = Field(default_factory=list)
    unresolved_editorial_issues: list[str] = Field(default_factory=list)
    revision_responses: list[RevisionResponse] = Field(default_factory=list)
    observation_links: list[ReportObservationLink] = Field(default_factory=list)

    @model_validator(mode="before")
    @classmethod
    def discard_deleted_cross_module_metadata(cls, value):
        if not isinstance(value, dict):
            return value
        value = dict(value)
        value.pop("synthesis_dispositions", None)
        value.pop("synthesis_tables", None)
        for field in ("assessment_background", "findings_overview", "regional_executive_summary", "risk_summary", "improvement_action_plan"):
            if isinstance(value.get(field), str):
                value[field] = strip_numbered_markdown_headings(value[field])
        return value

    @model_validator(mode="after")
    def complete_modules(self) -> "EditedReportSubmission":
        if set(self.module_narratives) != _MODULE_SET:
            raise ValueError("edited report requires exactly modules 2.1-2.5")
        for field in ("assessment_background", "findings_overview", "regional_executive_summary", "risk_summary", "improvement_action_plan"):
            if numbered_markdown_headings(getattr(self, field)):
                raise ValueError(f"{field} must contain section body only, without numbered headings")
        if (self.special_topic_plan is None) != (self.special_topic_analysis is None):
            raise ValueError("special_topic_plan and special_topic_analysis must either both be present or both be absent")
        if self.special_topic_plan is not None and self.special_topic_analysis is not None:
            self.special_topic_plan.validate_analysis(self.special_topic_analysis)
        return self


Submission = Annotated[ModuleSubmission | PhotoReadingSubmission | EditedReportSubmission, Field(discriminator="kind")]


SUBMISSION_INPUT_TYPES: dict[str, type[BaseModel]] = {
    "photo_reading_submission": PhotoReadingSubmission,
}


class CitationEntry(StrictModel):
    marker: int = Field(ge=1)
    claim_id: str
    source_ids: list[str] = Field(min_length=1)


class CitationPlan(StrictModel):
    entries: list[CitationEntry]
    evidence_index_markdown: str
