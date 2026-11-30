"""The run record (运行记录) of one run, and the register the choice table, the evidence cards and the report are made from.

Since 2026-11-28 a person decides on events, not rows (``cards``): the choice
table (选择表) and the evidence cards (证据卡) are written by ``choices``.  This
module builds the register (``register.json``, one source for all of them)
and writes the run record: everything the run computed, row by row, for
whoever wants to retrace it.  One row per row of a loss item (an item on one
meter): who proposed it, how it was found and the thinking, what the program
computed over the whole period (excess under each level, share, overlap,
decomposition, stability), the program's check facts and screening (facts,
never a decision), and what the event card says of the row (its event, its
relation to it, the reference the model finds comparable).  The rows come in
the order of the choice table's events.  Beside it:

- 损耗项: one line per item: who proposed it, its rows, the excess it accounts
  for, how it was found, the thinking, the causes and the tests;
- 程序差额: every difference the lenses computed, which item adopted it, or
  why the analyst set it aside;
- 覆盖与剩余: per meter, energy no lens looked at, the differences, the items
  by screening result, and the residual nobody explained;
- 剩余片: the largest unexplained pieces;
- 触发与处置: where the program sent the model and what it answered;
- 规格: every spec, what the program computed from it, and the YAML a person
  can paste into the preferences (P39 / P40) to make it a rule;
- 饱和: lenses in the order they add the most, independent discoveries, the
  residual rounds;
- 现场清单: every site question;
- the company model and the preferences as before.
"""

from __future__ import annotations

import hashlib
import html
from pathlib import Path
from typing import Any

import numpy as np
from openpyxl import Workbook
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.styles import Alignment, Font, PatternFill

from .analysis import BRIEFS_DIR, looks_of, probe_results, proposal_tests
from .cards import FIRST_LOOK_RULE, event_entries, row_views, settled_cards
from .desk import receipt_label
from .events import load_events
from .foundation import load_model
from .grading import STATE_ORDER, check_lead
from .items import SET_ASIDE_REASONS
from .ledger import Ledger, compose, system_of, union_of
from .lenses import LENSES
from .model_sheets import add_model_sheets
from .preparation import PARAMETERS, PREFERENCES_BOOK, ROLES, write_preferences_book
from .probes import result_label
from .screen import INVALID, PENDING, RULES, VALID
from .specs import (
    SPEC_KINDS,
    Basis,
    DriverSpec,
    GroupingSpec,
    ReferenceSpec,
    ResidualSpec,
    basis_text,
    driver_fit,
    parse_spec,
    reference_candidates,
    residual_mask,
    rule_snippet,
)
from .store import SiteData, read_json, write_json
from .submissions import (
    COMPETING_KINDS,
    EVIDENCE_LEVELS,
    GRADE_STATES,
    PRIORITIES,
    RELATIONS,
    STEP_CAUSES,
    SUGGESTIONS,
    EventJudgment,
    JudgmentSubmission,
)

SCHEMA = "manyselves.energy.register.4"
DECISION_LABELS = {"keep": "保留", "drop": "不保留", "needs_data": "需补资料"}
LABEL_DECISIONS = {label: decision for decision, label in DECISION_LABELS.items()}
LEDGER_SHEET = "全部行"
ID_HEADER = "编号"
CODE_HEADER = "核对码"
CHOICE_HEADER = "取舍"
NOTE_HEADER = "理由"
LEVEL_HEADER = "选定参照或载体"
PRIORITY_HEADER = "业务优先级"
FILL_HEADERS = (CHOICE_HEADER, NOTE_HEADER, LEVEL_HEADER, PRIORITY_HEADER)
EVENT_GROUP = "事件卡（模型，未核实）"
GROUP_COLORS = {
    "项": "DDEBF7",
    "提项（模型，未核实）": "E2EFDA",
    "计算": "EDEDED",
    "筛选": "FCE4D6",
    EVENT_GROUP: "E2EFDA",
}
EVIDENCE_STATUS = {"present": "有", "missing": "缺", "not_applicable": "用不上"}
COMPETING_STATUS = {"excluded": "已排除", "retained": "保留", "not_applicable": "不适用"}
ORDER_NOTE = (
    "默认排序：程序先放先看块（模型建议不保留的件，按载体行默认参照下的超出从大到小），再放其余的件；其余的件先按模型建议的机制状态分组，组的顺序是 " + " → ".join(GRADE_STATES[key] for key in STATE_ORDER)
    + "（没有判断的件在“未检查”）；组内先放载体行进电量合计的件、再放不进合计的件（费用上限、账实不符：和别的行不同口径），各自按载体行默认参照下的超出从大到小。"
    "这个组序是程序选的（像损耗的先看，要补资料的其次，像正常或不是损耗的再次，没人判断的最后），不是业务优先级；业务优先级由人填在“业务优先级”栏。"
    "分级是模型的建议：“程序核对”一栏照 EveryMe 0.5 的规则写出“支持”还缺什么、“未见异常”“不适用”缺什么不能结案（列为缺条件），只列出，不改组；有效性、重要性和留不留由人定。"
)
THRESHOLDS_NOTE = (
    "这一页列出这次按默认值用了的待标定、待确认的数（偏好文件里 calibration 写的状态）。知识库要求门槛按项目标定："
    "“暂不具备数值依据的参数标‘待标定’，写明标定测点与方法”（2285）；“阈值由历史、工艺和试验标定，不能将案例P25、2%/5%或某小时数直接迁移”（2376）；"
    "“没有通用项目阈值时默认无预设”（763）。这些数只用来定位、排序和组织，不判掉行（2026-11-30）。"
    "默认参照取 P25（P24、P28）是程序设定：知识库 1924 不主张固定“最小值优先”或默认 P25/P10，参照应按样本资格和可比域选；每件的各档参照都列在选择表里，人可以换。"
    "要改哪个数，写进分析偏好（preferences.yaml 或 分析偏好.xlsx），在同一运行编号上续跑。"
)
CAUSE_KINDS = {"loss": "浪费", "necessary": "必要", "data": "数据", "external": "外部驱动"}
CAUSE_STATUS = {"open": "未定", "kept": "保留", "dropped": "放弃"}
MEASURE_TYPES = {"management": "管理", "operation": "运行调整", "control": "控制改造", "repair": "检修", "retrofit": "改造"}
DISPOSITIONS = {
    "necessary_service": "必要服务",
    "possible_waste": "可能浪费",
    "comparable_group": "能比",
    "driver": "别的驱动",
    "needs_data": "要补资料",
    "not_a_problem": "看不出问题",
    "explained": "已解释（模型）",
    "new_item": "提了项",
    "cannot_tell": "看不出",
}
MECHANISM_OUTCOMES = {"item": "提了项", "no_evidence": "数据里没看到", "not_applicable": "不适用", "site_question": "转现场问题"}
PAGE_STYLE = """
body{font-family:system-ui,-apple-system,'PingFang SC','Microsoft YaHei',sans-serif;max-width:1040px;margin:0 auto;padding:16px;line-height:1.6;color:#1f2328;background:#fff}
h1{font-size:1.5rem}h2{font-size:1.2rem;margin-top:2rem}h3{font-size:1.05rem}
.item{border:1px solid #d0d7de;border-radius:8px;padding:12px 16px;margin:12px 0}
.check{border-collapse:collapse;margin:8px 0;font-size:.85rem;display:block;overflow-x:auto}.check td,.check th{border:1px solid #d0d7de;padding:4px 6px;vertical-align:top;text-align:left}
.warn{color:#9a6700}.note{color:#57606a;font-size:.85rem}
@media (prefers-color-scheme: dark){body{background:#0d1117;color:#e6edf3}.item,.check td,.check th{border-color:#30363d}.note{color:#8b949e}.warn{color:#d29922}}
"""


def check_code(run_id: str, item_id: str) -> str:
    return hashlib.sha1(f"{run_id}:{item_id}".encode()).hexdigest()[:6]


def _e(value: Any) -> str:
    return html.escape("" if value is None else str(value))


# Texts ---------------------------------------------------------------------------


def levels_text(item: dict[str, Any]) -> str:
    return "；".join(
        f"{'【默认】' if level['label'] == item['default_level'] else ''}{level['label']}：{level['reference']} → {level['excess_kwh']:,.0f} kWh"
        for level in item["levels"]
    )


def range_text(item: dict[str, Any]) -> str:
    values = [level["excess_kwh"] for level in item["levels"]]
    if len(values) < 2:
        return ""
    return f"参照换档 {min(values):,.0f}–{max(values):,.0f} kWh"


