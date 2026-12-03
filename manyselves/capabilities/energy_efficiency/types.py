"""What the program steps of the energy-efficiency entries hand each other, and what the diagnosis's model reads and submits.

The domain functions still return dictionaries with a ``run_id``; these
types name the fields the flow reads and keep the rest as they are
(``extra="allow"``), so what reaches the model is exactly what it was.  A
result is kept as the JSON its type dumps: declared fields first, then the
others in their order.  So each type declares its fields in the order the
domain function writes them, up to the last one it names, and gives none a
default: the stored dictionary is the one the function returned.  The
requests the candidates' and the formal report's model reads, and what it
submits, keep their YAML contracts (``LegacySchema``) until they move too;
the contract ids below are the ones the YAML had.  The diagnosis's are
Python types (2026-12-03): its forms (``domain.diagnosis_forms``) and the
requests below, under the same contract ids.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict

from manyselves.packkit import LegacySchema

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
from .domain.requests import AssumptionCorrection, AssumptionDraft
from .domain.requests import CandidatesRequest as _CandidatesRequest
from .domain.requests import ItemsAttempt as _ItemsAttempt
from .domain.requests import JudgmentAttempt as _JudgmentAttempt
from .domain.requests import LookAttempt as _LookAttempt
from .domain.requests import ReportRequest as _ReportRequest
from .domain.requests import ResidualAttempt as _ResidualAttempt
from .domain.requests import SettledResult as _SettledResult
from .domain.submissions import AttentionSubmission

# What both entrypoints deliver; still a YAML contract.
Summary = LegacySchema("energy-diagnosis-summary")


class DiagnosisRequest(_DiagnosisRequest):
    """Start a diagnosis on a finished energy-candidates run."""

    __contract__ = "energy-diagnosis-request"


class DiagnosisReportRequest(_DiagnosisReportRequest):
    """Assemble the formal report from what a person chose on a diagnosis's choice book."""

    __contract__ = "energy-diagnosis-report-request"


class _Result(BaseModel):
    model_config = ConfigDict(extra="allow")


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
    """The registered assumptions, and the plan's request standing on them."""

    __contract__ = "diagnosis-register-set"
    run_id: str
    plan_request: dict[str, Any]


class QuestionSet(_Result):
    """The plan's questions, each a request to investigate."""

    __contract__ = "diagnosis-question-set"
    run_id: str
    questions: list[QuestionBrief]


class KeptFinding(_Result):
    """A question's finding as kept, with its receipts."""

    __contract__ = "diagnosis-found"
    key: str
    finding: dict[str, Any]


class WriteSet(_Result):
    """The writer's request."""

    __contract__ = "diagnosis-write-set"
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


class FixSet(_Result):
    """The fixes the checks and the reader asked for."""

    __contract__ = "diagnosis-fix-set"
    run_id: str
    review: dict[str, Any]
    review_error: dict[str, Any]
    objections: list[dict[str, Any]]
    requests: list[dict[str, Any]]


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
# hand in is the domain's forms (``Manifest``, ``AssumptionDraft``, ``AssumptionCorrection``, ``AttentionSubmission``).
SiteManifest = Manifest


class SurveyBrief(_Result):
    """What the program saw in each file of a folder without a manifest."""

    __contract__ = "survey-brief"
    key: str


class CaliberBrief(_Result):
    """The meters, the production columns and the program's measured facts, for drafting what the data measures."""

    __contract__ = "caliber-brief"
    key: str


class AttentionBrief(_Result):
    """Every event card of the run as the program digests it, for the first-look page."""

    __contract__ = "attention-brief"
    key: str


# What the model reads and submits: the YAML contracts, word for word.
JudgeBrief = LegacySchema("judge-brief")
JudgePlan = LegacySchema("judge-plan")
CardRequest = LegacySchema("card-request")
JudgmentSubmission = LegacySchema("judgment-submission")
JudgmentFixRequest = LegacySchema("judgment-fix-request")
LookBrief = LegacySchema("look-brief")
LookPlan = LegacySchema("look-plan")
LookFixRequest = LegacySchema("look-fix-request")
ItemsRequest = LegacySchema("look-items-request")
ItemsSubmission = LegacySchema("look-items")
ItemsFixRequest = LegacySchema("look-items-fix-request")
ResidualBrief = LegacySchema("residual-brief")
ResidualSubmission = LegacySchema("residual-submission")
ResidualFixRequest = LegacySchema("residual-fix-request")
# The program's checks: still the YAML contract, which the unused check-judgment Tool also names (E7).
CheckResult = LegacySchema("check-result")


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


class JudgmentAttempt(_JudgmentAttempt):
    """One correction round of an event's cards: the cards merged into the first answer, and their check."""

    __contract__ = "judgment-attempt"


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


class LookAttempt(_LookAttempt):
    """One correction round of a system's plan: the plan and its check."""

    __contract__ = "look-attempt"


class ItemsAttempt(_ItemsAttempt):
    """One correction round of a few items: the items and their check."""

    __contract__ = "items-attempt"


class ResidualAttempt(_ResidualAttempt):
    """One correction round of a residual answer: the answer and its check."""

    __contract__ = "residual-attempt"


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
    "JudgmentAttempt",
    "JudgmentFixRequest",
    "JudgmentSubmission",
    "KeptFinding",
    "LookAttempt",
    "LookBrief",
    "LookFixRequest",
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
    "ResidualAttempt",
    "ResidualBrief",
    "ResidualFixRequest",
    "ResidualSet",
    "ResidualSubmission",
    "ReviewRequest",
    "RewriteRequest",
    "Rewritten",
    "SectionRewrite",
    "SelectionResult",
    "SettledResult",
    "SiteManifest",
    "StepSummary",
    "Summary",
    "SurveyBrief",
    "SurveySet",
    "ToolReceipt",
    "WriteRequest",
    "WriteSet",
]
