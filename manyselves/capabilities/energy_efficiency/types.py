"""What the diagnosis's and its report's program steps hand each other (migration phase M).

The domain functions still return dictionaries with a ``run_id``; these
types name the fields the flow reads and keep the rest as they are
(``extra="allow"``), so what reaches the model is exactly what it was.  A
result is kept as the JSON its type dumps: declared fields first, then the
others in their order.  So each type declares its fields in the order the
domain function writes them, up to the last one it names, and gives none a
default: the stored dictionary is the one the function returned.  The
requests the model reads, and what it submits, keep their YAML contracts
(``LegacySchema``); the contract ids below are the ones the YAML had.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict

from manyselves.packkit import LegacySchema

from .domain.diagnosis_forms import DiagnosisReportRequest as _DiagnosisReportRequest
from .domain.diagnosis_forms import DiagnosisRequest as _DiagnosisRequest

# What the model reads and submits: the YAML contracts, word for word.
BaseRequest = LegacySchema("diagnosis-base")
Noted = LegacySchema("diagnosis-noted")
RegisterDraft = LegacySchema("diagnosis-register-draft")
Plan = LegacySchema("diagnosis-plan")
Question = LegacySchema("diagnosis-question")
Finding = LegacySchema("diagnosis-finding")
ReviseRequest = LegacySchema("diagnosis-revise-request")
FindingPatch = LegacySchema("diagnosis-finding-patch")
WriteRequest = LegacySchema("diagnosis-write-request")
Report = LegacySchema("diagnosis-report")
ReviewRequest = LegacySchema("diagnosis-review-request")
Review = LegacySchema("diagnosis-review")
FixRequest = LegacySchema("diagnosis-fix-request")
Patch = LegacySchema("diagnosis-patch")
RewriteRequest = LegacySchema("diagnosis-rewrite-request")
SectionRewrite = LegacySchema("diagnosis-section-rewrite")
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
    questions: list[dict[str, Any]]


class FindingCheck(_Result):
    """What the program found wrong with a finding, as revision requests."""

    __contract__ = "diagnosis-finding-check"
    key: str
    ok: bool
    issues: list[str]
    requests: list[dict[str, Any]]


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


class RewriteCheck(_Result):
    """What the program cannot read back in a section written again, as one correction request."""

    __contract__ = "diagnosis-rewrite-check"
    key: str
    ok: bool
    issues: list[str]
    requests: list[dict[str, Any]]


class Rewritten(_Result):
    """One section as it was handed in last."""

    __contract__ = "diagnosis-rewritten"
    key: str
    rewrite: dict[str, Any]


__all__ = [
    "BaseRequest", "BaseSet", "ChoiceSet", "DiagnosisCheck", "DiagnosisReportRequest", "DiagnosisRequest", "Finding",
    "FindingCheck", "FindingPatch", "FixRequest", "FixSet", "KeptFinding", "Noted", "Patch", "Plan", "Question",
    "QuestionSet", "RegisterDraft", "RegisterSet", "Report", "ReviewRequest", "Review", "ReviseRequest",
    "RewriteCheck", "RewriteRequest", "Rewritten", "SectionRewrite", "Summary", "WriteRequest", "WriteSet",
]
