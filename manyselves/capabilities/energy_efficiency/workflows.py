"""Meter inputs → differences → diagnosis for review → report from human choices."""
from __future__ import annotations

import copy
from collections.abc import Callable
from pathlib import Path
from typing import Any

from manyselves.runtime.durable import Problem, RunContext, ToolContext, durable_flow, rule
from manyselves.runtime.durable import _to_json as plain

from . import roles, types
from .domain import caliber, foundation, manifest_draft, prepare
from .domain import diagnosis as dx
from .domain import diagnosis_ground as ground
from .domain.analysis import lens_step
from .domain.desk import as_desk_receipt
from .domain.diagnosis_assume import PERSON_REGISTER, REGISTER_FILE, assume_step, numbers_of
from .domain.diagnosis_base import base_step
from .domain.diagnosis_formal import CHOICE_INPUTS, choose_step, formal_step, rewrite_problems
from .domain.store import DATA_DIR, FROZEN_INPUTS, ORIGIN_FILE, SiteData, write_json
from .domain.workbook import write_record
from .tools import KB_TOOL, PROBES

REVIEW_CONVERSATION = "diagnosis-review"
REGISTER = "diagnosis-register"
PLAN = "diagnosis-plan"
FINDINGS = "diagnosis-findings"
SITE = "site"
# Preserve the inputs, edited register and selected choices on rerun.
FROZEN = (FROZEN_INPUTS, PERSON_REGISTER, CHOICE_INPUTS)


def _kept(root: Path) -> dict[str, Path]:
    files: dict[str, Path] = {}
    for folder in (*FROZEN, DATA_DIR):
        for path in sorted((root / folder).rglob("*")):
            relative = path.relative_to(root)
            if path.is_file() and not any(part.startswith(".") for part in relative.parts) and path.suffix != ".tmp":
                files[relative.as_posix()] = path
    if (root / ORIGIN_FILE).is_file():
        files[ORIGIN_FILE] = root / ORIGIN_FILE
    return files


def site_data(ctx: RunContext | ToolContext, *, notes: dict[str, Any] | None = None, deliver: Callable[[str, bytes], Any] | None = None) -> SiteData:
    site = ctx.read(SITE, types.Site)
    return SiteData(None, site.run_id, root=ctx.folder(site.files), notes=notes, deliver=deliver)


def diagnosis_site(ctx: RunContext, *names: str) -> SiteData:
    notes: dict[str, Any] = {}
    if REGISTER in names:
        notes[REGISTER_FILE] = ctx.read(REGISTER, types.RegisterSet).kept
    if PLAN in names:
        plan = ctx.find(PLAN, types.QuestionSet)
        if plan is not None:
            notes[dx.PLAN_FILE] = plan.model_dump(mode="json")
    if FINDINGS in names:
        notes[dx.FINDINGS_FILE] = ctx.read(FINDINGS, types.WriteSet).kept
    return site_data(ctx, notes=copy.deepcopy(notes), deliver=ctx.artifacts.write)


def manifest_rules(ctx: RunContext):
    current = result = None

    def trial(manifest):
        nonlocal current, result
        if current is not manifest:
            result = manifest_draft.try_manifest(ctx.workspace, ctx.run_id, plain(manifest))
            current = manifest
        return result

    @rule("MF-READ", text="读法要读得出：程序按它试读每块表、生产记录、日历、电价、问卷和台账，读的时候出错的地方退回。")
    def reads(manifest: types.SiteManifest) -> list[str]:
        return list(trial(manifest)["blocking"])

    @rule(
        "MF-ODD",
        text="读得出的也要像样：一条记录都读不出的表、累计和区间读数写反、时间间隔不齐、长表里还有值没写成表、生产记录读不出批次或一半以上批次的时间读不出、production_machines 写了生产记录里没有的机台，也退回；你仍认为原来的写法对时可以保留，在 assumptions 里写明为什么。",
    )
    def looks_right(manifest: types.SiteManifest) -> list[str]:
        return list(trial(manifest)["issues"])

    return [reads, looks_right]


