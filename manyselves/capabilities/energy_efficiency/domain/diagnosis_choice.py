"""The choice book (诊断选择表.xlsx) of a diagnosis, and what a person chose in it.

The model gives a preferred conclusion, a suggested amount and a suggestion
for every question; which of it counts is a person's (2026-11-06, 11-27,
12-01: evidence may be short, and some of it only the site has, for an
expert too).  The program makes the book from the final draft, with no model
call: the questions, each with its groups of differences by use, and every
difference on its own line, none left out.  The person's columns stay empty
until the person fills them; a rule file the person wrote may fill them in
bulk.  A line of one difference goes before its group, a group before its
question, all of them before a rule.  A question marked 保留 keeps its main
line (the main amounts, the other views of the same energy, the supporting
rows): what the text itself set apart as necessary, as a metering matter or
as not told apart wants its own mark.
"""

from __future__ import annotations

import hashlib
import io
import zipfile
from pathlib import Path
from typing import Any, ClassVar, Literal

import pandas as pd
import yaml
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .diagnosis_assume import CHANGE, COLUMNS, SHEET, WHY, changes_in, read_sheet, sheet_rows
from .diagnosis_base import Numbers
from .diagnosis_forms import CONFIDENCE, STATES, SUGGESTIONS, USES
from .diagnosis_ground import (
    answer_text,
    check_text,
    evidence_check,
    is_open,
    row_short,
    row_suggestion,
    state_text,
    step_order,
    step_text,
)
from .lenses import LENSES
from .preparation import ROLES
from .selection import (
    BLUE,
    CHOICE_SHEET,
    GRAY,
    GUIDE_SHEET,
    PINK,
    RULES_SHEET,
    VERIFIED_ON,
    VERIFIER,
    YELLOW,
    Condition,
    SelectionError,
    holds,
    verifier_of,
)
from .store import SiteData
from .workbook import CHOICE_HEADER, CODE_HEADER, ID_HEADER, LABEL_DECISIONS, NOTE_HEADER, _cell

CHOICE_BOOK = "诊断选择表.xlsx"
ROWS_SHEET = "全部差额"
ASKS_SHEET = "现场核实"
LEVEL_HEADER = "选定参照"
CONCLUSION_HEADER = "改成的结论"
LAYER_HEADER = "层"
PROGRAM_HEADER = "程序看证据（和模型写的不一样才有）"
LEFT = "其余"
MISSING = "没归的"
EXTRA_USES = {"leftover": "不进正文", "unplaced": "写作时漏了"}
MAIN_LINE = ("carrier", "other_view", "support")
USE_ORDER = (*USES, *EXTRA_USES)


def choice_code(run_id: str, name: str) -> str:
    return hashlib.sha1(f"{run_id}:diagnosis:{name}".encode()).hexdigest()[:6]


def use_text(use: str) -> str:
    return USES.get(use) or EXTRA_USES.get(use, use)


def used_in(report: dict[str, Any]) -> dict[str, list[str]]:
    """Which sections stand on which assumption: named by the conclusion, or cited in the text."""

    from .diagnosis import cites_of

    found: dict[str, list[str]] = {}
    for section in report["sections"]:
        conclusion = section.get("conclusion") or {}
        for name in dict.fromkeys([*conclusion.get("assumes", []), *(token for token in cites_of(section["body"]) if token.startswith("AS-"))]):
            found.setdefault(name, []).append(section["id"])
    return found


# What there is to choose -----------------------------------------------------------


def _scalars(row: dict[str, Any], numbers: Numbers, level: str) -> dict[str, Any]:
    values = {item["label"]: item["kwh"] for item in row["levels"]}
    meter = numbers.meters.get(row["meter"], {})
    total = meter.get("energy_kwh") or 0
    return {
        "excess_kwh": values[row["default"]],
        "suggested_kwh": values[level],
        "conservative_kwh": min(values.values()),
        "liberal_kwh": max(values.values()),
        "share_of_meter": round(values[row["default"]] / total, 4) if total else None,
        "meter_kwh": total or None,
        "hours": row["shape"].get("hours"),
        "days": row["shape"].get("days"),
        "money": row.get("money"),
    }


