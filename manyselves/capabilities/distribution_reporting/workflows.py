"""Durable report preparation, delivery and writing-method entrypoints."""

from __future__ import annotations

import asyncio
import json
from functools import partial
from typing import Any

from manyselves.kernel.definitions import TaskImageInput
from manyselves.runtime.artifacts.content_store import ContentAddressedStore
from manyselves.runtime.durable import BusinessError, Problem, RunContext, durable_flow, rule
from manyselves.runtime.durable import _to_json as plain
from manyselves.runtime.input_snapshot import RunInputSnapshotStore, snapshot_content

from .domain.evidence_readiness import (
    apply_evidence_decision,
    evaluate_evidence_readiness,
    reprepare_input,
)
from .domain.photo_bindings import runtime_photo_ids
from .ledger_workflow import report_ledger
from .roles import METHOD_CURATOR, PHOTO_READER, RESULT
from .runtime import entrypoint_tools as entry
from .runtime import render_existing as rendering
from .runtime.lesson_triage import LessonTriageTools, lesson_root, reporting_run_id
from .runtime.models.evidence_readiness import EvidenceReadinessInput
from .runtime.models.photo_reading import PHOTO_READING_LANES
from .runtime.models.preparation import PreparationContext
from .runtime.photo_reading import PhotoReadingTools
from .runtime.preparation_snapshot import PreparationSnapshotStore
from .runtime.preparation_tools import build_preparation_tools
from .runtime.run_taxonomy import with_project_taxonomy, with_run_taxonomy
from .runtime.storage import ReportingStore
from .runtime.template_skills import TemplateSkillTools, template_ref
from .types import (
    Decision,
    FullReportRequest,
    PhotoSubmission,
    Preparation,
    ReportOutput,
    RoleSubmission,
    Triage,
)
from .types import ExtractionRequest as TemplateSkillRequest
from .types import RenderRequest as RenderExistingRequest
from .types import RenderResult as RenderExistingOutput
from .types import SkillCandidates as TemplateSkillOutput
from .types import TriageRequest as LessonTriageRequest
from .types import TriageResult as LessonTriageOutput


async def reporting_preparation(context: PreparationContext, ctx: RunContext) -> PreparationContext:
    workspace = ctx.workspace
    store = ReportingStore(workspace)
    tools = build_preparation_tools(
        workspace=workspace,
        input_snapshot=RunInputSnapshotStore(workspace).load,
        snapshot_content=partial(snapshot_content, workspace, ContentAddressedStore(workspace)),
        runtime_photo_ids=runtime_photo_ids,
        store=store,
        global_knowledge_root=ctx.knowledge_root,
    )
    for operation in (
        tools.build_manifest,
        tools.prepare_report_taxonomy,
        tools.parse_artifacts,
        tools.normalize_evidence,
        tools.evaluate_coverage,
        tools.load_special_topic_plan,
        PreparationSnapshotStore(store).persist,
        tools.finalize_preparation,
    ):
        context = await ctx.step(operation.__name__, with_run_taxonomy(operation, workspace), context, output_model=Preparation)
    return context


async def evidence_readiness(context: PreparationContext, ctx: RunContext) -> PreparationContext:
    attempt = 0
    while True:
        state = evaluate_evidence_readiness(EvidenceReadinessInput(
            run_id=context.run_id, request=context.request, coverage_matrix=context.coverage_matrix, preparation_context=context,
        ))
        if state.route == "ask":
            ctx.publish("readiness", state, contract="evidence-readiness-result")
            decision = await ctx.wait_input(
                f"evidence-readiness-decision-{attempt}", prompt="Evidence readiness decision",
                contract=Decision.__contract__, schema=Decision.model_json_schema(),
            )
            state = apply_evidence_decision(state, Decision.model_validate(decision))
        if state.route in ("block", "stop"):
            raise BusinessError("evidence readiness blocked the workflow")
        if state.route != "prepare":
            return entry.attach_readiness_preparation(state)
        attempt += 1
        context = await reporting_preparation(reprepare_input(state), ctx.child(f"supplement-{attempt}"))


