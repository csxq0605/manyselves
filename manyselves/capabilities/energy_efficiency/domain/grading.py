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
- the same rule for the two states that close an event, 未见异常 and 不适用
  (2026-11-29).  The 0.5 reviewer applies it to every conclusion that cites a
  loss card, not to 支持 alone (``challenger.md:7``: 必要证据是否齐备——缺项不得
  PASS; ``investigator.md:20``: 缺项写进 limitations 或 unresolved，不据此升格结论
  强度), and the knowledge base holds the closing side to it as well: a
  necessary service needs its evidence (4.6.1: 服务对象、最低标准、适用时窗、
  质量/安全依据、实际服务量和负责人确认; 必要服务量不能直接等于整条现状曲线) and
  where necessity is unclear the event stays open (4.2 step 2: 必要服务存在与
  供给过量可以并存，需要拆分可观察边界; 6.3 证据不足、继续未决).  A closing state
  with an item of its anchor not present, or with a competing explanation
  still retained, is shown as 缺条件 (the 0.5 acceptance table's 不足时允许的
  结果：保留疑似/缺条件) beside the model's word, with what is missing.  One fact
  of the program's own lets a closing state stand without that: the carrier's
  difference cannot be told apart from nothing (screen S6: it is under the
  identifiable error, or the reference is no better than a random one; on a cross-line row, its own
  higher_than_peers test against shuffled batches came out 否; KB 3.4.9 :1025,
  step 7 :1927).
  A favourable reference leaving too little, or the most conservative one
  leaving none, is not such a fact: it says the conclusion turns on the
  reference, to be shown (step 7 :1929; :993 最小值不天然优于其他参照), not that
  nothing is there.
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
CLOSING = ("no_anomaly", "not_applicable")
# The S6 branches that say the difference cannot be told apart from nothing (``screen.S6_BRANCHES``).  The most
# conservative reference leaving none is a sensitivity since 2026-11-30 (知识库 993、1929), not one of them.
INDISTINCT = ("below_error", "random_as_strong")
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


CITABLE = "frames 里这一件的 cite（行、项、差额、行上的检验 T:行编号:原因编号）、citable 里的编号（事件、问卷行、口径推断、对象属性、触发、剩余片）、本卡新写的检验（T:原因编号）或本段回执（R…）"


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


def _peers_no_better(carrier: Candidate, entry: dict[str, Any]) -> bool:
    """A cross-line row (L3) whose own difference the program tested against shuffled batches, and found no larger than chance."""

    return (
        carrier.lens == "L3"
        and entry.get("candidate") == carrier.id
        and entry.get("type") == "higher_than_peers"
        and entry.get("result") == "contradicts"
        and entry.get("baseline", True)
        and entry.get("basis") is None
        and carrier.details.get("group") in (entry.get("measured") or {})
    )


def checked_state(
    carrier: Candidate,
    card: dict[str, Any] | None,
    screen: dict[str, Any],
    tests: list[dict[str, Any]],
    receipts: dict[str, dict[str, Any]],
    facts: dict[str, Any],
    lenses: set[str] | None = None,
) -> dict[str, Any]:
    """The model's state for an event, and the state its evidence reaches by the 0.5 rule (支持, and the closing states); the reasons when they differ.

    ``screen`` is the carrier's; ``tests`` are the cause tests on every row of the card; ``lenses`` the lenses of
    the card's rows.  Since the check sends back only structural problems (2026-11-29), what the card leaves out is
    counted here as missing: an evidence item of the anchor the card does not list, a cite the run does not have
    (dropped before this), and on a card with a feature row (L8) a competing kind it does not list.
    """

    if not card:
        return {"model": None, "checked": "not_checked", "checked_label": GRADE_STATES["not_checked"], "short": ["没有判断"]}
    parsed = EventJudgment.model_validate(card)
    state = parsed.grade.state
    short: list[str] = []

    def holds(refs: list[str]) -> bool:
        return any(ref not in receipts or receipts[ref]["state"] == "ran" for ref in refs)

    def evidence_short() -> list[str]:
        found = []
        grade = parsed.grade
        if not grade.necessary_evidence:
            found.append("没写必要证据")
        lacking = [entry.item for entry in grade.necessary_evidence if entry.status != "present" or not holds(entry.cites)]
        written = {_same(entry.item) for entry in grade.necessary_evidence}
        lacking += [item for item in kb_items().get(grade.anchor, {}).get("evidence_items", []) if _same(item) not in written]
        if lacking:
            found.append("必要证据没齐：" + "、".join(lacking))
        retained = [entry.explanation for entry in grade.competing if entry.status == "retained"]
        if retained:
            found.append("竞争解释没排除：" + "、".join(retained))
        if "L8" in (lenses or set()):
            listed = {entry.kind for entry in grade.competing}
            unlisted = [COMPETING_KINDS[kind] for kind in FEATURE_KINDS if kind not in listed]
            if unlisted:
                found.append("特征视角的行没列的竞争解释：" + "、".join(unlisted))
        return found

    if state in CLOSING:
        indistinct = [branch for branch in (screen.get("measured") or {}).get("s6", []) if branch in INDISTINCT]
        indistinct += ["peers_as_random" for entry in tests if _peers_no_better(carrier, entry)]
        short = [] if indistinct else evidence_short()
        checked = "missing_conditions" if short else state
        return {"model": state, "model_label": GRADE_STATES[state], "checked": checked, "checked_label": GRADE_STATES[checked], "short": short}
    if state == "supported":
        if screen.get("rule") in ("S4", "S5"):
            short.append(f"这块表的事实没过（{screen['rule']}：{screen.get('reason', '')}）")
        short += evidence_short()
        tested = any(entry.get("result") == "supports" and entry.get("baseline", True) and entry.get("basis") is None for entry in tests)
        tested = tested or any(receipt_supports(receipts.get(ref)) for ref in cited(parsed))
        if not tested:
            short.append("没有和随机对照比过、结果为“是”的检验（只描述的“是”、未执行或失败的回执都不算）")
        if not any(confirmed_quote(cause.basis, facts) for cause in parsed.causes):
            short.append("没有已核实的问卷原话（知识库 5.4：支持要“数据推断且现场证据支持”）")
    checked = "suspected" if short else state
    return {"model": state, "model_label": GRADE_STATES[state], "checked": checked, "checked_label": GRADE_STATES[checked], "short": short}


def check_lead(check: dict[str, Any]) -> str:
    """How the program's check is introduced where it differs from the model's state; empty where they agree."""

    if not check.get("model") or check.get("checked") == check.get("model"):
        return ""
    if check["model"] == "supported":
        return "按 0.5 的规则只到疑似："
    return f"按 0.5 的规则不能结案（缺项不得通过），程序列为{check['checked_label']}："


def cite_labels(refs: list[str], receipts: dict[str, dict[str, Any]]) -> list[str]:
    """Each cited id with what it is worth: a receipt says whether it ran; anything else is the program's or the survey's."""

    return [f"{ref}（{receipt_label(receipts.get(ref))}）" if re.fullmatch(r"R\d+", ref) else ref for ref in refs]


__all__ = ["CLOSING", "FEATURE_KINDS", "INDISTINCT", "STATE_ORDER", "check_lead", "checked_state", "cite_labels", "cited", "grade_issues", "kb_competing", "kb_items", "scope_problem"]
