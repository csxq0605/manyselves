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

from .reporting import (
    FINAL_SUMMARY_CONCLUSION_AUDIT_SECTION_IDS,
    SpecialTopicPlan,
)


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SourceKind(StrEnum):
    PROJECT_EVIDENCE = "project_evidence"
    LOCAL_REFERENCE = "local_reference"
    WEB = "web"


SOURCE_PREFIX = {
    SourceKind.PROJECT_EVIDENCE: "E-",
    SourceKind.LOCAL_REFERENCE: "R-",
    SourceKind.WEB: "W-",
}


_NUMBERED_MARKDOWN_HEADING = re.compile(r"^#{1,6}\s+\d+(?:\.\d+)*\.?\s+")


def numbered_markdown_headings(narrative: str) -> tuple[str, ...]:
    """Return every numbered Markdown heading in a report section body."""

    return tuple(
        line.strip()
        for line in narrative.splitlines()
        if _NUMBERED_MARKDOWN_HEADING.match(line.strip())
    )


def strip_numbered_markdown_headings(narrative: str) -> str:
    """Drop numbered Markdown heading lines; keep the remaining section body."""

    if not numbered_markdown_headings(narrative):
        return narrative
    lines = [
        line
        for line in narrative.splitlines()
        if not _NUMBERED_MARKDOWN_HEADING.match(line.strip())
    ]
    return "\n".join(lines).strip()


def extra_numbered_submodule_headings(
    submodule_id: str,
    narrative: str,
) -> tuple[str, ...]:
    """Return numbered Markdown headings outside one fixed taxonomy section."""

    lines = narrative.splitlines()
    first_content = next(
        (index for index, line in enumerate(lines) if line.strip()),
        None,
    )
    unexpected: list[str] = []
    for index, line in enumerate(lines):
        stripped = line.strip()
        if index == first_content and re.match(
            rf"^#{{1,6}}\s+{re.escape(submodule_id)}(?:\.|\s|$)",
            stripped,
        ):
            continue
        if _NUMBERED_MARKDOWN_HEADING.match(stripped):
            unexpected.append(stripped)
    return tuple(unexpected)


class TaskEnvelope(StrictModel):
    task_id: str = Field(min_length=1)
    task_attempt_id: str = Field(
        default_factory=lambda: f"attempt-{uuid4().hex}",
        min_length=1,
        description=(
            "Identity of one workflow dispatch/requeue. Provider retries, tool follow-ups, "
            "and submission corrections retain this value."
        ),
    )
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
    artifact_delivery_modes: dict[
        str, Literal["inline", "reference", "hash_retained"]
    ] = Field(
        default_factory=dict,
        description=(
            "One delivery mode per declared artifact. Inline artifacts are embedded in the "
            "task and cannot be reopened; reference artifacts are readable; hash_retained "
            "artifacts identify immutable prior state whose full finding/response contract "
            "and current content hashes are carried by the inline input; correctness must not "
            "depend on process-local conversation memory."
        ),
    )
    target_submodule_ids: list[str] = Field(default_factory=list)
    input_contract_kind: (
        Literal[
            "module_authoring_input",
            "module_review_input",
            "cross_review_input",
            "cross_owner_input",
            "final_review_input",
            "aggregate_final_review_input",
            "module_revision_input",
            "chief_revision_input",
            "chief_editor_input",
            "chief_chapter_input",
            "aggregate_editor_input",
            "chief_chapter_lane_input",
            "final_chapter_lane_input",
            "workflow_exception_input",
        ]
        | None
    ) = Field(
        default=None,
        description=(
            "Semantic contract for the primary structured input artifact. When present, "
            "input_contract_ref must identify the artifact that validates against it."
        ),
    )
    input_contract_ref: str | None = Field(
        default=None,
        description="Artifact ref containing the structured input named by input_contract_kind.",
    )

    @model_validator(mode="after")
    def targets_use_fixed_taxonomy(self) -> "TaskEnvelope":
        for submodule_id in self.target_submodule_ids:
            definition = resolve_submodule(submodule_id)
            if self.agent_id.startswith("module-"):
                module_id = self.agent_id.removeprefix("module-").removesuffix("-specialist")
                if definition.module_id != module_id:
                    raise ValueError(
                        f"target submodule {submodule_id} does not belong to module {module_id}"
                    )
        if bool(self.input_contract_kind) != bool(self.input_contract_ref):
            raise ValueError("input_contract_kind and input_contract_ref must be provided together")
        if self.input_contract_ref and self.input_contract_ref not in self.input_refs:
            raise ValueError("input_contract_ref must also appear in input_refs")
        declared_refs = {
            *self.input_refs,
            *self.context_summary_refs,
            *([self.prior_result_ref] if self.prior_result_ref else []),
        }
        unexpected_modes = sorted(set(self.artifact_delivery_modes) - declared_refs)
        if unexpected_modes:
            raise ValueError(
                f"artifact delivery modes reference undeclared artifacts: {unexpected_modes}"
            )
        modes = dict(self.artifact_delivery_modes)
        for ref in self.input_refs:
            modes.setdefault(
                ref,
                "inline" if ref == self.input_contract_ref else "reference",
            )
        for ref in self.context_summary_refs:
            modes.setdefault(ref, "reference")
        if self.prior_result_ref:
            modes.setdefault(self.prior_result_ref, "reference")
        if self.input_contract_ref and modes[self.input_contract_ref] != "inline":
            raise ValueError("input contract is embedded and must use inline delivery")
        self.artifact_delivery_modes = modes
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
    origin: Literal["unspecified", "runtime_part_binding"] = Field(
        default="unspecified",
        description="runtime_part_binding denotes whole-part citation bookkeeping, not a separately authored semantic judgment.",
    )
    module_id: Literal["2.1", "2.2", "2.3", "2.4", "2.5"]
    submodule_id: str = Field(min_length=1)
    text: str = Field(min_length=1)
    claim_type: Literal[
        "project_fact", "technical_interpretation", "risk_judgment", "recommendation"
    ]
    source_ids: list[str] = Field(default_factory=list)
    confidence: Annotated[float, Field(ge=0.0, le=1.0)] = 1.0
    footnote_required: bool = True
    unresolved: bool = False

    @model_validator(mode="after")
    def project_fact_uses_evidence(self) -> "ClaimRecord":
        if resolve_submodule(self.submodule_id).module_id != self.module_id:
            raise ValueError(
                f"submodule {self.submodule_id} does not belong to module {self.module_id}"
            )
        if self.claim_type == "project_fact" and not any(
            source_id.startswith("E-") for source_id in self.source_ids
        ):
            raise ValueError("project_fact requires at least one E-* source")
        return self