async def photo_reading(context: PreparationContext, ctx: RunContext):
    photos = PhotoReadingTools(ctx.workspace, ReportingStore(ctx.workspace))
    plan = await ctx.step("prepare-photo-reading", photos.prepare, context)
    sem = asyncio.Semaphore(24)

    async def read_one(lane_id: str, item: dict[str, Any]):
        async with sem:
            photo_id = item["photo_id"]
            reader = ctx.conversation(PHOTO_READER, key=f"photo-reading-lane-{lane_id}", item_key=photo_id)
            result = await ctx.ask(
                "photo-reading", item, agent=PHOTO_READER, conversation=reader, prompt="prompts/photo-reading.md",
                output_model=PhotoSubmission, reasoning_effort="none", attention_budget_tokens=50000, max_output_tokens=4096,
                image=TaskImageInput(path_field="photo_path", media_type_field="media_type"),
                step_key=ctx.step_key(f"photo-reading:{lane_id}:{photo_id}"),
            )
            return lane_id, photos.accept({"item": item, "result": plain(result)})

    outcomes: dict[str, list[dict[str, Any]]] = {}
    if photos.requires_agent(plan):
        work = [
            (lane_id, item)
            for lane_id in PHOTO_READING_LANES
            for item in photos.select_lane({"plan": plan, "lane_id": lane_id})
        ]
        done = vars(await ctx.parallel(**{f"p_{i}": read_one(lane_id, item) for i, (lane_id, item) in enumerate(work)}))
        outcomes = {lane_id: [] for lane_id in PHOTO_READING_LANES}
        for i in range(len(work)):
            lane_id, reading = done[f"p_{i}"]
            outcomes[lane_id].append(reading)
    return await ctx.step("reduce-photo-reading", photos.reduce, {"plan": plan, "outcomes": outcomes})


@durable_flow("full-report", input_model=FullReportRequest, output_model=ReportOutput)
async def full_report(request: FullReportRequest, ctx: RunContext) -> ReportOutput:
    inputs = request.model_dump(mode="python", exclude={"revision"})
    run = entry.initialize_reporting_run({"run_id": ctx.run_id, "request": inputs})
    prepared = await reporting_preparation(run.preparation_context, ctx)
    checked = await evidence_readiness(prepared, ctx)
    await photo_reading(checked, ctx)
    state = entry.build_reporting_state(entry.attach_preparation({"context": run, "preparation": checked}))
    result = await report_ledger(state, request.revision, ctx)
    ctx.publish("result", result, contract=RESULT.id)
    return result


@durable_flow("render-existing", input_model=RenderExistingRequest, output_model=RenderExistingOutput)
async def render_existing(request: RenderExistingRequest, ctx: RunContext) -> RenderExistingOutput:
    internal = rendering.RenderExistingRequest.model_validate(plain(request))
    prepare = partial(rendering.prepare_step, workspace=ctx.workspace)
    render = partial(rendering.render_step, workspace=ctx.workspace)
    context = await ctx.step("prepare-render-existing", with_run_taxonomy(prepare, ctx.workspace), {"run_id": ctx.run_id, "request": internal})
    result = await ctx.step("render-existing", with_run_taxonomy(render, ctx.workspace), plain(context))
    output = RenderExistingOutput.model_validate(plain(result))
    ctx.publish("result", output, contract=RenderExistingOutput.__contract__)
    return output


def _template_call(ctx, method, **values):
    operation = getattr(TemplateSkillTools(ctx.workspace), method)
    return with_project_taxonomy(operation, ctx.workspace)(plain(values))


def _lesson_call(ctx, method, **values):
    operation = getattr(LessonTriageTools(ctx.workspace), method)
    return with_run_taxonomy(operation, ctx.workspace)(plain(values))


def _once(ctx: RunContext, name: str, answer: Any, compute: Any) -> dict[str, Any]:
    value = answer.model_dump(mode="json")
    key = json.dumps(value, sort_keys=True, ensure_ascii=False)
    cached = getattr(ctx, name, None)
    if cached is None:
        cached = {}
        setattr(ctx, name, cached)
    if key not in cached:
        cached[key] = compute(value)
    return cached[key]


def _role(submission: RoleSubmission, packet: dict, ctx: RunContext) -> dict[str, Any]:
    return _once(ctx, "_role_checks", submission, lambda value: _template_call(ctx, "accept", item=packet, submission=value, template_ref=template_ref(ctx.run_id)))


@rule(
    "TR-ENTRY",
    text="每条条目要过程序核对：use 是本角色可用的用途，locator 是本角色小节里的坐标，quote 在该坐标处逐字找得到（至少六个字），text 和 applies_when 里没有模板的数值、编号和专家版项目的实际，写后果的条目写出前提。没过的条目退回。",
)
def entries_hold(submission: RoleSubmission, packet: dict, ctx: RunContext) -> list[Problem]:
    record = _role(submission, packet, ctx)["revision_input"]
    return [Problem(rule="TR-ENTRY", severity="hard", message="；".join(item["reasons"]), where=f"entries[{item['index']}]（{item['locator']}）") for item in record["rejected"]]


