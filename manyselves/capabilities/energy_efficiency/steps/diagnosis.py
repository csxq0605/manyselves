"""The diagnosis's program steps: the existing domain functions, through the existing adapters (migration phase M).

Each step builds the request its YAML Tool took and calls the same
implementation, so the domain code, the files it writes and the results
it returns stay as they were.  The implementations are bound once per
workspace and shared with the Tools the model calls (``tools``), so the
steps read the receipts of the same desk.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Any

from manyselves.packkit import Keyed, StepContext, step

from ..adapters.runtime import tool_implementations
from ..types import (
    BaseSet,
    DiagnosisCheck,
    DiagnosisRequest,
    Finding,
    FindingCheck,
    FindingPatch,
    FixSet,
    KeptFinding,
    Patch,
    Plan,
    QuestionSet,
    RegisterDraft,
    RegisterSet,
    Report,
    Review,
    Summary,
    WriteSet,
)


@lru_cache(maxsize=16)
def _bound(workspace: Path) -> dict[str, Any]:
    return tool_implementations(workspace)


def tools(workspace: Path) -> dict[str, Any]:
    """The capability's Tool implementations for ``workspace``: one set, shared by the steps and the model's Tools."""

    return _bound(Path(workspace).resolve())


def _call(ctx: StepContext, tool: str, **values: Any) -> Any:
    return tools(ctx.legacy.workspace)[tool]({"run_id": ctx.run_id, **values})


@step(id="diagnosis-base", legacy_files=True)
def diagnosis_base(ctx: StepContext, request: DiagnosisRequest) -> BaseSet:
    """Copy the source run's base into this run and make the one request that reads it."""

    return _call(ctx, "diagnosis-base", request=request.model_dump(mode="json"))


@step(id="diagnosis-assume", legacy_files=True)
def diagnosis_assume(ctx: StepContext, draft: RegisterDraft | None) -> RegisterSet:
    """Register the assumptions: the model's draft, or the register a person changed."""

    return _call(ctx, "diagnosis-assume", draft=draft)


@step(id="diagnosis-plan", legacy_files=True)
def diagnosis_plan(ctx: StepContext, plan: Plan) -> QuestionSet:
    """Keep each difference and clue in the first question that names it; one request per question."""

    return _call(ctx, "diagnosis-plan", plan=plan)


@step(id="diagnosis-finding-check", legacy_files=True)
def diagnosis_finding_check(ctx: StepContext, key: str, finding: Finding) -> FindingCheck:
    """The program's check of a question's finding, against its receipts."""

    return _call(ctx, "diagnosis-finding-check", key=key, finding=finding)


@step(id="diagnosis-found", legacy_files=True)
def diagnosis_found(ctx: StepContext, key: str, finding: Finding, patches: Keyed[FindingPatch],
                    patch_errors: Keyed[str]) -> KeptFinding:
    """Keep a question's finding, revised, with its receipts."""

    return _call(ctx, "diagnosis-found", key=key, finding=finding, patches=patches, patch_errors=patch_errors)


@step(id="diagnosis-write-request", legacy_files=True)
def diagnosis_write_request(ctx: StepContext, plan: QuestionSet | None, findings: Keyed[KeptFinding],
                            errors: Keyed[str]) -> WriteSet:
    """The writer's request: the base alone (direct), or the questions with their findings."""

    return _call(ctx, "diagnosis-write-request", plan=plan, findings=findings, errors=errors)


@step(id="diagnosis-check", legacy_files=True)
def diagnosis_check(ctx: StepContext, draft: Report, written: dict[str, Any]) -> DiagnosisCheck:
    """Read the draft's numbers back; the reader's requests for the statements that change a decision."""

    return _call(ctx, "diagnosis-check", draft=draft, written=written)


@step(id="diagnosis-fix-request", legacy_files=True)
def diagnosis_fix_request(ctx: StepContext, check: DiagnosisCheck, reviews: Keyed[Review],
                          review_errors: Keyed[str]) -> FixSet:
    """One list for the writer: what the program cannot read back and what the reader does not accept."""

    return _call(ctx, "diagnosis-fix-request", check=check, reviews=reviews, review_errors=review_errors)


@step(id="diagnosis-settle", legacy_files=True)
def diagnosis_settle(ctx: StepContext, draft: Report, check: DiagnosisCheck, fix: FixSet, patches: Keyed[Patch],
                     patch_errors: Keyed[str], written: dict[str, Any]) -> Summary:
    """The final draft with the writer's fixes, checked once more, and the choice book made from it."""

    return _call(ctx, "diagnosis-settle", draft=draft, check=check, fix=fix, patches=patches,
                 patch_errors=patch_errors, written=written)
