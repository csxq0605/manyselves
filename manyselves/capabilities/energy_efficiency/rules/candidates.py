"""The program's checks of the candidates' drafters, as rules: what each check finds goes back once in the drafter's conversation."""

from __future__ import annotations

import json
from typing import Any

from manyselves.packkit import Problem, RuleContext, rule

from ..domain.analysis import check_event, check_look
from ..domain.caliber import _draft_problems
from ..domain.desk import as_desk_receipt
from ..domain.manifest_draft import try_manifest
from ..domain.requests import AssumptionDraft
from ..domain.store import SiteData
from ..domain.submissions import JudgmentSubmission, LookPlan, ResidualSubmission
from ..types import SiteManifest


def _trial(manifest: SiteManifest, ctx: RuleContext) -> dict[str, Any]:
    """The program's trial read of the folder with this manifest (once per version)."""

    value = manifest.model_dump(mode="json")
    key = json.dumps(value, sort_keys=True, ensure_ascii=False)
    cached = getattr(ctx, "_manifest_trials", {})
    if key not in cached:
        cached[key] = try_manifest(ctx.legacy.workspace, ctx.run_id, value)
        ctx._manifest_trials = cached  # type: ignore[attr-defined] - the two rules read one trial
    return cached[key]


@rule(
    "MF-READ",
    text="读法要读得出：程序按它试读每块表、生产记录、日历、电价、问卷和台账，读的时候出错的地方退回。",
)
def reads(manifest: SiteManifest, ctx: RuleContext) -> list[str]:
    return list(_trial(manifest, ctx)["blocking"])


@rule(
    "MF-ODD",
    text="读得出的也要像样：一条记录都读不出的表、累计和区间读数写反、时间间隔不齐、长表里还有值没写成表、生产记录读不出批次或一半以上批次的时间读不出、production_machines 写了生产记录里没有的机台，也退回；你仍认为原来的写法对时可以保留，在 assumptions 里写明为什么。",
)
def looks_right(manifest: SiteManifest, ctx: RuleContext) -> list[str]:
    return list(_trial(manifest, ctx)["issues"])


MANIFEST = [reads, looks_right]


@rule(
    "CA-SOURCE",
    text="依据和表要对得上：basis_fact_ids 只写 fact_ids 里的编号或问卷行编号，meter_ids 和 objects 的 meters 只写 meters 里的表；objects 的 ref 是问卷里有的行，quote 是那一行答复的原话，value 在 quote 里。对不上的退回一次。",
)
def sourced(draft: AssumptionDraft, ctx: RuleContext) -> list[Problem]:
    issues = _draft_problems(SiteData(ctx.legacy.workspace, ctx.run_id), draft.model_dump(mode="json"))
    return [Problem(rule="CA-SOURCE", severity="hard", message=issue["problem"], where=issue["key"]) for issue in issues]


CALIBER = [sourced]


def _look_check(answer: LookPlan | ResidualSubmission, ctx: RuleContext, *, plan: bool) -> dict[str, Any]:
    """The program's check of a system's plan or of a residual round (``check_look``), once per version."""

    value = answer.model_dump(mode="json")
    key = json.dumps(value, sort_keys=True, ensure_ascii=False)
    cached = getattr(ctx, "_look_checks", {})
    if key not in cached:
        cached[key] = check_look(ctx.legacy.workspace, ctx.run_id, ctx.inputs["brief"].key, value, plan=plan)
        ctx._look_checks = cached  # type: ignore[attr-defined] - the hard and the soft rule read one check
    return cached[key]


def _problems(entries: list[dict[str, str]], rule_id: str, severity: str) -> list[Problem]:
    return [Problem(rule=rule_id, severity=severity, message=entry["problem"], where=entry["key"]) for entry in entries]  # type: ignore[arg-type]