def choice_model(final: dict[str, Any], numbers: Numbers) -> dict[str, Any]:
    """Every question, every group and every difference of the draft, with the model's suggestion.

    The questions come in the order the draft page prints them: kept ones
    that can start now, then those waiting for a fact, then the rest, the
    largest amount first; the differences in the order of the ledger.
    """

    report, run_id = final["report"], final["run_id"]
    placed: dict[str, tuple[str, dict[str, Any]]] = {}
    for section in report["sections"]:
        for entry in section["rows"]:
            placed.setdefault(entry["row"], (section["id"], entry))
    for entry in report["leftovers"]:
        for row in entry["rows"]:
            placed.setdefault(row, (LEFT, {"row": row, "use": "leftover", "level": "", "why": entry["why"], "suggest": None}))
    sections = {section["id"]: section for section in report["sections"]}
    rows = []
    for row in numbers.base["differences"]:
        question, entry = placed.get(row["id"], (MISSING, {"row": row["id"], "use": "unplaced", "level": "", "why": "", "suggest": None}))
        section = sections.get(question)
        conclusion = (section or {}).get("conclusion")
        labels = [item["label"] for item in row["levels"]]
        level = entry["level"] if entry.get("level") in labels else row["default"]
        short = row_short(entry, section, numbers)
        rows.append(
            {
                "id": row["id"],
                "check_code": choice_code(run_id, row["id"]),
                "question": question,
                "group": f"{question}·{entry['use']}",
                "use": entry["use"],
                "why": entry.get("why", ""),
                "level": level,
                "labels": labels,
                "levels": [{"label": item["label"], "kwh": item["kwh"]} for item in row["levels"]],
                "energy_total": row["energy_total"],
                "suggestion": row_suggestion(entry, conclusion),
                "meter": row["meter"],
                "name": numbers.meters.get(row["meter"], {}).get("name", ""),
                "what": row["what"],
                "when": row["when"],
                "lens": row["lens"].split()[0],
                "system": numbers.meters.get(row["meter"], {}).get("system"),
                "state": (section or {}).get("state"),
                "checked_state": evidence_check(section, numbers)["state"] if section else None,
                "evidence": "short" if short else "ok",
                "short": short,
                "confidence": (conclusion or {}).get("confidence"),
                "scalars": _scalars(row, numbers, level),
            }
        )
    questions = [
        {"id": section["id"], "check_code": choice_code(run_id, section["id"]), "title": section["title"], "state": section["state"], "check": evidence_check(section, numbers), "conclusion": section.get("conclusion"), "step": step_text(section["id"], report), "rows": [row["id"] for row in rows if row["question"] == section["id"]]}
        for section in step_order(report["sections"], report, numbers)
    ]
    for name, title in ((LEFT, "模型放在正文外的差额"), (MISSING, "写作时漏了、没有归到任何一题的差额")):
        own = [row["id"] for row in rows if row["question"] == name]
        if own:
            questions.append({"id": name, "check_code": choice_code(run_id, name), "title": title, "state": None, "check": None, "conclusion": None, "rows": own})
    groups = []
    for question in questions:
        for use in USE_ORDER:
            own = [row for row in rows if row["question"] == question["id"] and row["use"] == use]
            if not own:
                continue
            name = f"{question['id']}·{use}"
            suggestions = {row["suggestion"] for row in own}
            groups.append({"id": name, "check_code": choice_code(run_id, name), "question": question["id"], "use": use, "rows": [row["id"] for row in own], "suggestion": suggestions.pop() if len(suggestions) == 1 else None, "mixed": len({row["suggestion"] for row in own}) > 1})
    return {"run_id": run_id, "questions": questions, "groups": groups, "rows": rows}


# The book --------------------------------------------------------------------------


def _amount(row: dict[str, Any]) -> str:
    """One difference's amount: the suggested reference and the span of all of them; money where it is no energy."""

    values = [item["kwh"] for item in row["levels"]]
    if not row["energy_total"] and row["scalars"]["money"] is not None:
        return f"{row['id']} {row['meter']} 多付 {row['scalars']['money']:,.0f} 元（不进电量）"
    span = f"，各档 {min(values):,.0f}–{max(values):,.0f}" if round(min(values)) != round(max(values)) else ""
    return f"{row['id']} {row['meter']} {row['scalars']['suggested_kwh']:,.0f} kWh（{row['level']}{span}{'' if row['energy_total'] else '，不进电量'}）"


def _amounts(rows: list[dict[str, Any]], limit: int = 5) -> str:
    """The largest few, never added up: different meters have no known order, and views of one meter share energy."""

    ordered = sorted(rows, key=lambda row: -row["scalars"]["suggested_kwh"])
    more = f"；另 {len(ordered) - limit} 条见“{ROWS_SHEET}”" if len(ordered) > limit else ""
    return "；".join(_amount(row) for row in ordered[:limit]) + more


def _objects(rows: list[dict[str, Any]]) -> str:
    return "、".join(dict.fromkeys(f"{row['meter']} {row['name']}".strip() for row in rows))


