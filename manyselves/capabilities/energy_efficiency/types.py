"""What the program steps of the energy-efficiency entries hand each other, and what the diagnosis's model reads and submits.

The domain functions still return dictionaries with a ``run_id``; these
types name the fields the flow reads and keep the rest as they are
(``extra="allow"``), so what reaches the model is exactly what it was.  A
result is kept as the JSON its type dumps: declared fields first, then the
others in their order.  So each type declares its fields in the order the
domain function writes them, up to the last one it names, and gives none a
default: the stored dictionary is the one the function returned.  What the
model reads and submits is Python types (2026-12-03) under the contract ids
the YAML had: the domain's forms (``domain.diagnosis_forms``,
``domain.submissions``, ``domain.requests``) and the requests below.
"""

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
    Finding,
    FindingPatch,
    RegisterDraft,
    SectionRewrite,
)
from .domain.diagnosis_forms import DiagnosisReportRequest as _DiagnosisReportRequest
from .domain.diagnosis_forms import DiagnosisRequest as _DiagnosisRequest
from .domain.inputs import Manifest
from .domain.requests import (
    AssumptionCorrection,
    AssumptionDraft,
    CardRequest,
    ItemsFixRequest,
    ItemsRequest,
)
from .domain.requests import CandidatesRequest as _CandidatesRequest
from .domain.requests import ItemsAttempt as _ItemsAttempt
from .domain.requests import ReportRequest as _ReportRequest
from .domain.requests import SettledResult as _SettledResult
from .domain.submissions import (
    AttentionSubmission,
    ItemsSubmission,
    JudgePlan,
    JudgmentSubmission,
    LookPlan,
    ResidualSubmission,
)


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
    tool_calls: int


class RewriteRequest(_Result):
    """One section of a diagnosis to be written again under what a person chose."""

    __contract__ = "diagnosis-rewrite-request"
    key: str


class DiagnosisFixRequest(_Result):
    """What the program cannot read back and what the reader does not accept, for the writer to fix once."""

    __contract__ = "diagnosis-fix-request"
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


class DiagnosisCheck(_Result):
    """The numbers read back from the draft, and the reader's requests."""

    __contract__ = "diagnosis-check"
    run_id: str
    ok: bool
    issues: list[dict[str, Any]]
    hints: list[dict[str, Any]]
    claims: list[dict[str, Any]]
    review_requests: list[dict[str, Any]]


class FixSet(_Result):
    """The fixes the checks and the reader asked for."""

    __contract__ = "diagnosis-fix-set"
    run_id: str
    review: dict[str, Any]
    review_error: dict[str, Any]
    objections: list[dict[str, Any]]
    requests: list[dict[str, Any]]
    reader_receipts: dict[str, Any]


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
# What the drafters and the first-look page read (2026-12-03: Python types under the YAML's contract ids); what they
# hand in is the domain's forms (``Manifest``, ``AssumptionDraft``, ``AssumptionCorrection``, ``AttentionSubmission``;
# for the looks ``LookPlan``, ``ItemsSubmission``, ``ResidualSubmission``, and the items' requests ``ItemsRequest`` and
# ``ItemsFixRequest``, which the program writes whole).
SiteManifest = Manifest


class SurveyBrief(_Result):
    """What the program saw in each file of a folder without a manifest."""

    __contract__ = "survey-brief"
    key: str


class CaliberBrief(_Result):
    """The meters, the production columns and the program's measured facts, for drafting what the data measures."""

    __contract__ = "caliber-brief"
    key: str


class LookBrief(_Result):
    """One system's meters, its feature records, all its program differences and what to answer, for the analyst's look."""

    __contract__ = "look-brief"
    key: str


class ResidualBrief(_Result):
    """The largest excess no item explains, for one residual round."""

    __contract__ = "residual-brief"
    key: str


class AttentionBrief(_Result):
    """Every event card of the run as the program digests it, for the first-look page."""

    __contract__ = "attention-brief"
    key: str


class JudgeBrief(_Result):
    """One segment of a mechanism family: what every segment shares, the family side by side, its events and their rows."""

    __contract__ = "judge-brief"
    key: str


# The program's checks of an answer that are still program steps (a few items against their plan).
class CheckResult(_Result):
    """Problems the program found in a submission against the run's data (``issues``), and its notes beside them."""

    __contract__ = "check-result"
    ok: bool
    issues: list[dict[str, Any]]
    hints: list[dict[str, Any]] = Field(default_factory=list, description="The program's own notes; shown, never sent back")
    fix: dict[str, Any] = Field(default_factory=dict, description="What the correction round is sent: the issues, and the notes when there are issues")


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


class LookSet(_Result):
    """The lenses' differences, one brief per system."""

    __contract__ = "look-set"
    run_id: str
    summary: dict[str, Any]
    briefs: list[dict[str, Any]]