class RevisionResponse(StrictModel):
    """One author-owned response to an immutable review finding."""

    finding_id: str = Field(
        min_length=1,
        description=(
            "Stable finding identifier copied exactly from the assigned review input. "
            "Do not invent, rename, or omit an assigned finding id."
        ),
    )
    action: Literal["implemented", "disputed", "needs_input"] = Field(
        description=(
            "implemented means the submitted revision addresses the finding; disputed "
            "means the author believes no content change is appropriate and explains why; "
            "needs_input means a concrete external fact or user decision is required."
        )
    )
    summary: str = Field(
        min_length=20,
        description=(
            "Concise author explanation of the actual change, the reason for disagreement, "
            "or the exact missing input. This is not a reviewer closure decision."
        ),
    )
    changed_target_ids: list[str] = Field(
        default_factory=list,
        description=(
            "Fixed submodule or final-report section ids actually changed for this finding. "
            "Use an empty list only for disputed or needs_input responses."
        ),
    )

    @model_validator(mode="after")
    def implemented_responses_name_changed_targets(self) -> "RevisionResponse":
        if self.action == "implemented" and not self.changed_target_ids:
            raise ValueError(
                "implemented revision response requires at least one changed target id"
            )
        if self.action != "implemented" and self.changed_target_ids:
            raise ValueError("only implemented revision responses may declare changed target ids")
        return self


class AssessmentRuleBasis(StrictModel):
    """An author's rule selection, not a runtime certification of that rule."""

    source_id: str = Field(description="Registered R-*, W-* or E-* source containing the rule.")
    locator: str = Field(min_length=1, description="Version and precise clause/section within the source.")
    verification: Literal["verified", "unverified", "superseded", "not_applicable"] = Field(
        description="Author-declared status; verified requires a status source and checked_at."
    )
    status_source_id: str | None = Field(default=None, description="Registered source supporting the version/status check, when available.")
    checked_at: str | None = Field(default=None, description="Actual status-check date, not the report generation date.")
    applicability: str = Field(min_length=1, description="Object, quantity/unit, operating conditions and limits; explicitly identify missing conditions.")