@rule(
    "CA-SOURCE", text="依据和表要对得上：basis_fact_ids 只写 fact_ids 里的编号或问卷行编号，meter_ids 和 objects 的 meters 只写 meters 里的表；objects 的 ref 是问卷里有的行，quote 是那一行答复的原话，value 在 quote 里。对不上的退回一次。"
)
def sourced(draft: types.AssumptionDraft, brief: dict, ctx: RunContext) -> list[Problem]:
    issues = caliber._draft_problems(SiteData(ctx.workspace, ctx.run_id), draft.model_dump(mode="json"))
    return [Problem(rule="CA-SOURCE", severity="hard", message=issue["problem"], where=issue["key"]) for issue in issues]


async def draft_manifest(item: dict, ctx: RunContext):
    checked = await ctx.ask(
        "draft-manifest", item, agent=roles.MANIFEST_DRAFTER, conversation=ctx.conversation(roles.MANIFEST_DRAFTER, key="manifest", item_key=item["key"]),
        prompt="prompts/draft-manifest.md", output_model=types.SiteManifest,
        rules=manifest_rules(ctx), fix_rounds=1, fix_prompt="prompts/draft-manifest--fix.md", keep_draft=False,
    )
    first = checked.draft or checked.value
    correction = checked.value if checked.draft is not None else None
    return await ctx.step("settle-manifest", manifest_draft.settle_manifest, ctx.workspace, ctx.run_id,
                          plain(first), plain(correction))


async def draft_assumptions(item: dict, ctx: RunContext):
    checked = await ctx.ask(
        "draft-assumptions", item, agent=roles.CALIBER_DRAFTER, conversation=ctx.conversation(roles.CALIBER_DRAFTER, key="caliber", item_key=item["key"]),
        prompt="prompts/draft-assumptions.md", output_model=types.AssumptionDraft,
        rules=sourced, fix_rounds=1, fix_prompt="prompts/draft-assumptions--fix.md", context_fields=("facts_text",),
        fix_output=types.AssumptionCorrection, apply_fix=caliber.corrected_draft, keep_draft=False,
    )
    return await ctx.step("settle-assumptions", caliber.settle_assumptions, ctx.workspace, ctx.run_id,
                          plain(checked.value), None)


@durable_flow("energy-candidates", input_model=types.CandidatesRequest, output_model=types.RecordSummary)
async def energy_candidates(request: types.CandidatesRequest, ctx: RunContext):
    run = ctx.workspace, ctx.run_id
    survey = await ctx.step("survey-energy-inputs", manifest_draft.survey_brief, *run)
    await ctx.map("manifest", survey["briefs"], draft_manifest, concurrency=1, on_error="fail")
    await ctx.step("parse-energy-inputs", prepare.parse_inputs, *run)
    await ctx.step("profile-energy-data", prepare.profile_meters, *run)
    facts = await ctx.step("caliber-facts", caliber.caliber_brief, *run)
    assumptions = await ctx.map("caliber", facts["briefs"], draft_assumptions, concurrency=1)
    await ctx.step("build-foundation", foundation.build_foundation, *run)
    await ctx.step("run-lenses", lens_step, *run)
    record = types.RecordSummary.model_validate(await ctx.step("write-run-record", write_record, *run, assumptions.errors))
    ctx.publish("record", record, contract=roles.CANDIDATE_RECORD.id)
    return record


