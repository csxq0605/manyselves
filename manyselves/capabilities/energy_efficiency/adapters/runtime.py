"""Python Tools and runtime binding for the energy-efficiency Capability.

Every Tool is one deterministic step.  The program runs the lenses, computes
every item the analyst proposes over the whole period and screens its rows;
the analyst's turns (items per system, the residual rounds, the judgments)
and the one correction round of each are declared in the workflow files.
"""

from __future__ import annotations

import shutil
from collections.abc import Callable
from pathlib import Path
from typing import Any

from pydantic import ValidationError
from pydantic_core import to_jsonable_python

from manyselves.kernel.workflow.models import WorkflowStatus
from manyselves.runtime.generic_binding import GenericCapabilityRuntimeBinding
from manyselves.runtime.state_store import FileWorkflowStateStore
from manyselves.runtime.tool_journal import current_tool_call, read_entries

from .. import CAPABILITY_FILE
from ..domain.analysis import (
    apply_looks,
    apply_residual,
    assemble_judgment,
    assemble_look,
    card_requests,
    check_items,
    item_requests,
    check_event,
    check_judgment,
    check_look,
    judge_briefs,
    lens_step,
    residual_brief,
    save_judgments,
    settle,
    settle_judgment,
)
from ..domain.attention import attention_brief, settle_attention
from ..domain.caliber import caliber_brief, check_assumptions, settle_assumptions
from ..domain.cards import row_views
from ..domain.desk import ProbeDesk, ReceiptJournal
from ..domain.diagnosis import OPTIONS_FILE, REVIEW_KEY, check_step, copy_source, finding_check_step, finding_step, fix_step, plan_step, settle_step, write_step
from ..domain.diagnosis_assume import PERSON_REGISTER, assume_step, register_from_book
from ..domain.diagnosis_base import base_step
from ..domain.diagnosis_formal import choose_step, copy_draft, formal_step, freeze_choices, rewrite_step, rewritten_step
from ..domain.diagnosis_forms import (
    BaseStep,
    ChooseStep,
    DiagnosisReportRequest,
    DiagnosisRequest,
    DraftStep,
    FindingStep,
    FixStep,
    FormalStep,
    PlanStep,
    RegisterStep,
    RewriteStep,
    SettleStep,
    WriteStep,
)
from ..domain.foundation import build_foundation
from ..domain.inputs import MANIFEST_NAME, InputFormatError, file_sha256, load_manifest
from ..domain.ledger import compose, write_ledger
from ..domain.manifest_draft import settle_manifest, survey_brief, try_manifest
from ..domain.preparation import load_task, merged_scope
from ..domain.prepare import parse_inputs, profile_meters
from ..domain.report import build_report, write_report
from ..domain.requests import (
    ApplyLooksRequest,
    ApplyResidualRequest,
    AssembleRequest,
    ItemRequestsRequest,
    ItemsCheckRequest,
    LookAssembleRequest,
    AssumptionCheckRequest,
    AttentionBriefRequest,
    CandidatesRequest,
    CardRequestsRequest,
    CheckRequest,
    EventCheckRequest,
    RegisterRequest,
    RenderRequest,
    ReportRequest,
    ResidualRoundRequest,
    RunRef,
    SelectRequest,
    SettleAssumptionsRequest,
    SettleAttentionRequest,
    SettleManifestRequest,
    SettleRequest,
    TryManifestRequest,
)
from ..domain.selection import SelectionError, load_rules, read_marks, require_chosen, select
from ..domain.store import (
    DATA_DIR,
    FROZEN_INPUTS,
    RunDataError,
    SiteData,
    freeze_inputs,
    narrowed,
    read_json,
    run_dir,
    write_json,
    write_task_scope,
)
from ..domain.workbook import build_register, write_register

SELECTION_INPUTS = "energy-selection"
SOURCE_COPY = "source-register"
SOURCE_FILES = ("register.json", "sources.json")
REPORT_DIR = "energy-report"
FROZEN = ("energy-inputs", SELECTION_INPUTS, PERSON_REGISTER)


def _relative(workspace: Path, path: Path) -> str:
    return path.resolve().relative_to(Path(workspace).resolve()).as_posix()


def _project_file(workspace: Path, name: str) -> Path:
    root = Path(workspace).resolve()
    path = (root / name).resolve()
    if not path.is_relative_to(root) or not path.is_file():
        raise ValueError(f"not a project file: {name}")
    return path