class ObservationAssessment(StrictModel):
    """Compact reasoning handoff authored alongside one section's prose."""

    evidence_ids: list[str] = Field(min_length=1, description="Exact E-* observations judged together; group only when disposition, reasoning and anchors are the same. Each E-* id keeps its own object, location and time.")
    scope: str = Field(default="", description="Only conditions not already in the cited E-* records (operating state, time window, limits); object, location and time are read from those records. Never merge objects merely because their names match.")
    disposition: Literal["concern", "no_concern", "undetermined", "not_applicable"] = Field(description="Author judgment for these observations; source OK/NG alone is not a verified judgment.")
    basis: str = Field(default="", description="Only reasoning the prose at narrative_anchor does not state: missing observation, missing condition, unverified rule, inapplicability, or a quantity/unit comparison. Do not restate the E-* fact or the prose.")
    rules: list[AssessmentRuleBasis] = Field(default_factory=list, description="Rules actually considered, with their applicability/status; [] means no rule was selected, not that none exists.")
    narrative_anchor: str = Field(default="", description="Short exact substring locating this judgment in the submitted prose, such as the object name or measured value as written; the prose carries no E-*/P-* ids. Empty means it is not expressed there.")
    action_anchor: str = Field(default="", description="Short exact substring locating the action or verification step in the same prose; empty means no action is expressed there.")
    no_action_reason: str = Field(default="", description="Reason no action is needed or why action must be deferred; not a substitute for a missing necessary action.")


class PartAssessment(StrictModel):
    """Persisted scope and author records; absence is never inferred as success."""

    expected_evidence_ids: list[str] | None = Field(default=None, description="Runtime-enumerated observations in the frozen section scope; null means the snapshot was unavailable.")
    records: list[ObservationAssessment] | None = Field(default=None, description="Explicit author assessments; null means not supplied (including older saved drafts).")
    rule_source_refs: dict[str, str] = Field(default_factory=dict, description="Runtime-owned complete source-content refs for the selected rules and their status evidence; never model-authored excerpts.")


class ModuleSubmission(StrictModel):
    kind: Literal["module_submission"] = "module_submission"
    module_id: Literal["2.1", "2.2", "2.3", "2.4", "2.5"]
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
            missing = sorted(expected - actual)
            extra = sorted(actual - expected)
            raise ValueError(
                "module submission requires exact fixed submodules; "
                f"missing={missing}; extra={extra}"
            )
        if any(not narrative.strip() for narrative in self.submodule_narratives.values()):
            raise ValueError("submodule narratives cannot be empty")
        for submodule_id, narrative in self.submodule_narratives.items():
            unexpected = extra_numbered_submodule_headings(submodule_id, narrative)
            if unexpected:
                raise ValueError(
                    f"submodule {submodule_id} body contains an extra numbered heading: "
                    f"{unexpected[0]}"
                )
        wrong_claims = [claim.id for claim in self.claims if claim.module_id != self.module_id]
        if wrong_claims:
            raise ValueError(f"claims do not belong to module {self.module_id}: {wrong_claims}")
        claim_sources = {source_id for claim in self.claims for source_id in claim.source_ids}
        undeclared = sorted(claim_sources - set(self.source_ids))
        if undeclared:
            raise ValueError(
                f"module source_ids must include every Claim source; missing={undeclared}"
            )
        claim_by_id = {claim.id: claim for claim in self.claims}
        if len(claim_by_id) != len(self.claims):
            raise ValueError("module claims contain duplicate ids")
        marker_pattern = re.compile(r"\[\[CLAIM:(C-[^\]\s]+)\]\]")
        marker_locations: dict[str, list[str]] = {}
        for submodule_id, narrative in self.submodule_narratives.items():
            for claim_id in marker_pattern.findall(narrative):
                marker_locations.setdefault(claim_id, []).append(submodule_id)
        unknown_markers = sorted(set(marker_locations) - set(claim_by_id))
        if unknown_markers:
            raise ValueError(f"module narratives contain unknown Claim markers: {unknown_markers}")
        for claim in self.claims:
            locations = marker_locations.get(claim.id, [])
            requires_marker = claim.footnote_required and bool(claim.source_ids)
            if requires_marker and locations != [claim.submodule_id]:
                raise ValueError(
                    f"Claim {claim.id} marker must occur exactly once in "
                    f"submodule {claim.submodule_id}; got {locations}"
                )
            if not requires_marker and locations:
                raise ValueError(f"Claim {claim.id} does not require a citation marker")
        return self

    @property
    def markdown(self) -> str:
        """Deterministically render the typed submodule narratives for consumers."""

        return compose_module_markdown(self.module_id, self.submodule_narratives)


TEMPLATE_SKILL_TRANSFER_CATEGORIES = frozenset(
    {
        "analysis_method",
        "synthesis_method",
        "visual_method",
        "quality_check",
    }
)
TEMPLATE_SKILL_EXCLUSION_CATEGORIES = frozenset(
    {
        "domain_knowledge",
        "domain_standard_or_threshold",
        "project_fact_or_number",
        "customer_identity",
        "project_finding_or_risk",
        "project_conclusion_or_recommendation",
        "evidence_or_claim_identifier",
    }
)