def investigation_rules(ctx: RunContext, question: types.QuestionBrief):
    # Share one evidence view per draft. A correction can bring new receipts.
    site = diagnosis_site(ctx, REGISTER, PLAN)
    current = facts = None

    def evidence(finding):
        nonlocal current, facts
        if current is not finding:
            own = {r.receipt: as_desk_receipt(r) for r in ctx.journal(ctx.conversation_id)
                   if r.conversation_id == ctx.conversation_id and r.tool != KB_TOOL}
            numbers = numbers_of(site, own)
            value = plain(finding)
            facts = numbers, ground.finding_issues(value, numbers), set(ground.cap_issues(value, numbers))
            current = finding
        return facts

    @rule(
        "DX-FINDING", text="首选结论要写全（怎么处置、什么机制、站在什么证据或假设上），主行的建议和它撑的结论一致，分不出的行也写建议；现场问题是资料答不了的、答复会改变建议、写清答复前按哪条假设；动作是要现场动手的，waits 只写这一题的问题。"
    )
    def finding_complete(finding: types.Finding) -> list[str]:
        numbers, found, capped = evidence(finding)
        issues = ground.sent_back(found, capped)
        if finding.body.strip():
            issues.extend(dx.section_prose_issues(plain(finding), numbers))
        return issues

    @rule("DX-CLUE", text="归到这一题的线索都要回应，引〔G-n〕说它说明了什么；decisive 线索只能用执行过的回执或已核实的问卷推翻，和〔G-n〕写在同一句。")
    def clues_answered(finding: types.Finding) -> list[str]:
        numbers, _, _ = evidence(finding)
        own, near = dx.question_clues(site, question.key, numbers)
        return ground.clue_issues(finding.model_dump(mode="json"), own, near, numbers)

    @rule("DX-CAP", severity="soft", text="证据状态只能写到引到的证据撑得住的那一级；写高了，按证据封顶并排印出来。")
    def state_capped(finding: types.Finding) -> list[str]:
        _, found, capped = evidence(finding)
        return [problem for problem in found if problem in capped]

    @rule("DX-PACKED", severity="soft", text="现场问题一条只问一件事（一个对象、一个事实）；问了几件的按件数算，拆开写，或者只留最会改变建议的那一件。")
    def one_fact_an_ask(finding: types.Finding) -> list[str]:
        _, found, _ = evidence(finding)
        return [problem for problem in found if ground.PACKED in problem]

    return [finding_complete, clues_answered, state_capped, one_fact_an_ask]


@rule("DR-REWRITE", text="只按人定的改写：主数用人定的参照写，人定不保留的数不再用，不添原来没有的证据，证据状态照原来的；句柄和引用都要读得出来。")
def as_chosen(rewrite: types.SectionRewrite, request: types.RewriteRequest, ctx: RunContext) -> list[str]:
    return rewrite_problems(ctx.workspace, ctx.run_id, request.key, rewrite.model_dump(mode="json"))


def diagnosis_base(ctx: RunContext, request: types.DiagnosisRequest):
    dx.copy_source(ctx.workspace, request.source_run_id, ctx.run_id)
    write_json(SiteData(ctx.workspace, ctx.run_id).path(dx.OPTIONS_FILE), {"max_asks": request.max_asks})
    return base_step(ctx.workspace, ctx.run_id, request.mode, "person" if request.assumptions_file else "model")


def snapshot_site(ctx: RunContext):
    return types.Site(run_id=ctx.run_id, files=ctx.keep_files(_kept(ctx.run_dir)))


async def investigate(item: types.QuestionBrief, ctx: RunContext):
    checked = await ctx.ask(
        "investigate-question", item, agent=roles.DIAGNOSTICIAN, conversation=ctx.conversation(roles.DIAGNOSTICIAN, key="diagnosis-ask", item_key=item.key),
        prompt="prompts/investigate-question.md", output_model=types.Finding,
        tools=PROBES, tool_budget="tool_calls", free_rejections=1, fix_tool_budget="tool_budget", fix_extra_calls=2,
        rules=investigation_rules(ctx, item), fix_rounds=1, fix_prompt="prompts/investigate-question--fix.md",
        fix_output=types.FindingPatch, apply_fix=lambda v, patch: types.Finding.model_validate(dx.patched_finding(v, patch)),
        keep_draft=False, reasoning_effort="low",
    )
    receipts = [as_desk_receipt(r) for r in ctx.journal() if r.tool != KB_TOOL and (r.scope == ctx.scope or r.scope.startswith(ctx.scope + "/"))]
    errors = {"fix-1": checked.fix_error} if checked.fix_error and checked.draft is None else {}
    return await ctx.step("diagnosis-found", dx.finding_step, diagnosis_site(ctx, REGISTER, PLAN),
                          item.key, plain(checked.value), {}, errors, receipts)


async def write_section(item: dict, ctx: RunContext):
    @rule("DX-WRITE", text="Fix program-checked handle, citation, weekday, or wording issues in one diagnosis section")
    def section_validation(draft: types.SectionDraft) -> list[str]:
        site = diagnosis_site(ctx, REGISTER, PLAN, FINDINGS)
        return dx.section_draft_issues(site, plain(draft), item["question"])

    conversation = ctx.conversation(roles.DIAGNOSTICIAN, key="diagnosis-write-section", item_key=item["key"])
    checked = await ctx.ask("write-diagnosis-section", item, agent=roles.DIAGNOSTICIAN, conversation=conversation,
                            prompt="prompts/write-diagnosis-section.md", output_model=types.SectionDraft,
                            rules=section_validation, fix_rounds=1, fix_prompt="prompts/write-diagnosis-section--fix.md", keep_draft=True, reasoning_effort="none")
    return checked.value