def _value(value: Any) -> dict[str, Any]:
    """A tool's input as plain data: the runtime may hand over models, also nested ones (an agent's answer)."""

    return dict(to_jsonable_python(value))


def _dumped(values: dict[str, Any]) -> dict[str, Any]:
    return {key: _value(value) for key, value in values.items()}


def _attention(request: RegisterRequest) -> dict[str, Any] | None:
    """The settled page of what to look at first, or why there is none."""

    if request.attention_results:
        return dict(next(iter(_dumped(request.attention_results).values())))
    if request.attention_errors:
        return {"entries": [], "refused": [], "error": f"模型写先关注页失败：{str(next(iter(request.attention_errors.values())))[:300]}"}
    return None


def register_candidates(workspace: Path, request: RegisterRequest) -> dict[str, Any]:
    """S6 and S7: recompose the ledger, keep the judgments and write the choice table, the cards and the run record."""

    site = SiteData(workspace, request.run_id)
    results = _dumped(request.judge_results)
    ledger = compose(site, row_views(results))  # the judged rows: a step the model calls seasonal or planned may be pending (S14)
    write_ledger(site, ledger)
    save_judgments(site, results, request.judge_errors)
    register = build_register(site, ledger, results, request.judge_errors, request.assumption_errors, _attention(request))
    paths = write_register(site, run_dir(workspace, request.run_id) / DATA_DIR, register)
    files = [_relative(workspace, path) for path in paths]
    return {
        "run_id": request.run_id,
        "site": register["site"],
        "period": register["period"],
        "counts": register["counts"],
        "files": files,
        "output_artifacts": [{"path": path} for path in files],
    }


