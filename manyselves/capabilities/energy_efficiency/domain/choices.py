"""The choice table (选择表.xlsx) and the evidence cards (证据卡.html): what a person reads and fills in to decide.

One line per event card, every column once (2026-11-28: the 76-row, 58-column
ledger had the model's text repeated per row).  Beside every column a person
fills in there is the model's suggestion for it (the person, 12:40: "模型都可以
给出建议"); the person's columns stay empty until the person fills them:
a recommendation system that lets the user review the basis of a
recommendation is meant to keep the user from relying "primarily on any of
the recommendations" (FDA, Clinical Decision Support Software guidance,
criterion 4), and the person decided on 2026-11-06 that the model does not
decide what is kept.  To take the model's suggestions in bulk the person
writes a rule (``selection``), recorded as the person's rule.

Sheets: 怎么用 (with the verifier's name and date, written once), 先关注（模型拟）
(the model's page of what to look at first), 选择表, 人定规则 (how to write a
rule and the fields it may read), 现场清单 (every site question by whom to
ask), 取数回执 (every receipt of the model's read-only tools).  The cards
page holds one card per event: everything the line says, in full, with the
program's numbers, the model's grading and causes and the receipts.
"""

from __future__ import annotations

import html
from collections import defaultdict
from pathlib import Path
from typing import Any

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation

from .cards import FIRST_LOOK
from .grading import check_lead
from .preparation import ROLES
from .submissions import PRIORITIES, SUGGESTIONS
from .workbook import (
    CHOICE_HEADER,
    CODE_HEADER,
    DECISION_LABELS,
    LEVEL_HEADER,
    NOTE_HEADER,
    ORDER_NOTE,
    PAGE_STYLE,
    PRIORITY_HEADER,
    _cell,
    _receipt_text,
    card_grade_texts,
    card_texts,
    decomposition_text,
    facts_text,
    question_text,
    stability_text,
    step_cause_text,
    step_fact_text,
)

CHOICE_BOOK = "选择表.xlsx"
CARDS_PAGE = "证据卡.html"
GUIDE_SHEET = "怎么用"
ATTENTION_SHEET = "先关注（模型拟）"
CHOICE_SHEET = "选择表"
RULES_SHEET = "人定规则"
QUESTIONS_SHEET = "现场清单"
RECEIPTS_SHEET = "取数回执"
SMALL_SHEET = "小差额（没出卡）"
CARD_HEADER = "编号"
VERIFIER = "核实人"
VERIFIED_ON = "核实日期"
GRAY, BLUE, YELLOW, PINK = "EDEDED", "DCE8F7", "FFF3C4", "F9DEDC"
RULE_FIELDS_TEXT = [
    ("excess_kwh", "载体行默认参照下超出（kWh）"),
    ("conservative_kwh", "载体行最保守一档的超出（kWh）"),
    ("liberal_kwh", "载体行最宽一档的超出（kWh）"),
    ("share_of_meter", "载体行占本表全期电量的比例"),
    ("meter_kwh", "本表全期电量（kWh）"),
    ("hours", "载体行超出的时长（小时）"),
    ("money", "金额上限"),
    ("overlap_kwh", "载体行和别的行共用的最大电量（kWh）"),
    ("data_coverage", "本表数据覆盖率"),
    ("half_ratio", "前后两半较小的一半是较大一半的比例"),
    ("largest_day_share", "最大一天占的比例"),
    ("lens", "载体行的视角（L1…L8、D1、M）"),
    ("system", "系统"),
    ("source", "载体行谁算的：program、rule、model"),
    ("screen", "载体行的筛选结果：有效、无效、待定"),
    ("screen_rule", "载体行的筛选规则：S0…S15"),
    ("meter_ids", "表（contains）"),
    ("suggestion", "模型建议的取舍：keep、needs_data、drop"),
    ("block", "先看、其余"),
]


def size_text(entry: dict[str, Any]) -> str:
    values = [level["excess_kwh"] for level in entry["levels"]]
    low, high = (min(values), max(values)) if values else (entry["excess_kwh"], entry["excess_kwh"])
    span = f"{low:,.0f}" if round(low) == round(high) else f"{low:,.0f}–{high:,.0f}"
    text = f"默认 {entry['excess_kwh']:,.0f}（{entry['default_level']}）；各档 {span}"
    if not entry["in_totals"]:
        money = f"，金额上限 {entry['money']:,.0f}" if entry.get("money") is not None else ""
        text += f"；不进电量合计{money}"
    return text