class TemplateSkillBoundaryManifest(StrictModel):
    """Typed proof that template guidance was classified before Skill transfer.

    Each allowed method category includes its fact-free worked examples and
    output skeletons.  Those examples are teaching material inside the Skill,
    not a separate output-profile artifact.
    """

    policy_version: Literal[1] = Field(
        default=1,
        description=(
            "Version of the enforced reusable-guidance policy. Allowed methods include "
            "fact-free worked examples and output skeletons inside the Skill."
        ),
    )
    transferred_categories: list[
        Literal[
            "analysis_method",
            "synthesis_method",
            "visual_method",
            "quality_check",
        ]
    ] = Field(
        min_length=4,
        description=(
            "Exact reusable method categories transferred into the Template Skill; each "
            "category may and should carry fact-free positive, negative, or structural examples."
        ),
    )
    excluded_categories: list[
        Literal[
            "domain_knowledge",
            "domain_standard_or_threshold",
            "project_fact_or_number",
            "customer_identity",
            "project_finding_or_risk",
            "project_conclusion_or_recommendation",
            "evidence_or_claim_identifier",
        ]
    ] = Field(
        min_length=7,
        description="Exact non-method categories excluded from every Template Skill file.",
    )
    boundary_statement: str = Field(
        min_length=80,
        max_length=1_500,
        description=(
            "Concise declaration that only reusable method was transferred and every "
            "excluded category must be sourced from Module Skill, Knowledge, or Evidence."
        ),
    )

    @model_validator(mode="after")
    def exact_boundary_categories(self) -> "TemplateSkillBoundaryManifest":
        if (
            set(self.transferred_categories) != TEMPLATE_SKILL_TRANSFER_CATEGORIES
            or len(self.transferred_categories) != len(TEMPLATE_SKILL_TRANSFER_CATEGORIES)
        ):
            raise ValueError(
                "template Skill must transfer exactly the four reusable guidance categories"
            )
        if (
            set(self.excluded_categories) != TEMPLATE_SKILL_EXCLUSION_CATEGORIES
            or len(self.excluded_categories) != len(TEMPLATE_SKILL_EXCLUSION_CATEGORIES)
        ):
            raise ValueError("template Skill must exclude every non-method content category")
        return self


class ModuleReviewCoverage(StrictModel):
    submodule_ids: list[str] = Field(
        min_length=1,
        description=(
            "Every fixed submodule actually reviewed in this pass. Initial review must "
            "cover the assigned module scope; recheck covers changed targets plus regression."
        ),
    )


class ModuleReviewFinding(StrictModel):
    id: str = Field(
        min_length=1,
        description=(
            "Reviewer-created stable finding id. It is immutable after first submission "
            "and is referenced by later author responses and reviewer verdicts."
        ),
    )
    target_submodule_id: str = Field(
        min_length=1,
        description=(
            "Single fixed submodule owned by the audited module where the author must act."
        ),
    )
    category: str = Field(
        min_length=1,
        description=(
            "Short stable defect category such as factual_accuracy, analysis_depth, "
            "action_closure, duplicate_argument, exemplar_structure, or editorial_quality."
        ),
    )
    impact: Literal["blocking", "advisory"] = Field(
        description=(
            "blocking requires correction and recheck for factual, risk, source-support or "
            "required task/interface defects, and for prose that departs from the exemplar "
            "organisation by repeating the argument object by object or by expounding evidence "
            "boundaries. advisory is optional improvement only: retained "
            "without automatic author revision or a resolved verdict in module review v3. "
            "On recheck, every required_finding still requires an explicit verdict."
        )
    )
    observation: str = Field(
        min_length=20,
        description=(
            "Concrete description of what is wrong in the current subject. Quote or locate "
            "the relevant fact, claim, wording, or missing analysis; do not write a generic preference."
        ),
    )
    evidence_refs: list[str] = Field(
        min_length=1,
        description=(
            "Artifact or source ids that let the author and later reviewer reproduce the observation."
        ),
    )
    required_change: str = Field(
        min_length=20,
        description=(
            "Observable content change required from the module author. It must stay within "
            "target_submodule_id and must not prescribe unsupported project facts."
        ),
    )
    reviewer_checks: list[str] = Field(
        min_length=1,
        description=(
            "Semantic checks the same reviewer will perform during recheck before resolving "
            "this finding. These are reviewer judgments, not machine-generated closure."
        ),
    )