def tool_implementations(workspace: Path) -> dict[str, Callable[[Any], Any]]:
    """Bind the Capability Tools to one project workspace."""

    workspace = Path(workspace)
    # The judging tools' receipts and quota, per segment: kept with the
    # model's journaled Tool calls, so they follow the run's versions.
    desk = ProbeDesk(workspace, journal=_receipt_journal(workspace))

    def run_ref(handler: Callable[[Path, str], dict[str, Any]]) -> Callable[[Any], Any]:
        return lambda values: handler(workspace, RunRef.model_validate(_value(values)).run_id)

    def checked(handler: Callable[[Path, str, str, dict[str, Any]], dict[str, Any]]) -> Callable[[Any], Any]:
        def call(values: Any) -> dict[str, Any]:
            request = CheckRequest.model_validate(_value(values))
            return handler(workspace, request.run_id, request.key, request.submission)

        return call

    def judgment_checked(values: Any) -> dict[str, Any]:
        request = CheckRequest.model_validate(_value(values))
        return check_judgment(workspace, request.run_id, request.key, request.submission, desk.receipts(request.run_id, request.key), request.first)

    def planned(values: Any) -> dict[str, Any]:
        request = CardRequestsRequest.model_validate(_value(values))
        return card_requests(workspace, request.run_id, request.key, request.plan, request.tools_on)

    def event_checked(values: Any) -> dict[str, Any]:
        request = EventCheckRequest.model_validate(_value(values))
        receipts = desk.receipts(request.run_id, request.key)
        return check_event(workspace, request.run_id, request.key, request.event, request.submission, receipts, request.first)

    def plan_checked(values: Any) -> dict[str, Any]:
        request = CheckRequest.model_validate(_value(values))
        return check_look(workspace, request.run_id, request.key, request.submission, plan=True)

    def items_planned(values: Any) -> dict[str, Any]:
        request = ItemRequestsRequest.model_validate(_value(values))
        return item_requests(workspace, request.run_id, request.key, request.plan_result["submission"])

    def items_checked(values: Any) -> dict[str, Any]:
        request = ItemsCheckRequest.model_validate(_value(values))
        return check_items(workspace, request.run_id, request.key, request.group, request.submission, request.plan_result["submission"])

    def look_assembled(values: Any) -> dict[str, Any]:
        request = LookAssembleRequest.model_validate(_value(values))
        return assemble_look(workspace, request.run_id, request.key, request.plan_result, _dumped(request.results), request.errors)

    def assembled(values: Any) -> dict[str, Any]:
        request = AssembleRequest.model_validate(_value(values))
        receipts = desk.receipts(request.run_id, request.key)
        return assemble_judgment(workspace, request.run_id, request.key, _dumped(request.results), request.errors, receipts)

    def check_draft(values: Any) -> dict[str, Any]:
        request = TryManifestRequest.model_validate(_value(values))
        return try_manifest(workspace, request.run_id, request.manifest.model_dump(mode="json"))

    def settle_draft(values: Any) -> dict[str, Any]:
        request = SettleManifestRequest.model_validate(_value(values))
        corrected = next(iter(request.corrected.values()), None)
        return settle_manifest(
            workspace,
            request.run_id,
            request.first.model_dump(mode="json"),
            corrected.model_dump(mode="json") if corrected else None,
        )

    def check_drafted(values: Any) -> dict[str, Any]:
        request = AssumptionCheckRequest.model_validate(_value(values))
        return check_assumptions(workspace, request.run_id, request.draft.model_dump(mode="json"))

    def settle_drafted(values: Any) -> dict[str, Any]:
        request = SettleAssumptionsRequest.model_validate(_value(values))
        corrected = next(iter(request.corrected.values()), None)
        return settle_assumptions(
            workspace, request.run_id, request.draft.model_dump(mode="json"), corrected.model_dump(mode="json") if corrected else None
        )

    def settled(values: Any) -> dict[str, Any]:
        request = SettleRequest.model_validate(_value(values))
        return settle(
            request.first_submission,
            request.first_check,
            _dumped(request.corrected),
            request.correction_errors,
        )

    def judgment_settled(values: Any) -> dict[str, Any]:
        request = SettleRequest.model_validate(_value(values))
        return settle_judgment(request.first_submission, request.first_check, _dumped(request.corrected), request.correction_errors)

    def applied(values: Any) -> dict[str, Any]:
        request = ApplyLooksRequest.model_validate(_value(values))
        return apply_looks(workspace, request.run_id, _dumped(request.results), request.errors)

    def round_brief(values: Any) -> dict[str, Any]:
        request = ResidualRoundRequest.model_validate(_value(values))
        return residual_brief(workspace, request.run_id, request.round)

    def round_applied(values: Any) -> dict[str, Any]:
        request = ApplyResidualRequest.model_validate(_value(values))
        return apply_residual(workspace, request.run_id, request.round, _dumped(request.results), request.errors)

    def attention_set(values: Any) -> dict[str, Any]:
        request = AttentionBriefRequest.model_validate(_value(values))
        return attention_brief(workspace, request.run_id, _dumped(request.judge_results), request.judge_errors)

    def attention_settled(values: Any) -> dict[str, Any]:
        request = SettleAttentionRequest.model_validate(_value(values))
        return settle_attention(workspace, request.run_id, request.submission.model_dump(mode="json"))

    def registered(values: Any) -> dict[str, Any]:
        return register_candidates(workspace, RegisterRequest.model_validate(_value(values)))

    def choose(values: Any) -> dict[str, Any]:
        request = SelectRequest.model_validate(_value(values))
        report_request = ReportRequest.model_validate(request.request)
        frozen = run_dir(workspace, request.run_id) / SELECTION_INPUTS
        selection = _selection(frozen, report_request)
        require_chosen(selection)
        write_json(run_dir(workspace, request.run_id) / REPORT_DIR / "selection.json", selection)
        return selection

    def render(values: Any) -> dict[str, Any]:
        request = RenderRequest.model_validate(_value(values))
        report_request = ReportRequest.model_validate(request.request)
        source = run_dir(workspace, request.run_id) / SELECTION_INPUTS / SOURCE_COPY
        register = read_json(source / "register.json")
        sources = read_json(source / "sources.json")["files"]
        markdown, page = build_report(register, request.selection, sources)
        paths = write_report(run_dir(workspace, request.run_id) / REPORT_DIR, markdown, page)
        files = [_relative(workspace, path) for path in paths]
        return {
            "run_id": request.run_id,
            "source_run_id": report_request.source_run_id,
            "counts": request.selection["counts"],
            "files": files,
            "output_artifacts": [{"path": path} for path in files],
        }

    def diagnosis_base(values: Any) -> dict[str, Any]:
        request = BaseStep.model_validate(_value(values))
        asked = DiagnosisRequest.model_validate(request.request)
        copy_source(workspace, asked.source_run_id, request.run_id)
        write_json(SiteData(workspace, request.run_id).path(OPTIONS_FILE), {"max_asks": asked.max_asks})
        return base_step(workspace, request.run_id, asked.mode, "person" if asked.assumptions_file else "model")

    def diagnosis_assume(values: Any) -> dict[str, Any]:
        request = RegisterStep.model_validate(_value(values))
        given = next(iter(sorted((run_dir(workspace, request.run_id) / PERSON_REGISTER).glob("*"))), None)
        return assume_step(workspace, request.run_id, request.draft, given)

    def diagnosis_plan(values: Any) -> dict[str, Any]:
        request = PlanStep.model_validate(_value(values))
        return plan_step(workspace, request.run_id, request.plan)

    def diagnosis_found(values: Any) -> dict[str, Any]:
        request = FindingStep.model_validate(_value(values))
        return finding_step(workspace, request.run_id, request.key, request.finding, _dumped(request.patches), request.patch_errors, desk.receipts(request.run_id, request.key))

    def diagnosis_finding_check(values: Any) -> dict[str, Any]:
        request = FindingStep.model_validate(_value(values))
        return finding_check_step(workspace, request.run_id, request.key, request.finding, desk.receipts(request.run_id, request.key))

    def diagnosis_write_request(values: Any) -> dict[str, Any]:
        request = WriteStep.model_validate(_value(values))
        return write_step(workspace, request.run_id, request.plan, _dumped(request.findings), request.errors)

    def diagnosis_check(values: Any) -> dict[str, Any]:
        request = DraftStep.model_validate(_value(values))
        return check_step(workspace, request.run_id, request.draft)

    def diagnosis_fix_request(values: Any) -> dict[str, Any]:
        request = FixStep.model_validate(_value(values))
        return fix_step(workspace, request.run_id, request.check, _dumped(request.reviews), request.review_errors, desk.receipts(request.run_id, REVIEW_KEY))

    def diagnosis_settle(values: Any) -> dict[str, Any]:
        request = SettleStep.model_validate(_value(values))
        return settle_step(workspace, request.run_id, request.draft, request.check, request.fix, _dumped(request.patches), request.patch_errors, request.written)

    def diagnosis_choose(values: Any) -> dict[str, Any]:
        request = ChooseStep.model_validate(_value(values))
        return choose_step(workspace, request.run_id, request.request)

    def diagnosis_rewrite_check(values: Any) -> dict[str, Any]:
        request = RewriteStep.model_validate(_value(values))
        return rewrite_step(workspace, request.run_id, request.key, request.rewrite)

    def diagnosis_rewritten(values: Any) -> dict[str, Any]:
        request = RewriteStep.model_validate(_value(values))
        return rewritten_step(workspace, request.run_id, request.key, request.rewrite, _dumped(request.patches))

    def diagnosis_formal(values: Any) -> dict[str, Any]:
        request = FormalStep.model_validate(_value(values))
        return formal_step(workspace, request.run_id, request.choice, _dumped(request.rewrites), request.rewrite_errors)

    return {
        "survey-energy-inputs": run_ref(survey_brief),
        "check-manifest": check_draft,
        "settle-manifest": settle_draft,
        "parse-energy-inputs": run_ref(parse_inputs),
        "profile-energy-data": run_ref(profile_meters),
        "caliber-facts": run_ref(caliber_brief),
        "check-assumptions": check_drafted,
        "settle-assumptions": settle_drafted,
        "build-foundation": run_ref(build_foundation),
        "run-lenses": run_ref(lens_step),
        "check-look": checked(check_look),
        "settle-look": settled,
        "check-look-plan": plan_checked,
        "item-requests": items_planned,
        "check-items": items_checked,
        "assemble-look": look_assembled,
        "apply-looks": applied,
        "residual-brief": round_brief,
        "apply-residual": round_applied,
        "judge-briefs": run_ref(judge_briefs),
        "check-judgment": judgment_checked,
        "card-requests": planned,
        "check-event": event_checked,
        "assemble-judgment": assembled,
        "energy-read-data": lambda values: desk.read(_value(values)),
        "energy-run-test": lambda values: desk.test(_value(values)),
        "energy-read-records": lambda values: desk.records(_value(values)),
        "energy-compute": lambda values: desk.compute(_value(values)),
        "settle-judgment": judgment_settled,
        "attention-brief": attention_set,
        "settle-attention": attention_settled,
        "register-candidates": registered,
        "select-energy-items": choose,
        "render-energy-report": render,
        "diagnosis-base": diagnosis_base,
        "diagnosis-assume": diagnosis_assume,
        "diagnosis-plan": diagnosis_plan,
        "diagnosis-finding-check": diagnosis_finding_check,
        "diagnosis-found": diagnosis_found,
        "diagnosis-write-request": diagnosis_write_request,
        "diagnosis-check": diagnosis_check,
        "diagnosis-fix-request": diagnosis_fix_request,
        "diagnosis-settle": diagnosis_settle,
        "diagnosis-choose": diagnosis_choose,
        "diagnosis-rewrite-check": diagnosis_rewrite_check,
        "diagnosis-rewritten": diagnosis_rewritten,
        "diagnosis-formal": diagnosis_formal,
    }


