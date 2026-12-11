from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from manyselves.packkit import Stored

from .domain.diagnosis_forms import (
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


class Site(Stored):
    """One run's site data: its frozen inputs and normalized data, kept by content.

    ``files`` maps each file's path in the run (``energy-inputs/...``,
    ``energy/...``) to its content in the Run's store; a Tool or a step
    reads them as a folder (``ctx.folder``).  What reads the site
    (``reads=("site",)``) is answered from what was kept, so it changes
    when the data does, and only then.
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


# What the diagnosis's model reads.  The program writes each request whole; the
# fields named here come first in it, in the order it writes them, so the model
# reads the request as it was written.
class BaseRequest(_Result):
    """The base to read, or what to draft or plan on it (the base itself was read once, before)."""

    __contract__ = "diagnosis-base"
    key: str


class QuestionBrief(_Result):
    """One business question to investigate, with the tool calls it may make."""

    __contract__ = "diagnosis-question"
    key: str
    question: dict[str, Any]
    tool_calls: int


class WriteRequest(_Result):
    """What the writer writes the whole diagnosis from."""

    __contract__ = "diagnosis-write-request"
    key: str
    kind: str


class ReviewRequest(_Result):
    """The statements of the draft that change a decision, for a reader who did not see them written."""

    __contract__ = "diagnosis-review-request"
    key: str
    context: dict[str, Any] = Field(default_factory=dict)
    tool_calls: int


class RewriteRequest(_Result):
    """One section of a diagnosis to be written again under what a person chose."""

    __contract__ = "diagnosis-rewrite-request"
    key: str


class DiagnosisFixRequest(_Result):
    """What the program cannot read back and what the reader does not accept, for the writer to fix once."""

    __contract__ = "diagnosis-fix-request"
    key: str
    context: dict[str, Any] = Field(default_factory=dict)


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


class KeptFinding(_Result):
    """A question's finding as kept, with its receipts."""

    __contract__ = "diagnosis-found"
    key: str
    finding: dict[str, Any]


class WriteSet(_Result):
    """The writer's request, and the findings as the checks read them (published as ``diagnosis-findings``)."""

    __contract__ = "diagnosis-write-set"
    run_id: str
    request: dict[str, Any]
    kept: dict[str, Any]
    sharded: bool = False
    section_requests: list[dict[str, Any]] = Field(default_factory=list)


class SectionWriteRequest(_Result):
    __contract__ = "diagnosis-section-write-request"
    key: str
    context: dict[str, Any] = Field(default_factory=dict)


class SynthesisRequest(_Result):
    __contract__ = "diagnosis-synthesis-request"
    key: str
    context: dict[str, Any] = Field(default_factory=dict)


class SynthesisSet(_Result):
    __contract__ = "diagnosis-synthesis-set"
    run_id: str
    request: dict[str, Any]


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


class ChoiceSet(_Result):
    """The person's decisions counted, and the sections to be written again."""

    __contract__ = "diagnosis-choice-set"
    run_id: str
    counts: dict[str, Any]
    requests: list[dict[str, Any]]


class Rewritten(_Result):
    """One section as it was handed in last."""

    __contract__ = "diagnosis-rewritten"
    key: str
    rewrite: dict[str, Any]


# energy-candidates ---------------------------------------------------------------------
# What the drafters read (2026-12-03: Python types under the YAML's contract ids); what they hand in is the domain's
# forms (``Manifest``, ``AssumptionDraft``, ``AssumptionCorrection``).
SiteManifest = Manifest


class SurveyBrief(_Result):
    """What the program saw in each file of a folder without a manifest."""

    __contract__ = "survey-brief"
    key: str


class CaliberBrief(_Result):
    """The meters, the production columns and the program's measured facts, for drafting what the data measures."""

    __contract__ = "caliber-brief"
    key: str


class CandidatesRequest(_CandidatesRequest):
    """Find the loss items in one site's meter data."""

    __contract__ = "energy-candidates-request"


class StepSummary(_Result):
    """What a program step did, for the run record."""

    __contract__ = "energy-step-summary"
    run_id: str


class SurveySet(_Result):
    """The folder's survey for the manifest drafter; no brief when the folder has a manifest."""

    __contract__ = "survey-set"
    run_id: str
    briefs: list[dict[str, Any]]


class ManifestCheck(_Result):
    """Whether the folder reads with a drafted manifest, and what does not."""

    __contract__ = "manifest-check"
    run_id: str
    ok: bool


class CaliberSet(_Result):
    """The data's measured behaviour, one brief for the caliber drafter."""

    __contract__ = "caliber-set"
    run_id: str
    briefs: list[dict[str, Any]]


class AssumptionSummary(_Result):
    """How many inferences and attributes were numbered."""

    __contract__ = "assumption-summary"
    run_id: str


class LensSummary(_Result):
    """What the lenses found, in sums."""

    __contract__ = "lens-summary"
    run_id: str
    summary: dict[str, Any]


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
    "AssumptionSummary",
    "BaseNoted",
    "BaseRequest",
    "BaseSet",
    "CaliberBrief",
    "CaliberSet",
    "CandidatesRequest",
    "ChoiceSet",
    "DiagnosisCheck",
    "DiagnosisFixRequest",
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
    "KeptFinding",
    "LensSummary",
    "ManifestCheck",
    "QuestionBrief",
    "QuestionSet",
    "RegisterDraft",
    "RegisterSet",
    "RecordSummary",
    "ReviewRequest",
    "RewriteRequest",
    "Rewritten",
    "SectionRewrite",
    "SectionDraft",
    "Site",
    "SiteManifest",
    "StepSummary",
    "Summary",
    "SurveyBrief",
    "SurveySet",
    "ToolReceipt",
    "WriteRequest",
    "WriteSet",
    "SectionWriteRequest",
    "SynthesisRequest",
    "SynthesisSet",
]