def others_text(entry: dict[str, Any]) -> str:
    parts = []
    for row in entry["rows"][1:]:
        values = [level["excess_kwh"] for level in row["levels"]] or [row["excess_kwh"]]
        span = f"{min(values):,.0f}" if round(min(values)) == round(max(values)) else f"{min(values):,.0f}–{max(values):,.0f}"
        shared = f"，和载体共用 {row['shared_with_carrier_kwh']:,.0f} kWh" if row.get("shared_with_carrier_kwh") else ""
        parts.append(f"{row['lens']} {row['lens_name']} {span} kWh（{row['relation_label']}{shared}）")
    return "；".join(parts)


def program_facts(entry: dict[str, Any]) -> str:
    """The carrier's screening when a rule held, and only the floors and facts that were crossed."""

    screen = entry["screen"]
    crossed = [fact["text"] for fact in entry["screen"].get("facts", []) if fact.get("crossed")] if "facts" in screen else []
    head = "" if screen["rule"] == "S0" else f"{screen['result']}（{screen['rule']}）"
    return "；".join(part for part in (head, *crossed) if part)


def state_text(entry: dict[str, Any]) -> str:
    texts = card_grade_texts(entry)
    check = entry["grade_check"]
    if check_lead(check):
        return f"{texts['state']}（{texts['check']}）"
    return texts["state"]


def carrier_text(entry: dict[str, Any]) -> str:
    lead = entry["rows"][0]
    who = "模型建议" if entry["carrier_by"] == "model" else "程序默认（没有判断）"
    choice = lead.get("reference_choice")
    reference = f"，参照 {choice}" if choice and choice != "other" else ("，参照都不合适" if choice == "other" else "")
    return f"{lead['row']}（{lead['lens']} {lead['lens_name']}{reference}；{who}）"


def choice_columns() -> list[tuple[str, str, int, Any]]:
    """(header, colour, width, value) of the choice table; the person's columns are named as the selection reads them."""

    def model(key: str) -> Any:
        return lambda entry: card_texts(entry)[key]

    return [
        ("序号", GRAY, 6, lambda entry: entry["display_order"]),
        ("块", GRAY, 6, lambda entry: entry["block"]),
        (CARD_HEADER, GRAY, 9, lambda entry: entry["id"]),
        (CODE_HEADER, GRAY, 8, lambda entry: entry["check_code"]),
        ("事件（模型）", BLUE, 18, lambda entry: card_texts(entry)["title"] or "（没有判断）"),
        ("对象", GRAY, 20, lambda entry: f"{entry['meter']} {entry['name']}"),
        ("一句话（模型）", BLUE, 50, model("sentence")),
        ("电量 kWh（程序，载体行）", GRAY, 22, size_text),
        ("载体（模型建议）", BLUE, 20, carrier_text),
        ("其他视角和关系（程序的数，模型的关系）", GRAY, 36, others_text),
        ("模型建议", BLUE, 9, lambda entry: SUGGESTIONS.get(entry["suggestion"] or "", "")),
        ("为什么（模型）", BLUE, 30, lambda entry: (entry["card"] or {}).get("suggestion_reason", "")),
        ("要你定的一点（模型）", BLUE, 30, model("attention")),
        ("先问（模型）", BLUE, 36, model("questions")),
        ("措施建议（模型，待人定）", BLUE, 32, model("measures")),
        ("优先级建议（模型）", BLUE, 8, lambda entry: PRIORITIES.get((entry["card"] or {}).get("priority", ""), "")),
        ("机制状态（模型；程序核对）", BLUE, 16, state_text),
        ("程序事实（只列触线的）", GRAY, 30, program_facts),
        ("证据卡", GRAY, 8, lambda entry: f"{CARDS_PAGE}#{entry['id']}"),
        (CHOICE_HEADER, YELLOW, 10, lambda entry: ""),
        (NOTE_HEADER, YELLOW, 24, lambda entry: ""),
        (LEVEL_HEADER, YELLOW, 18, lambda entry: ""),
        (PRIORITY_HEADER, YELLOW, 9, lambda entry: ""),
    ]