@rule("TR-COVER", text="每个有内容的小节至少有一条通过核对的条目，或放进 skipped 写明原因；required 的用途至少有一条通过核对的条目。缺的退回。")
def roles_covered(submission: RoleSubmission, packet: dict, ctx: RunContext) -> list[Problem]:
    found = _role(submission, packet, ctx)
    record = found["revision_input"]
    problems = [Problem(rule="TR-COVER", severity="hard", message="这一节还没有通过核对的条目，也不在 skipped 里", where=number) for number in record["uncovered_sections"]]
    problems += [Problem(rule="TR-COVER", severity="hard", message="这个用途是 required，还没有一条通过核对的条目", where=use) for use in record["missing_uses"]]
    if not found["passed"] and not problems and not record["rejected"]:
        problems.append(Problem(rule="TR-COVER", severity="hard", message="没有一条通过核对的条目"))
    return problems


TEMPLATE_ROLE = [entries_hold, roles_covered]


def _triage(triage: Triage, packet: dict, ctx: RunContext) -> dict[str, Any]:
    source = packet["source_run_id"]
    context = {"run_id": ctx.run_id, "source_run_id": source, "reporting_run_id": reporting_run_id(ctx.workspace, source),
               "packet": packet, "terms_ref": f"{lesson_root(ctx.run_id)}/run-terms.json"}
    return _once(ctx, "_triage_checks", triage, lambda value: _lesson_call(ctx, "check", context=context, triage=value))


@rule(
    "LT-ITEM",
    text="每项要过程序核对：finding_ids 是 findings 里有的编号；教训写了 roles 且都是写作角色的编号，error_type 和 rule 里没有数值、编号和本次运行的对象，trigger 合乎 triggers 的说明，error_type 不和已采用的教训重复。没过的项退回。",
)
def items_hold(triage: Triage, packet: dict, ctx: RunContext) -> list[Problem]:
    record = _triage(triage, packet, ctx)["revision_input"]
    return [Problem(rule="LT-ITEM", severity="hard", message="；".join(item["reasons"]), where=f"items[{item['index']}]（{'、'.join(item['finding_ids'])}）") for item in record["problems"]]


@rule("LT-ROUTED", text="每条意见都要出现在某一项的 finding_ids 里。没分流的退回。")
def all_routed(triage: Triage, packet: dict, ctx: RunContext) -> list[Problem]:
    return [Problem(rule="LT-ROUTED", severity="hard", message="这条意见还没有分流", where=finding) for finding in _triage(triage, packet, ctx)["revision_input"]["unrouted_findings"]]


LESSON_TRIAGE = [items_hold, all_routed]


@durable_flow("extract-template-skills", input_model=TemplateSkillRequest, output_model=TemplateSkillOutput)
async def extract_template_skills(request: TemplateSkillRequest, ctx: RunContext) -> TemplateSkillOutput:
    context = await ctx.step("prepare-template-extraction", _template_call, ctx, "prepare", run_id=ctx.run_id, request=request)

    async def extract(item, ctx):
        role_id = item["role_id"]
        role = ctx.conversation(METHOD_CURATOR, key="template-role", item_key=role_id)
        checked = await ctx.ask(
            "extract-template-role", item, agent=METHOD_CURATOR, conversation=role, prompt="prompts/extract-template-role.md",
            output_model=RoleSubmission, rules=TEMPLATE_ROLE, fix_rounds=1,
            fix_prompt="prompts/extract-template-role--fix.md", keep_draft=False,
        )
        return await ctx.step("close-template-role", _template_call, ctx, "close", role_id=role_id,
                              submission=checked.value, revised=checked.draft is not None, template_ref=context["template_ref"])

    roles = await ctx.map("template-roles", context["roles"], extract, key="role_id", concurrency=4)
    result = await ctx.step("render-template-skills", _template_call, ctx, "render", context=context, extractions=roles.results, errors=roles.errors)
    output = TemplateSkillOutput.model_validate(result)
    ctx.publish("result", output, contract=TemplateSkillOutput.__contract__)
    return output


@durable_flow("triage-writing-lessons", input_model=LessonTriageRequest, output_model=LessonTriageOutput)
async def triage_writing_lessons(request: LessonTriageRequest, ctx: RunContext) -> LessonTriageOutput:
    context = await ctx.step("prepare-lesson-triage", _lesson_call, ctx, "prepare", run_id=ctx.run_id, request=request)
    reviewer = ctx.conversation(METHOD_CURATOR, key="lesson-triage")
    checked = await ctx.ask(
        "triage-lessons", context["packet"], agent=METHOD_CURATOR, conversation=reviewer, prompt="prompts/triage-lessons.md",
        output_model=Triage, rules=LESSON_TRIAGE, fix_rounds=1,
        fix_prompt="prompts/triage-lessons--fix.md", keep_draft=False,
    )
    result = await ctx.step("close-lesson-triage", _lesson_call, ctx, "close", context=context, triage=checked.value, revised=checked.draft is not None)
    output = LessonTriageOutput.model_validate(result)
    ctx.publish("result", output, contract=LessonTriageOutput.__contract__)
    return output