def _style(sheet: Any, widths: list[int], head: int = 1) -> None:
    for number, width in enumerate(widths, start=1):
        sheet.column_dimensions[get_column_letter(number)].width = width
    for row in sheet.iter_rows():
        for cell in row:
            cell.alignment = Alignment(wrap_text=True, vertical="top")
    for cell in sheet[head]:
        cell.font = Font(bold=True)


def _paint(sheet: Any, names: list[str], colors: dict[str, str], first: int) -> None:
    for number, name in enumerate(names, start=1):
        if name in colors:
            for row in range(first, sheet.max_row + 1):
                sheet.cell(row=row, column=number).fill = PatternFill("solid", fgColor=colors[name])


def _choose_list(sheet: Any, column: int, first: int) -> None:
    validation = DataValidation(type="list", formula1='"' + ",".join(SUGGESTIONS.values()) + '"', allow_blank=True)
    sheet.add_data_validation(validation)
    if sheet.max_row >= first:
        letter = get_column_letter(column)
        validation.add(f"{letter}{first}:{letter}{sheet.max_row}")


CHOICE_COLUMNS = (
    (LAYER_HEADER, 6),
    (ID_HEADER, 14),
    (CODE_HEADER, 8),
    ("事情（模型）", 26),
    ("看法（模型）", 18),
    ("条数", 6),
    ("对象", 24),
    ("建议的量（程序的数，不相加）", 44),
    ("首选结论·怎么处置（模型，待人定）", 50),
    ("首选结论·什么机制（模型）", 36),
    ("模型建议", 9),
    ("第一步（程序按动作分）", 22),
    ("信度", 6),
    ("证据状态", 16),
    (PROGRAM_HEADER, 40),
    ("用了哪条假设", 30),
    ("最强的反证", 34),
    ("什么会推翻它", 34),
    ("另一种解释和那时的量", 40),
    (CHOICE_HEADER, 10),
    (NOTE_HEADER, 26),
    (CONCLUSION_HEADER, 34),
)
ROW_COLUMNS = (
    (ID_HEADER, 18),
    (CODE_HEADER, 8),
    ("题", 6),
    ("看法（模型）", 18),
    ("对象", 20),
    ("是什么", 34),
    ("时段", 24),
    ("建议参照（模型）", 14),
    ("建议参照下 kWh", 12),
    ("各档 kWh", 34),
    ("为什么这样看（模型）", 40),
    ("模型建议", 9),
    (PROGRAM_HEADER, 24),
    (CHOICE_HEADER, 10),
    (NOTE_HEADER, 26),
    (LEVEL_HEADER, 14),
)
RULE_TEXT = (
    ("excess_kwh", "默认参照下的差额（kWh）"),
    ("suggested_kwh", "建议参照下的差额（kWh）"),
    ("conservative_kwh", "最小一档的差额（kWh）"),
    ("liberal_kwh", "最大一档的差额（kWh）"),
    ("share_of_meter", "默认参照下的差额占本表全期电量的比例"),
    ("meter_kwh", "本表全期电量（kWh）"),
    ("hours", "差额的时长（小时）"),
    ("days", "差额的天数"),
    ("money", "多付的电费"),
    ("lens", "视角（L1…L8、D1、M）"),
    ("system", "系统"),
    ("meter_ids", "表（contains）"),
    ("question", "哪一题：Q1…、其余、没归的"),
    ("use", "看法：" + "、".join(f"{key} {text}" for key, text in (*USES.items(), *EXTRA_USES.items()))),
    ("suggestion", "模型建议的取舍：keep、needs_data、drop"),
    ("state", "这一题的证据状态（模型写的）：" + "、".join(STATES)),
    ("checked_state", "这一题的证据状态（程序按引到的证据封顶以后）"),
    ("evidence", "模型建议不保留时缺不缺条件：short 缺（靠假设、没排除的另一种解释、没引证据），ok 不缺或没有建议不保留"),
    ("confidence", "这一题首选结论的信度：high、medium、low"),
)