def _selection(frozen: Path, request: ReportRequest) -> dict[str, Any]:
    """The person's choices (marks, then rules) on the frozen register, with the register's fingerprint."""

    copy = frozen / SOURCE_COPY / "register.json"
    register = read_json(copy)
    marks = None
    rules = None
    if request.marks_file:
        codes = {entry["id"]: entry["check_code"] for entry in register["events"]}
        marks = read_marks(frozen / Path(request.marks_file).name, codes)
    if request.rules_file:
        rules = load_rules(frozen / Path(request.rules_file).name)
    selection = select(register, marks, rules)
    selection["register_sha256"] = file_sha256(copy)
    return selection


def _source_completed(workspace: Path, source_run_id: str) -> None:
    """Refuse a candidates run the runtime recorded as not completed."""

    try:
        state = FileWorkflowStateStore(workspace).load(source_run_id)
    except FileNotFoundError:
        return  # steps run outside the runtime (tests, tools) keep no state
    if state.status != WorkflowStatus.COMPLETED:
        raise ValueError(f"run {source_run_id} did not complete ({state.status}); its register is not final")


def _freeze_selection(workspace: Path, run_id: str, request: ReportRequest) -> None:
    """Copy the source register and the person's files into the run, then check them.

    The report is assembled only once a person chose every row with an
    excess, by marks or by a rule (2026-11-28): before that there is only
    the workbook.  A problem in a file, or a row nobody chose, refuses the
    start, so the person can fix it and start again; nothing half-copied is
    left behind.
    """

    source = run_dir(workspace, request.source_run_id) / DATA_DIR
    frozen = run_dir(workspace, run_id) / SELECTION_INPUTS
    names = [name for name in (request.marks_file, request.rules_file) if name]
    if len({Path(name).name for name in names}) != len(names):
        raise ValueError("marks_file and rules_file need different file names")
    if any(Path(name).name == SOURCE_COPY for name in names):
        raise ValueError(f"a marks or rules file cannot be named {SOURCE_COPY}")
    fresh = not frozen.exists()
    try:
        copy = frozen / SOURCE_COPY
        if not (copy / SOURCE_FILES[0]).is_file():
            _source_completed(workspace, request.source_run_id)
        copy.mkdir(parents=True, exist_ok=True)
        for name in SOURCE_FILES:
            if (copy / name).is_file():
                continue
            if not (source / name).is_file():
                raise ValueError(f"run {request.source_run_id} has no candidate register ({name})")
            shutil.copy2(source / name, copy / name)
        for name in names:
            target = frozen / Path(name).name
            if not target.is_file():
                shutil.copy2(_project_file(workspace, name), target)
        require_chosen(_selection(frozen, request))
    except Exception:
        if fresh:
            shutil.rmtree(frozen, ignore_errors=True)
        raise