def decomposition_text(item: dict[str, Any]) -> str:
    part = item.get("decomposition") or {}
    if not part.get("excess_kwh"):
        return ""
    texts = [f"{part['hours']:g} 小时，平均超出 {part['mean_excess_kw']} kW，{part['days']} 天（{part['first_day']} 至 {part['last_day']}）"]
    if part.get("plant_stop_share") is not None:
        texts.append(f"全厂停时占 {part['plant_stop_share']:.0%}")
    if part.get("top_days_share") is not None:
        texts.append(f"最多的两成天数占 {part['top_days_share']:.0%}")
    weekdays = part.get("weekday_share") or {}
    if weekdays:
        top = max(weekdays, key=lambda key: weekdays[key] or 0)
        texts.append(f"星期{top}最多（{weekdays[top]:.0%}）")
    clock = part.get("clock_share") or {}
    if clock:
        top = max(clock, key=lambda key: clock[key] or 0)
        texts.append(f"{top}最多（{clock[top]:.0%}）")
    if part.get("production_correlation") is not None:
        texts.append(f"和产线逐日电量秩相关 {part['production_correlation']}")
    change = part.get("change")
    if change:
        texts.append(f"变化最大的分界 {change['date']}：之前日均 {change['before_kwh_per_day']} kWh，之后 {change['after_kwh_per_day']} kWh")
    batches = part.get("batches")
    if batches:
        texts.append(
            f"高于参照的 {batches['above']} 批对其余 {batches['rest']} 批：运行功率 {batches['run_kw_above']} 对 {batches['run_kw_rest']} kW，"
            f"单位数量运行时长 {batches['hours_per_unit_above']} 对 {batches['hours_per_unit_rest']} h"
        )
    return "；".join(texts)


def stability_text(item: dict[str, Any]) -> str:
    steady = item.get("stability") or {}
    texts = []
    if steady.get("split_day"):
        texts.append(f"以 {steady['split_day']} 分前后两半：{steady['first_half_kwh']:,.0f} / {steady['second_half_kwh']:,.0f} kWh")
    if steady.get("largest_day_share") is not None:
        texts.append(f"最大一天 {steady['largest_day']} 占 {steady['largest_day_share']:.0%}")
    shift = steady.get("shift") or {}
    if shift.get("change_share") is not None:
        texts.append(f"时段提前、推后一格：{shift['earlier_kwh']:,.0f} / {shift['later_kwh']:,.0f} kWh（最多变 {shift['change_share']:.0%}）")
    return "；".join(texts)


def set_aside_text(item: dict[str, Any]) -> str:
    """What the analyst wrote when it left a large difference out of every item: an opinion, never screened."""

    entry = item.get("set_aside")
    if not entry:
        return ""
    return f"{SET_ASIDE_REASONS.get(entry.get('reason'), entry.get('reason', ''))}：{entry.get('note', '')}（{entry.get('origin', '')}）"


def _test_text(test: dict[str, Any] | None) -> str:
    """A test as data, not as a verdict on the cause: what was checked and what the data shows."""

    if not test:
        return ""
    return f"；检验 {test['type']}（数据形态）：{result_label(test)}" + (f"（{test['why']}）" if test.get("why") else "")


def _cause_text(cause: dict[str, Any], entries: list[dict[str, Any]], status: bool) -> str:
    """One cause with its test and its basis; the survey's own words apart from the analyst's reading, and the data beside the reading."""

    test = next((entry for entry in entries if entry["cause"] == cause["id"] and entry.get("basis") is None), None)
    readings: list[dict[str, Any] | None] = [None] * len(cause.get("basis", []))
    for entry in entries:
        if entry["cause"] == cause["id"] and entry.get("basis") is not None and entry["basis"] < len(readings):
            readings[entry["basis"]] = entry
    basis = basis_text([Basis.model_validate(entry) for entry in cause.get("basis", [])], readings)
    kind = CAUSE_KINDS.get(cause["kind"], cause["kind"]) + (f"·{CAUSE_STATUS.get(cause.get('status', 'open'))}" if status else "")
    return f"{cause['id']} [{kind}] {cause['cause']}{_test_text(test)}" + (f"；依据：{basis}" if basis else "")


def proposal_cause_text(item: dict[str, Any]) -> str:
    entries = item.get("proposal_tests", [])
    return "；".join(_cause_text(cause, entries, status=False) for cause in item.get("proposal", {}).get("causes", []))


def step_fact_text(item: dict[str, Any]) -> str:
    """A step row's (L7) facts the program gives: when the rise falls, whether it came back down, other meters stepping then."""

    if item.get("lens") != "L7":
        return ""
    details = item.get("details") or {}
    texts = []
    schedule = details.get("schedule") or {}
    if schedule.get("text"):
        texts.append(f"作息：{schedule['text']}")
    revert = details.get("revert") or {}
    if revert.get("text"):
        texts.append(f"回落：{revert['text']}")
    together = details.get("together")
    if together is not None:
        near = together.get("meters") or []
        listed = "、".join(f"{entry['meter']} {entry['name']}（{entry['date']}，整周打乱后同样大的占 {entry['share_as_large_shuffled']}）" for entry in near)
        texts.append(f"同期：{listed}" if near else f"同期：本视角看过的别的表，前后 {together.get('window_days')} 天内没有台阶")
    return "；".join(texts)


def step_cause_text(item: dict[str, Any]) -> str:
    """What the model said a step row (L7) is, with its basis: an opinion, read by the screening only for S14."""

    change = (item.get("judgment") or {}).get("step_change")
    if not change:
        return ""
    basis = basis_text([Basis.model_validate(entry) for entry in change.get("basis", [])])
    return f"{STEP_CAUSES.get(change['cause'], change['cause'])}：{change['reason']}" + (f"；依据：{basis}" if basis else "")


def screen_reason_text(item: dict[str, Any]) -> str:
    screen = item["screen"]
    return screen["reason"] + (f"；{screen['note']}" if screen.get("note") else "")


def overlap_text(item: dict[str, Any]) -> str:
    return "；".join(f"{entry['id']} {entry['kwh']:,.0f} kWh" for entry in item.get("overlaps", [])[:5])


def facts_text(item: dict[str, Any]) -> str:
    return "；".join(fact["text"] for fact in item["screen"].get("facts", []))


def event_overlap_text(item: dict[str, Any]) -> str:
    return "；".join(
        f"和 {entry['id']}（{entry['lens']} {entry['lens_name']}，{entry['selection']}）共用 {entry['kwh']:,.0f} kWh，占本行 {entry['share_of_this']:.0%}、占它 {entry['share_of_other']:.0%}"
        for entry in item.get("event_overlaps", [])
    )


def _receipt_text(entry: dict[str, Any]) -> str:
    trace = entry.get("trace") or {}
    records = "；".join(
        f"{record['file']}" + (f"（{record['sheet']}）" if record.get("sheet") else "") + f" {record['time_column']}/{record['value_column']}"
        + (f" 筛 {record['filter']}" if record.get("filter") else "") + f" {record['from']}–{record['to']} {record['readings']} 条"
        + (f" sha256 {record['sha256'][:12]}…" if record.get("sha256") else "")
        for record in trace.get("records", [])
    )
    request = entry.get("request") or {}
    what = request.get("test", {}).get("type") if request.get("test") else ("问卷理解对照" if request.get("reading") else f"取数 {request.get('meter', '')} {request.get('start', '')}–{request.get('end', '')}")
    result = f"：{entry.get('result_label')}" if entry.get("result_label") else (f"：共 {entry.get('total_kwh'):,.1f} kWh" if entry.get("total_kwh") is not None else "")
    why = f"（{entry['why']}）" if entry.get("why") and entry["state"] != "ran" else ""
    return f"{entry['receipt']} {what} {entry.get('state_label', entry['state'])}{result}{why}" + (f"；原始记录 {records}" if records else "")


def cite_text(refs: list[str], receipts: dict[str, dict[str, Any]]) -> str:
    return "、".join(f"{ref}（{receipt_label(receipts.get(ref))}）" if ref in receipts else ref for ref in refs)


def card_grade_texts(entry: dict[str, Any]) -> dict[str, str]:
    """An event's grading, one text per part: the model's state, the program's check (支持 and the closing states), the anchor and the evidence."""

    card = entry.get("card") or {}
    grade = card.get("grade")
    check = entry.get("grade_check") or {}
    receipts = {receipt["receipt"]: receipt for receipt in entry.get("segment_receipts", [])}
    texts = {"state": check.get("model_label") or GRADE_STATES["not_checked"], "check": "；".join(check.get("short", [])), "anchor": "", "evidence": "", "competing": "", "confidence": "", "receipts": ""}
    if check_lead(check):
        texts["check"] = check_lead(check) + texts["check"]
    if not grade:
        return texts
    texts["anchor"] = grade["anchor"]
    texts["evidence"] = "；".join(
        f"[{EVIDENCE_STATUS[item['status']]}] {item['item']}" + (f"（{cite_text(item['cites'], receipts)}）" if item.get("cites") else "") + f"：{item['note']}"
        for item in grade.get("necessary_evidence", [])
    )
    texts["competing"] = "；".join(
        f"[{COMPETING_KINDS.get(item['kind'], item['kind'])}·{COMPETING_STATUS[item['status']]}] {item['explanation']}：{item['how']}"
        + (f"；最小补证：{item['minimal_evidence']}" if item.get("minimal_evidence") else "")
        for item in grade.get("competing", [])
    )
    texts["confidence"] = grade.get("confidence", "")
    texts["receipts"] = "；".join(_receipt_text(receipt) for receipt in entry.get("receipts", []))
    return texts