def _guide(book: Workbook, final: dict[str, Any], model: dict[str, Any], numbers: Numbers) -> None:
    sheet = book.active
    sheet.title = GUIDE_SHEET
    period = numbers.base["period"]
    lines: list[tuple[str, bool]] = [
        (f"{numbers.base['site']} 能效诊断：选择表", True),
        (f"数据期 {period['first_day']} 至 {period['last_day']}；{sum(1 for item in model['questions'] if item['conclusion'] is not None or item['state'])} 个业务问题、{len(model['groups'])} 组、{len(model['rows'])} 条差额，一条不漏。", False),
        ("", False),
        ("怎么选", True),
        ("1. “选择表”页：每个业务问题一行，下面是这一题按看法分的组。模型已经给了首选结论、建议的量、用了哪条假设、什么会推翻它；它只是建议，留不留、怎么算由你定。问题行的先后是程序排的：模型建议保留、第一步不用等人回答（“第一步”栏写现在就动手）的在前，要等确认一个事实的其次，再是需补资料、不保留的；同类按建议的量从大到小。", False),
        ("2. 在“取舍”栏填 保留、不保留或需补资料。填在问题行：不保留、需补资料管这一题的全部差额；保留只管主线（主数、同一份电的另一种看法、旁证），其余的组要另填。填在组行管这一组。", False),
        (f"3. 要逐条定、要换参照的，在“{ROWS_SHEET}”页那一条上填。一条上的填法优先于组，组优先于题，都优先于规则。", False),
        (f"4. 不同意结论的，在问题行的“{CONCLUSION_HEADER}”写你的话；不同意假设的，在“{SHEET}”页的“{CHANGE}”写你的取法。只有受影响的那几节会按你的选择重写，别的原样用。", False),
        ("5. 想整批处理的写规则文件（见“人定规则”页），报告里记为人写的规则。", False),
        ("6. 每一条差额都定过，才出正式报告；没定完不出。程序不预填任何一格。", False),
        ("", False),
        ("核实人和日期只写一次，在下面两格的 B 栏：", True),
        (VERIFIER, True),
        (VERIFIED_ON, True),
        ("", False),
        ("颜色：灰 程序算的；蓝 模型的建议（未核实）；黄 你填；粉 问题行", False),
        ("电量都是数据期内和参照比的候选差额，不是节约量，不年化；各行不相加：同一块表上看同一份电的几行只有一个主数，不同的表没有确认上下级。", False),
        (f"没有登记的假设、没过核对的现场问题，都列在“{SHEET}”和“{ASKS_SHEET}”页。", False),
    ]
    for number, (text, bold) in enumerate(lines, start=1):
        cell = sheet.cell(row=number, column=1, value=_cell(text))
        cell.font = Font(bold=bold, size=14 if number == 1 else 11)
        cell.alignment = Alignment(wrap_text=True, vertical="top")
        if text in (VERIFIER, VERIFIED_ON):
            sheet.cell(row=number, column=2).fill = PatternFill("solid", fgColor=YELLOW)
    sheet.column_dimensions["A"].width = 110
    sheet.column_dimensions["B"].width = 30


