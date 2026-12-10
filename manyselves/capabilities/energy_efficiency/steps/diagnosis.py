"""The diagnosis's program steps.

``diagnosis-base`` copies the source run into this run and makes the base
there, in the run's directory; ``snapshot-site`` (``steps/site.py``) keeps
what it made by content.  Every step after reads that site from the Run's
store, with what the steps before it published: the register
(``diagnosis-register``), the plan (``diagnosis-plan``) and the findings
(``diagnosis-findings``), which the domain functions read as the files they
were (``SiteData.notes``).  The files they write go into the run as
deliverables (``ctx.artifacts``), as before.  So each step is replayed by
content: changing one executes it and what reads its result again, and
nothing before it.

The steps that read the model's Tool calls take them from the run's tool
journal: a question's from its own fork, the reader's from the review.
``diagnosis-base`` and the formal report's steps call their domain
functions on the run's directory (``legacy_files``).
"""

from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from manyselves.packkit import Checked, JournalEntry, Keyed, StepContext, step

from ..domain.desk import as_desk_receipt
from ..domain.diagnosis import (
    FINDINGS_FILE,
    OPTIONS_FILE,
    PLAN_FILE,
    _dx_sections_issues,
    check_step,
    copy_source,
    finding_step,
    fix_step,
    plan_step,
    settle_step,
    write_step,
)
from ..domain.diagnosis_assume import PERSON_REGISTER, REGISTER_FILE, assume_step
from ..domain.diagnosis_base import base_step
from ..domain.store import SiteData, write_json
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
from .site import SITE, site_data

REVIEW_CONVERSATION = "diagnosis-review"  # the flow's fork key of the reader's conversation
REGISTER = "diagnosis-register"
PLAN = "diagnosis-plan"
FINDINGS = "diagnosis-findings"


def workspace_of(ctx: StepContext) -> Path:
    """The project a step's run directory is in, resolved, as the domain functions have always been given it."""

    return Path(ctx.legacy.workspace).resolve()