def _style(sheet: Any, widths: list[int]) -> None:
    for number, width in enumerate(widths, start=1):
        sheet.column_dimensions[get_column_letter(number)].width = width
    for row in sheet.iter_rows():
        for cell in row:
            cell.alignment = Alignment(wrap_text=True, vertical="top")


def _fill(color: str) -> PatternFill:
    return PatternFill("solid", fgColor=color)


def _guide(book: Workbook, register: dict[str, Any]) -> None:
    sheet = book.active
    sheet.title = GUIDE_SHEET
    counts = register["counts"]
    period = register["period"]
    lines: list[tuple[str, str | None]] = [
        (f"{register['site']} 能效诊断：选择表", None),
        (
            f"数据期 {period['start']} 至 {period['end']}；{len(register['meters'])} 块表；有超出的行归成 {counts['events']} 件事、{counts['cards']} 张卡"
            f"（模型拆开的 {counts['split']} 件）；模型判断了 {counts['judged']} 张，先看块 {counts['first_look']} 张。",
            None,
        ),
        ("", None),
        ("怎么选", "bold"),
        ("1. 先看“先关注”页：模型拟的你最该先看的几件事，每件写了为什么、要你定什么。", None),
        ("2. 再看选择表最前面粉色的“先看”块：模型建议不保留的件，按电量从大到小。这一块由程序列出，不看大小线，也不依赖模型的先关注页。", None),
        ("3. 每件填“取舍”：保留、需补资料、不保留。蓝色栏是模型对每一栏的建议，可以照抄也可以改；黄色栏是你的，程序不预填。", None),
        ("4. 要换载体或参照的，在“选定参照或载体”栏写：参照档的名字（载体行 levels 里的 label），或本件的行编号（换载体），或“行编号：参照档”。空着就是沿用模型建议的载体和默认参照。", None),
        ("5. 想整批处理的，写规则文件（见“人定规则”页），程序按它填，报告里记为人写的规则。", None),
        ("6. 每件都有取舍后，程序用这份台账（register.json，记 sha256）组装报告；没选完不出报告。想往下查就打开证据卡（证据卡.html，按编号跳）。", None),
        (f"7. “小差额”页：低于定位线 P36、被模型放下的 {len(small_differences(register))} 条程序差额，没出判断卡，写了电量和模型的理由。想让哪一条下次判断，把编号写进分析偏好 P67，在同一运行编号上续跑。", None),
        ("", None),
        ("核实人和日期只写一次，在下面两格的 B 栏：", "bold"),
        (VERIFIER, None),
        (VERIFIED_ON, None),
        ("", None),
        ("颜色：灰 程序算的；蓝 模型的建议（未核实）；黄 你填；粉 先看块", None),
        (ORDER_NOTE, None),
        (register["display_order"].get("first_look", ""), None),
        (
            "电量都是数据期内的候选偏差（实际 − 参照），不是节约量，不年化：节约量没法直接测量，要按措施后的同条件对比核验（IPMVP：savings “cannot be directly measured”）；"
            "参照换一档会变多少每件都列出（各档），不同的件不相加。",
            None,
        ),
    ]
    for number, (text, style) in enumerate(lines, start=1):
        cell = sheet.cell(row=number, column=1, value=_cell(text))
        if style:
            cell.font = Font(bold=True)
        if text in (VERIFIER, VERIFIED_ON):
            cell.font = Font(bold=True)
            sheet.cell(row=number, column=2).fill = _fill(YELLOW)
    sheet["A1"].font = Font(bold=True, size=14)
    _style(sheet, [110, 30])