class CrossReviewFinding(StrictModel):
    id: str = Field(
        min_length=1,
        description=(
            "Cross-reviewer-created stable finding id. Only the same cross reviewer may "
            "later resolve or reopen it."
        ),
    )
    owner_module_id: Literal["2.1", "2.2", "2.3", "2.4", "2.5"] = Field(
        description=(
            "Single responsibility module that must write the missing or corrected "
            "cross-module relationship into its own content."
        )
    )
    target_submodule_ids: list[str] = Field(
        min_length=1,
        description=(
            "Fixed submodules inside owner_module_id where the relationship must be written."
        ),
    )
    related_module_ids: list[Literal["2.1", "2.2", "2.3", "2.4", "2.5"]] = Field(
        min_length=1,
        description=(
            "Other modules whose facts, risks, dependencies, or verification interfaces "
            "participate in this finding; never include owner_module_id."
        ),
    )
    category: Literal[
        "terminology",
        "facts",
        "risk_levels",
        "dependencies",
        "propagation",
        "joint_verification",
    ] = Field(description="Cross-review dimension that produced the finding.")
    impact: Literal["blocking", "advisory"] = Field(
        description=(
            "blocking requires correction and recheck for factual, risk, source-support or "
            "necessary interface defects. advisory is optional improvement only: retained "
            "for downstream visibility, not automatically revised or marked resolved."
        )
    )
    observation: str = Field(
        min_length=30,
        description=(
            "Concrete interface defect in the current modules, including the connected "
            "objects or premises and why the existing module-local text is insufficient."
        ),
    )
    evidence_refs: list[str] = Field(
        min_length=1,
        description=(
            "Current module, Claim, or source references that reproduce the cross-module defect."
        ),
    )
    required_change: str = Field(
        min_length=30,
        description=(
            "Module-local writeback required from owner_module_id, including mechanism, "
            "effect on its risk or action, dependencies, and joint verification where applicable."
        ),
    )
    reviewer_checks: list[str] = Field(
        min_length=1,
        description=(
            "Semantic checks the same cross reviewer will apply after the module author revises."
        ),
    )
    @model_validator(mode="after")
    def cross_targets_belong_to_owner(self) -> "CrossReviewFinding":
        if self.owner_module_id in self.related_module_ids:
            raise ValueError("cross finding cannot relate the owner module to itself")
        for submodule_id in self.target_submodule_ids:
            if resolve_submodule(submodule_id).module_id != self.owner_module_id:
                raise ValueError(
                    "cross finding target submodule belongs to a different owner module"
                )
        return self


class FinalReviewTargetChange(StrictModel):
    target_section_id: str = Field(
        min_length=1,
        description="One fixed chief-owned Chapter 1, 3, or 4 section to revise.",
    )
    required_change: str = Field(
        min_length=20,
        description="Observable chief-editor change required in this exact section.",
    )
    reviewer_checks: list[str] = Field(
        min_length=1,
        description=("Semantic checks the same final reviewer will apply to this exact section."),
    )

    @model_validator(mode="after")
    def target_is_chief_owned(self) -> "FinalReviewTargetChange":
        if self.target_section_id not in FINAL_AUDIT_SECTION_IDS:
            raise ValueError(
                f"final target change contains invalid section id: {self.target_section_id}"
            )
        return self


class FinalReviewFinding(StrictModel):
    id: str = Field(
        min_length=1,
        description=(
            "Final-reviewer-created stable finding id. It remains immutable across chief-editor revisions."
        ),
    )
    target_section_ids: list[str] = Field(
        min_length=1,
        description=(
            "Fixed final-report sections where the chief editor must act. Use only ids "
            "declared by the final-review input contract."
        ),
    )
    target_changes: list[FinalReviewTargetChange] = Field(
        min_length=1,
        description=(
            "One explicit chief-editor change contract per targeted Chapter 1, 3, or 4 section."
        ),
    )
    category: str = Field(
        min_length=1,
        description=(
            "Stable final-delivery defect category such as retention, synthesis, traceability, "
            "actionability, citation_integrity, or editorial_quality."
        ),
    )
    impact: Literal["blocking", "advisory"] = Field(
        description=(
            "blocking prevents delivery; advisory requires explicit response and reviewer "
            "disposition but does not itself claim that upstream technical facts are wrong."
        )
    )
    observation: str = Field(
        min_length=20,
        description=(
            "Concrete defect introduced or exposed by final editing, located in the current report."
        ),
    )
    evidence_refs: list[str] = Field(
        min_length=1,
        description=(
            "Current edited-report or trusted upstream artifact refs that reproduce the defect."
        ),
    )
    @model_validator(mode="after")
    def final_targets_use_fixed_sections(self) -> "FinalReviewFinding":
        invalid = sorted(set(self.target_section_ids) - set(FINAL_AUDIT_SECTION_IDS))
        if invalid:
            raise ValueError(f"final finding contains invalid section ids: {invalid}")
        change_ids = [change.target_section_id for change in self.target_changes]
        if len(change_ids) != len(set(change_ids)):
            raise ValueError("final finding target changes must use unique section ids")
        if set(change_ids) != set(self.target_section_ids):
            raise ValueError("final finding target_section_ids must exactly match target_changes")
        return self