async def _write_sharded(ctx: RunContext, write: types.WriteSet):
    sections = await ctx.map("sections", write.section_requests, write_section, concurrency=16)
    args = plain(write), plain(sections.results), sections.errors
    request = await ctx.step("diagnosis-synth-request", dx.synth_request_step, diagnosis_site(ctx, REGISTER, PLAN, FINDINGS), *args)
    synthesis = await ctx.ask(
        "synthesize-diagnosis", request["request"], agent=roles.DIAGNOSTICIAN,
        conversation=ctx.conversation(roles.DIAGNOSTICIAN, key="diagnosis-synthesize"),
        prompt="prompts/synthesize-diagnosis.md", output_model=types.DiagnosisSynthesis,
        reasoning_effort="none",
    )
    return types.DiagnosisReport.model_validate(await ctx.step(
        "diagnosis-assemble", dx.assemble_step, diagnosis_site(ctx, REGISTER, PLAN, FINDINGS), *args, plain(synthesis)))


def diagnosis_check(ctx: RunContext, draft: types.DiagnosisReport, written: dict):
    result = dx.check_step(diagnosis_site(ctx, REGISTER, PLAN, FINDINGS), plain(draft))
    request = written["request"] if isinstance(written.get("request"), dict) else written
    extra = dx._dx_sections_issues(draft, request)
    if extra:
        return {**result, "ok": False, "issues": [*result["issues"], *extra]}
    return result


async def review(item: dict, ctx: RunContext):
    conversation = ctx.conversation(roles.DIAGNOSTICIAN, key=REVIEW_CONVERSATION, item_key=item["key"])
    return await ctx.ask("review-diagnosis", item, agent=roles.DIAGNOSTICIAN, conversation=conversation,
                         prompt="prompts/review-diagnosis.md", output_model=types.DiagnosisReview,
                         tools=PROBES, tool_budget="tool_calls", reasoning_effort="low")


def diagnosis_fix_request(ctx: RunContext, check, draft, reviews):
    read: dict[str, list[dict]] = {}
    marker = f":{REVIEW_CONVERSATION}:"
    for entry in ctx.journal():
        if entry.tool == KB_TOOL:
            continue
        conv_id = entry.conversation_id
        if conv_id.endswith(f":{REVIEW_CONVERSATION}") or marker in conv_id:
            key = conv_id.split(marker, 1)[1] if marker in conv_id else dx.REVIEW_KEY
            read.setdefault(key, []).append(as_desk_receipt(entry))
    return dx.fix_step(diagnosis_site(ctx, REGISTER, FINDINGS), plain(check), plain(draft),
                       plain(reviews.results), reviews.errors, read)


async def fix(item: dict, ctx: RunContext):
    conversation = ctx.conversation(roles.DIAGNOSTICIAN, key="diagnosis-fix", item_key=item["key"])
    return await ctx.ask("fix-diagnosis", item, agent=roles.DIAGNOSTICIAN, conversation=conversation,
                         prompt="prompts/fix-diagnosis.md", output_model=types.DiagnosisPatch, reasoning_effort="none")