def _choices(book: Workbook, model: dict[str, Any], numbers: Numbers) -> None:
    from .diagnosis import shown

    sheet = book.create_sheet(CHOICE_SHEET)
    names = [name for name, _width in CHOICE_COLUMNS]
    sheet.append(names)
    by_id = {row["id"]: row for row in model["rows"]}
    lines: list[int] = []
    for question in model["questions"]:
        rows = [by_id[name] for name in question["rows"]]
        value = question["conclusion"]
        main = [row for row in rows if row["use"] == "carrier"]
        cells = {
            LAYER_HEADER: "问题",
            ID_HEADER: question["id"],
            CODE_HEADER: question["check_code"],
            "事情（模型）": question["title"],
            "条数": len(rows),
            "对象": _objects(main or rows) if rows else "（底稿没有这一条：模型自己组计算链找出来的，量见首选结论里引的回执）",
            "建议的量（程序的数，不相加）": _amounts(main) if main else "",
            "证据状态": state_text(question["check"]) if question["check"] else "",
            "第一步（程序按动作分）": question.get("step", ""),
            PROGRAM_HEADER: check_text(question["check"]).removeprefix("程序看证据：") if question["check"] else "",
        }
        if value:
            assumed = [f"{name} {numbers.register[name]['rule']}" if name in numbers.register else f"{name}（没有登记）" for name in value["assumes"]]
            assumed += [f"没有登记：{topic}" for topic in value["unregistered"]]
            cells |= {
                "首选结论·怎么处置（模型，待人定）": shown(value["text"], numbers),
                "首选结论·什么机制（模型）": shown(value["mechanism"], numbers),
                "模型建议": SUGGESTIONS[value["suggestion"]],
                "信度": CONFIDENCE[value["confidence"]],
                "用了哪条假设": "；".join(assumed),
                "最强的反证": shown(value["against"], numbers),
                "什么会推翻它": shown(value["overturned_by"], numbers),
                "另一种解释和那时的量": "；".join(f"{shown(entry['explanation'], numbers)}（{'没排除' if is_open(entry, numbers) else '已排除 ' + '、'.join(entry['excluded_by'])}）：{shown(entry['amount'], numbers) or '没写量'}{'，建议' + SUGGESTIONS[entry['suggestion']] if entry['suggestion'] else ''}" for entry in value["alternatives"]),
            }
        elif question["state"]:
            cells["首选结论·怎么处置（模型，待人定）"] = "（模型没写首选结论）"
        sheet.append([_cell(cells.get(name, "")) for name in names])
        lines.append(sheet.max_row)
        for group in (item for item in model["groups"] if item["question"] == question["id"]):
            own = [by_id[name] for name in group["rows"]]
            cells = {
                LAYER_HEADER: "组",
                ID_HEADER: group["id"],
                CODE_HEADER: group["check_code"],
                "看法（模型）": use_text(group["use"]),
                "条数": len(own),
                "对象": _objects(own),
                "建议的量（程序的数，不相加）": _amounts(own),
                "模型建议": SUGGESTIONS[group["suggestion"]] if group["suggestion"] else ("各条不一，见“全部差额”" if group["mixed"] else "模型没给"),
            }
            sheet.append([_cell(cells.get(name, "")) for name in names])
    _style(sheet, [width for _name, width in CHOICE_COLUMNS])
    blue = {name: BLUE for name in ("事情（模型）", "看法（模型）", "首选结论·怎么处置（模型，待人定）", "首选结论·什么机制（模型）", "模型建议", "信度", "证据状态", "用了哪条假设", "最强的反证", "什么会推翻它", "另一种解释和那时的量")}
    gray = {name: GRAY for name in (LAYER_HEADER, ID_HEADER, CODE_HEADER, "条数", "对象", "建议的量（程序的数，不相加）", "第一步（程序按动作分）", PROGRAM_HEADER)}
    _paint(sheet, names, {**gray, **blue, CHOICE_HEADER: YELLOW, NOTE_HEADER: YELLOW, CONCLUSION_HEADER: YELLOW}, 2)
    for line in lines:
        for number in (1, 2, 3):
            sheet.cell(row=line, column=number).fill = PatternFill("solid", fgColor=PINK)
    _choose_list(sheet, names.index(CHOICE_HEADER) + 1, 2)
    sheet.freeze_panes = "E2"


def _rows(book: Workbook, model: dict[str, Any], numbers: Numbers) -> None:
    from .diagnosis import shown

    sheet = book.create_sheet(ROWS_SHEET)
    names = [name for name, _width in ROW_COLUMNS]
    sheet.append(names)
    order = {question["id"]: number for number, question in enumerate(model["questions"])}
    for row in sorted(model["rows"], key=lambda item: (order[item["question"]], USE_ORDER.index(item["use"]), -item["scalars"]["suggested_kwh"])):
        sheet.append(
            [
                _cell(value)
                for value in (
                    row["id"],
                    row["check_code"],
                    row["question"],
                    use_text(row["use"]),
                    f"{row['meter']} {row['name']}".strip(),
                    row["what"],
                    row["when"],
                    row["level"],
                    round(row["scalars"]["suggested_kwh"]),
                    "；".join(f"{item['label']} {item['kwh']:,.0f}" for item in row["levels"]) + ("" if row["energy_total"] else "；不进电量"),
                    shown(row["why"], numbers),
                    SUGGESTIONS[row["suggestion"]] if row["suggestion"] else "模型没给",
                    f"缺条件：{row['short']}" if row["short"] else "",
                    "",
                    "",
                    "",
                )
            ]
        )
    _style(sheet, [width for _name, width in ROW_COLUMNS])
    blue = {name: BLUE for name in ("看法（模型）", "建议参照（模型）", "为什么这样看（模型）", "模型建议")}
    gray = {name: GRAY for name in (ID_HEADER, CODE_HEADER, "题", "对象", "是什么", "时段", "建议参照下 kWh", "各档 kWh", PROGRAM_HEADER)}
    _paint(sheet, names, {**gray, **blue, CHOICE_HEADER: YELLOW, NOTE_HEADER: YELLOW, LEVEL_HEADER: YELLOW}, 2)
    _choose_list(sheet, names.index(CHOICE_HEADER) + 1, 2)
    sheet.freeze_panes = "C2"


def _register(book: Workbook, final: dict[str, Any]) -> None:
    sheet = book.create_sheet(SHEET)
    sheet.append(list(COLUMNS))
    for line in sheet_rows(final["register"], used_in(final["report"])):
        sheet.append([_cell(value) for value in line])
    _style(sheet, [12, 20, 18, 50, 40, 44, 36, 36, 12, 10, 40, 26])
    _paint(sheet, list(COLUMNS), {CHANGE: YELLOW, WHY: YELLOW}, 2)
    sheet.freeze_panes = "C2"