class ResolutionVerdict(StrictModel):
    finding_id: str = Field(
        min_length=1,
        description=(
            "Stable id copied from a required prior finding. Do not repeat or alter the finding contract."
        ),
    )
    verdict: Literal["resolved", "open", "escalate"] = Field(
        description=(
            "resolved means reviewer_checks are satisfied; open means more author revision "
            "is required; escalate means a genuine disagreement or external decision requires Main."
        )
    )
    reason: str = Field(
        min_length=20,
        description=(
            "Reviewer-owned explanation based on the current subject and the original reviewer_checks."
        ),
    )
    evidence_refs: list[str] = Field(
        default_factory=list,
        description=(
            "Current subject refs and precise evidence used for the verdict. Required for resolved."
        ),
    )

    @model_validator(mode="after")
    def resolved_verdict_has_current_evidence(self) -> "ResolutionVerdict":
        if self.verdict == "resolved" and not self.evidence_refs:
            raise ValueError("resolved verdict requires current evidence refs")
        return self


class CrossSynthesisInput(StrictModel):
    id: str = Field(
        min_length=1,
        description="Stable synthesis input id for chief-editor traceability.",
    )
    related_module_ids: list[Literal["2.1", "2.2", "2.3", "2.4", "2.5"]] = Field(
        min_length=2,
        description="Modules connected by this already-supported synthesis input.",
    )
    cluster_type: str = Field(
        min_length=1,
        description=(
            "Evidence-based label for this supported cross-module relationship; "
            "the workflow does not require a fixed category portfolio."
        ),
    )
    causal_chain: str = Field(
        min_length=30,
        description=(
            "One concise supported relationship, including the common preconditions and ordered links. Do not repeat the same mechanism in separate cause/propagation lists or write report prose."
        ),
    )
    decision_implication: str = Field(
        min_length=20,
        description="Concise decision consequence, including any necessary action dependency or coordinated response already supported by the modules. Chief writes the final explanation.",
    )
    verification_method: str = Field(
        min_length=20,
        description="Joint verification method and observable acceptance conditions in one concise statement; retain required conditions without inventing thresholds.",
    )
    module_statement_refs: list[str] = Field(
        min_length=2,
        description=(
            "Existing module/submodule refs proving that every local link is already "
            "written back; otherwise the reviewer must create a Cross finding."
        ),
    )
    confidence_and_boundary: str = Field(
        min_length=20,
        description="Confidence, missing evidence, and limits on the supported inference.",
    )
    target_report_section_ids: list[Literal["3.1", "3.2"]] = Field(
        min_length=1,
        description="Final synthesis sections that must account for this input.",
    )
    evidence_refs: list[str] = Field(
        min_length=1,
        description=(
            "Reviewed module/source refs supporting the synthesis input, including at "
            "least one registered current-run E-* project-evidence id."
        ),
    )

    @model_validator(mode="before")
    @classmethod
    def consolidate_persisted_relation_details(cls, value):
        """Keep expanded, already-saved relation details readable on same-run resume.

        New Agent schemas contain only the compact fields. Existing artifacts
        are not rewritten; their extra detail is retained in the matching text
        when loaded, rather than silently discarded or regenerated by a model.
        """
        if not isinstance(value, dict):
            return value
        value = dict(value)
        for previous, destination in (
            ("root_causes", "causal_chain"),
            ("propagation_steps", "causal_chain"),
            ("action_dependencies", "decision_implication"),
            ("joint_actions", "decision_implication"),
            ("acceptance_criteria", "verification_method"),
        ):
            if previous not in value:
                continue
            details = value.pop(previous)
            if not isinstance(details, list) or not all(isinstance(item, str) for item in details):
                raise ValueError(f"{previous} must contain text details")
            if not isinstance(value.get(destination), str):
                raise ValueError(f"{destination} is required for saved relation details")
            if details:
                value[destination] += "\n" + previous + ":\n" + "\n".join(details)
        return value

    @model_validator(mode="after")
    def traceable_modules_and_claims(self) -> "CrossSynthesisInput":
        if len(self.related_module_ids) != len(set(self.related_module_ids)):
            raise ValueError("related_module_ids must be unique")
        statement_modules = {
            match.group(1)
            for ref in self.module_statement_refs
            for match in re.finditer(r"(?<!\d)(2\.[1-5])(?:\.\d+)*(?!\d)", ref)
        }
        missing_statements = sorted(set(self.related_module_ids) - statement_modules)
        if missing_statements:
            raise ValueError(
                f"module_statement_refs must cover every related module: {missing_statements}"
            )
        if not any(ref.startswith("E-") for ref in self.evidence_refs):
            raise ValueError("Cross synthesis input requires at least one E-* evidence ref")
        return self


