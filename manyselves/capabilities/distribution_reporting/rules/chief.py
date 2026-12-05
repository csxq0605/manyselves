"""The program's check of chapter 3's tables, as the chief's rule: what it finds goes back once in the chief's conversation.

The check is the one the flow's program step made (``check-chief-tables``
on a chapter 3 just written): against the settled ledger this version's
finalize step wrote (the Run's ``ledger/judgments.json``, named on the
chief's step with the other files the check reads)
and the action groups the chief was given, with the run's slots and
instruction texts.  A finding is
one problem at its place (3.1, 3.2, row_ids, a text field); a blocking one
is hard.
"""

from __future__ import annotations

import json
from typing import Any

from manyselves.packkit import Problem, RuleContext, rule

from ..steps.chief import chapter_3_check
from ..types import ChiefChapter3


@rule(
    "CH-TABLES",
    text="第三章交上来后先核对程序能定的部分：action_groups 每组在 actions 里写一条、组编号照抄，不写不存在的组；"
         "组内判断行的时限不止一种的要写 interim，措施只写本组判断行给的时限；有措施的判断行都进入 3.2；"
         "只引用台账里有的判断行；cross_findings 引用两个以上模块的现有判断行，conclusion 原样写进正文；"
         "action_lead 不画表格；占位符都能填值，一个对象的数值占位符不放在另一个对象旁边；不照抄写作说明。没过的退回。",
)
def chapter_3_tables(chapter3: ChiefChapter3, ctx: RuleContext) -> list[Problem]:
    chief_input = ctx.inputs["chief_input"]
    found = chapter_3_check(ctx.legacy, ctx.run_id, _plain(chief_input), chapter3.model_dump(mode="json"))
    return [
        Problem(
            rule="CH-TABLES",
            severity="hard" if finding.get("severity") == "blocking" else "soft",
            message=finding["problem"] + (f"（建议：{suggestion}）" if (suggestion := finding.get("suggestion")) else ""),
            where=key,
        )
        for key, finding in found["findings"].items()
    ]


def _plain(value: Any) -> Any:
    if hasattr(value, "model_dump"):
        return value.model_dump(mode="json")
    return json.loads(json.dumps(value, ensure_ascii=False))


CHIEF_TABLES = [chapter_3_tables]
