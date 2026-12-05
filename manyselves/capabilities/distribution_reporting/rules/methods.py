"""The program's checks of the method curator's answers, as rules: what each finds goes back once in the curator's conversation.

A role's entries are checked against the template the extraction froze
(``run_root(run id)/template.docx``) and the role's sections; a triage
against the findings and object names of the report run it reads.  The
checks are the ones the flows' program steps made (``accept-template-entries``,
``check-lesson-triage``), worded per rule.
"""

from __future__ import annotations

import json
from typing import Any

from manyselves.packkit import Problem, RuleContext, rule

from ..steps.lessons import triage_check
from ..steps.template_skills import role_check
from ..types import RoleSubmission, Triage


def _once(ctx: RuleContext, name: str, answer: Any, compute: Any) -> dict[str, Any]:
    """The program's check of one version of an answer, made once for the rules that read it."""

    value = answer.model_dump(mode="json")
    key = json.dumps(value, sort_keys=True, ensure_ascii=False)
    cached = getattr(ctx, name, None)
    if cached is None:
        cached = {}
        setattr(ctx, name, cached)
    if key not in cached:
        cached[key] = compute(value)
    return cached[key]


def _role(submission: RoleSubmission, ctx: RuleContext) -> dict[str, Any]:
    packet = ctx.inputs["packet"].model_dump(mode="json")
    return _once(ctx, "_role_checks", submission,
                 lambda value: role_check(ctx.legacy.workspace, ctx.run_id, packet, value))


@rule(
    "TR-ENTRY",
    text="每条条目要过程序核对：use 是本角色可用的用途，locator 是本角色小节里的坐标，quote 在该坐标处逐字找得到（至少六个字），"
         "text 和 applies_when 里没有模板的数值、编号和专家版项目的实际，写后果的条目写出前提。没过的条目退回。",
)
def entries_hold(submission: RoleSubmission, ctx: RuleContext) -> list[Problem]:
    record = _role(submission, ctx)["revision_input"]
    return [
        Problem(rule="TR-ENTRY", severity="hard", message="；".join(item["reasons"]),
                where=f"entries[{item['index']}]（{item['locator']}）")
        for item in record["rejected"]
    ]


@rule(
    "TR-COVER",
    text="每个有内容的小节至少有一条通过核对的条目，或放进 skipped 写明原因；required 的用途至少有一条通过核对的条目。缺的退回。",
)
def roles_covered(submission: RoleSubmission, ctx: RuleContext) -> list[Problem]:
    found = _role(submission, ctx)
    record = found["revision_input"]
    problems = [
        Problem(rule="TR-COVER", severity="hard", message="这一节还没有通过核对的条目，也不在 skipped 里", where=number)
        for number in record["uncovered_sections"]
    ]
    problems += [
        Problem(rule="TR-COVER", severity="hard", message="这个用途是 required，还没有一条通过核对的条目", where=use)
        for use in record["missing_uses"]
    ]
    if not found["passed"] and not problems and not record["rejected"]:
        problems.append(Problem(rule="TR-COVER", severity="hard", message="没有一条通过核对的条目"))
    return problems


TEMPLATE_ROLE = [entries_hold, roles_covered]


def _triage(triage: Triage, ctx: RuleContext) -> dict[str, Any]:
    packet = ctx.inputs["packet"].model_dump(mode="json")
    return _once(ctx, "_triage_checks", triage,
                 lambda value: triage_check(ctx.legacy.workspace, ctx.run_id, packet, value))


@rule(
    "LT-ITEM",
    text="每项要过程序核对：finding_ids 是 findings 里有的编号；教训写了 roles 且都是写作角色的编号，error_type 和 rule 里没有数值、"
         "编号和本次运行的对象，trigger 合乎 triggers 的说明，error_type 不和已采用的教训重复。没过的项退回。",
)
def items_hold(triage: Triage, ctx: RuleContext) -> list[Problem]:
    record = _triage(triage, ctx)["revision_input"]
    return [
        Problem(rule="LT-ITEM", severity="hard", message="；".join(item["reasons"]),
                where=f"items[{item['index']}]（{'、'.join(item['finding_ids'])}）")
        for item in record["problems"]
    ]


@rule("LT-ROUTED", text="每条意见都要出现在某一项的 finding_ids 里。没分流的退回。")
def all_routed(triage: Triage, ctx: RuleContext) -> list[Problem]:
    return [
        Problem(rule="LT-ROUTED", severity="hard", message="这条意见还没有分流", where=finding)
        for finding in _triage(triage, ctx)["revision_input"]["unrouted_findings"]
    ]


LESSON_TRIAGE = [items_hold, all_routed]