@rule(
    "LK-PLAN",
    text="计划要交代全：differences 里每一条都被一项采用或写进 set_aside，一条差额只归一项、编号是本系统的；每项有差额或规格；触发各有一条处置；mechanisms 至少一条；规格编译得过、选出的时段不是空的；问卷编号存在，写成已核实的要是已核实的。没过的先退回计划，不用重写各项。",
)
def plan_complete(plan: LookPlan, ctx: RuleContext) -> list[Problem]:
    return _problems(_look_check(plan, ctx, plan=True)["issues"], "LK-PLAN", "hard")


@rule("LK-NUMBER", severity="soft", text="规格的 why 和各项的文字里不写程序没算过的数：数由程序在全期算。")
def plan_numbers(plan: LookPlan, ctx: RuleContext) -> list[Problem]:
    return _problems(_look_check(plan, ctx, plan=True)["hints"], "LK-NUMBER", "soft")


LOOK_PLAN = [plan_complete, plan_numbers]


@rule(
    "RS-ROUND",
    text="每片各有一条处置，处置对应的项和规格写全；差额编号是这些表上的、没被采用过，一条差额只归一项；每项的原因至少一条不是损耗；规格只用 axes 里的维度、算得出，参照规格挂在一个项上，编号不和已交过的重复；问卷编号存在、quote 是答复原话。没过的退回一次。",
)
def round_complete(answer: ResidualSubmission, ctx: RuleContext) -> list[Problem]:
    return _problems(_look_check(answer, ctx, plan=False)["issues"], "RS-ROUND", "hard")


@rule("RS-NUMBER", severity="soft", text="规格的 why 和各项的文字里不写程序没算过的数：数由程序在全期算。")
def round_numbers(answer: ResidualSubmission, ctx: RuleContext) -> list[Problem]:
    return _problems(_look_check(answer, ctx, plan=False)["hints"], "RS-NUMBER", "soft")


RESIDUAL = [round_complete, round_numbers]


def _card_check(submission: JudgmentSubmission, ctx: RuleContext) -> dict[str, Any]:
    """The segment's check kept to this event (``check_event``), with the receipts this conversation can cite, once per version."""

    value = submission.model_dump(mode="json")
    key = json.dumps(value, sort_keys=True, ensure_ascii=False)
    cached = getattr(ctx, "_card_checks", {})
    if key not in cached:
        request = ctx.inputs["request"]
        receipts = [as_desk_receipt(entry) for entry in ctx.receipts]
        cached[key] = check_event(ctx.legacy.workspace, ctx.run_id, request.key, request.event, value, receipts)
        ctx._card_checks = cached  # type: ignore[attr-defined] - the hard and the soft rule read one check
    return cached[key]


@rule(
    "JG-CARD",
    text="卡要合上面的规则：这一件的每一行恰好写进一张卡、不写别的件的行；每张卡恰好一行是载体；参照档是 levels 里的 label 或 other；"
    "写 kept 的原因有和随机对照比过的“是”或已核实问卷行的原话，检验为“否”、问卷理解和数据对不上的不写 kept；证据等级写现场支持的有已核实问卷行的原话，quote 是答复原话；"
    "检修、改造类措施依赖一个检验支持的原因；本表前后台阶（L7）的行写 step_change，台阶日期和表名照抄；单段台阶或平台期的行写 scope；"
    "grade 的必要证据逐条写，写了有的引出处，保留的竞争解释写最小补证，有特征视角（L8）的行写全天气、实际服务需求、控制和计量；"
    "cites 和 related 里的编号是这次运行里有的。没合的退回一次。",
)
def card_complete(submission: JudgmentSubmission, ctx: RuleContext) -> list[Problem]:
    return _problems(_card_check(submission, ctx)["issues"], "JG-CARD", "hard")


@rule(
    "JG-NOTE",
    severity="soft",
    text="卡上写的数和程序算的对不上；必要证据只引了没执行或失败的回执（程序不算作有）；判为季节性或计划性的台阶，而程序的作息事实不是避开全厂停（这一行保持原筛选）。",
)
def card_notes(submission: JudgmentSubmission, ctx: RuleContext) -> list[Problem]:
    return _problems(_card_check(submission, ctx)["hints"], "JG-NOTE", "soft")


CARD = [card_complete, card_notes]