def _asks(book: Workbook, final: dict[str, Any], numbers: Numbers) -> None:
    from .diagnosis import shown

    sheet = book.create_sheet(ASKS_SHEET)
    sheet.append(["编号", "问谁", "问什么", "要什么记录", "关系到哪几题", "问之前查过什么", "答复之前按什么定", "怎么答就怎么变", "在哪里"])
    for ask, where in [*((ask, "现场问题") for ask in final["report"]["asks"]), *((ask, f"先不问，照假设定：{ask['merged_because']}") for ask in final.get("merged_asks", []))]:
        sheet.append(
            [
                _cell(value)
                for value in (
                    ask["id"],
                    ROLES.get(ask["role"], ask["role"]),
                    shown(ask["question"], numbers),
                    ask["record"],
                    "、".join(ask["questions"]),
                    "；".join([*(f"{entry['id']}{' ' + '、'.join(entry['columns']) if entry['columns'] else ''}：{entry['found']}" for entry in ask["searched"]), *(f"没写查过 {text}" for text in ask.get("not_looked", []))]),
                    "、".join(ask["meanwhile"]),
                    "；".join(shown(answer_text(entry), numbers) for entry in ask["answers"]) or shown(ask["effect"], numbers),
                    where,
                )
            ]
        )
    _style(sheet, [8, 14, 50, 36, 12, 50, 14, 50, 40])


def _rules(book: Workbook) -> None:
    sheet = book.create_sheet(RULES_SHEET)
    for line in (
        ["规则写在一个 YAML 文件里（出正式报告时作为 rules_file 给），按差额一条一条套：when 里的条件都成立时，decision 定这一条的取舍；人在选择表里填的优先于规则。"],
        ["规则只读程序算的数、结构字段，以及模型的建议和看法（各是一个值，不是模型的文字）；decision 写 keep、needs_data、drop，或 follow_suggestion（采纳模型对这一条的建议，报告里记为人写的规则采纳了模型建议）。"],
        ["例子："],
        ["rules:\n- when:\n  - {field: use, op: in, value: [support, other_view]}\n  - {field: excess_kwh, op: lt, value: 1000}\n  decision: follow_suggestion\n  note: 小于 1000 kWh 的旁证，同意模型"],
        [""],
        ["字段", "是什么"],
        *([field, text] for field, text in RULE_TEXT),
    ):
        sheet.append([_cell(value) for value in line])
    _style(sheet, [60, 80])


def write_choice_book(site: SiteData, final: dict[str, Any], numbers: Numbers) -> str:
    """Write the book beside the pages, nothing in a person's column; its path relative to the workspace."""

    model = choice_model(final, numbers)
    book = Workbook()
    _guide(book, final, model, numbers)
    _choices(book, model, numbers)
    _rows(book, model, numbers)
    _register(book, final)
    _asks(book, final, numbers)
    _rules(book)
    data = io.BytesIO()
    book.save(data)
    return site.deliver(f"energy-diagnosis/{CHOICE_BOOK}", data.getvalue())


# What the person chose ---------------------------------------------------------------


class RowCondition(Condition):
    KINDS: ClassVar[dict[str, str]] = {
        **{name: "number" for name in ("excess_kwh", "suggested_kwh", "conservative_kwh", "liberal_kwh", "share_of_meter", "meter_kwh", "hours", "days", "money")},
        **{name: "text" for name in ("lens", "system", "question", "use", "suggestion", "state", "checked_state", "evidence", "confidence")},
        "meter_ids": "list",
    }
    WORDS: ClassVar[dict[str, set[str]]] = {"lens": set(LENSES), "use": {*USES, *EXTRA_USES}, "suggestion": set(SUGGESTIONS), "state": set(STATES), "checked_state": set(STATES), "evidence": {"ok", "short"}, "confidence": set(CONFIDENCE)}


class RowRule(BaseModel):
    model_config = ConfigDict(extra="forbid")
    when: list[RowCondition] = Field(min_length=1)
    decision: Literal["keep", "drop", "needs_data", "follow_suggestion"]
    note: str = ""


class RowRules(BaseModel):
    model_config = ConfigDict(extra="forbid")
    rules: list[RowRule] = Field(min_length=1)