_CROSS_DECISION_MODULE_IDS = ("2.1", "2.2", "2.3", "2.4", "2.5")


class CrossDecisionPack(StrictModel):
    """Typed Cross output admitted to Chief/Final semantic inputs."""

    version: int = Field(default=1, ge=1)
    run_id: str = Field(min_length=1)
    module_ids: list[Literal["2.1", "2.2", "2.3", "2.4", "2.5"]] = Field(
        min_length=5,
        max_length=5,
    )
    cross_review_completion_ref: str = Field(min_length=1)
    synthesis_inputs: list[CrossSynthesisInput] = Field(default_factory=list)
    deferred_advisories: list[CrossReviewFinding] = Field(
        default_factory=list,
        description="Optional unimplemented suggestions, not accepted facts, risks or required corrections.",
    )

    @model_validator(mode="before")
    @classmethod
    def discard_legacy_digest_metadata(cls, value):
        if isinstance(value, dict):
            value = dict(value)
            value.pop("artifact_sha256", None)
            value.pop("pack_sha256", None)
        return value

    @model_validator(mode="after")
    def pack_is_closed(self) -> "CrossDecisionPack":
        if set(self.module_ids) != set(_CROSS_DECISION_MODULE_IDS):
            raise ValueError("Cross decision pack requires exactly modules 2.1 through 2.5")
        if len(self.module_ids) != len(set(self.module_ids)):
            raise ValueError("Cross decision module_ids must be unique")
        if not self.cross_review_completion_ref.startswith(f"Work/runs/{self.run_id}/"):
            raise ValueError("Cross decision artifacts must belong to the current run")
        return self


class ReportObservationLink(StrictModel):
    """Chief-owned placement of existing observations, not a new judgment."""

    evidence_ids: list[str] = Field(min_length=1, description="E-* observations represented by this passage; one passage may retain several separately identified objects.")
    section_id: str = Field(min_length=1, description="Exact final section ID containing the passage.")
    narrative_anchor: str = Field(default="", description="Short exact substring locating the observation/judgment in this final section; empty means not expressed.")
    action_anchor: str = Field(default="", description="Short exact substring locating the action, verification step or explicit justified deferral in this final section; empty means not expressed.")


FINAL_AUDIT_SECTION_IDS = FINAL_SUMMARY_CONCLUSION_AUDIT_SECTION_IDS


class PhotoTranscribedItem(StrictModel):
    """One thing copied from a photo exactly as it is shown."""

    label: str = Field(
        min_length=1,
        max_length=40,
        description="What was copied, e.g. screen reading, nameplate, form column or row.",
    )
    text: str = Field(max_length=200, description="The characters as shown, unchanged.")
    legible: bool = Field(description="False when the characters cannot be read with certainty.")
    after_photo_date: bool = Field(
        default=False,
        description="A dated entry (row/cell of a dated record) later than the photo's own date.",
    )


class PhotoQuantityReading(StrictModel):
    """One declared quantity as the photo shows it."""

    quantity: str = Field(min_length=1, description="The quantity key from quantities.")
    value: float | None = Field(default=None, description="The number shown; null when not legible.")
    unit: str = Field(default="", max_length=20, description="The unit shown, as written.")
    legible: bool = Field(description="False when the number cannot be read with certainty.")