def _plain(value: Any) -> Any:
    if isinstance(value, BaseModel):
        return value.model_dump(mode="json")
    if isinstance(value, dict):
        return {key: _plain(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_plain(item) for item in value]
    return value


def _within(entry: JournalEntry, scope: str) -> bool:
    found = str(getattr(entry, "scope", "") or "")
    return found == scope or found.startswith(f"{scope}/")


def diagnosis_site(ctx: Any, *names: str) -> SiteData:
    """The site with the files the steps before wrote after it, as they published them (``names``).

    The plan is there only in question mode: read straight from the base, a
    diagnosis has none, as it had no plan file.  What the domain writes goes
    into the run as the step's deliverables.
    """

    notes: dict[str, Any] = {}
    if REGISTER in names:
        notes[REGISTER_FILE] = ctx.read(REGISTER, RegisterSet).kept
    if PLAN in names:
        plan = ctx.find(PLAN, QuestionSet)
        if plan is not None:
            notes[PLAN_FILE] = plan.model_dump(mode="json")
    if FINDINGS in names:
        notes[FINDINGS_FILE] = ctx.read(FINDINGS, WriteSet).kept
    artifacts = getattr(ctx, "artifacts", None)
    # A value read from the store is shared by whatever reads it in this process: the domain gets its own copy.
    return site_data(ctx, notes=copy.deepcopy(notes), deliver=artifacts.write if artifacts is not None else None)


@step(id="diagnosis-base", legacy_files=True)
def diagnosis_base(ctx: StepContext, request: DiagnosisRequest) -> BaseSet:
    """Copy the source run's base into this run and make the one request that reads it."""

    workspace = workspace_of(ctx)
    copy_source(workspace, request.source_run_id, ctx.run_id)
    write_json(SiteData(workspace, ctx.run_id).path(OPTIONS_FILE), {"max_asks": request.max_asks})
    return base_step(workspace, ctx.run_id, request.mode, "person" if request.assumptions_file else "model")


@step(id="diagnosis-assume", publishes=REGISTER, reads=(SITE,))
def diagnosis_assume(ctx: StepContext, draft: RegisterDraft | None) -> RegisterSet:
    """Register the assumptions: the model's draft, or the register a person changed."""

    site = diagnosis_site(ctx)
    given = next(iter(sorted((site.root / PERSON_REGISTER).glob("*"))), None)
    return assume_step(site, _plain(draft), given)


@step(id="diagnosis-plan", publishes=PLAN, reads=(SITE,))
def diagnosis_plan(ctx: StepContext, plan: DiagnosisPlan) -> QuestionSet:
    """Keep each difference and clue in the first question that names it; one request per question."""

    return plan_step(diagnosis_site(ctx), _plain(plan))


@step(id="diagnosis-found", reads=(SITE, REGISTER, PLAN))
def diagnosis_found(ctx: StepContext, key: str, checked: Checked[Finding]) -> KeptFinding:
    """Keep a question's finding as its check settled it, with the receipts of its own calls and what the program still finds."""

    receipts = [as_desk_receipt(entry) for entry in ctx.journal() if _within(entry, ctx.scope)]
    errors = {} if checked.fix_error is None else {"fix-1": checked.fix_error}
    return finding_step(diagnosis_site(ctx, REGISTER, PLAN), key, _plain(checked.value), {}, errors, receipts)


@step(id="diagnosis-write-request", publishes=FINDINGS, reads=(SITE, REGISTER))
def diagnosis_write_request(ctx: StepContext, plan: QuestionSet | None, findings: Keyed[KeptFinding],
                            errors: Keyed[str]) -> WriteSet:
    """The writer's request: the base alone (direct), or the questions with their findings."""

    return write_step(diagnosis_site(ctx, REGISTER), _plain(plan), _plain(findings), dict(errors))


@step(id="diagnosis-check", reads=(SITE, REGISTER, PLAN, FINDINGS))
def diagnosis_check(ctx: StepContext, draft: DiagnosisReport, written: dict[str, Any]) -> DiagnosisCheck:
    """Read the draft's numbers back; the reader's requests for the statements that change a decision."""

    result = check_step(diagnosis_site(ctx, REGISTER, PLAN, FINDINGS), _plain(draft))
    request = written.get("request") if isinstance(written, dict) and isinstance(written.get("request"), dict) else (written if isinstance(written, dict) else {})
    extra = _dx_sections_issues(draft, request)
    if extra:
        return {**result, "ok": False, "issues": [*result["issues"], *extra]}
    return result


@step(id="diagnosis-fix-request", reads=(SITE, FINDINGS))
def diagnosis_fix_request(ctx: StepContext, check: DiagnosisCheck, draft: DiagnosisReport,
                          reviews: Keyed[DiagnosisReview], review_errors: Keyed[str]) -> FixSet:
    """One list for the writer: what the program cannot read back and what the reader does not accept, with the reader's receipts."""

    read = [as_desk_receipt(entry) for entry in ctx.journal()
            if str(getattr(entry, "conversation_id", "")).endswith(f":{REVIEW_CONVERSATION}")]
    return fix_step(diagnosis_site(ctx, FINDINGS), _plain(check), _plain(draft), _plain(reviews), dict(review_errors), read)


@step(id="diagnosis-settle", reads=(SITE, REGISTER, PLAN, FINDINGS))
def diagnosis_settle(ctx: StepContext, draft: DiagnosisReport, check: DiagnosisCheck, fix: FixSet,
                     patches: Keyed[DiagnosisPatch], patch_errors: Keyed[str], written: dict[str, Any]) -> Summary:
    """The final draft with the writer's fixes, checked once more, and the choice book made from it."""

    return settle_step(diagnosis_site(ctx, REGISTER, PLAN, FINDINGS), _plain(draft), _plain(check), _plain(fix),
                       _plain(patches), dict(patch_errors), dict(written))