def _attention(book: Workbook, register: dict[str, Any]) -> None:
    sheet = book.create_sheet(ATTENTION_SHEET)
    order = {entry["id"]: entry for entry in register["events"]}
    attention = register.get("attention") or {}
    sheet.append(["#", "涉及的件（序号 编号 事件）", "为什么先看（模型）", "要你定的（模型）"])
    for number, entry in enumerate(attention.get("entries", []), start=1):
        named = "；".join(
            f"{order[ref]['display_order']} {ref} {(order[ref]['card'] or {}).get('title', '')}" if ref in order else ref for ref in entry["events"]
        )
        sheet.append([number, _cell(named), _cell(entry["why"]), _cell(entry["decide"])])
    if not attention.get("entries"):
        why = attention.get("error") or "模型没写先关注页"
        sheet.append(["", "", _cell(f"（{why}：看选择表的先看块和默认排序）"), ""])
    for entry in attention.get("refused", []):
        sheet.append(["没收", _cell("、".join(entry["events"])), _cell(entry["why"]), _cell(entry["decide"])])
    if attention.get("note"):
        sheet.append(["说明", "", _cell(attention["note"]), ""])
    for cell in sheet[1]:
        cell.font = Font(bold=True)
    _style(sheet, [5, 40, 70, 50])
    for row in sheet.iter_rows(min_row=2):
        for cell in row[2:]:
            cell.fill = _fill(BLUE)


def _choices(book: Workbook, register: dict[str, Any]) -> None:
    sheet = book.create_sheet(CHOICE_SHEET)
    columns = choice_columns()
    sheet.append([name for name, _color, _width, _value in columns])
    for entry in register["events"]:
        sheet.append([_cell(value(entry)) for _name, _color, _width, value in columns])
    _style(sheet, [width for _name, _color, width, _value in columns])
    for number, (_name, color, _width, _value) in enumerate(columns, start=1):
        for row in range(1, sheet.max_row + 1):
            cell = sheet.cell(row=row, column=number)
            if row == 1:
                cell.font = Font(bold=True)
                cell.fill = _fill(color)
            elif color != GRAY:
                cell.fill = _fill(color)
    for row in range(2, sheet.max_row + 1):
        if sheet.cell(row=row, column=2).value == FIRST_LOOK:
            for number in (1, 2):
                sheet.cell(row=row, column=number).fill = _fill(PINK)
    validation = DataValidation(type="list", formula1='"' + ",".join(DECISION_LABELS.values()) + '"', allow_blank=True)
    sheet.add_data_validation(validation)
    letter = get_column_letter([name for name, *_rest in columns].index(CHOICE_HEADER) + 1)
    if sheet.max_row > 1:
        validation.add(f"{letter}2:{letter}{sheet.max_row}")
    sheet.freeze_panes = "F2"


def small_differences(register: dict[str, Any]) -> list[dict[str, Any]]:
    """The program's differences with an excess that are no row: under P36 and set aside (or not answered), by size."""

    rows = [
        entry
        for entry in register.get("differences", [])
        if entry["excess_kwh"] > 0 and not entry.get("adopted_by") and not entry.get("unclaimed") and not entry.get("must_answer")
    ]
    return sorted(rows, key=lambda entry: (-entry["excess_kwh"], entry["id"]))


def _small(book: Workbook, register: dict[str, Any]) -> None:
    sheet = book.create_sheet(SMALL_SHEET)
    energy = {row["meter"]: row["energy_kwh"] for row in register.get("coverage", [])}
    reasons = register.get("set_aside_reasons", {})
    minimum = (register.get("parameters") or {}).get("screen_min_kwh", {}).get("value")
    sheet.append([_cell(
        f"程序差额里默认参照下低于定位线 P36（{minimum} kWh）、模型放下的，按电量从大到小。它们不出判断卡（定位线只用来排序和定成不成行，不是结论：知识库 961、1732）。"
        "想让哪一条下次判断，把“差额编号”抄进分析偏好 P67（judge_differences），在同一运行编号上续跑：程序把它当够大的差额，放下了也照样成行。"
    )])
    sheet.append(["#", "差额编号", "表", "表名", "视角", "说明", "默认参照下超出 kWh", "占本表", "模型暂不立项的理由（未核实）", "依据（模型）"])
    for number, entry in enumerate(small_differences(register), start=1):
        aside = entry.get("set_aside") or {}
        total = energy.get(entry["meter"]) or 0
        sheet.append(
            [
                number, entry["id"], entry["meter"], entry["name"], f"{entry['lens']} {entry['lens_name']}", _cell(entry["title"]), entry["excess_kwh"],
                f"{entry['excess_kwh'] / total:.2%}" if total else "", reasons.get(aside.get("reason"), "没人交代") if aside else "没人交代", _cell(aside.get("note", "")),
            ]
        )
    for cell in sheet[2]:
        cell.font = Font(bold=True)
    _style(sheet, [5, 30, 12, 18, 16, 36, 14, 10, 18, 60])