class PhotoReadingSubmission(StrictModel):
    """What one project photo visibly shows, copied without judging it."""

    kind: Literal["photo_reading_submission"] = "photo_reading_submission"
    visible: str = Field(
        min_length=1,
        max_length=300,
        description="Only what is visible in the photo: object, part, condition.",
    )
    transcription: list[PhotoTranscribedItem] = Field(
        default_factory=list,
        max_length=40,
        description=(
            "Screen characters, nameplates and form entries copied as shown; "
            "blank form entries are copied as empty text."
        ),
    )
    photo_date: str | None = Field(
        default=None,
        max_length=40,
        description="Date or time printed on the photo (watermark or screen), as written.",
    )
    readings: list[PhotoQuantityReading] = Field(
        default_factory=list,
        max_length=40,
        description="Each quantity from quantities that the photo shows, read off the photo.",
    )
    needs_review: bool = Field(
        description="True when a person should look at the photo (unclear, unsafe-looking).",
    )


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
    module_narratives: dict[Literal["2.1", "2.2", "2.3", "2.4", "2.5"], str]
    risk_summary: str = Field(min_length=1)
    improvement_action_plan: str = Field(min_length=1)
    special_topic_plan: SpecialTopicPlan | None = Field(
        default=None,
        description="Runtime-owned immutable Chapter 4 headings and requirements from Inputs."
    )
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
        if isinstance(value, dict):
            value = dict(value)
            value.pop("synthesis_dispositions", None)
            value.pop("synthesis_tables", None)
            for field in (
                "assessment_background",
                "findings_overview",
                "regional_executive_summary",
                "risk_summary",
                "improvement_action_plan",
            ):
                body = value.get(field)
                if isinstance(body, str):
                    value[field] = strip_numbered_markdown_headings(body)
            # Chapter 4 keeps the numbered headings required by its Inputs plan.
        return value

    @model_validator(mode="after")
    def complete_modules(self) -> "EditedReportSubmission":
        if set(self.module_narratives) != {"2.1", "2.2", "2.3", "2.4", "2.5"}:
            raise ValueError("edited report requires exactly modules 2.1-2.5")
        body_fields = (
            "assessment_background",
            "findings_overview",
            "regional_executive_summary",
            "risk_summary",
            "improvement_action_plan",
        )
        for field in body_fields:
            value = getattr(self, field)
            if numbered_markdown_headings(value):
                raise ValueError(
                    f"{field} must contain section body only, without numbered headings"
                )
        if (self.special_topic_plan is None) != (self.special_topic_analysis is None):
            raise ValueError(
                "special_topic_plan and special_topic_analysis must either both be present "
                "or both be absent"
            )
        if self.special_topic_plan is not None and self.special_topic_analysis is not None:
            self.special_topic_plan.validate_analysis(self.special_topic_analysis)
        return self


class TextArtifactRef(StrictModel):
    """Task-scoped text parts materialized before domain validation."""

    artifact_refs: list[str] = Field(min_length=1)
    separator: str = Field(default="\n\n", max_length=20)


class ModuleSubmissionInput(StrictModel):
    """Small author-facing commit; runtime owns prose paths and Claim ids."""

    kind: Literal["module_submission"] = "module_submission"
    module_id: Literal["2.1", "2.2", "2.3", "2.4", "2.5"]
    unresolved_questions: list[str]
    revision: int = Field(ge=0)
    revision_responses: list[RevisionResponse] = Field(default_factory=list)


class ModuleRevisionSubmissionInput(StrictModel):
    """Small revision commit; changed prose and evidence live in result parts."""

    kind: Literal["module_revision_submission"] = "module_revision_submission"
    module_id: Literal["2.1", "2.2", "2.3", "2.4", "2.5"]
    base_revision: int = Field(ge=0)
    revision: int = Field(ge=1)
    unresolved_questions: list[str] = Field(default_factory=list)
    revision_responses: list[RevisionResponse] = Field(default_factory=list)


class ChiefRevisionSubmissionInput(StrictModel):
    """Small chief revision commit; changed prose lives in result parts."""

    kind: Literal["chief_revision_submission"] = "chief_revision_submission"
    base_subject_ref: str = Field(min_length=1)
    revision: int = Field(ge=1)
    revision_responses: list[RevisionResponse] = Field(min_length=1)


class SkillEvolutionSubmission(StrictModel):
    kind: Literal["skill_evolution_submission"] = "skill_evolution_submission"
    scope: Literal["product"] = "product"
    action: Literal[
        "feedback_recorded", "candidate_created", "evaluated", "published", "rolled_back"
    ]
    skill_id: str = Field(min_length=1)
    artifact_ids: list[str] = Field(min_length=1)
    summary: str = Field(min_length=1)


Submission = Annotated[
    ModuleSubmission
    | PhotoReadingSubmission
    | EditedReportSubmission
    | SkillEvolutionSubmission,
    Field(discriminator="kind"),
]


SUBMISSION_INPUT_TYPES: dict[str, type[BaseModel]] = {
    "module_submission": ModuleSubmissionInput,
    "module_revision_submission": ModuleRevisionSubmissionInput,
    "chief_revision_submission": ChiefRevisionSubmissionInput,
    "photo_reading_submission": PhotoReadingSubmission,
    "skill_evolution_submission": SkillEvolutionSubmission,
}


class CitationEntry(StrictModel):
    marker: int = Field(ge=1)
    claim_id: str
    source_ids: list[str] = Field(min_length=1)


class CitationPlan(StrictModel):
    entries: list[CitationEntry]
    evidence_index_markdown: str