def _freeze_register(workspace: Path, run_id: str, name: str) -> None:
    """Copy the register a person changed into the run; a book without one, or one that does not read, refuses the start."""

    source = _project_file(workspace, name)
    if not register_from_book(source)["assumptions"]:
        raise ValueError(f"{name} 的假设表没有一条假设")
    folder = run_dir(workspace, run_id) / PERSON_REGISTER
    folder.mkdir(parents=True, exist_ok=True)
    if not (folder / source.name).is_file():
        shutil.copy2(source, folder / source.name)


def start_input(workspace: Path) -> Callable[[str, str, Any], dict[str, Any]]:
    """Validate each entrypoint's public input and freeze the files it names."""

    def project(run_id: str, workflow_id: str, values: Any) -> dict[str, Any]:
        try:
            if workflow_id == "energy-candidates":
                request = CandidatesRequest.model_validate(values)
                frozen = freeze_inputs(workspace, run_id, request.input_dir)
                scope = merged_scope(request.task_scope(), load_task(frozen))
                write_task_scope(workspace, run_id, scope)
                if (frozen / MANIFEST_NAME).is_file():
                    narrowed(load_manifest(frozen), scope)
                return {"request": request.model_dump(mode="json"), "run-id": run_id}
            if workflow_id == "energy-report":
                request = ReportRequest.model_validate(values)
                _freeze_selection(workspace, run_id, request)
                return {"request": request.model_dump(mode="json"), "run-id": run_id}
            if workflow_id == "energy-diagnosis":
                request = DiagnosisRequest.model_validate(values)
                _source_completed(workspace, request.source_run_id)
                copy_source(workspace, request.source_run_id, run_id)  # refuses the start when the run has no computed differences
                if request.assumptions_file:
                    _freeze_register(workspace, run_id, request.assumptions_file)
                return {"request": request.model_dump(mode="json"), "run-id": run_id}
            if workflow_id == "energy-diagnosis-report":
                chosen = DiagnosisReportRequest.model_validate(values)
                _source_completed(workspace, chosen.source_run_id)
                freeze_choices(workspace, run_id, chosen, lambda name: _project_file(workspace, name))
                return {"request": chosen.model_dump(mode="json"), "run-id": run_id}
        except (ValidationError, InputFormatError, RunDataError, SelectionError, OSError) as exc:
            raise ValueError(str(exc)) from exc
        raise ValueError(f"{workflow_id} is not an entrypoint of energy-efficiency")

    return project