def load_row_rules(path: Path) -> RowRules:
    try:
        return RowRules.model_validate(yaml.safe_load(Path(path).read_text(encoding="utf-8")))
    except (OSError, yaml.YAMLError, UnicodeDecodeError, ValidationError) as exc:
        raise SelectionError(f"rules file is not valid: {exc}") from exc


def _sheet(path: Path, name: str, needed: tuple[str, ...]) -> pd.DataFrame:
    try:
        frame = pd.read_excel(path, sheet_name=name, dtype=str).fillna("")
    except (OSError, ValueError, KeyError, ImportError, SyntaxError, zipfile.BadZipFile) as exc:
        raise SelectionError(f"{CHOICE_BOOK} 的“{name}”页读不出来（另存为 .xlsx）：{exc}") from exc
    frame.columns = [str(column).strip() for column in frame.columns]
    for column in needed:
        if column not in frame.columns:
            raise SelectionError(f"“{name}”页没有“{column}”栏")
    return frame


def read_choices(path: Path, model: dict[str, Any]) -> dict[str, Any]:
    """What was filled in, per question, group and difference; a line of another run or an edited number is refused."""

    path = Path(path)
    if path.suffix.casefold() not in {".xlsx", ".xlsm"}:
        raise SelectionError(f"填好的选择表要是 .xlsx，不是 {path.suffix or '没有后缀的文件'}")
    known = {entry["id"]: entry["check_code"] for part in ("questions", "groups", "rows") for entry in model[part]}
    labels = {row["id"]: row["labels"] for row in model["rows"]}
    marks: dict[str, dict[str, str]] = {}
    problems: list[str] = []
    for name, extra in ((CHOICE_SHEET, (CONCLUSION_HEADER,)), (ROWS_SHEET, (LEVEL_HEADER,))):
        frame = _sheet(path, name, (ID_HEADER, CODE_HEADER, CHOICE_HEADER))
        for position, line in frame.iterrows():
            value = {key: str(line.get(key, "") or "").strip() for key in (ID_HEADER, CODE_HEADER, CHOICE_HEADER, NOTE_HEADER, *extra)}
            filled = {key: value[key] for key in (CHOICE_HEADER, NOTE_HEADER, *extra) if value[key]}
            if not value[ID_HEADER]:
                if filled:
                    problems.append(f"“{name}”第 {position + 2} 行填了内容，没有编号")
                continue
            where = f"“{name}”第 {position + 2} 行 {value[ID_HEADER]}"
            if value[ID_HEADER] not in known:
                problems.append(f"{where} 不在这份选择表里")
                continue
            if value[CODE_HEADER] != known[value[ID_HEADER]]:
                problems.append(f"{where} 的核对码是 {value[CODE_HEADER]!r}，这里是 {known[value[ID_HEADER]]!r}（可能来自另一次运行，或编号被改过）")
                continue
            if not filled:
                continue
            if value[CHOICE_HEADER] and value[CHOICE_HEADER] not in LABEL_DECISIONS:
                problems.append(f"{where} 的取舍 {value[CHOICE_HEADER]!r} 不是 保留/不保留/需补资料")
                continue
            if filled.get(LEVEL_HEADER) and filled[LEVEL_HEADER] not in labels.get(value[ID_HEADER], []):
                problems.append(f"{where} 的参照 {filled[LEVEL_HEADER]!r} 不在这一条的各档里：{'、'.join(labels.get(value[ID_HEADER], []))}")
                continue
            if value[ID_HEADER] in marks:
                problems.append(f"{where} 写了不止一行")
                continue
            marks[value[ID_HEADER]] = {"decision": LABEL_DECISIONS.get(value[CHOICE_HEADER], ""), "note": value[NOTE_HEADER], "level": filled.get(LEVEL_HEADER, ""), "conclusion": filled.get(CONCLUSION_HEADER, "")}
    if problems:
        raise SelectionError("选择表有问题：" + "；".join(problems[:12]))
    return {"marks": marks, "assumptions": changes_in(read_sheet(path)), **verifier_of(path)}


def _value(row: dict[str, Any], name: str) -> Any:
    if name == "meter_ids":
        return [row["meter"]]
    return row["scalars"].get(name) if name in row["scalars"] else row.get(name)


