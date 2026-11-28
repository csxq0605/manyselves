"""The model's grading of an event, checked by the program (2026-11-28).

The person decided the grading uses the six mechanism states of EveryMe 0.5
(``prompts/diagnostic_formal/investigator.md:20``: 未见异常、疑似、支持、不适用、
缺条件、未检查) with the knowledge base's step 4 (the anchored loss item's
necessary evidence) and step 5 (competing explanations, 5.5).  The model
suggests; the person decides validity, importance and what is kept.

What the program does with a grade, and nothing more:

- whether it is complete: every necessary evidence item of the anchored KB
  item answered, a retained competing explanation with its smallest
  evidence to collect, the cited ids exist; on a feature row (L8) weather,
  service demand, control and metering among the competing explanations
  (KB 1.3.1 is unknown on every object, see ``features.ENVIRONMENT``);
- how far the evidence reaches for 支持, as the 0.5 reviewer and program do
  (``challenger.md:7``: 必要证据不齐、竞争解释没逐一排除不得判支持；证据只到观察层
  的最多疑似; ``formal_machine.py:335-341`` caps the state by the evidence):
  the carrier's meter facts hold (no S4 or S5), every necessary evidence item present
  on something other than a receipt that did not run, no competing
  explanation retained, a test that came out 是 against shuffled data, and a
  verified survey quote (KB 5.4 数据推断且现场证据支持).  A 支持 short of that
  is shown as 疑似 beside the model's word, with what is missing.  Whether
  the cited evidence really meets an item, or the anchor is right, the
  program cannot tell: that is the person's.
"""

from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

from .desk import receipt_label, receipt_supports
from .lenses import Candidate
from .screen import single_segment
from .specs import confirmed_quote
from .submissions import COMPETING_KINDS, GRADE_STATES, OUTSIDE_KB, EventJudgment, RowRole

# The order the choice table groups its events in by default (2026-11-28 the person chose state groups, then kWh):
# the events the model finds most like a loss first, then the ones that need data, then the ones it finds normal or
# not a loss, and the events nobody graded last.  This order is the program's choice and is written in the workbook.
STATE_ORDER = ("supported", "suspected", "missing_conditions", "no_anomaly", "not_applicable", "not_checked")
FEATURE_KINDS = ("weather", "service_demand", "control", "metering")
_SPACE = re.compile(r"\s+")


@lru_cache(maxsize=1)
def kb_items() -> dict[str, dict[str, Any]]:
    data = yaml.safe_load(Path(__file__).with_name("kb_categories.yaml").read_text(encoding="utf-8"))
    return {entry["id"]: entry for entry in data["categories"]}


@lru_cache(maxsize=1)
def kb_competing() -> dict[str, Any]:
    """KB 5.5, row by row as written: the phenomenon, the competing explanations to keep, the smallest record or test."""

    return yaml.safe_load(Path(__file__).with_name("kb_competing.yaml").read_text(encoding="utf-8"))


def _same(text: str) -> str:
    return _SPACE.sub("", text).casefold()


def cited(card: EventJudgment) -> list[str]:
    grade = card.grade
    return [*grade.cites, *(ref for entry in grade.necessary_evidence for ref in entry.cites), *(ref for entry in grade.competing for ref in entry.cites)]


CITABLE = "行、差额、项、事件、问卷行、口径推断（A…、D…）、触发（T-…）、剩余片、本件原因的检验（T:原因编号，或 T:行编号:原因编号）或本段回执（R…）"


def scope_problem(candidate: Candidate, role: RowRole) -> str | None:
    """A single window of the feature lens says what it supports and what it lacks beyond it (2026-11-28 Q1); no other row does."""

    segment = single_segment(candidate)
    if segment and role.scope is None:
        return "特征视角（L8）的单段台阶或平台期要写 scope：这段观测支持什么（supports）、外推到这段以外缺什么（extrapolation_missing）"
    if not segment and role.scope is not None:
        return "scope 只给特征视角（L8）的单段台阶和平台期写，这一行不写"
    return None


