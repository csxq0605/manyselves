"""The program's checks of the candidates' drafters, as rules: what each check finds goes back once in the drafter's conversation."""

from __future__ import annotations

import json
from typing import Any

from manyselves.packkit import Problem, RuleContext, rule

from ..domain.caliber import _draft_problems
from ..domain.manifest_draft import try_manifest
from ..domain.requests import AssumptionDraft
from ..domain.store import SiteData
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
