from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from .domain.diagnosis_forms import (
    AssumptionsAndPlan,
    BaseNoted,
    DiagnosisPatch,
    DiagnosisPlan,
    DiagnosisReport,
    DiagnosisReview,
    DiagnosisSynthesis,
    Finding,
    FindingPatch,
    RegisterDraft,
    SectionDraft,
    SectionRewrite,
)
from .domain.diagnosis_forms import DiagnosisReportRequest as _DiagnosisReportRequest
from .domain.diagnosis_forms import DiagnosisRequest as _DiagnosisRequest
from .domain.inputs import Manifest
from .domain.requests import AssumptionCorrection, AssumptionDraft
from .domain.requests import CandidatesRequest as _CandidatesRequest


class DiagnosisRequest(_DiagnosisRequest):
    """Start a diagnosis on a finished energy-candidates run."""

    __contract__ = "energy-diagnosis-request"


class DiagnosisReportRequest(_DiagnosisReportRequest):
    """Assemble the formal report from what a person chose on a diagnosis's choice book."""

    __contract__ = "energy-diagnosis-report-request"


class _Result(BaseModel):
    model_config = ConfigDict(extra="allow")


class Site(BaseModel):
    """One run's site data: its frozen inputs and normalized data, kept by content.

    ``files`` maps each file's path in the run (``energy-inputs/...``,
    ``energy/...``) to its content in the Run's store; a Tool or a step
    reads them as a folder (``ctx.folder``).
    """

    run_id: str
    files: dict[str, str]


class Summary(_Result):
    """The printed diagnosis and its counts: what both diagnosis entrypoints deliver."""

    __contract__ = "energy-diagnosis-summary"
    run_id: str
    counts: dict[str, Any]
    files: list[str]
    output_artifacts: list[dict[str, Any]]


class QuestionBrief(_Result):
    """One business question to investigate, with the tool calls it may make."""

    __contract__ = "diagnosis-question"
    key: str
    question: dict[str, Any]
    tool_calls: int
    context: dict[str, Any] = Field(default_factory=dict)


class RewriteRequest(_Result):
    """One section of a diagnosis to be written again under what a person chose."""

    __contract__ = "diagnosis-rewrite-request"
    key: str


class ToolReceipt(_Result):
    """What a read-only Tool call answers: its receipt (R1, R2…), whether it ran, the result and where its numbers come from."""

    __contract__ = "energy-probe-receipt"


class BaseSet(_Result):
    """The base read and how this diagnosis goes on."""

    __contract__ = "diagnosis-base-set"
    run_id: str
    mode: Literal["direct", "questions"]
    register_from: Literal["model", "person"]
    request: dict[str, Any]
    assume_request: dict[str, Any]


class RegisterSet(_Result):
    """The plan's request standing on the registered assumptions, and the register as the steps after read it (published as ``diagnosis-register``)."""

    __contract__ = "diagnosis-register-set"
    run_id: str
    plan_request: dict[str, Any]
    counts: dict[str, Any]
    kept: dict[str, Any]


class QuestionSet(_Result):
    """The plan's questions, each a request to investigate (published as ``diagnosis-plan``)."""

    __contract__ = "diagnosis-question-set"
    run_id: str
    questions: list[QuestionBrief]


class WriteSet(_Result):
    """The writer's request, and the findings as the checks read them (published as ``diagnosis-findings``)."""

    __contract__ = "diagnosis-write-set"
    run_id: str
    request: dict[str, Any]
    kept: dict[str, Any]
    sharded: bool = False
    section_requests: list[dict[str, Any]] = Field(default_factory=list)


class DiagnosisCheck(_Result):
    """The numbers read back from the draft, and the reader's requests."""

    __contract__ = "diagnosis-check"
    run_id: str
    ok: bool
    issues: list[dict[str, Any]]
    hints: list[dict[str, Any]]
    claims: list[dict[str, Any]]
    review_requests: list[dict[str, Any]]
    sharded: bool = False


class FixSet(_Result):
    """The fixes the checks and the reader asked for."""

    __contract__ = "diagnosis-fix-set"
    run_id: str
    review: dict[str, Any]
    review_error: dict[str, Any]
    objections: list[dict[str, Any]]
    requests: list[dict[str, Any]]
    reader_receipts: dict[str, Any]
    sharded: bool = False


class Rewritten(_Result):
    """One section as it was handed in last."""

    __contract__ = "diagnosis-rewritten"
    key: str
    rewrite: dict[str, Any]


# energy-candidates ---------------------------------------------------------------------
# What the drafters read (2026-12-03: Python types under the YAML's contract ids); what they hand in is the domain's
# forms (``Manifest``, ``AssumptionDraft``, ``AssumptionCorrection``).
SiteManifest = Manifest


class CandidatesRequest(_CandidatesRequest):
    """Find the loss items in one site's meter data."""

    __contract__ = "energy-candidates-request"


class RecordSummary(_Result):
    """The run record (运行记录) of one candidates run, in counts, and the files it was written to."""

    __contract__ = "candidate-record-summary"
    run_id: str
    site: Any
    period: Any
    counts: dict[str, Any]
    files: list[str]
    output_artifacts: list[dict[str, Any]]


__all__ = [
    "AssumptionCorrection",
    "AssumptionDraft",
    "AssumptionsAndPlan",
    "BaseNoted",
    "BaseSet",
    "CandidatesRequest",
    "DiagnosisCheck",
    "DiagnosisPatch",
    "DiagnosisPlan",
    "DiagnosisReport",
    "DiagnosisReportRequest",
    "DiagnosisRequest",
    "DiagnosisReview",
    "DiagnosisSynthesis",
    "Finding",
    "FindingPatch",
    "FixSet",
    "QuestionBrief",
    "QuestionSet",
    "RegisterDraft",
    "RegisterSet",
    "RecordSummary",
    "RewriteRequest",
    "Rewritten",
    "SectionRewrite",
    "SectionDraft",
    "Site",
    "SiteManifest",
    "Summary",
    "ToolReceipt",
    "WriteSet",
]