def rerun_input(workspace: Path) -> Callable[[str, str, Any, dict[str, Any], Path], dict[str, Any]]:
    """A run executed again in place starts from its saved start input, and from what its start wrote into its data.

    Starting a run writes into its data folder: the task's scope (candidates)
    or a copy of the source run's inputs and program results (a diagnosis,
    and the report chosen on it).  Executing the run again in place archives
    the data folder with the previous version, and the steps that read those
    files may be replayed or executed; so they are written again here, the
    way the start wrote them.  The scope comes from the frozen inputs, the
    copy from the source run as it is now, as a new start would take it.
    The person's files were frozen and are kept; nothing is read again from
    the project folder.
    """

    def again(run_id: str, workflow_id: str, values: Any, previous: dict[str, Any], archive: Path) -> dict[str, Any]:
        del archive
        if values is not None:
            raise ValueError("energy-efficiency takes no revision input")
        request = previous.get("request") or {}
        try:
            if workflow_id == "energy-candidates":
                frozen = run_dir(workspace, run_id) / FROZEN_INPUTS
                write_task_scope(workspace, run_id, merged_scope(CandidatesRequest.model_validate(request).task_scope(), load_task(frozen)))
            elif workflow_id == "energy-diagnosis":
                copy_source(workspace, DiagnosisRequest.model_validate(request).source_run_id, run_id)
            elif workflow_id == "energy-diagnosis-report":
                copy_draft(workspace, DiagnosisReportRequest.model_validate(request).source_run_id, run_id)
        except (ValidationError, InputFormatError, RunDataError, OSError) as exc:
            raise ValueError(str(exc)) from exc
        return previous

    return again


def _receipt_journal(workspace: Path) -> ReceiptJournal:
    def serving() -> list[dict[str, Any]] | None:
        call = current_tool_call()
        return None if call is None else call.run_entries()

    def keep(detail: dict[str, Any]) -> None:
        call = current_tool_call()
        if call is not None:
            call.keep(detail)

    def of_run(run_id: str) -> list[dict[str, Any]]:
        return read_entries(workspace / "Work" / "runs" / run_id)

    return ReceiptJournal(serving=serving, keep=keep, of_run=of_run)


def build_runtime_binding(
    *,
    workspace: Path,
    services: Any,
    **options: Any,
) -> GenericCapabilityRuntimeBinding:
    return GenericCapabilityRuntimeBinding(
        capability_file=CAPABILITY_FILE,
        workspace=workspace,
        services=services,
        tool_implementations=tool_implementations(Path(workspace)),
        start_input=start_input(Path(workspace)),
        rerun_input=rerun_input(Path(workspace)),
        frozen_inputs=FROZEN,
        # The judging turns call read-only Tools; their calls are journaled so
        # a re-executed run replays those turns instead of asking again.
        journal_tools=True,
        **options,
    )


__all__ = ["build_runtime_binding", "rerun_input", "start_input", "tool_implementations"]