def grade_issues(rows: list[Candidate], card: EventJudgment, known: set[str], receipts: dict[str, dict[str, Any]]) -> tuple[list[str], list[str]]:
    """What is missing from an event's grade (sent back once) and what the program notes beside it (hints)."""

    problems: list[str] = []
    hints: list[str] = []
    grade = card.grade
    items = kb_items()
    if grade.anchor != OUTSIDE_KB and grade.anchor not in items:
        problems.append(f"机制锚 {grade.anchor!r} 不是 kb 里损耗项的 id，也不是“{OUTSIDE_KB}”")
    elif grade.anchor in items:
        written = {_same(entry.item) for entry in grade.necessary_evidence}
        missing = [item for item in items[grade.anchor].get("evidence_items", []) if _same(item) not in written]
        if missing:
            problems.append(f"机制锚 {grade.anchor} 的必要证据要逐条写（有、缺或用不上），照抄原文，没写的：{missing}")
    elif not grade.necessary_evidence:
        problems.append(f"机制锚是“{OUTSIDE_KB}”时，写你认为这个机制必要的证据，逐条：有、缺或用不上")
    for entry in grade.necessary_evidence:
        if entry.status == "present" and not entry.cites:
            problems.append(f"必要证据“{entry.item}”写了有，要在 cites 里引出处")
        elif entry.status == "present" and all(ref in receipts and receipts[ref]["state"] != "ran" for ref in entry.cites):
            hints.append(f"必要证据“{entry.item}”只引了没执行或失败的回执（{'、'.join(entry.cites)}）：程序不把它算作有")
    for entry in grade.competing:
        if entry.status == "retained" and not entry.minimal_evidence.strip():
            problems.append(f"竞争解释“{entry.explanation}”保留，要写最小补证（minimal_evidence）")
    unknown = sorted({ref for ref in cited(card) if ref not in known})
    if unknown:
        problems.append(f"cites 里的 {unknown} 不是这次运行里的编号；能引的是{CITABLE}")
    if any(row.lens == "L8" for row in rows):
        kinds = {entry.kind for entry in grade.competing}
        lacking = [COMPETING_KINDS[kind] for kind in FEATURE_KINDS if kind not in kinds]
        if lacking:
            problems.append(
                "有特征视角（L8）的行的件要把天气、实际服务需求、控制和计量都列为竞争解释（排除、保留或不可能适用，都写理由；保留的写最小补证）；"
                f"这块表的 1.3.1 环境耦合是未知。没列的：{lacking}"
            )
    return problems, hints


def checked_state(
    carrier: Candidate,
    card: dict[str, Any] | None,
    screen: dict[str, Any],
    tests: list[dict[str, Any]],
    receipts: dict[str, dict[str, Any]],
    facts: dict[str, Any],
) -> dict[str, Any]:
    """The model's state for an event, and the state its evidence reaches by the 0.5 rule for 支持; the reasons when they differ.

    ``screen`` is the carrier's; ``tests`` are the cause tests on every row of the card.
    """

    if not card:
        return {"model": None, "checked": "not_checked", "checked_label": GRADE_STATES["not_checked"], "short": ["没有判断"]}
    parsed = EventJudgment.model_validate(card)
    state = parsed.grade.state
    short: list[str] = []
    if state == "supported":
        if screen.get("rule") in ("S4", "S5"):
            short.append(f"这块表的事实没过（{screen['rule']}：{screen.get('reason', '')}）")
        if not parsed.grade.necessary_evidence:
            short.append("没写必要证据")

        def holds(refs: list[str]) -> bool:
            return any(ref not in receipts or receipts[ref]["state"] == "ran" for ref in refs)

        lacking = [entry.item for entry in parsed.grade.necessary_evidence if entry.status != "present" or not holds(entry.cites)]
        if lacking:
            short.append("必要证据没齐：" + "、".join(lacking))
        retained = [entry.explanation for entry in parsed.grade.competing if entry.status == "retained"]
        if retained:
            short.append("竞争解释没排除：" + "、".join(retained))
        tested = any(entry.get("result") == "supports" and entry.get("baseline", True) and entry.get("basis") is None for entry in tests)
        tested = tested or any(receipt_supports(receipts.get(ref)) for ref in cited(parsed))
        if not tested:
            short.append("没有和随机对照比过、结果为“是”的检验（只描述的“是”、未执行或失败的回执都不算）")
        if not any(confirmed_quote(cause.basis, facts) for cause in parsed.causes):
            short.append("没有已核实的问卷原话（知识库 5.4：支持要“数据推断且现场证据支持”）")
    checked = "suspected" if short else state
    return {"model": state, "model_label": GRADE_STATES[state], "checked": checked, "checked_label": GRADE_STATES[checked], "short": short}


def cite_labels(refs: list[str], receipts: dict[str, dict[str, Any]]) -> list[str]:
    """Each cited id with what it is worth: a receipt says whether it ran; anything else is the program's or the survey's."""

    return [f"{ref}（{receipt_label(receipts.get(ref))}）" if re.fullmatch(r"R\d+", ref) else ref for ref in refs]


__all__ = ["FEATURE_KINDS", "STATE_ORDER", "checked_state", "cite_labels", "cited", "grade_issues", "kb_competing", "kb_items", "scope_problem"]