def card_grade_summary(entry: dict[str, Any]) -> str:
    """One line: the state, the anchor, how many evidence items are there or missing, the competing explanations."""

    card = entry.get("card") or {}
    grade = card.get("grade")
    check = entry.get("grade_check") or {}
    if not grade:
        return f"{GRADE_STATES['not_checked']}（{'；'.join(check.get('short', []))}）"
    evidence = grade.get("necessary_evidence", [])
    competing = grade.get("competing", [])
    count = {key: sum(1 for item in evidence if item["status"] == key) for key in EVIDENCE_STATUS}
    rival = {key: sum(1 for item in competing if item["status"] == key) for key in COMPETING_STATUS}
    text = (
        f"{check.get('model_label')}；机制锚 {grade['anchor']}；必要证据 有 {count['present']}、缺 {count['missing']}、用不上 {count['not_applicable']}；"
        f"竞争解释 已排除 {rival['excluded']}、保留 {rival['retained']}、不适用 {rival['not_applicable']}"
    )
    if check_lead(check):
        text += "；程序核对：" + check_lead(check).rstrip("：") + "（" + "；".join(check.get("short", [])) + "）"
    return text


def _cause_line(cause: dict[str, Any], entries: list[dict[str, Any]]) -> str:
    row = cause.get("row")
    text = _cause_text(cause, [entry for entry in entries if row is None or entry.get("candidate") == row], status=True)
    level = EVIDENCE_LEVELS.get(cause.get("level", ""), "")
    return text + (f"；证据等级：{level}" if level else "") + (f"；反对：{cause['against']}" if cause.get("against") else "") + (f"（在 {row} 上）" if row else "")


def card_texts(entry: dict[str, Any]) -> dict[str, str]:
    """The model's text of an event card, each part once; empty when the event was not judged."""

    card = entry.get("card")
    keys = ("title", "sentence", "thinking", "causes", "suggestion", "attention", "questions", "measures", "priority", "related", "note")
    if not card:
        return {key: "" for key in keys}
    tests = [test for test in entry.get("tests", []) if test.get("candidate") in entry["row_ids"]]
    carrier_tests = [test for test in tests if test.get("candidate") == entry["carrier"]]
    causes = [_cause_line(cause, carrier_tests if cause.get("row") in (None, entry["carrier"]) else tests) for cause in card.get("causes", [])]
    measures = [
        f"[{MEASURE_TYPES.get(measure['type'], measure['type'])}] {measure['action']}（{ROLES.get(measure['owner_role'], measure['owner_role'])}"
        + (f"，依赖 {'、'.join(measure['depends_on'])}" if measure.get("depends_on") else "")
        + "）"
        for measure in card.get("measures", [])
    ]
    return {
        "title": card["title"],
        "sentence": card["sentence"],
        "thinking": card["thinking"],
        "causes": "；".join(causes),
        "suggestion": f"{SUGGESTIONS[card['suggestion']]}：{card['suggestion_reason']}",
        "attention": card["attention"],
        "questions": "；".join(question_text(question) for question in card.get("site_questions", [])),
        "measures": "；".join(measures),
        "priority": f"{PRIORITIES[card['priority']]}：{card['priority_reason']}",
        "related": "、".join(card.get("related", [])),
        "note": card.get("note", ""),
    }


def question_text(question: dict[str, Any]) -> str:
    return f"{question['question']}（问{ROLES.get(question['ask_role'], question['ask_role'])}）"


def row_view_texts(item: dict[str, Any]) -> dict[str, str]:
    """What the event card says of one row: its card, its relation, the reference the model finds comparable, the scope of a window."""

    view = item.get("judgment") or {}
    if not view:
        return {"event": item.get("card_id") or "", "relation": "", "reference": "", "scope": ""}
    scope = view.get("scope")
    return {
        "event": item.get("card_id") or view.get("event", ""),
        "relation": RELATIONS.get(view.get("relation") or "", ""),
        "reference": f"{view.get('reference_choice')}：{view.get('reference_reason')}",
        "scope": f"支持：{scope['supports']}；外推缺：{scope['extrapolation_missing']}" if scope else "",
    }


# Register ------------------------------------------------------------------------


def _items(
    site: SiteData,
    ledger: Ledger,
    views: dict[str, dict[str, Any]],
    tests: dict[str, list[dict[str, Any]]],
    proposed: dict[str, list[dict[str, Any]]],
) -> list[dict[str, Any]]:
    """The rows of the loss items, as the cards, the run record and the report read them.

    ``views``: row id → what its event card says of it (``cards.row_views``).
    """

    from .probes import decompose

    grid = ledger.grid
    rows = []
    for candidate in ledger.candidates:
        screen = ledger.screening[candidate.id]
        values = [level["excess_kwh"] for level in candidate.levels]
        energy = grid.total(candidate.meter)
        overlaps = ledger.overlaps.get(candidate.id, [])
        part = decompose(grid, candidate, ledger.lens_run.batches)
        item = ledger.items.get(candidate.item or "", {})
        proposal = item.get("proposal", {})
        steady = candidate.details.get("stability") or {}
        rows.append(
            {
                "id": candidate.id,
                "check_code": check_code(site.run_id, candidate.id),
                "item": candidate.item,
                "item_title": proposal.get("title", ""),
                "origin": item.get("origin", ""),
                "item_source": item.get("source", "model"),
                "set_aside": item.get("set_aside"),
                "proposal": {key: proposal.get(key) for key in ("finding", "reasoning", "causes", "missing_info", "related")},
                "proposal_tests": proposed.get(candidate.id, []),
                "lens": candidate.lens,
                "lens_name": LENSES.get(candidate.lens, (candidate.lens, ""))[0],
                "meter": candidate.meter,
                "meter_ids": [candidate.meter],
                "name": grid.names.get(candidate.meter, ""),
                "system": system_of(grid, candidate.meter),
                "part": candidate.part,
                "title": candidate.title,
                "selection": candidate.selection,
                "source": candidate.source,
                "spec_id": candidate.spec_id,
                "levels": candidate.levels,
                "default_level": candidate.default,
                "conservative_level": candidate.conservative,
                "excess_kwh": round(candidate.excess, 1),
                "money": None if candidate.money is None else round(candidate.money, 1),
                "in_totals": candidate.in_union,
                "notes": candidate.notes,
                "preferences": candidate.preferences,
                "screen": screen,
                "overlaps": overlaps,
                "overlap_group": ledger.overlap_group.get(candidate.id),
                "decomposition": part,
                "stability": steady,
                "details": {key: value for key, value in candidate.details.items() if key != "stability"},
                "judgment": views.get(candidate.id),
                "event_overlaps": ledger.event_overlaps(candidate.id),
                "tests": tests.get(candidate.id, []),
                "scalars": {
                    "excess_kwh": round(candidate.excess, 1),
                    "conservative_kwh": min(values) if values else None,
                    "liberal_kwh": max(values) if values else None,
                    "share_of_meter": round(candidate.excess / energy, 4) if energy > 0 else None,
                    "meter_kwh": round(energy, 1),
                    "hours": part.get("hours"),
                    "money": None if candidate.money is None else round(candidate.money, 1),
                    "overlap_kwh": max((entry["kwh"] for entry in overlaps), default=0.0),
                    "data_coverage": round(grid.coverage(candidate.meter), 4),
                    "half_ratio": steady.get("half_ratio"),
                    "largest_day_share": steady.get("largest_day_share"),
                },
            }
        )
    return rows


