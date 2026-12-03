"""The diagnosis's program steps: the existing domain functions, reading and writing the run's directory as before.

Most build the request their YAML Tool took and call the same
implementation (``_call``), so the domain code, the files it writes and the
results it returns stay as they were.  The implementations are bound once
per workspace (``tools``), which the YAML Tools the candidates' model still
calls share.  The two steps that read the model's Tool calls take them from
the run's tool journal: a question's from its own fork, the reader's from
the review.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from manyselves.packkit import Checked, JournalEntry, Keyed, StepContext, step

from ..adapters.runtime import tool_implementations
from ..domain.desk import as_desk_receipt
from ..domain.diagnosis import finding_step, fix_step
from ..types import (
    BaseSet,
    DiagnosisCheck,
    DiagnosisPatch,
    DiagnosisPlan,
    DiagnosisReport,
    DiagnosisRequest,
    DiagnosisReview,
    Finding,
    FixSet,
    KeptFinding,
    QuestionSet,
    RegisterDraft,
    RegisterSet,
    Summary,
    WriteSet,
)

REVIEW_CONVERSATION = "diagnosis-review"  # the flow's fork key of the reader's conversation


@lru_cache(maxsize=16)
def _bound(workspace: Path) -> dict[str, Any]:
    return tool_implementations(workspace)


def tools(workspace: Path) -> dict[str, Any]:
    """The capability's Tool implementations for ``workspace``: one set, shared by the steps and the model's YAML Tools."""

    return _bound(Path(workspace).resolve())


def _plain(value: Any) -> Any:
    if isinstance(value, BaseModel):
        return value.model_dump(mode="json")
    if isinstance(value, dict):
        return {key: _plain(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_plain(item) for item in value]
    return value


def _call(ctx: StepContext, tool: str, **values: Any) -> Any:
    return tools(ctx.legacy.workspace)[tool]({"run_id": ctx.run_id, **_plain(values)})


def _within(entry: JournalEntry, scope: str) -> bool:
    found = str(getattr(entry, "scope", "") or "")
    return found == scope or found.startswith(f"{scope}/")


@step(id="diagnosis-base", legacy_files=True)
def diagnosis_base(ctx: StepContext, request: DiagnosisRequest) -> BaseSet:
    """Copy the source run's base into this run and make the one request that reads it."""

    return _call(ctx, "diagnosis-base", request=request)


@step(id="diagnosis-assume", legacy_files=True)
def diagnosis_assume(ctx: StepContext, draft: RegisterDraft | None) -> RegisterSet:
    """Register the assumptions: the model's draft, or the register a person changed."""

    return _call(ctx, "diagnosis-assume", draft=draft)


@step(id="diagnosis-plan", legacy_files=True)
def diagnosis_plan(ctx: StepContext, plan: DiagnosisPlan) -> QuestionSet:
    """Keep each difference and clue in the first question that names it; one request per question."""

    return _call(ctx, "diagnosis-plan", plan=plan)


@step(id="diagnosis-found", legacy_files=True)
def diagnosis_found(ctx: StepContext, key: str, checked: Checked[Finding]) -> KeptFinding:
    """Keep a question's finding as its check settled it, with the receipts of its own calls and what the program still finds."""

    receipts = [as_desk_receipt(entry) for entry in ctx.journal() if _within(entry, ctx.scope)]
    errors = {} if checked.fix_error is None else {"fix-1": checked.fix_error}
    return finding_step(ctx.legacy.workspace, ctx.run_id, key, checked.value.model_dump(mode="json"), {}, errors, receipts)


@step(id="diagnosis-write-request", legacy_files=True)
def diagnosis_write_request(ctx: StepContext, plan: QuestionSet | None, findings: Keyed[KeptFinding],
                            errors: Keyed[str]) -> WriteSet:
    """The writer's request: the base alone (direct), or the questions with their findings."""

    return _call(ctx, "diagnosis-write-request", plan=plan, findings=findings, errors=errors)


@step(id="diagnosis-check", legacy_files=True)
def diagnosis_check(ctx: StepContext, draft: DiagnosisReport, written: dict[str, Any]) -> DiagnosisCheck:
    """Read the draft's numbers back; the reader's requests for the statements that change a decision."""

    return _call(ctx, "diagnosis-check", draft=draft, written=written)


@step(id="diagnosis-fix-request", legacy_files=True)
def diagnosis_fix_request(ctx: StepContext, check: DiagnosisCheck, reviews: Keyed[DiagnosisReview],
                          review_errors: Keyed[str]) -> FixSet:
    """One list for the writer: what the program cannot read back and what the reader does not accept, with the reader's receipts."""

    read = [as_desk_receipt(entry) for entry in ctx.journal()
            if str(getattr(entry, "conversation_id", "")).endswith(f":{REVIEW_CONVERSATION}")]
    return fix_step(ctx.legacy.workspace, ctx.run_id, _plain(check), _plain(reviews), dict(review_errors), read)


@step(id="diagnosis-settle", legacy_files=True)
def diagnosis_settle(ctx: StepContext, draft: DiagnosisReport, check: DiagnosisCheck, fix: FixSet,
                     patches: Keyed[DiagnosisPatch], patch_errors: Keyed[str], written: dict[str, Any]) -> Summary:
    """The final draft with the writer's fixes, checked once more, and the choice book made from it."""

    return _call(ctx, "diagnosis-settle", draft=draft, check=check, fix=fix, patches=patches,
                 patch_errors=patch_errors, written=written)