class JudgeSet(_Result):
    """One brief per segment of a mechanism family."""

    __contract__ = "judge-set"
    run_id: str
    briefs: list[dict[str, Any]]


class AttentionSet(_Result):
    """Every event card, one brief for what a person should look at first (none without cards)."""

    __contract__ = "attention-set"
    run_id: str
    briefs: list[dict[str, Any]]


class RegisterSummary(_Result):
    """The workbook (台账) of one run and the files it was written to."""

    __contract__ = "candidate-register-summary"
    run_id: str
    site: Any
    period: Any
    counts: dict[str, Any]
    files: list[str]
    output_artifacts: list[dict[str, Any]]


# S5, judging.
class CardSet(_Result):
    """One card request per event of a segment, in the brief's order."""

    __contract__ = "card-set"
    requests: list[dict[str, Any]]


class AttentionResult(_Result):
    """The entries kept (naming cards of this run) and the ones not taken, with why."""

    __contract__ = "attention-result"
    key: str
    entries: list[dict[str, Any]]
    refused: list[dict[str, Any]]


# S2 and S4, the looks and the residual rounds.
class SettledResult(_SettledResult):
    """The answer kept for one brief, its last check and notes."""

    __contract__ = "settled-result"


class ItemsAttempt(_ItemsAttempt):
    """One correction round of a few items: the items and their check."""

    __contract__ = "items-attempt"


class ItemSet(_Result):
    """One request per few items of a look's plan, the same family together, in the plan's order."""

    __contract__ = "item-set"
    requests: list[dict[str, Any]]


class LooksApplied(_Result):
    """The register after the systems' items were computed, and the residual rounds still allowed."""

    __contract__ = "looks-applied"
    run_id: str
    summary: dict[str, Any]
    rounds: list[dict[str, Any]]


class ResidualSet(_Result):
    """The brief of one residual round, or none when the rounds stopped or nothing is left."""

    __contract__ = "residual-set"
    run_id: str
    round: int
    briefs: list[dict[str, Any]]


class ApplySummary(_Result):
    """What a residual round added, and whether the rounds stop."""

    __contract__ = "apply-summary"
    run_id: str
    round: int
    ran: bool



# energy-report ---------------------------------------------------------------------------
class ReportRequest(_ReportRequest):
    """Assemble the report from the items a person marked or a person-written rule selected on a candidates run."""

    __contract__ = "energy-report-request"


class SelectionResult(_Result):
    """The decision on every event card and who made it (a person's mark, or a person's rule that may take the model's suggestion)."""

    __contract__ = "selection-result"
    source_run_id: str
    decisions: list[dict[str, Any]]
    counts: dict[str, Any]


class ReportSummary(_Result):
    """The report of the selected items and the files it was written to."""

    __contract__ = "energy-report-summary"
    run_id: str
    source_run_id: str
    counts: dict[str, Any]
    files: list[str]
    output_artifacts: list[dict[str, Any]]


__all__ = [
    "ApplySummary",
    "AssumptionCorrection",
    "AssumptionDraft",
    "AssumptionSummary",
    "AttentionBrief",
    "AttentionResult",
    "AttentionSet",
    "AttentionSubmission",
    "BaseNoted",
    "BaseRequest",
    "BaseSet",
    "CaliberBrief",
    "CaliberSet",
    "CandidatesRequest",
    "CardRequest",
    "CardSet",
    "CheckResult",
    "ChoiceSet",
    "DiagnosisCheck",
    "DiagnosisFixRequest",
    "DiagnosisPatch",
    "DiagnosisPlan",
    "DiagnosisReport",
    "DiagnosisReportRequest",
    "DiagnosisRequest",
    "DiagnosisReview",
    "Finding",
    "FindingPatch",
    "FixSet",
    "ItemSet",
    "ItemsAttempt",
    "ItemsFixRequest",
    "ItemsRequest",
    "ItemsSubmission",
    "JudgeBrief",
    "JudgePlan",
    "JudgeSet",
    "JudgmentSubmission",
    "KeptFinding",
    "LookBrief",
    "LookPlan",
    "LookSet",
    "LooksApplied",
    "ManifestCheck",
    "QuestionBrief",
    "QuestionSet",
    "RegisterDraft",
    "RegisterSet",
    "RegisterSummary",
    "ReportRequest",
    "ReportSummary",
    "ResidualBrief",
    "ResidualSet",
    "ResidualSubmission",
    "ReviewRequest",
    "RewriteRequest",
    "Rewritten",
    "SectionRewrite",
    "SelectionResult",
    "SettledResult",
    "Site",
    "SiteManifest",
    "StepSummary",
    "Summary",
    "SurveyBrief",
    "SurveySet",
    "ToolReceipt",
    "WriteRequest",
    "WriteSet",
]