def _rules(book: Workbook) -> None:
    sheet = book.create_sheet(RULES_SHEET)
    lines = [
        ["规则写在一个 YAML 文件里（出报告时作为 rules_file 给），每条规则：when 里的条件都成立时，decision 定这一件的取舍；人在选择表里填的取舍优先于规则。"],
        ["规则只读程序算的数和结构字段，以及模型建议的取舍（suggestion，一个值，不是模型的文字）；decision 写 keep、needs_data、drop，或 follow_suggestion（采纳模型对这一件的建议，报告里记为人写的规则采纳了模型建议）。"],
        ["例子："],
        ["rules:\n- when:\n  - {field: block, op: eq, value: 其余}\n  - {field: suggestion, op: eq, value: drop}\n  - {field: excess_kwh, op: lt, value: 1000}\n  decision: follow_suggestion\n  note: 不在先看块、小于 1000 kWh 的，同意模型"],
        [""],
        ["字段", "是什么"],
        *[[field, text] for field, text in RULE_FIELDS_TEXT],
    ]
    for line in lines:
        sheet.append([_cell(value) for value in line])
    _style(sheet, [40, 60])


def _questions(book: Workbook, register: dict[str, Any]) -> None:
    sheet = book.create_sheet(QUESTIONS_SHEET)
    by_role: dict[str, list[list[Any]]] = defaultdict(list)
    for question in register["site_questions"]:
        role = ROLES.get(question["ask_role"], question["ask_role"])
        by_role[role].append([role, question["question"], question["source"], "、".join(question.get("objects", [])), "、".join(question.get("settles", []))])
    sheet.append(["问谁", "问什么", "来源", "对象", "问清后能定"])
    for role in sorted(by_role, key=lambda key: (-len(by_role[key]), key)):
        for line in by_role[role]:
            sheet.append([_cell(value) for value in line])
    for cell in sheet[1]:
        cell.font = Font(bold=True)
    _style(sheet, [16, 70, 22, 22, 26])


def _receipts(book: Workbook, register: dict[str, Any]) -> None:
    sheet = book.create_sheet(RECEIPTS_SHEET)
    sheet.append(["段", "回执", "工具", "状态", "请求和结果、原始记录"])
    for key, judge in sorted(register["judges"].items()):
        for receipt in judge.get("receipts", []):
            # A call made while writing one event's cards is numbered in that event's conversation, after the reading's.
            label = receipt["receipt"] + (f"（{receipt['event']} 写卡时）" if receipt.get("event") else "")
            sheet.append([key, label, receipt.get("tool", ""), receipt.get("state_label", receipt["state"]), _cell(_receipt_text(receipt))])
    if sheet.max_row == 1:
        sheet.append(["", "", "", "", f"这次没有调用取数和检验工具（P54 每件 {register['parameters']['judge_tool_calls']['value']} 次）"])
    for cell in sheet[1]:
        cell.font = Font(bold=True)
    _style(sheet, [18, 16, 16, 12, 110])


def write_choices(path: Path, register: dict[str, Any]) -> None:
    book = Workbook()
    _guide(book, register)
    _attention(book, register)
    _choices(book, register)
    _small(book, register)
    _rules(book)
    _questions(book, register)
    _receipts(book, register)
    book.active = book.sheetnames.index(CHOICE_SHEET)
    book.save(path)


# Evidence cards ----------------------------------------------------------------------------

CARD_STYLE = """
.card{border:1px solid #d0d7de;border-radius:8px;padding:12px 16px;margin:16px 0}
.card h2{margin-top:0}.tag{display:inline-block;border-radius:4px;padding:0 6px;font-size:.8rem;background:#eef1f4;margin-right:6px}
.first{background:#f9dedc}.model{border-left:3px solid #6b9bd2;padding-left:8px}.prog{border-left:3px solid #9aa4ad;padding-left:8px}
details{margin:6px 0}summary{cursor:pointer}
@media (prefers-color-scheme: dark){.card{border-color:#30363d}.tag{background:#21262d}.first{background:#4a2421}}
"""


def _e(value: Any) -> str:
    return html.escape("" if value is None else str(value))


