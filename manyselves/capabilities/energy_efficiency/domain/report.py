"""Assemble the report from a person's selection, from the same register the person chose on: per event, by the program.

Only a person's marks or a person's rules decide what is kept (2026-11-28);
the program assembles the report once every card was chosen, and names the
register (its sha256) it was assembled from.  No writing model takes part:
every sentence is the card's or the program's, every number the register's.

The structure follows what an energy audit report hands over (ISO 50002:
"ranked recommendations for improvement in terms of energy performance",
"sufficiently detailed to allow for effective decision making") within what
this run can show:

1 范围和版本 · 2 总览 (the kept events in one table) · 3 保留的 (one part per
event: what it is, how it was found and from which data, how large under the
person's reference with every other level and view, why it may be a loss,
the possible causes with their evidence level, the person's choice, what to
confirm and whom to ask, the model's measures marked as the person's to
decide) · 4 需补资料的 · 5 不保留的 · 6 查了什么、没查到什么 · appendices: the
thresholds, the data sources, the site checklist by role, the cards.

Amounts are candidate deviations within the data period, not savings, and
never annualised: savings "cannot be directly measured, because savings
represent the absence of energy" and are estimated "such that they are not
overstated" (IPMVP); KB 8.7 keeps "待验证" amounts out of any total of proven
ones.  Each event shows the range from its most conservative to its widest
reference (IPMVP Option A reports "the range of possible savings").  The
kept events' amounts are added only after taking off what their carriers on
one meter share (KB 4.7.1: one event, one carrier); events on different
meters may nest, which the total says.
"""

from __future__ import annotations

import html
import re
from collections import defaultdict
from pathlib import Path
from typing import Any

from .choices import CARDS_PAGE, CHOICE_BOOK, others_text
from .model_sheets import model_html, parameter_lines
from .preparation import ROLES
from .submissions import EVIDENCE_LEVELS, SUGGESTIONS
from .workbook import PAGE_STYLE, card_grade_summary, card_texts, coverage_html, day_type_rows, metering_doubts, question_text

_LABELS = {"keep": "保留", "drop": "不保留", "needs_data": "需补资料", "unselected": "没选"}
REPORT_PARAMETERS = ("P13", "P36", "P37", "P44", "P46", "P53", "P54")


def _by(decision: dict[str, Any]) -> str:
    if decision["by"] == "person":
        return "人"
    if (decision["by"] or "").startswith("rule "):
        text = f"人写的规则 {decision['by'].removeprefix('rule ')}"
        return text + ("（采纳模型建议）" if decision.get("followed_suggestion") else "")
    return "没选"


def _md(value: Any) -> str:
    """Text kept on one Markdown line (and in one table cell)."""

    return re.sub(r"\s*[\r\n]+\s*", " ", "" if value is None else str(value)).replace("|", "｜").strip()


def _chosen(entry: dict[str, Any], decision: dict[str, Any], rows: dict[str, dict[str, Any]]) -> tuple[str, str, float]:
    """The carrier and reference the person chose (or the model's carrier and the default), and the amount under them."""

    carrier = decision.get("carrier") or entry["carrier"]
    row = rows[carrier]
    level = decision.get("level") or row["default_level"]
    found = next((item for item in row["levels"] if item["label"] == level), None)
    return carrier, level, float(found["excess_kwh"] if found else row["excess_kwh"])


def _range(row: dict[str, Any]) -> tuple[float, float]:
    values = [level["excess_kwh"] for level in row["levels"]] or [row["excess_kwh"]]
    return min(values), max(values)


def _span(low: float, high: float) -> str:
    return f"{low:,.0f}" if round(low) == round(high) else f"{low:,.0f}–{high:,.0f}"


def _main_level(entry: dict[str, Any]) -> str:
    causes = (entry.get("card") or {}).get("causes", [])
    order = ("direct", "field_supported", "hypothesis")
    levels = [cause.get("level", "hypothesis") for cause in causes if cause.get("status") != "dropped"]
    return EVIDENCE_LEVELS[min(levels, key=order.index)] if levels else "（没有原因）"