@durable_flow("energy-diagnosis", input_model=types.DiagnosisRequest, output_model=types.Summary)
async def energy_diagnosis(request: types.DiagnosisRequest, ctx: RunContext):
    base = types.BaseSet.model_validate(await ctx.step("diagnosis-base", diagnosis_base, ctx, request))
    ctx.store_set(SITE, await ctx.step("snapshot-site", snapshot_site, ctx))
    shared = ctx.conversation(roles.DIAGNOSTICIAN, key="diagnosis-base")

    site = diagnosis_site(ctx)
    given = next(iter(sorted((site.root / PERSON_REGISTER).glob("*"))), None)

    assumptions = proposed = None
    if base.register_from != "person":
        if base.mode == "questions":
            proposed = assumptions = await ctx.ask(
                "plan-diagnosis-combined", base.assume_request, agent=roles.DIAGNOSTICIAN, conversation=shared,
                prompt="prompts/plan-diagnosis-combined.md", output_model=types.AssumptionsAndPlan,
                reasoning_effort="low")
        else:
            assumptions = await ctx.ask(
                "draft-diagnosis-assumptions", base.assume_request, agent=roles.DIAGNOSTICIAN, conversation=shared,
                prompt="prompts/draft-diagnosis-assumptions.md", output_model=types.RegisterDraft,
                reasoning_effort="low")
    register = await ctx.step("diagnosis-assume", assume_step, site, plain(assumptions), given)
    ctx.store_set(REGISTER, register)

    plan, findings, errors = None, {}, {}
    if base.mode == "questions":
        if proposed is None:
            proposed = await ctx.ask("plan-diagnosis", register["plan_request"], agent=roles.DIAGNOSTICIAN,
                                     conversation=shared, prompt="prompts/plan-diagnosis.md",
                                     output_model=types.DiagnosisPlan, reasoning_effort="low")
        plan = types.QuestionSet.model_validate(await ctx.step(
            "diagnosis-plan", dx.plan_step, diagnosis_site(ctx, REGISTER), plain(proposed)))
        ctx.store_set(PLAN, plan)
        found = await ctx.map("questions", plan.questions, investigate, concurrency=16)
        findings, errors = found.results, found.errors

    write = types.WriteSet.model_validate(await ctx.step(
        "diagnosis-write-request", dx.write_step, diagnosis_site(ctx, REGISTER), plain(plan), plain(findings), errors))
    ctx.store_set(FINDINGS, write)
    if write.sharded:
        draft = await _write_sharded(ctx, write)
    else:
        draft = await ctx.ask("write-diagnosis", write.request, agent=roles.DIAGNOSTICIAN,
                              conversation=ctx.conversation(roles.DIAGNOSTICIAN, key="diagnosis-write"),
                              prompt="prompts/write-diagnosis.md", output_model=types.DiagnosisReport,
                              reasoning_effort="low")
    check = types.DiagnosisCheck.model_validate(await ctx.step(
        "diagnosis-check", diagnosis_check, ctx, draft, write.request, code_digest="v1"))
    reviews = await ctx.map("reviews", check.review_requests, review, concurrency=16)
    fixes = types.FixSet.model_validate(await ctx.step("diagnosis-fix-request", diagnosis_fix_request, ctx, check, draft, reviews))
    patches = await ctx.map("patches", fixes.requests, fix, concurrency=16)
    summary = types.Summary.model_validate(await ctx.step(
        "diagnosis-settle", dx.settle_step, diagnosis_site(ctx, REGISTER, PLAN, FINDINGS),
        plain(draft), plain(check), plain(fixes), plain(patches.results), patches.errors, write.request))
    ctx.publish("diagnosis", summary, contract=roles.DIAGNOSIS.id)
    return summary


async def rewrite_one(item: dict, ctx: RunContext):
    checked = await ctx.ask(
        "rewrite-diagnosis-section", types.RewriteRequest.model_validate(item), agent=roles.DIAGNOSTICIAN,
        conversation=ctx.conversation(roles.DIAGNOSTICIAN, key="diagnosis-rewrite", item_key=item["key"]),
        prompt="prompts/rewrite-diagnosis-section.md", output_model=types.SectionRewrite,
        rules=as_chosen, fix_rounds=1, fix_prompt="prompts/rewrite-diagnosis-section--fix.md", keep_draft=False, reasoning_effort="low")
    return types.Rewritten(key=item["key"], rewrite=plain(checked.value))


@durable_flow("energy-diagnosis-report", input_model=types.DiagnosisReportRequest, output_model=types.Summary)
async def energy_diagnosis_report(request: types.DiagnosisReportRequest, ctx: RunContext):
    run = ctx.workspace, ctx.run_id
    choice = await ctx.step("diagnosis-choose", choose_step, *run, plain(request))
    rewrites = await ctx.map("rewrite", choice["requests"], rewrite_one, concurrency=8)
    summary = types.Summary.model_validate(await ctx.step(
        "diagnosis-formal", formal_step, *run, choice, plain(rewrites.results), rewrites.errors))
    ctx.publish("report", summary, contract=roles.DIAGNOSIS_REPORT.id)
    return summary