def _list(items: list[str]) -> str:
    items = [item for item in items if item]
    return "<ul>" + "".join(f"<li>{_e(item)}</li>" for item in items) + "</ul>" if items else "<p class='note'>（没有）</p>"


def _levels_table(row: dict[str, Any]) -> str:
    body = "".join(
        f"<tr><td>{_e(level['label'])}{'（默认）' if level['label'] == row['default_level'] else ''}</td><td>{_e(level.get('reference', ''))}</td><td>{level['excess_kwh']:,.0f}</td></tr>"
        for level in row["levels"]
    )
    return f"<table class='check'><tr><th>参照档</th><th>参照</th><th>超出 kWh</th></tr>{body}</table>"


def _receipt_html(receipt: dict[str, Any]) -> str:
    rows = receipt.get("rows") or []
    table = ""
    if rows:
        body = "".join(f"<tr><td>{_e(row['t'])}</td><td>{row['kwh']:,.2f}</td><td>{row.get('hours_with_data', '')}</td></tr>" for row in rows)
        table = f"<details><summary>逐行数据（{len(rows)} 行）</summary><table class='check'><tr><th>时间</th><th>kWh</th><th>有数据的小时</th></tr>{body}</table></details>"
    return f"<li>{_e(_receipt_text(receipt))}{table}</li>"


def card_html(entry: dict[str, Any], rows_by_id: dict[str, dict[str, Any]]) -> str:
    texts = card_texts(entry)
    grade = card_grade_texts(entry)
    card = entry["card"] or {}
    lead = rows_by_id[entry["carrier"]]
    parts = [
        f"<section class='card' id='{_e(entry['id'])}'>",
        f"<h2>{_e(entry['id'])} · {_e(texts['title'] or '（没有判断）')}</h2>",
        f"<p><span class='tag{' first' if entry['block'] == FIRST_LOOK else ''}'>{_e(entry['block'])}</span><span class='tag'>{_e(entry['meter'])} {_e(entry['name'])}</span>"
        f"<span class='tag'>模型建议：{_e(SUGGESTIONS.get(entry['suggestion'] or '', '—'))}</span><span class='tag'>机制状态：{_e(state_text(entry))}</span></p>",
    ]
    if entry["notes"]:
        parts.append(f"<p class='warn'>程序说明：{_e('；'.join(entry['notes']))}</p>")
    if card:
        parts += [
            f"<div class='model'><p><b>一句话。</b>{_e(texts['sentence'])}</p><p><b>要你定的一点。</b>{_e(texts['attention'])}</p>"
            f"<p><b>建议。</b>{_e(texts['suggestion'])}</p><p><b>优先级建议。</b>{_e(texts['priority'])}</p></div>",
        ]
    parts.append("<h3>多大（程序）</h3><div class='prog'>")
    parts.append(f"<p>载体 {_e(carrier_text(entry))}：{_e(size_text(entry))}。这是数据期内的候选偏差，不是节约量。</p>")
    parts.append(_levels_table(entry["rows"][0]))
    if len(entry["rows"]) > 1:
        parts.append("<p>同一件的其他行：</p>" + _list([others_text({**entry, "rows": [entry["rows"][0], row]}) for row in entry["rows"][1:]]))
    parts.append("</div><h3>怎么找到的、数据来源</h3><div class='prog'>")
    found = []
    for row in entry["rows"]:
        item = rows_by_id[row["row"]]
        found.append(f"{row['row']}：{row['lens']} {row['lens_name']}，{item['title']}；时段 {item['selection']}；表 {item['meter']} {item['name']}")
    for proposal in entry["proposals"]:
        found.append(f"损耗项 {proposal['item']} {proposal.get('title', '')}（{proposal.get('origin', '')}）寻找方式（模型，未核实）：{proposal.get('finding') or ''}")
    parts.append(_list(found) + "</div>")
    if card:
        parts += [
            f"<h3>思考过程（模型，未核实）</h3><div class='model'><p>{_e(texts['thinking'])}</p>"
            + "".join(f"<p>提项时（{_e(proposal['item'])}）：{_e(proposal.get('reasoning') or '')}</p>" for proposal in entry["proposals"] if proposal.get("reasoning"))
            + "</div>",
            "<h3>可能的原因（模型，未核实；证据等级按知识库 5.4）</h3><div class='model'>" + _list(texts["causes"].split("；") if texts["causes"] else []) + "</div>",
            "<h3>分级（模型建议，程序核对）</h3><div class='model'>"
            + _list([f"机制状态：{grade['state']}" + (f"（程序核对：{grade['check']}）" if grade["check"] else ""), f"机制锚：{grade['anchor']}", f"置信：{grade['confidence']}"])
            + "<p>必要证据：</p>" + _list(grade["evidence"].split("；") if grade["evidence"] else [])
            + "<p>竞争解释与最小补证：</p>" + _list(grade["competing"].split("；[") if grade["competing"] else [])
            + "</div>",
        ]
        roles = []
        for row in entry["rows"]:
            text = f"{row['row']}：{row['relation_label']}；参照意见 {row.get('reference_choice')}：{row.get('reference_reason', '')}"
            step = step_cause_text(rows_by_id[row["row"]])
            if step:
                text += f"；台阶像什么：{step}"
            scope = row.get("scope")
            if scope:
                text += f"；这段观测支持：{scope['supports']}；外推缺：{scope['extrapolation_missing']}"
            roles.append(text)
        parts.append("<h3>每一行（模型，未核实）</h3><div class='model'>" + _list(roles) + "</div>")
        parts.append("<h3>先问谁什么（模型）</h3><div class='model'>" + _list([question_text(question) for question in card.get("site_questions", [])]) + "</div>")
        parts.append("<h3>措施建议（模型，待人定）</h3><div class='model'>" + _list(texts["measures"].split("；") if texts["measures"] else []) + "</div>")
        if texts["related"]:
            parts.append(f"<p>相关的件：{_e(texts['related'])}</p>")
    receipts = entry.get("receipts") or []
    parts.append(
        "<h3>取数和检验回执（程序）</h3>"
        + ("<ul>" + "".join(_receipt_html(receipt) for receipt in receipts) + "</ul>" if receipts else "<p class='note'>（这张卡没有引回执）</p>")
        + "<p class='note'>未执行或失败的回执不是已验证的证据。</p>"
    )
    facts = [
        f"筛选：{lead['screen']['result']}（{lead['screen']['rule']} {lead['screen']['reason']}）",
        f"检查事实：{facts_text(lead)}",
        f"拆分：{decomposition_text(lead)}",
        f"稳定性：{stability_text(lead)}",
        f"台阶事实：{step_fact_text(lead)}" if step_fact_text(lead) else "",
    ]
    parts.append(f"<details><summary>载体行的检查事实、拆分和稳定性（程序）</summary>{_list(facts)}</details>")
    parts.append("</section>")
    return "\n".join(parts)