def _first_role(entry: dict[str, Any]) -> str:
    questions = (entry.get("card") or {}).get("site_questions", [])
    return ROLES.get(questions[0]["ask_role"], questions[0]["ask_role"]) if questions else ""


def _heading(entry: dict[str, Any], decision: dict[str, Any], rows: dict[str, dict[str, Any]]) -> str:
    """The event's name in the report: the model's title where the person took the model's suggestion.

    Otherwise the program's description of the carrier row, so that no heading carries a verdict the person did not
    take; the model's title stays in the event's part, marked as the model's.
    """

    title = (entry.get("card") or {}).get("title") or ""
    if title and entry.get("suggestion") == decision["decision"]:
        return title
    carrier = decision.get("carrier") or entry["carrier"]
    return rows[carrier]["title"] if carrier in rows else (title or entry["id"])


def _number(entry: dict[str, Any]) -> str:
    return f"{entry['display_order']}（{entry['id']}）"


def _shared_between(kept: list[tuple[dict[str, Any], str]], rows: dict[str, dict[str, Any]]) -> tuple[float, list[str]]:
    """What the kept events' carriers on one meter share (under their default reference), taken off once per pair."""

    total = 0.0
    lines = []
    for position, (first, first_row) in enumerate(kept):
        for second, second_row in kept[position + 1 :]:
            if first["meter"] != second["meter"]:
                continue
            shared = next((entry["kwh"] for entry in rows[first_row].get("overlaps", []) if entry["id"] == second_row), 0.0)
            if shared:
                total += shared
                lines.append(f"{first['id']} 和 {second['id']} 共用 {shared:,.0f} kWh")
    return total, lines


def _event_part(entry: dict[str, Any], decision: dict[str, Any], rows: dict[str, dict[str, Any]], number: str) -> list[str]:
    texts = card_texts(entry)
    card = entry.get("card") or {}
    carrier, level, amount = _chosen(entry, decision, rows)
    low, high = _range(rows[carrier])
    others = others_text(entry)
    found = [f"{row['row']}（{row['lens']} {row['lens_name']}）：{rows[row['row']]['title']}" for row in entry["rows"]]
    findings = [f"{proposal['item']} {proposal.get('title', '')}：{proposal.get('finding') or ''}" for proposal in entry["proposals"] if proposal.get("finding")]
    heading = _heading(entry, decision, rows)
    lines = [
        f"### {number} {_md(heading)}（{_md(entry['meter'])} {_md(entry['name'])}）",
        "",
    ]
    if texts["title"] and texts["title"] != heading:
        lines += [
            f"**模型拟的标题。** {_md(texts['title'])}（模型建议{SUGGESTIONS.get(entry.get('suggestion') or '', '—')}，人定为{_LABELS[decision['decision']]}；上面的标题是程序对载体行的说明）",
            "",
        ]
    lines += [
        f"**是什么（模型）。** {_md(texts['sentence']) or '（模型没有判断这一件）'}",
        "",
        f"**怎么找到的、数据来源。** {_md('；'.join(found))}。" + (f" 提项时的寻找方式（模型）：{_md('；'.join(findings))}。" if findings else ""),
        "",
        f"**多大。** {'人选' if decision.get('carrier') or decision.get('level') else '默认'}的载体和参照：{_md(carrier)}，“{_md(level)}”下 {amount:,.0f} kWh；这一行各档 {_span(low, high)} kWh"
        + (f"。其他视角：{_md(others)}" if others else "")
        + ("。不进电量合计（和别的行不同口径）" if not rows[carrier]["in_totals"] else "")
        + "。这是数据期内的候选偏差，多少可避免没有验证。",
        "",
    ]
    if card:
        lines += [
            f"**为什么可能是损耗（模型，未核实）。** {_md(texts['thinking'])}",
            "",
            "**可能的原因（模型，未核实）。**",
            "",
            *[f"- {_md(cause['cause'])}：{EVIDENCE_LEVELS.get(cause.get('level', ''), '')}" + (f"；反对：{_md(cause['against'])}" if cause.get("against") else "") for cause in card.get("causes", []) if cause.get("status") != "dropped"],
            "",
            f"**分级（模型建议）。** {_md(card_grade_summary(entry))}",
            "",
        ]
    note = f"，理由：{_md(decision['note'])}" if decision.get("note") else ""
    suggestion = f"（模型建议：{SUGGESTIONS[entry['suggestion']]}）" if entry.get("suggestion") else "（模型没有建议）"
    lines += [f"**人的判断。** {_LABELS[decision['decision']]}（{_by(decision)}）{note}{suggestion}" + (f"；业务优先级：{_md(decision['priority'])}" if decision.get("priority") else "") + "。", ""]
    if card:
        questions = "；".join(question_text(question) for question in card.get("site_questions", []))
        lines += [f"**要确认的事。** {_md(questions) or '（没有）'}" + (f" 措施方向（模型建议，待人定）：{_md(texts['measures'])}" if texts["measures"] else ""), ""]
    lines += [f"证据卡：{CARDS_PAGE}#{entry['id']}", ""]
    return lines