def select_rows(model: dict[str, Any], chosen: dict[str, Any] | None, rules: RowRules | None) -> dict[str, Any]:
    """The decision on every difference and who made it; nothing the model suggested decides."""

    marks = (chosen or {}).get("marks", {})
    rows: list[dict[str, Any]] = []
    unchosen: list[str] = []
    warnings: list[str] = []
    for row in model["rows"]:
        found: dict[str, Any] = {"row": row["id"], "question": row["question"], "use": row["use"], "suggestion": row["suggestion"], "decision": "unselected", "by": "", "note": "", "level": row["level"], "level_by": "model"}
        own = marks.get(row["id"])
        if own and own["level"]:
            found |= {"level": own["level"], "level_by": "person" if own["level"] != row["level"] else "model"}
        for name, by in ((row["id"], "person"), (row["group"], "person（组）"), (row["question"], "person（题）")):
            mark = marks.get(name)
            if not mark or not mark["decision"]:
                continue
            if by == "person（题）" and mark["decision"] == "keep" and row["use"] not in MAIN_LINE:
                continue
            found |= {"decision": mark["decision"], "by": by, "note": mark["note"]}
            break
        else:
            for number, rule in enumerate(rules.rules if rules else [], start=1):
                if not all(holds(condition, _value(row, condition.field)) for condition in rule.when):
                    continue
                if rule.decision == "follow_suggestion":
                    if not row["suggestion"]:
                        warnings.append(f"规则 {number} 要采纳模型建议，{row['id']} 没有模型建议，不按这条定")
                        continue
                    found |= {"decision": row["suggestion"], "by": f"rule {number}", "note": rule.note, "followed_suggestion": True}
                else:
                    found |= {"decision": rule.decision, "by": f"rule {number}", "note": rule.note}
                break
        if found["decision"] == "unselected":
            unchosen.append(row["id"])
        rows.append(found)
    counts = {decision: sum(1 for row in rows if row["decision"] == decision) for decision in ("keep", "drop", "needs_data", "unselected")}
    questions = []
    for question in model["questions"]:
        own = [row for row in rows if row["question"] == question["id"]]
        leading = [row for row in own if row["use"] == "carrier"] or [row for row in own if row["use"] in MAIN_LINE] or own
        decisions = [row["decision"] for row in leading]
        decision = next((name for name in ("keep", "needs_data", "drop") if name in decisions), "unselected")
        mark = marks.get(question["id"], {})
        if not question["rows"] and question["id"].startswith("Q"):  # what the model found with its own chains: only the person keeps or drops it
            decision = mark.get("decision") or "unselected"
            if decision == "unselected":
                unchosen.append(question["id"])
        questions.append({"id": question["id"], "decision": decision, "note": mark.get("note", ""), "conclusion": mark.get("conclusion", "")})
    return {
        "source_run_id": model["run_id"],
        "rows": rows,
        "questions": questions,
        "counts": counts,
        "unchosen": unchosen,
        "warnings": warnings,
        "assumptions": (chosen or {}).get("assumptions", []),
        "verifier": (chosen or {}).get("verifier", ""),
        "verified_on": (chosen or {}).get("verified_on", ""),
    }


def require_rows_chosen(selection: dict[str, Any], model: dict[str, Any]) -> None:
    """Refuse the formal report while a difference has no person's choice (no mark, no rule); say which groups they are in."""

    unchosen = set(selection["unchosen"])
    if not unchosen:
        return
    groups = [f"{group['id']}（{len(unchosen & set(group['rows']))} 条）" for group in model["groups"] if unchosen & set(group["rows"])]
    found = [question["id"] for question in model["questions"] if question["id"] in unchosen]
    groups += [f"{question}（模型自己算出来的，没有底稿差额）" for question in found]
    # A rule file decides differences only; what the model found with its own chains only the person decides
    # (select_rows reads no rule for a question without rows).
    ways = []
    if len(unchosen) > len(found):
        ways.append(f"差额在 {CHOICE_BOOK} 的“{CHOICE_SHEET}”页填组或题的取舍，或在“{ROWS_SHEET}”页逐条填，或写规则文件定")
    if found:
        ways.append(f"模型自己算出来的事（{'、'.join(found)}）只能人在 {CHOICE_BOOK} 的“{CHOICE_SHEET}”页填这一题的取舍，规则文件定不了")
    raise SelectionError(
        f"还有 {len(unchosen)} 条差额或模型自己算出来的事没有人定过：{'、'.join(groups[:10])}{'…' if len(groups) > 10 else ''}。正式报告要在人选完以后才出："
        f"{'；'.join(ways)}；人选之前只有待选稿和选择表"
    )


__all__ = [
    "CHOICE_BOOK",
    "CONCLUSION_HEADER",
    "LEFT",
    "LEVEL_HEADER",
    "MAIN_LINE",
    "ROWS_SHEET",
    "RowRules",
    "choice_code",
    "choice_model",
    "load_row_rules",
    "read_choices",
    "require_rows_chosen",
    "select_rows",
    "use_text",
    "used_in",
    "write_choice_book",
]