def write_cards(path: Path, register: dict[str, Any]) -> None:
    rows_by_id = {item["id"]: item for item in register["items"]}
    period = register["period"]
    index = "".join(
        f"<li><a href='#{_e(entry['id'])}'>{entry['display_order']} {_e(entry['id'])}</a> {_e((entry['card'] or {}).get('title', '（没有判断）'))}（{_e(entry['block'])}）</li>"
        for entry in register["events"]
    )
    body = [
        f"<h1>{_e(register['site'])} 证据卡</h1>",
        f"<p>数据期 {_e(period['start'])} 至 {_e(period['end'])}；{len(register['events'])} 张卡，顺序和选择表一样。灰边是程序算的，蓝边是模型的建议（未核实）；取舍在选择表里由人填。</p>",
        f"<details><summary>目录</summary><ol>{index}</ol></details>",
        *[card_html(entry, rows_by_id) for entry in register["events"]],
    ]
    page = (
        "<!doctype html><html lang='zh-CN'><head><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'>"
        f"<title>证据卡</title><style>{PAGE_STYLE}{CARD_STYLE}</style></head><body>" + "\n".join(body) + "</body></html>"
    )
    path.write_text(page, encoding="utf-8")


__all__ = [
    "ATTENTION_SHEET",
    "CARDS_PAGE",
    "CARD_HEADER",
    "CHOICE_BOOK",
    "CHOICE_SHEET",
    "GUIDE_SHEET",
    "SMALL_SHEET",
    "VERIFIED_ON",
    "VERIFIER",
    "card_html",
    "carrier_text",
    "others_text",
    "program_facts",
    "size_text",
    "small_differences",
    "state_text",
    "write_cards",
    "write_choices",
]
