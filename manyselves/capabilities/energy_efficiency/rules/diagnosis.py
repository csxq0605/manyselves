"""The program's check of one investigated question, as rules.

They are the check the diagnosis ran before (``finding_issues`` and
``clue_issues``), split by what it did with each kind: what the model can
settle by looking it up goes back once (hard); what the program caps or
counts by itself (a state written too high, several facts asked in one line)
is only said, and the finding is kept with it (soft).  Each rule reads the
receipts of the question's own conversation, as the desk kept them, and the
site, the register and the plan from the Run's store.
"""

from __future__ import annotations

import json
from typing import Any

from manyselves.packkit import RuleContext, rule

from ..domain import diagnosis_ground as ground
from ..domain.desk import as_desk_receipt
from ..domain.diagnosis import question_clues
from ..domain.diagnosis_assume import numbers_of
from ..domain.store import SiteData
from ..steps.diagnosis import PLAN, REGISTER, diagnosis_site
from ..types import Finding


def _site(ctx: RuleContext) -> SiteData:
    """The site with the register and the plan, as the question's step reads them (``investigate_question``'s ``reads``)."""

    cached = getattr(ctx, "_diagnosis_site", None)
    if cached is None:
        cached = diagnosis_site(ctx, REGISTER, PLAN)
        ctx._diagnosis_site = cached  # type: ignore[attr-defined] - the four rules read one site
    return cached


def _numbers(ctx: RuleContext) -> Any:
    """The numbers a finding may name: the run's, and the receipts of this question's own calls (not of the plan before it)."""

    cached = getattr(ctx, "_diagnosis_numbers", None)
    if cached is None:
        own = [entry for entry in ctx.receipts if getattr(entry, "conversation_id", None) == ctx.conversation_id]
        cached = numbers_of(_site(ctx), {entry.receipt: as_desk_receipt(entry) for entry in own})
        ctx._diagnosis_numbers = cached  # type: ignore[attr-defined] - the four rules check one version against the same numbers
    return cached


def _issues(finding: Finding, ctx: RuleContext) -> tuple[list[str], set[str]]:
    """Everything the check finds in the finding, and the states it caps by itself."""

    value = finding.model_dump(mode="json")
    key = json.dumps(value, sort_keys=True, ensure_ascii=False)
    cached = getattr(ctx, "_diagnosis_issues", {})
    if key not in cached:
        numbers = _numbers(ctx)
        cached[key] = (ground.finding_issues(value, numbers), set(ground.cap_issues(value, numbers)))
        ctx._diagnosis_issues = cached  # type: ignore[attr-defined]
    return cached[key]


@rule("DX-FINDING", text="首选结论要写全（怎么处置、什么机制、站在什么证据或假设上），主行的建议和它撑的结论一致，分不出的行也写建议；现场问题是资料答不了的、答复会改变建议、写清答复前按哪条假设；动作是要现场动手的，waits 只写这一题的问题。")
def finding_complete(finding: Finding, ctx: RuleContext) -> list[str]:
    found, capped = _issues(finding, ctx)
    return [problem for problem in found if problem not in capped and ground.PACKED not in problem]


@rule("DX-CLUE", text="归到这一题的线索都要回应，引〔G-n〕说它说明了什么；decisive 线索只能用执行过的回执或已核实的问卷推翻，和〔G-n〕写在同一句。")
def clues_answered(finding: Finding, ctx: RuleContext) -> list[str]:
    numbers = _numbers(ctx)
    own, near = question_clues(_site(ctx), ctx.inputs["question"].key, numbers)
    return ground.clue_issues(finding.model_dump(mode="json"), own, near, numbers)


@rule("DX-CAP", severity="soft", text="证据状态只能写到引到的证据撑得住的那一级；写高了，按证据封顶并排印出来。")
def state_capped(finding: Finding, ctx: RuleContext) -> list[str]:
    found, capped = _issues(finding, ctx)
    return [problem for problem in found if problem in capped]


@rule("DX-PACKED", severity="soft", text="现场问题一条只问一件事（一个对象、一个事实）；问了几件的按件数算，拆开写，或者只留最会改变建议的那一件。")
def one_fact_an_ask(finding: Finding, ctx: RuleContext) -> list[str]:
    found, _capped = _issues(finding, ctx)
    return [problem for problem in found if ground.PACKED in problem]


INVESTIGATION = [finding_complete, clues_answered, state_capped, one_fact_an_ask]