def _loss_items(ledger: Ledger, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """One line per item: who proposed it, its rows and what they account for (one cell counted once)."""

    by_item: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        by_item.setdefault(row["item"], []).append(row)
    listed = []
    for item_id, item in ledger.items.items():
        members = [candidate for candidate in ledger.candidates if candidate.item == item_id]
        proposal = item.get("proposal", {})
        results: dict[str, int] = {}
        for row in by_item.get(item_id, []):
            results[row["screen"]["result"]] = results.get(row["screen"]["result"], 0) + 1
        listed.append(
            {
                "id": item_id,
                "origin": item.get("origin", ""),
                "source": item.get("source", "model"),
                "title": proposal.get("title", ""),
                "accepted": bool(item.get("accepted")),
                "problems": item.get("problems", []),
                "differences": proposal.get("differences", []),
                "spec": proposal.get("spec"),
                "rows": [candidate.id for candidate in members],
                "meters": sorted({candidate.meter for candidate in members}),
                "excess_kwh": round(float(union_of(ledger.grid, members).sum()), 1) if members else 0.0,
                "screen": results,
                "finding": proposal.get("finding", ""),
                "reasoning": proposal.get("reasoning", ""),
                "causes": proposal.get("causes", []),
                "missing_info": proposal.get("missing_info", ""),
                "related": proposal.get("related", []),
                "set_aside": item.get("set_aside"),
            }
        )
    listed.sort(key=lambda entry: (not entry["accepted"], -entry["excess_kwh"], entry["id"]))
    return listed


def _differences(ledger: Ledger) -> list[dict[str, Any]]:
    set_aside = {entry["difference"]: entry for entry in ledger.set_aside}
    must = set(ledger.must_answer)
    unclaimed = set(ledger.unclaimed)
    grid = ledger.grid
    rows = []
    for difference in ledger.differences:
        row = grid.row(difference.meter)
        left = float(np.where(difference.cells > 0, ledger.residual[row], 0.0).sum())
        rows.append(
            {
                "id": difference.id,
                "lens": difference.lens,
                "lens_name": LENSES.get(difference.lens, (difference.lens, ""))[0],
                "meter": difference.meter,
                "name": grid.names.get(difference.meter, ""),
                "system": system_of(grid, difference.meter),
                "title": difference.title,
                "selection": difference.selection,
                "levels": difference.levels,
                "default_level": difference.default,
                "excess_kwh": round(difference.excess, 1),
                "in_totals": difference.in_union,
                "money": None if difference.money is None else round(difference.money, 1),
                "must_answer": difference.id in must,
                "adopted_by": ledger.adopted.get(difference.id),
                "unclaimed": difference.id in unclaimed,
                "set_aside": set_aside.get(difference.id),
                "residual_kwh": round(left, 1),
            }
        )
    rows.sort(key=lambda entry: (entry["adopted_by"] is not None, entry["system"], -entry["excess_kwh"], entry["id"]))
    return rows


def _specs(ledger: Ledger) -> list[dict[str, Any]]:
    grid = ledger.grid
    rows = []
    for record in ledger.specs:
        spec = parse_spec(record["spec"])
        computed: Any = None
        if isinstance(spec, ReferenceSpec):
            made, _problems = reference_candidates(grid, spec, record.get("source", "model"))
            computed = [{"meter": candidate.meter, "levels": candidate.levels} for candidate in made]
        elif isinstance(spec, ResidualSpec):
            masks, _problems = residual_mask(grid, spec)
            computed = [
                {
                    "meter": meter_id,
                    "energy_kwh": round(float(grid.energy_of(meter_id)[mask].sum()), 1),
                    "residual_kwh": round(float((ledger.residual[grid.row(meter_id)] + ledger.residual_rule[grid.row(meter_id)])[mask].sum()), 1),
                }
                for meter_id, mask in masks.items()
            ]
        elif isinstance(spec, DriverSpec):
            computed = driver_fit(grid, spec)
        elif isinstance(spec, GroupingSpec):
            computed = {"group": spec.group, "lines": spec.lines or "全部", "status": "待人确认（A05 peer_group）"}
        rows.append(
            {
                "origin": record["origin"],
                "source": record.get("source", "model"),
                "kind": spec.kind,
                "kind_name": SPEC_KINDS[spec.kind],
                "id": spec.id,
                "objects": getattr(spec, "objects", None) or getattr(spec, "lines", None) or [],
                "selection": spec.when.text() if getattr(spec, "when", None) else "",
                "accepted": record["accepted"],
                "problems": record.get("problems", []),
                "why": spec.why,
                "basis": basis_text(getattr(spec, "basis", [])),
                "computed": computed,
                "snippet": rule_snippet(spec) if spec.kind in ("reference", "residual") and record.get("source") != "rule" else "",
                "paste_into": {"reference": "P39 reference_rules", "residual": "P40 residual_rules"}.get(spec.kind, ""),
                "spec": record["spec"],
            }
        )
    return rows


def _questions(looks: dict[str, Any], rounds: list[dict[str, Any]], items: list[dict[str, Any]], events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    rows = []
    for key, look in sorted(looks.items()):
        for question in (look.get("submission") or {}).get("site_questions", []):
            rows.append({"source": f"盲区 {look.get('system', key)}", **question})
    for entry in rounds:
        for question in ((entry.get("answers") or {}).get("submission") or {}).get("site_questions", []):
            rows.append({"source": f"补找第 {entry['round']} 轮", **question})
    for entry in events:
        for question in (entry.get("card") or {}).get("site_questions", []):
            rows.append({"source": f"判断 {entry['id']}", **question})
    followers: dict[str, list[str]] = {}
    for item in items:
        if item["screen"]["rule"] == "S15":
            followers.setdefault(item["screen"]["measured"]["step_row"], []).append(item["id"])
    for item in items:
        if item["screen"]["rule"] != "S14":
            continue
        details = item["details"]
        rows.append(
            {
                "source": f"筛选 S14 {item['id']}",
                "question": f"{item['meter']} {item['name']} 从 {details.get('date')} 起用电抬升（日均 {details.get('before_kwh_per_day')} → {details.get('after_kwh_per_day')} kWh），"
                "是否为季节性或计划开机；开机后的用量与往年同期、设计负荷或同类表相比是否偏多",
                "ask_role": "equipment",
                "objects": [item["meter"]],
                "settles": [item["id"], *followers.get(item["id"], [])],
            }
        )
    return rows


def step_changes(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The step rows (L7) the model called seasonal or planned: pending when the program's schedule fact agreed (S14), otherwise as screened."""

    return [item for item in items if ((item.get("judgment") or {}).get("step_change") or {}).get("cause") in ("seasonal", "planned")]


def step_followers_of(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The rows pending beside a step row (S15): the same change, seen by another lens on the same meter."""

    return [item for item in items if item["screen"]["rule"] == "S15"]


def _segments(site: SiteData) -> dict[str, str]:
    """Event id → the key of the judging segment it was briefed in."""

    found: dict[str, str] = {}
    folder = site.path(BRIEFS_DIR)
    for path in sorted(folder.glob("judge-*.json")) if folder.is_dir() else []:
        brief = read_json(path)
        for event in brief.get("events", []):
            found[event["id"]] = brief["key"]
    return found


def register_rows(site: SiteData, judge_results: dict[str, Any], ledger: Ledger | None = None) -> tuple[Ledger, dict[str, dict[str, Any]], list[dict[str, Any]], dict[str, str]]:
    """The ledger with the cards' views of the rows (S14), the register's rows by id, the events and their segments."""

    views = row_views(judge_results)
    ledger = ledger if ledger is not None else compose(site, views)
    tests: dict[str, list[dict[str, Any]]] = {}
    cards, _unreadable = settled_cards(judge_results)
    for key, card, _receipts, _notes in cards:
        submission = JudgmentSubmission(key=key, events=[EventJudgment.model_validate(card)])
        for entry in probe_results(site, ledger, submission):
            tests.setdefault(entry["candidate"], []).append(entry)
    rows = _items(site, ledger, views, tests, proposal_tests(site, ledger))
    return ledger, {row["id"]: row for row in rows}, load_events(site, ledger), _segments(site)


def build_register(
    site: SiteData,
    ledger: Ledger,
    judge_results: dict[str, Any],
    judge_errors: dict[str, Any],
    assumption_errors: dict[str, Any],
    attention: dict[str, Any] | None = None,
) -> dict[str, Any]:
    looks = looks_of(site)
    ledger, by_id, events, segments = register_rows(site, judge_results, ledger)
    judges: dict[str, Any] = {}
    cards, unreadable = settled_cards(judge_results)
    for key, result in sorted(judge_results.items()):
        if key in unreadable:
            judges[key] = {"error": unreadable[key]}
            continue
        receipts = [entry for entry in (result.get("check") or {}).get("receipts", []) if entry.get("receipt")]
        judges[key] = {
            "notes": result.get("notes", []),
            "issues": (result.get("check") or {}).get("issues", []),
            "corrected": result.get("corrected", False),
            "receipts": receipts,
        }
    for key, error in judge_errors.items():
        judges[key] = {"error": str(error)[:500]}
    failed = {key: entry["error"] for key, entry in judges.items() if "error" in entry}
    entries = event_entries(site, ledger, events, by_id, judge_results, failed, segments)
    # The run record lists the rows in the order of their cards: the carrier first, then the others by size.
    placed: dict[str, tuple[int, int]] = {}
    for entry in entries:
        for position, view in enumerate(entry["rows"]):
            placed[view["row"]] = (entry["display_order"], position)
            by_id[view["row"]]["card_id"] = entry["id"]
    items = sorted(by_id.values(), key=lambda row: (*placed.get(row["id"], (len(entries) + 1, 0)), -row["excess_kwh"], row["id"]))
    for number, row in enumerate(items, start=1):
        row["display_order"] = number
        row["card_id"] = row.get("card_id")
    meters = []
    for meter_id in ledger.grid.meters:
        quality = site.quality(meter_id)
        meters.append(
            {
                "meter_id": meter_id,
                "name": ledger.grid.names.get(meter_id, ""),
                "group": ledger.grid.groups.get(meter_id),
                "system": system_of(ledger.grid, meter_id),
                "energy_kwh": round(ledger.grid.total(meter_id), 1),
                "data_coverage": round(ledger.grid.coverage(meter_id), 4),
                "quality_notes": quality.notes(),
            }
        )
    answers = {}
    mechanisms = []
    loss_items = _loss_items(ledger, items)
    for look in looks.values():
        submission = look.get("submission") or {}
        for answer in submission.get("triggers", []):
            answers[answer["trigger"]] = {**answer, "system": look.get("system")}
        for mechanism in submission.get("mechanisms", []):
            mechanisms.append({**mechanism, "system": look.get("system")})
    counts = {
        "loss_items": sum(1 for entry in loss_items if entry["accepted"]),
        "loss_items_unclaimed": len(ledger.unclaimed),
        "loss_items_refused": sum(1 for entry in loss_items if not entry["accepted"]),
        "differences": len(ledger.differences),
        "differences_adopted": len(ledger.adopted),
        "differences_set_aside": len(ledger.set_aside),
        "items": len(items),
        "valid": sum(1 for item in items if item["screen"]["result"] == VALID),
        "pending": sum(1 for item in items if item["screen"]["result"] == PENDING),
        "invalid": sum(1 for item in items if item["screen"]["result"] == INVALID),
        "events": len(events),
        "cards": len(entries),
        "split": len({entry["event"] for entry in entries if entry["id"] != entry["event"]}),
        "judged": sum(1 for entry in entries if entry["judged"]),
        "rows_judged": sum(1 for item in items if item["judgment"]),
        "graded": sum(1 for entry in entries if entry["grade_check"]["model"]),
        "first_look": sum(1 for entry in entries if entry["block"] == "先看"),
        "states": {GRADE_STATES[state]: sum(1 for entry in entries if (entry["grade_check"]["model"] or "not_checked") == state) for state in STATE_ORDER},
        "suggestions": {label: sum(1 for entry in entries if entry["suggestion"] == key) for key, label in SUGGESTIONS.items()},
        "receipts": sum(len(entry.get("receipts", [])) for entry in judges.values()),
        "receipts_ran": sum(1 for entry in judges.values() for receipt in entry.get("receipts", []) if receipt.get("state") == "ran"),
        "attention": len((attention or {}).get("entries", [])),
        "systems_looked": sum(1 for look in looks.values() if "submission" in look),
        "systems_failed": sum(1 for look in looks.values() if "error" in look),
        "judges_failed": sum(1 for entry in judges.values() if "error" in entry),
        "specs": len(ledger.specs),
        "specs_accepted": sum(1 for record in ledger.specs if record["accepted"]),
        "residual_rounds": len([entry for entry in ledger.rounds if entry.get("round")]),
        "assumptions_drafted": sum(1 for entry in site.assumptions() if entry.get("origin") == "drafted"),
    }
    period = site.period()
    return {
        "schema": SCHEMA,
        "run_id": site.run_id,
        "site": site.manifest.site.name,
        "period": {"start": period[0].isoformat(sep=" "), "end": period[1].isoformat(sep=" ")},
        "summary": ledger.summary(),
        "counts": counts,
        "meters": meters,
        "events": entries,
        "attention": attention,
        "items": items,
        "loss_items": loss_items,
        "differences": _differences(ledger),
        "coverage": ledger.coverage,
        "slices": ledger.slices,
        "triggers": [{**trigger, "answer": answers.get(trigger["id"])} for trigger in ledger.triggers],
        "mechanisms": mechanisms,
        "specs": _specs(ledger),
        "saturation": ledger.saturation,
        "rounds": ledger.rounds,
        "site_questions": _questions(looks, ledger.rounds, items, entries),
        "looks": {key: {"system": look.get("system"), "error": look.get("error"), "notes": look.get("notes", []), "corrected": look.get("corrected", False)} for key, look in looks.items()},
        "judges": judges,
        "problems": ledger.problems,
        "drafting_failed": bool(assumption_errors),
        "lens_notes": ledger.lens_run.notes,
        "screen_rules": {rule: {"result": outcome, "text": text} for rule, (outcome, text) in RULES.items()},
        "display_order": {"states": [GRADE_STATES[state] for state in STATE_ORDER], "text": ORDER_NOTE, "first_look": FIRST_LOOK_RULE},
        "set_aside_reasons": SET_ASIDE_REASONS,
        "lenses": {lens: {"name": name, "reference": text} for lens, (name, text) in LENSES.items()},
        "parameters": {
            spec.key: {
                "id": spec.id,
                "value": ledger.params.value(spec.key),
                "unit": spec.unit,
                "topic": spec.topic,
                "calibration": ledger.params.entry(spec.key).calibration_label(),
                "source": ledger.params.entry(spec.key).source,
            }
            for spec in PARAMETERS
        },
        "thresholds_note": THRESHOLDS_NOTE,
        "company_model": load_model(site),
        "assumptions": site.assumptions(),
        "caliber_facts": read_json(site.path("caliber.json"))["facts"] if site.path("caliber.json").is_file() else [],
        **_object_lists(site),
        "manifest_origin": site.manifest_origin(),
    }


def _object_lists(site: SiteData) -> dict[str, list[dict[str, Any]]]:
    """The objects' attributes the drafter took from the survey, and the ones the check refused (assumptions.json)."""

    path = site.path("assumptions.json")
    saved = read_json(path) if path.is_file() else {}
    return {"objects": saved.get("objects", []), "objects_refused": saved.get("objects_refused", [])}


# Workbook --------------------------------------------------------------------------


def _cell(value: Any) -> Any:
    if isinstance(value, str):
        return ILLEGAL_CHARACTERS_RE.sub("", value)
    if isinstance(value, (list, dict)):
        return ILLEGAL_CHARACTERS_RE.sub("", str(value))
    return value


def ledger_columns() -> list[tuple[str, str, Any]]:
    return [
        ("项", ID_HEADER, lambda item: item["id"]),
        ("项", "显示顺序", lambda item: item["display_order"]),
        ("项", "事件卡", lambda item: item.get("card_id") or ""),
        ("项", "损耗项", lambda item: item["item"]),
        ("项", "项名称", lambda item: item["item_title"]),
        ("项", "提出", lambda item: item["origin"]),
        ("项", "系统", lambda item: item["system"]),
        ("项", "表", lambda item: item["meter"]),
        ("项", "表名", lambda item: item["name"]),
        ("项", "视角", lambda item: f"{item['lens']} {item['lens_name']}"),
        ("项", "说明", lambda item: item["title"]),
        ("项", "时段", lambda item: item["selection"]),
        ("提项（模型，未核实）", "寻找方式", lambda item: item["proposal"].get("finding") or ""),
        ("提项（模型，未核实）", "思考过程", lambda item: item["proposal"].get("reasoning") or ""),
        ("提项（模型，未核实）", "提项时的原因与检验", proposal_cause_text),
        ("提项（模型，未核实）", "还缺的资料", lambda item: item["proposal"].get("missing_info") or ""),
        ("提项（模型，未核实）", "暂不立项的理由", set_aside_text),
        ("计算", "默认参照", lambda item: item["default_level"]),
        ("计算", "默认参照下超出 kWh", lambda item: item["excess_kwh"]),
        ("计算", "最保守参照下 kWh", lambda item: item["scalars"]["conservative_kwh"]),
        ("计算", "占本表", lambda item: item["scalars"]["share_of_meter"]),
        ("计算", "各档参照与超出", levels_text),
        ("计算", "金额（上限）", lambda item: item["money"]),
        ("计算", "进合计", lambda item: "是" if item["in_totals"] else "否"),
        ("计算", "重叠组", lambda item: item["overlap_group"]),
        ("计算", "与谁重叠", overlap_text),
        ("计算", "拆分", decomposition_text),
        ("计算", "稳定性", stability_text),
        ("计算", "台阶事实（作息、回落、同期）", step_fact_text),
        ("计算", "L7/L8 重叠（程序）", event_overlap_text),
        ("计算", "说明（程序）", lambda item: "；".join(item["notes"])),
        ("筛选", "检查事实", facts_text),
        ("筛选", "筛选结果", lambda item: item["screen"]["result"]),
        ("筛选", "规则", lambda item: item["screen"]["rule"]),
        ("筛选", "理由", screen_reason_text),
        (EVENT_GROUP, "和本件的关系", lambda item: row_view_texts(item)["relation"]),
        (EVENT_GROUP, "参照意见", lambda item: row_view_texts(item)["reference"]),
        (EVENT_GROUP, "台阶像什么", step_cause_text),
        (EVENT_GROUP, "单段观测范围", lambda item: row_view_texts(item)["scope"]),
    ]


def _header(sheet: Any, columns: list[tuple[str, str, Any]]) -> None:
    sheet.append([group for group, _name, _value in columns])
    sheet.append([name for _group, name, _value in columns])
    start = 1
    for index in range(1, len(columns) + 1):
        group = columns[index - 1][0]
        if index == len(columns) or columns[index][0] != group:
            fill = PatternFill("solid", fgColor=GROUP_COLORS.get(group, "FFFFFF"))
            for column in range(start, index + 1):
                for row in (1, 2):
                    cell = sheet.cell(row=row, column=column)
                    cell.fill = fill
                    cell.font = Font(bold=True)
                    cell.alignment = Alignment(wrap_text=True, vertical="top")
            if index > start:
                sheet.merge_cells(start_row=1, start_column=start, end_row=1, end_column=index)
            start = index + 1


def _table_sheet(book: Workbook, title: str, notes: list[str], head: list[str], rows: list[list[Any]]) -> None:
    sheet = book.create_sheet(title)
    for note in notes:
        sheet.append([note])
    sheet.append(head)
    for cell in sheet[sheet.max_row]:
        cell.font = Font(bold=True)
    for row in rows:
        sheet.append([_cell(value) for value in row])


def _feature_text(record: dict[str, Any], unit: str) -> str:
    if record["feature"] == "1.4.2":
        return f"每天 {record['slope_per_day']:+g} {unit}"
    return f"高出段外中位 {record['shift']:g} {unit}（段外中位 {record['reference']:g}，段内 P10–P90 {record['range'][0]:g}–{record['range'][1]:g}）"


def _feature_sheet(book: Workbook, features: dict[str, Any]) -> None:
    """The feature records (KB steps 1 and 2): every object, every feature computed, whether it stands out and why it is or is not a row."""

    if not features:
        return
    rows = []
    for entry in features.get("objects", []):
        records = entry.get("records")
        environment = entry.get("environment")
        if environment:
            rows.append(
                [
                    entry["meter"], entry["name"], entry["role"], entry["series"], environment["code"], environment["name"], environment["status"], "", "", "",
                    "缺：" + "；".join(environment["missing"]), "", "", "", "", environment["why"],
                ]
            )
        if not records:
            for code, status in (entry.get("cells") or {}).items():
                rows.append([entry["meter"], entry["name"], entry["role"], entry["series"], code, features["features"][code]["name"], status, "", "", "", "", "", "", "", "", ""])
            continue
        for record in records:
            rows.append(
                [
                    entry["meter"], entry["name"], entry["role"], entry["series"], record["feature"], features["features"][record["feature"]]["name"], record["kind"],
                    record["first"], record["last"], record["samples"], _feature_text(record, entry.get("unit", "")), record["excess_kwh"], record["identifiable_kwh"],
                    record["share_as_large_in_noise"], "是" if record["stands_out"] else "否", record.get("row") or record.get("why_no_row", ""),
                ]
            )
        lower = entry.get("lower")
        if lower:
            rows.append(
                [
                    entry["meter"], entry["name"], entry["role"], entry["series"], "", "低于其余时段（只描述）", lower["direction"], lower["first"], lower["last"], lower["samples"],
                    f"{lower['shift']:g} {entry.get('unit', '')}", "", "", lower["share_as_large_in_noise"], "是" if lower["stands_out"] else "否", "低于其余时段的一段不成行：可以拿来当参照写规格",
                ]
            )
    elsewhere = "；".join(f"{code} {item['name']}：{item['where']}" for code, item in (features.get("elsewhere") or {}).items())
    _table_sheet(
        book,
        "特征档案",
        [
            features.get("what", ""),
            "序列：" + "；".join(f"{kind} {text}" for kind, text in (features.get("series") or {}).items()),
            "方法：" + "；".join(f"{kind}：{text}" for kind, text in (features.get("method") or {}).items()),
            "其他运行特征在哪看：" + elsewhere,
            "1.3.1 环境耦合：每个对象都记一行（程序不按表名判断哪些受天气影响）；输入里没有天气、介质、室内服务条件的数据时写“未知”和缺什么，模型判断时把天气、实际服务需求、控制和计量列为竞争解释并写最小补证",
        ],
        ["表", "表名", "对象", "序列", "特征", "特征名", "形态", "起", "止", "样本数", "幅度", "超出 kWh（段外中位）", "可识别误差 kWh", "噪声给出同样大的比例", "分得出", "行或不成行的原因"],
        rows,
    )


def write_workbook(path: Path, register: dict[str, Any]) -> None:
    book = Workbook()
    sheet = book.active
    sheet.title = LEDGER_SHEET
    columns = ledger_columns()
    _header(sheet, columns)
    for item in register["items"]:
        sheet.append([_cell(render(item)) for _group, _name, render in columns])
    sheet.freeze_panes = "C3"
    _table_sheet(
        book,
        "事件",
        [
            "每张事件卡一行（选择表和证据卡里的件）：卡里有哪些行、载体是哪一行、谁定的载体。人在选择表里按件选；这一页只为对照。",
        ],
        ["卡", "程序的事件", "表", "表名", "行（载体在前）", "载体", "载体谁定", "模型建议", "程序说明"],
        [
            [
                entry["id"], entry["event"], entry["meter"], entry["name"], "、".join(entry["row_ids"]), entry["carrier"], "模型" if entry["carrier_by"] == "model" else "程序（没有判断）",
                SUGGESTIONS.get(entry["suggestion"] or "", ""), "；".join(entry["notes"]),
            ]
            for entry in register["events"]
        ],
    )
    _table_sheet(
        book,
        "损耗项",
        [
            "每个损耗项一行：谁提的（模型按系统、补找第几轮，人定的参照规则 P39，或程序：够大却没有项采用的差额自成一项，编号 D-，最多待定）、"
            "落在哪几行、这些行合起来的超出（同一格只算一次，不同的项不要相加）。"
            "寻找方式、思考过程、原因和暂不立项的理由是模型的意见，未核实，不进筛选；没收下的项写了原因，不进台账。"
        ],
        ["编号", "提出", "名称", "收下", "问题", "采用的差额", "参照规格", "行", "表", "超出 kWh", "各行筛选", "寻找方式", "思考过程", "候选原因", "还缺的资料", "相关项", "暂不立项的理由"],
        [
            [
                entry["id"], entry["origin"], entry["title"], "是" if entry["accepted"] else "否", "；".join(entry["problems"]), "、".join(entry["differences"]),
                entry["spec"] or "", "、".join(entry["rows"]), "、".join(entry["meters"]), entry["excess_kwh"],
                "、".join(f"{result} {count}" for result, count in entry["screen"].items()), entry["finding"], entry["reasoning"],
                "；".join(f"{cause['id']} [{CAUSE_KINDS.get(cause['kind'], cause['kind'])}] {cause['cause']}" for cause in entry["causes"]),
                entry["missing_info"], "、".join(entry["related"]), set_aside_text(entry),
            ]
            for entry in register["loss_items"]
        ],
    )
    reasons = register.get("set_aside_reasons", {})
    _table_sheet(
        book,
        "程序差额",
        [
            "程序按各视角算出的“实际 − 参照”，每个视角在每块表上一条。差额本身不是损耗项。"
            "够大的差额（默认参照下不低于定位线 P36，只看绝对电量；或人在 P67 点名的）都进台账：被某个损耗项采用的，算那一项的行；没有项采用的，程序让它自成一项（编号 D-），照常筛选，最多待定（S12）。"
            "模型对每条差额都要交代：采用，或写暂不立项的理由；理由只是意见，未核实，不进筛选，也不让够大的差额离开台账。"
            "低于 P36 又被放下的差额不成行，列在选择表的“小差额”页；它们已有交代，不算进剩余，补找不再看。"
        ],
        ["编号", "视角", "系统", "表", "表名", "说明", "时段", "默认参照", "默认参照下超出 kWh", "各档参照与超出", "进合计", "够大要交代", "采用它的项", "暂不立项的理由", "依据", "仍在剩余里 kWh"],
        [
            [
                entry["id"], f"{entry['lens']} {entry['lens_name']}", entry["system"], entry["meter"], entry["name"], entry["title"], entry["selection"],
                entry["default_level"], entry["excess_kwh"], levels_text(entry), "是" if entry["in_totals"] else "否", "是" if entry["must_answer"] else "",
                entry["adopted_by"] or (f"D-{entry['id']}（没有项采用，程序自成一项）" if entry.get("unclaimed") else ""), reasons.get((entry["set_aside"] or {}).get("reason"), "") if entry["set_aside"] else "",
                (entry["set_aside"] or {}).get("note", ""), entry["residual_kwh"],
            ]
            for entry in register["differences"]
        ],
    )
    _table_sheet(
        book,
        "覆盖与剩余",
        [
            "每块表的电：多少被视角看过（看过一次、两次以上、没看过），程序差额（同一格只算一次），损耗项的行有多少（按参照规格回算的可以超出程序差额）、按筛选结果分，"
            "够大却没有项采用的差额（程序照样成行，最多待定），以及没解释的剩余（程序差额里既没被采用、也没写暂不立项理由、又没被任何一行盖到的部分）。"
            "剩余里人确认的剩余规则（P40）算已解释；模型的剩余解释规格只列出来，不算已解释。"
        ],
        ["表", "表名", "系统", "全期电量 kWh", "数据覆盖率", "看过的视角", "看过 kWh", "看过两次以上 kWh", "没看过 kWh", "程序差额 kWh", "损耗项 kWh", "够大但没有项采用 kWh", "有效 kWh", "待定 kWh", "无效 kWh", "没解释的剩余 kWh", "其中模型有解释 kWh", "人定规则已解释 kWh"],
        [
            [
                row["meter"], row["name"], row["system"], row["energy_kwh"], row["data_coverage"], "、".join(row["lenses"]),
                row["examined_kwh"], row["examined_twice_kwh"], row["not_examined_kwh"], row["differences_kwh"], row["items_kwh"], row.get("unclaimed_kwh", 0), row["valid_kwh"], row["pending_kwh"],
                row["invalid_kwh"], row["residual_open_kwh"], row["residual_model_kwh"], row["residual_rule_kwh"],
            ]
            for row in register["coverage"]
        ],
    )
    _feature_sheet(book, (register.get("lens_notes") or {}).get("features") or {})
    _table_sheet(
        book,
        "剩余片",
        ["没解释的剩余里最大的几片（一块表的一周）：补找时模型看的就是这些。"],
        ["编号", "表", "表名", "周一", "kWh", "其中模型有解释", "钟点占比", "全厂停时占比", "逐日"],
        [
            [entry["id"], entry["meter"], entry["name"], entry["week"], entry["kwh"], entry["model_explained_kwh"], "；".join(f"{label} {value:.0%}" for label, value in (entry.get("clock_share") or {}).items()), entry["stop_share"], "；".join(f"{day} {value}" for day, value in entry["days"])]
            for entry in register["slices"]
        ],
    )
    _table_sheet(
        book,
        "触发与处置",
        ["程序按偏好里的触发线（P31、P32、P21）把模型引到这些地方；处置是模型的意见。每个系统另外都做了一次领域先验和问卷检查（见下方机理）。"],
        ["编号", "触发", "系统", "表", "程序算的", "要模型做的", "处置", "对应的项和规格", "理由"],
        [
            [
                trigger["id"], trigger["title"], trigger["system"], "、".join(trigger["meters"]), trigger["text"], trigger["asks"],
                DISPOSITIONS.get((trigger.get("answer") or {}).get("disposition"), "没有处置"),
                "、".join((trigger.get("answer") or {}).get("items", []) + (trigger.get("answer") or {}).get("specs", [])), (trigger.get("answer") or {}).get("note", ""),
            ]
            for trigger in register["triggers"]
        ]
        + [["机理", mechanism["mechanism"], mechanism["system"], "、".join(mechanism.get("objects", [])), "", "", MECHANISM_OUTCOMES.get(mechanism["outcome"], mechanism["outcome"]), "、".join(mechanism.get("items", [])), mechanism["note"]] for mechanism in register["mechanisms"]],
    )
    _table_sheet(
        book,
        "规格",
        [
            "模型交的规格和人确认的规则；数都是程序按规格算的。确认一条参照或剩余解释，把“可抄进偏好”一栏的 YAML 贴进分析偏好的对应项（参照 → P39 reference_rules，剩余 → P40 residual_rules），下次运行就是确定性规则。"
        ],
        ["来源", "种类", "编号", "对象", "时段", "收下", "问题", "为什么", "依据", "程序算的", "可抄进偏好", "贴到"],
        [
            [
                spec["origin"], spec["kind_name"], spec["id"], "、".join(spec["objects"]), spec["selection"], "是" if spec["accepted"] else "否",
                "；".join(spec["problems"]), spec["why"], spec["basis"], str(spec["computed"])[:2000], spec["snippet"], spec["paste_into"],
            ]
            for spec in register["specs"]
        ],
    )
    saturation = register["saturation"]
    rows = [["按新增电量加入", entry["lens"], entry["name"], entry["added_kwh"], entry["total_kwh"], "", ""] for entry in saturation["order"]]
    rows += [["独立发现", entry["lens"], entry["name"], "", "", entry["slices"], f"{entry['independent_slices']} 片 / {entry['independent_kwh']} kWh"] for entry in saturation["discovery"]]
    rows += [["补找", f"第 {entry['round']} 轮", entry.get("reason", ""), entry.get("gain_kwh"), entry.get("residual_after_kwh"), "", "停" if entry.get("stopped") else "继续"] for entry in register["rounds"]]
    _table_sheet(
        book,
        "饱和",
        [f"视角按新增的超出贪心加入；独立发现是只有这一个视角在那片（{saturation['slice']}，超出不少于当天电量 × P41 {saturation['min_share']:g}）有发现。补找按 P33、P34 停。"],
        ["项", "视角", "名称", "新增 kWh", "累计 kWh", "有发现的片", "独立发现"],
        rows,
    )
    _table_sheet(
        book,
        "季节性与计划性降级",
        [
            "本表前后台阶（L7）的行里，模型判为季节性或计划性变化的。程序的作息事实也同意（抬升避开全厂停的时段，P52）时，这一行从有效改为待定（S14）：电量不扣，照样进报告，转现场核实；"
            "不同意或判断不了时保持原筛选，两边并列写出。只能降为待定，不能判无效，也不让这一行离开台账。模型的判断未核实，程序只核对它引用了台阶日期和这块表。"
            "同一块表上别的视角的行，和 S14 待定的台阶行共用的电量占这一行超出不少于 P13 的，是同一次变化被别的视角看到的部分，跟着待定（S15，列在后面）。"
        ],
        ["编号", "表", "表名", "分组", "台阶日期", "之前日均 kWh", "之后日均 kWh", "默认参照下超出 kWh", "模型判断", "程序事实", "筛选结果", "规则", "说明"],
        [
            [
                item["id"], item["meter"], item["name"], item["system"], item["details"].get("date"), item["details"].get("before_kwh_per_day"), item["details"].get("after_kwh_per_day"),
                item["excess_kwh"], step_cause_text(item), step_fact_text(item), item["screen"]["result"], item["screen"]["rule"], item["screen"].get("note", ""),
            ]
            for item in step_changes(register["items"])
        ]
        + [
            [
                item["id"], item["meter"], item["name"], item["system"], item["screen"]["measured"].get("step_date"), "", "", item["excess_kwh"],
                f"跟台阶行 {item['screen']['measured']['step_row']}", f"和台阶行共用 {item['screen']['measured']['shared_with_step_kwh']:,.0f} kWh，占这一行超出的 {item['screen']['measured']['shared_share']:.0%}",
                item["screen"]["result"], item["screen"]["rule"], item["screen"].get("note", ""),
            ]
            for item in step_followers_of(register["items"])
        ],
    )
    _table_sheet(
        book,
        "现场清单",
        ["模型提的现场问题（意见，未核实），以及程序给筛为待定（S14）的台阶加的核实问题（问清后也定跟着它待定的 S15 行）。问清以后写进 confirmations、偏好或问卷，再跑。"],
        ["来源", "问题", "问谁", "对象", "问清后能定"],
        [[entry["source"], entry["question"], ROLES.get(entry["ask_role"], entry["ask_role"]), "、".join(entry.get("objects", [])), "、".join(entry.get("settles", []))] for entry in register["site_questions"]],
    )
    objects = [["收下", entry["id"], "、".join(entry["meters"]), entry["attribute"], entry["value"], entry["ref"], entry["quote"], ""] for entry in register.get("objects", [])]
    objects += [["不收", "", "、".join(entry.get("meters", [])), entry.get("attribute", ""), entry.get("value", ""), entry.get("ref", ""), entry.get("quote", ""), entry.get("why", "")] for entry in register.get("objects_refused", [])]
    _table_sheet(
        book,
        "对象属性",
        ["模型从问卷原话里摘的对象属性（O…）。程序只核对原话在那一行的回答里、值在原话里、表存在；退回一次仍不对的不收，列在后面。收下的也未经人确认。"],
        ["结果", "编号", "表", "属性", "值", "问卷行", "原话", "不收的原因"],
        objects,
    )
    thresholds = [
        [entry["id"], entry["topic"], _text_value(entry["value"]), entry.get("unit") or "", entry.get("calibration", ""), entry.get("source", "")]
        for entry in sorted((register.get("parameters") or {}).values(), key=lambda entry: entry["id"])
        if entry.get("calibration") in ("待标定", "待确认")
    ]
    _table_sheet(
        book,
        "待标定门槛",
        [register.get("thresholds_note") or THRESHOLDS_NOTE],
        ["编号", "是什么", "这次的值", "单位", "状态", "来历"],
        thresholds,
    )
    add_model_sheets(book, register)
    for name in book.sheetnames:
        for row in book[name].iter_rows():
            for cell in row:
                if isinstance(cell.value, str):
                    cell.value = ILLEGAL_CHARACTERS_RE.sub("", cell.value)
    book.save(path)


def _text_value(value: Any) -> str:
    if isinstance(value, (list, tuple)):
        return "、".join(str(part) for part in value) or "（空）"
    if isinstance(value, bool):
        return "是" if value else "否"
    return f"{value:g}" if isinstance(value, float) else str(value)


def _table(head: list[str], rows: list[list[Any]]) -> str:
    cells = "".join(f"<th>{_e(cell)}</th>" for cell in head)
    body = "".join("<tr>" + "".join(f"<td>{_e(cell)}</td>" for cell in row) + "</tr>" for row in rows)
    return f"<table class='check'><tr>{cells}</tr>{body}</table>"


def metering_doubts(register: dict[str, Any]) -> list[str]:
    """Objects with no meter or a doubtful one, from this run's own data: a machine in the production records with no
    meter, a meter with no usable reading or under the coverage floor (P38), a line running with no batch registered
    above the locating lines (P36, P37), a meter that moves with the sum of the others.  Facts to ask about, not findings.
    """

    parameters = register.get("parameters") or {}
    floor = float((parameters.get("screen_min_coverage") or {}).get("value", 0.0))
    minimum = float((parameters.get("screen_min_kwh") or {}).get("value", 0.0))
    share = float((parameters.get("screen_min_share") or {}).get("value", 0.0))
    energy = {meter["meter_id"]: meter["energy_kwh"] for meter in register["meters"]}
    lines = []
    for gap in (register.get("company_model") or {}).get("gaps", []):
        if gap.get("kind") == "unmetered_machine":
            lines.append(f"{gap['what']}：{gap['question']}（问{gap.get('ask_label') or gap.get('ask')}）")
    for meter in register["meters"]:
        name = f"表 {meter['meter_id']}（{meter['name']}）"
        notes = "；".join(meter.get("quality_notes") or [])
        if meter["data_coverage"] <= 0:
            lines.append(f"{name}整期没有可用读数" + (f"（{notes}）" if notes else "") + "：没接上、没投用还是读数没传上来，要问")
        elif meter["data_coverage"] < floor:
            lines.append(f"{name}数据覆盖率 {meter['data_coverage']:.0%}，不到 P38（{floor:g}）" + (f"（{notes}）" if notes else "") + "：落在数据不全时段的行筛为待定（S5），不当别线的参照")
    for row in register.get("differences", []):
        size = row["excess_kwh"]
        if row["lens"] == "D1" and size >= minimum and size >= share * energy.get(row["meter"], 0.0):
            lines.append(
                f"表 {row['meter']}（{row['name']}）没登记批次却在运行档 {size:,.0f} kWh，占本表 {size / energy[row['meter']]:.0%}：生产记录和电表对不上，"
                "可能是漏登、别的机台接在这块表上或登记时间不准"
                if energy.get(row["meter"])
                else f"表 {row['meter']}（{row['name']}）没登记批次却在运行档 {size:,.0f} kWh：生产记录和电表对不上"
            )
    for meter_id, info in ((register.get("lens_notes") or {}).get("suspected_total") or {}).items():
        lines.append(f"表 {meter_id} 疑似总表（和其余各表之和同步，相关 {info['correlation']}）：表之间的上下级没人确认（P06），合计时要现场核实")
    return lines


def day_type_rows(register: dict[str, Any]) -> tuple[list[str], list[list[str]]]:
    """Each meter's daily energy by how long the plant stood still (lens notes ``day_types``), and its power with the
    plant stopped and producing on each kind of day: head and rows."""

    notes = (register.get("lens_notes") or {}).get("day_types") or {}
    labels = notes.get("labels") or {}
    counts = notes.get("counts") or {}
    head = [
        "表",
        "表名",
        *[f"{label}（{counts.get(key, 0)} 天）日电量中位 kWh" for key, label in labels.items()],
        f"{labels.get('all', '全天停')}日平均 kW",
        f"{labels.get('part', '部分时段停')}日：停着 / 在产 kW",
        f"{labels.get('none', '没停')}日平均 kW",
    ]
    names = {meter["meter_id"]: meter["name"] for meter in register["meters"]}

    def kw(entry: dict[str, Any], key: str, field: str) -> str:
        value = (entry.get(key) or {}).get(field)
        return "—" if value is None else f"{value:,.1f}"

    rows = []
    for meter_id, entry in (notes.get("meters") or {}).items():
        rows.append(
            [
                meter_id,
                names.get(meter_id, ""),
                *[f"{entry[key]['median_kwh']:,.0f}" if key in entry and entry[key].get("median_kwh") is not None else "—" for key in labels],
                kw(entry, "all", "stopped_kw"),
                f"{kw(entry, 'part', 'stopped_kw')} / {kw(entry, 'part', 'producing_kw')}",
                kw(entry, "none", "producing_kw"),
            ]
        )
    return head, rows


def coverage_html(register: dict[str, Any]) -> str:
    return "<h2>覆盖与剩余</h2>" + _table(
        ["表", "表名", "全期 kWh", "没看过 kWh", "程序差额 kWh", "损耗项 kWh", "没有项采用 kWh", "有效 kWh", "待定 kWh", "没解释的剩余 kWh", "模型有解释"],
        [
            [row["meter"], row["name"], f"{row['energy_kwh']:,.0f}", f"{row['not_examined_kwh']:,.0f}", f"{row['differences_kwh']:,.0f}", f"{row['items_kwh']:,.0f}", f"{row.get('unclaimed_kwh', 0):,.0f}", f"{row['valid_kwh']:,.0f}", f"{row['pending_kwh']:,.0f}", f"{row['residual_open_kwh']:,.0f}", f"{row['residual_model_kwh']:,.0f}"]
            for row in register["coverage"]
        ],
    ) + _doubts_html(register)


def _doubts_html(register: dict[str, Any]) -> str:
    doubts = metering_doubts(register)
    head, rows = day_type_rows(register)
    parts = []
    if doubts:
        parts.append("<h2>没接表或计量存疑的对象</h2><ul>" + "".join(f"<li>{html.escape(line)}</li>" for line in doubts) + "</ul>")
    if rows:
        parts.append("<h2>按日型的用电</h2>" + _table(head, rows))
    return "".join(parts)


RECORD_BOOK = "运行记录.xlsx"


def write_register(site: SiteData, data_dir: Path, register: dict[str, Any]) -> list[Path]:
    """The choice table, the evidence cards, the run record and the preferences; the register last."""

    from .choices import CARDS_PAGE, CHOICE_BOOK, write_cards, write_choices

    data_dir.mkdir(parents=True, exist_ok=True)
    paths = [data_dir / CHOICE_BOOK, data_dir / CARDS_PAGE, data_dir / RECORD_BOOK]
    write_choices(paths[0], register)
    write_cards(paths[1], register)
    write_workbook(paths[2], register)
    book = write_preferences_book(site.parameter_set(), data_dir / PREFERENCES_BOOK)
    # Last: a report starts only from a register whose other files were written.
    write_json(data_dir / "register.json", register)
    return [data_dir / "register.json", *paths, book]


__all__ = [
    "CHOICE_HEADER",
    "CODE_HEADER",
    "DECISION_LABELS",
    "FILL_HEADERS",
    "ID_HEADER",
    "LABEL_DECISIONS",
    "LEDGER_SHEET",
    "LEVEL_HEADER",
    "NOTE_HEADER",
    "ORDER_NOTE",
    "PAGE_STYLE",
    "PRIORITY_HEADER",
    "RECORD_BOOK",
    "build_register",
    "card_grade_summary",
    "card_grade_texts",
    "card_texts",
    "check_code",
    "cite_text",
    "coverage_html",
    "day_type_rows",
    "THRESHOLDS_NOTE",
    "metering_doubts",
    "decomposition_text",
    "event_overlap_text",
    "facts_text",
    "levels_text",
    "overlap_text",
    "proposal_cause_text",
    "question_text",
    "range_text",
    "register_rows",
    "row_view_texts",
    "screen_reason_text",
    "set_aside_text",
    "stability_text",
    "step_cause_text",
    "step_changes",
    "step_fact_text",
    "step_followers_of",
    "write_register",
]