def build_report(register: dict[str, Any], selection: dict[str, Any], sources: list[dict[str, Any]]) -> tuple[str, str]:
    decisions = {decision["card_id"]: decision for decision in selection["decisions"]}
    rows = {item["id"]: item for item in register["items"]}
    entries = [entry for entry in register["events"] if entry["id"] in decisions]
    kept = [entry for entry in entries if decisions[entry["id"]]["decision"] == "keep"]
    waiting = [entry for entry in entries if decisions[entry["id"]]["decision"] == "needs_data"]
    dropped = [entry for entry in entries if decisions[entry["id"]]["decision"] == "drop"]
    counts = selection["counts"]
    summary = register["summary"]
    period = register["period"]
    numbers = {entry["id"]: _number(entry) for entry in entries}
    md = [
        f"# {_md(register['site'])} 能效诊断报告（待审）",
        "",
        "## 1 范围和版本",
        "",
        f"- 数据期：{period['start']} 至 {period['end']}；{len(register['meters'])} 块表；全期电量 {sum(meter['energy_kwh'] for meter in register['meters']):,.0f} kWh。",
        "- 数据文件：" + "、".join(_md(source["file"]) for source in sources) + "（sha256 见附录 B）。",
        f"- 运行编号：{register['run_id']}；选择表和台账：register.json，sha256 {selection.get('register_sha256', '')[:16]}…（人在 {CHOICE_BOOK} 上选的就是这一份）。",
        f"- 谁选的：{_md(selection.get('verifier')) or '（选择表上没写核实人）'}；日期：{_md(selection.get('verified_on')) or '（没写）'}。",
        "- 性质：专家辅助诊断草稿，结论要人确认。电量都是数据期内的候选偏差（实际 − 参照），不是节约量，不年化；节约量要在措施后按同条件对比核验。",
        "",
    ]
    md += [f"> 提示：{_md(warning)}" for warning in selection.get("warnings", [])]
    chosen = [(entry, *_chosen(entry, decisions[entry["id"]], rows)) for entry in kept]
    in_totals = [(entry, carrier, amount) for entry, carrier, _level, amount in chosen if rows[carrier]["in_totals"]]
    shared, shared_lines = _shared_between([(entry, carrier) for entry, carrier, _amount in in_totals], rows)
    total = sum(amount for _entry, _carrier, amount in in_totals)
    low_total = sum(_range(rows[carrier])[0] for _entry, carrier, _amount in in_totals)
    high_total = sum(_range(rows[carrier])[1] for _entry, carrier, _amount in in_totals)
    meters = {entry["meter"] for entry, _carrier, _amount in in_totals}
    md += [
        "",
        "## 2 总览",
        "",
        f"有超出的行归成 {register['counts']['events']} 件事、{register['counts']['cards']} 张卡。人选的结果：保留 {counts['keep']}，需补资料 {counts['needs_data']}，不保留 {counts['drop']}"
        + (f"（其中按人写的规则定的 {sum(1 for decision in decisions.values() if (decision['by'] or '').startswith('rule '))} 件）" if any((decision["by"] or "").startswith("rule ") for decision in decisions.values()) else "")
        + "。",
        "",
    ]
    if in_totals:
        md += [
            f"保留的件里进电量合计的 {len(in_totals)} 件，按人选（或默认）的参照合计 **{total - shared:,.0f} kWh**"
            + (f"（扣掉同一块表上载体共用的 {shared:,.0f} kWh：{'；'.join(shared_lines)}；共用按默认参照算）" if shared else "")
            + f"；各件从最保守到最宽的参照合计 {low_total:,.0f}–{high_total:,.0f} kWh。"
            + ("落在几块表上，表计之间可能有上下级包含，合计只作量级参考。" if len(meters) > 1 else "")
            + "这是数据期内的现象大小，多少可避免要按第 3 部分各件“要确认的事”核实后才知道。",
            "",
        ]
    md += ["| 序号 | 事件 | 对象 | 电量 kWh（人选的参照） | 范围 kWh | 主要证据等级 | 下一步问谁 |", "|---|---|---|---|---|---|---|"]
    for entry, carrier, level, amount in chosen:
        low, high = _range(rows[carrier])
        md.append(
            f"| {numbers[entry['id']]} | {_md(_heading(entry, decisions[entry['id']], rows))} | {_md(entry['meter'])} {_md(entry['name'])} | {amount:,.0f}（{_md(level)}）"
            + ("，不进合计" if not rows[carrier]["in_totals"] else "")
            + f" | {_span(low, high)} | {_main_level(entry)} | {_md(_first_role(entry))} |"
        )
    if not chosen:
        md.append("| （没有保留的件） | | | | | | |")
    md += ["", "## 3 保留的损耗项", ""]
    for number, entry in enumerate(kept, start=1):
        md += _event_part(entry, decisions[entry["id"]], rows, f"3.{number}")
    if not kept:
        md += ["（没有保留的件）", ""]
    md += ["## 4 需补资料的", "", "| 序号 | 事件 | 电量 kWh（各档） | 模型建议 | 人的理由 | 问谁、问什么 | 要你定的一点（模型） |", "|---|---|---|---|---|---|---|"]
    for entry in waiting:
        decision = decisions[entry["id"]]
        texts = card_texts(entry)
        low, high = _range(rows[entry["carrier"]])
        md.append(
            f"| {numbers[entry['id']]} | {_md(_heading(entry, decision, rows))} | {_span(low, high)}{'，不进合计' if not entry['in_totals'] else ''} | {SUGGESTIONS.get(entry['suggestion'] or '', '—')} | "
            f"{_md(decision['note']) or '—'}（{_by(decision)}） | {_md(texts['questions']) or '—'} | {_md(texts['attention']) or '—'} |"
        )
    if not waiting:
        md.append("| （没有） | | | | | | |")
    md += ["", "## 5 不保留的", "", "| 序号 | 事件 | 电量 kWh（各档） | 谁定的 | 理由 | 模型建议 |", "|---|---|---|---|---|---|"]
    for entry in dropped:
        decision = decisions[entry["id"]]
        low, high = _range(rows[entry["carrier"]])
        md.append(
            f"| {numbers[entry['id']]} | {_md(_heading(entry, decision, rows))} | {_span(low, high)} | {_by(decision)} | {_md(decision['note']) or '—'} | {SUGGESTIONS.get(entry['suggestion'] or '', '—')} |"
        )
    if not dropped:
        md.append("| （没有） | | | | | |")
    coverage = register["coverage"]
    energy = sum(row["energy_kwh"] for row in coverage)
    unseen = sorted(coverage, key=lambda row: -row["not_examined_kwh"])[:4]
    receipts = register["counts"].get("receipts", 0)
    md += [
        "",
        "## 6 查了什么、没查到什么",
        "",
        f"- {len(coverage)} 块表全期 {energy:,.0f} kWh，被至少一个视角看过 {energy - sum(row['not_examined_kwh'] for row in coverage):,.0f} kWh；"
        f"程序差额 {summary.get('differences_kwh', 0):,.0f} kWh，损耗项的行共 {summary['found_kwh']:,.0f} kWh（同一格只算一次），没解释的剩余 {summary['residual_open_kwh']:,.0f} kWh。",
        "- 没被看过的主要在：" + "；".join(f"{_md(row['meter'])} {_md(row['name'])} {row['not_examined_kwh']:,.0f} kWh（数据覆盖率 {row['data_coverage']:.0%}）" for row in unseen if row["not_examined_kwh"] > 0) + "。"
        if any(row["not_examined_kwh"] > 0 for row in unseen)
        else "- 每块表的电都被至少一个视角看过。",
        f"- 模型判断时调用取数和检验工具 {receipts} 次（执行了 {register['counts'].get('receipts_ran', 0)} 次；额度 P54 每件 {register['parameters']['judge_tool_calls']['value']} 次）；未执行或失败的回执不当证据。",
        "- 输入里没有天气数据：随天气变化的解释在暖通和公辅上都排除不了（知识库 1.3.1 环境耦合是未知）。",
    ]
    doubts = metering_doubts(register)
    md += ["- 没接表或计量存疑的对象（程序从这次的数据里看到的，要问，不是结论）：" + ("" if doubts else "没有。")]
    md += [f"  - {_md(line)}" for line in doubts]
    day_notes = (register.get("lens_notes") or {}).get("day_types") or {}
    if day_notes:
        md.append(
            "- 按全厂停的时长分日型："
            + "；".join(f"{label} {day_notes['counts'].get(key, 0)} 天" + (f"（{_md(day_notes['days'].get(key))}）" if key != "none" and day_notes["days"].get(key) else "") for key, label in day_notes["labels"].items())
            + "。各表按日型的日电量见附录 E。"
        )
    if register["counts"].get("judges_failed"):
        md.append(f"- 判断失败的段 {register['counts']['judges_failed']} 个：这些件没有模型的卡，按程序的载体列出。")
    md += [
        "",
        "## 附录 A 门槛和参数（每个只列一次）",
        "",
        "| 编号 | 参数 | 取值 | 来历 |",
        "|---|---|---|---|",
    ]
    model = register.get("company_model") or {}
    for parameter in model.get("parameters", []):
        if parameter["id"] in REPORT_PARAMETERS:
            md.append(f"| {parameter['id']} | {_md(parameter['topic'])} | {_md(parameter['value'])} {_md(parameter.get('unit') or '')} | {_md(parameter.get('rationale') or parameter.get('source') or '')} |")
    lines = parameter_lines(register)
    if lines:
        md += ["", "现场假设和资料缺口：", ""] + [f"- {_md(line)}" for line in lines]
    md += ["", "## 附录 B 数据来源", "", "| 文件 | sha256 |", "|---|---|"]
    md += [f"| {_md(source['file'])} | {source['sha256']} |" for source in sources]
    md += ["", "表计质量："] + [f"- {meter['meter_id']} {_md(meter['name'])}：{_md('；'.join(meter['quality_notes']) or '无异常')}" for meter in register["meters"]]
    md += ["", "## 附录 C 人工核实清单（知识库第 5–9 步：原因确认、基准、收益、措施、验证，由人做）", ""]
    by_role: dict[str, list[str]] = defaultdict(list)
    for entry in [*kept, *waiting]:
        decision = decisions[entry["id"]]
        for question in (entry.get("card") or {}).get("site_questions", []):
            by_role[ROLES.get(question["ask_role"], question["ask_role"])].append(
                f"- [ ] {_md(question['question'])}（{numbers[entry['id']]} {_md(_heading(entry, decision, rows))}，{_LABELS[decision['decision']]}）"
            )
    for question in register["site_questions"]:
        if question["source"].startswith("判断 "):
            continue
        by_role[ROLES.get(question["ask_role"], question["ask_role"])].append(f"- [ ] {_md(question['question'])}（{_md(question['source'])}）")
    for role in sorted(by_role, key=lambda key: (-len(by_role[key]), key)):
        md += [f"**{role}**", "", *by_role[role], ""]
    if not by_role:
        md += ["（没有）", ""]
    md += ["## 附录 D 证据卡", "", f"每件一张卡，在 {CARDS_PAGE}（按编号跳，如 {CARDS_PAGE}#{entries[0]['id'] if entries else 'EV01'}）：程序算的数、模型的判断全文、取数和检验回执。", ""]
    head, day_rows = day_type_rows(register)
    if day_rows:
        md += [
            "## 附录 E 按日型的用电",
            "",
            f"{_md(day_notes.get('rule'))}。",
            "",
            "| " + " | ".join(head) + " |",
            "|" + "---|" * len(head),
            *["| " + " | ".join(_md(cell) for cell in row) + " |" for row in day_rows],
            "",
        ]
    markdown = "\n".join(md) + "\n"

    def part_html(entry: dict[str, Any], number: str) -> str:
        lines = _event_part(entry, decisions[entry["id"]], rows, number)
        body = "".join(f"<p>{html.escape(line).replace('**', '')}</p>" for line in lines[1:] if line and not line.startswith("- "))
        items = "".join(f"<li>{html.escape(line[2:])}</li>" for line in lines if line.startswith("- "))
        return f"<div class='item'><h3>{html.escape(lines[0][4:])}</h3>{body}" + (f"<ul>{items}</ul>" if items else "") + "</div>"

    body = [
        f"<h1>{html.escape(register['site'])} 能效诊断报告（待审）</h1>",
        f"<p>数据期 {html.escape(period['start'])} 至 {html.escape(period['end'])}；保留 {counts['keep']}、需补资料 {counts['needs_data']}、不保留 {counts['drop']}。"
        f"谁选的：{html.escape(selection.get('verifier') or '（没写）')}。</p>",
        "<p class='note'>电量是数据期内的候选偏差（实际 − 参照），不是节约量，不年化；参照换档的范围每件都列出；原因、措施和现场问题是模型的意见，未经核实。</p>",
        *[f"<p class='warn'>提示：{html.escape(warning)}</p>" for warning in selection.get("warnings", [])],
        "<h2>保留的损耗项</h2>",
        *([part_html(entry, f"3.{number}") for number, entry in enumerate(kept, start=1)] or ["<p>（没有保留的件）</p>"]),
    ]
    if waiting:
        body.append("<h2>需补资料的</h2><ul>")
        body += [f"<li>{html.escape(numbers[entry['id']])} {html.escape(_heading(entry, decisions[entry['id']], rows))}：{html.escape(decisions[entry['id']]['note'] or '')}（{html.escape(_by(decisions[entry['id']]))}）</li>" for entry in waiting]
        body.append("</ul>")
    if dropped:
        body.append("<h2>不保留的</h2><ul>")
        body += [f"<li>{html.escape(numbers[entry['id']])} {html.escape(_heading(entry, decisions[entry['id']], rows))}（{html.escape(_by(decisions[entry['id']]))}）</li>" for entry in dropped]
        body.append("</ul>")
    body.append(coverage_html(register))
    body.append(model_html(register))
    page = (
        "<!doctype html><html lang='zh-CN'><head><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'>"
        f"<title>能效诊断报告</title><style>{PAGE_STYLE}</style></head><body>" + "\n".join(body) + "</body></html>"
    )
    return markdown, page


def write_report(directory: Path, markdown: str, page: str) -> list[Path]:
    directory.mkdir(parents=True, exist_ok=True)
    paths = [directory / "report.md", directory / "report.html"]
    paths[0].write_text(markdown, encoding="utf-8")
    paths[1].write_text(page, encoding="utf-8")
    return paths


__all__ = ["build_report", "write_report"]
