"""Print a diagnosis: one text for the person who decides, with every number, source and leftover behind it.

The same printing serves the draft a person chooses from (待选稿: the model's
preferred conclusions and suggestions) and the formal report made after the
person chose (``selection``): what was kept, what still needs data, what was
not kept and why, each with who decided.  Both files come from the same final record (KB 9.7: one approved result
gives the totals, the text, the ledger and the plan of verification).  The
program writes the amounts, the sources and the appendix; the model wrote
the sentences.
"""

from __future__ import annotations

import html
import re
from typing import Any

from .diagnosis_assume import ORIGINS, basis_text
from .diagnosis_base import CITE, Numbers, kwh_text
from .diagnosis_first import first_page_notes
from .diagnosis_forms import CONFIDENCE, SUGGESTIONS, USES
from .diagnosis_ground import (
    STEPS,
    answer_text,
    check_text,
    evidence_check,
    facts_asked,
    first_step,
    is_open,
    state_text,
    step_order,
    step_text,
    turning,
)
from .preparation import ROLES
from .search_grid import FAMILIES, clue_place
from .store import SiteData

PAGE_DIR = "energy-diagnosis"
DRAFT_NAME = "能效诊断待选稿"
REPORT_NAME = "能效诊断报告"

STYLE = """
:root{--ink:#1d2530;--soft:#5b6675;--line:#d9dee5;--paper:#fff;--tint:#f4f6f9;--mark:#0f6b5c;--warn:#8a5a00;--bar:#b8c4d2;--over:#c2542d}
@media (prefers-color-scheme:dark){:root{--ink:#e7ebf0;--soft:#9aa6b4;--line:#333c47;--paper:#14181d;--tint:#1c2229;--mark:#5cc2ae;--warn:#e0b050;--bar:#46525f;--over:#e58a62}}
body{font-family:system-ui,-apple-system,'PingFang SC','Microsoft YaHei',sans-serif;max-width:920px;margin:0 auto;padding:24px 18px 60px;line-height:1.75;color:var(--ink);background:var(--paper)}
h1{font-size:1.6rem;line-height:1.35;margin:.2em 0}h2{font-size:1.25rem;margin:2.4em 0 .6em;padding-top:.6em;border-top:1px solid var(--line)}h3{font-size:1.08rem;margin:1.8em 0 .4em}
p{margin:.6em 0}.state{display:inline-block;font-size:.8rem;border:1px solid var(--mark);color:var(--mark);border-radius:99px;padding:0 .7em;margin-left:.5em;vertical-align:middle;white-space:nowrap}
.note{color:var(--soft);font-size:.88rem}.beside{font-size:.8rem;line-height:1.55;border-left:2px solid var(--line);padding-left:10px;margin:.15em 0}.warn{color:var(--warn);font-size:.88rem}
.wrap{overflow-x:auto}table{border-collapse:collapse;font-size:.88rem;width:100%;margin:.8em 0}td,th{border-bottom:1px solid var(--line);padding:6px 8px;text-align:left;vertical-align:top}th{color:var(--soft);font-weight:600;white-space:nowrap}
td.n{font-variant-numeric:tabular-nums;text-align:right;white-space:nowrap}
sup a{color:var(--mark);text-decoration:none;font-size:.75em;margin-left:1px}figure{margin:1em 0}figcaption{color:var(--soft);font-size:.82rem}svg{width:100%;height:auto;display:block}
details{margin:.6em 0}summary{cursor:pointer;color:var(--soft)}
.box{background:var(--tint);border-radius:10px;padding:14px 18px;margin:1em 0}
.decide{border-left:3px solid var(--mark);padding:2px 0 2px 14px;margin:1em 0}.decide p{margin:.3em 0}.decide .lead{font-weight:600}
"""


def _e(value: Any) -> str:
    return html.escape("" if value is None else str(value))


class _Sources:
    """Every cited id once, numbered in the order the text cites it."""

    def __init__(self, numbers: Numbers) -> None:
        self.numbers = numbers
        self.order: list[str] = []

    def number(self, name: str) -> int:
        if name not in self.order:
            self.order.append(name)
        return self.order.index(name) + 1


def _tokens(text: str) -> list[str]:
    return [token for token in re.split(r"[、,，;；\s]+", text.strip()) if token]


def _once_named(text: str) -> str:
    """In a run of amounts on one reference, name the reference once, at the last of them."""

    return re.sub(r"（([^（）]{1,16}参照)）(?=[、，和]\s?(?:[^（）。；、，]{0,14})?[\d,.]+ kWh（\1）)", "", text)


def _inline(text: str, sources: _Sources, marked: bool) -> str:
    """One paragraph: handles printed, citations as numbers, assumptions by name (they have a table of their own); HTML when ``marked``, Markdown otherwise."""

    from .diagnosis import shown

    text = _once_named(shown(text, sources.numbers))

    def cite(found: re.Match[str]) -> str:
        assumed = [token for token in _tokens(found.group(1)) if token in sources.numbers.register]
        known = [token for token in _tokens(found.group(1)) if token in sources.numbers.entries and token not in assumed]
        named = f"〔{'、'.join(assumed)}〕" if assumed else ""
        unknown = [token for token in _tokens(found.group(1)) if token not in sources.numbers.entries]
        if marked:
            links = "".join(f"<sup><a href='#s{sources.number(token)}'>[{sources.number(token)}]</a></sup>" for token in known)
            return named + links + (f"<sup>[{_e('、'.join(unknown))}?]</sup>" if unknown else "")
        return named + "".join(f"[{sources.number(token)}]" for token in known) + (f"[{'、'.join(unknown)}?]" if unknown else "")

    if not marked:
        return CITE.sub(cite, text)
    parts = []
    last = 0
    for found in CITE.finditer(text):
        parts += [_bold(_e(text[last : found.start()])), cite(found)]
        last = found.end()
    parts.append(_bold(_e(text[last:])))
    return "".join(parts)


def _bold(text: str) -> str:
    return re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", text)


def _html_text(text: str, sources: _Sources, notes: dict[int, list[str]] | None = None) -> str:
    """A small Markdown: paragraphs, lists, sub-headings, bold; ``notes`` go under the line they are for."""

    out: list[str] = []
    items: list[str] = []
    kind = ""

    def flush() -> None:
        nonlocal items, kind
        if items:
            out.append(f"<{kind}>" + "".join(f"<li>{item}</li>" for item in items) + f"</{kind}>")
        items, kind = [], ""

    for index, line in enumerate(text.split("\n")):
        line = line.strip()
        if not line:
            flush()
            continue
        below = "".join(f"<div class='note beside'>{_e(note)}</div>" for note in (notes or {}).get(index, []))
        bullet = re.match(r"^[-*•]\s+(.*)$", line)
        numbered = re.match(r"^\d+[.、)]\s*(.*)$", line)
        heading = re.match(r"^#{1,6}\s*(.*)$", line)
        if bullet or numbered:
            wanted = "ul" if bullet else "ol"
            if kind and kind != wanted:
                flush()
            kind = wanted
            items.append(_inline((bullet or numbered).group(1), sources, True) + below)
        elif heading:
            flush()
            out.append(f"<h4>{_inline(heading.group(1), sources, True)}</h4>")
        else:
            flush()
            out.append(f"<p>{_inline(line, sources, True)}</p>{below}")
    flush()
    return "\n".join(out)


def _amounts(section: dict[str, Any], numbers: Numbers, chosen: dict[str, dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    """The section's main rows: the level taken (the writer's, or the person's), with the smallest and the largest reference beside it."""

    found = []
    for entry in section["rows"]:
        row = numbers.rows.get(entry["row"])
        if row is None or entry["use"] != "carrier":
            continue
        if chosen is not None and chosen[entry["row"]]["decision"] == "drop":
            continue
        label = (chosen[entry["row"]]["level"] if chosen is not None else entry["level"]) or row["default"]
        level = next((item for item in row["levels"] if item["label"] == label), None) or next(item for item in row["levels"] if item["label"] == row["default"])
        values = [item["kwh"] for item in row["levels"]]
        found.append({"row": row, "label": level["label"], "kwh": level["kwh"], "low": min(values), "high": max(values), "reference": level["reference"], "why": entry["why"]})
    return found


def _main(item: dict[str, Any]) -> tuple[str, str]:
    """A main amount and its span: money where the row is money (no energy above a reference), kWh otherwise."""

    row = item["row"]
    if row.get("money") is not None and not row["energy_total"]:
        return f"多付 {row['money']:,.0f} 元", f"涉及 {item['kwh']:,.0f} kWh，不是多用的电"
    span = f"{item['low']:,.0f}–{item['high']:,.0f}" if round(item["low"]) != round(item["high"]) else f"{item['low']:,.0f}"
    return f"{item['kwh']:,.0f} kWh（{item['label']}）" + ("" if row["energy_total"] else "，不进电量合计"), span


def _chart(row_id: str, numbers: Numbers) -> str:
    """The meter day by day, with the part above the row's default reference on top of it."""

    grid = numbers.ledger.grid
    candidate = numbers.ledger.difference_by_id[row_id]
    total = grid.daily(grid.energy_of(candidate.meter))
    over = grid.meter_daily(candidate.meter, candidate.cells) if hasattr(grid, "meter_daily") else grid.daily(candidate.cells)
    top = float(max(total.max(), 1.0))
    width, height, count = 860, 130, len(total)
    step = width / max(1, count)
    bars = []
    for index in range(count):
        whole = float(total[index]) / top * (height - 18)
        part = min(float(over[index]), float(total[index])) / top * (height - 18)
        x = index * step
        bars.append(f"<rect x='{x + .5:.1f}' y='{height - whole:.1f}' width='{max(step - 1, .8):.1f}' height='{whole:.1f}' fill='var(--bar)'/>")
        if part > 0.2:
            bars.append(f"<rect x='{x + .5:.1f}' y='{height - whole:.1f}' width='{max(step - 1, .8):.1f}' height='{part:.1f}' fill='var(--over)'/>")
    return (
        f"<figure><svg viewBox='0 0 {width} {height + 18}' role='img' aria-label='{_e(candidate.meter)} 每天的电量'>{''.join(bars)}"
        f"<text x='0' y='{height + 14}' font-size='11' fill='var(--soft)'>{_e(grid.day_keys[0])}</text><text x='{width}' y='{height + 14}' font-size='11' text-anchor='end' fill='var(--soft)'>{_e(grid.day_keys[-1])}</text>"
        f"<text x='0' y='11' font-size='11' fill='var(--soft)'>最高一天 {top:,.0f} kWh</text></svg>"
        f"<figcaption>{_e(candidate.meter)} {_e(grid.names.get(candidate.meter, ''))} 每天的电量；上面一段是高出“{_e(candidate.default)}”参照的部分（{_e(row_id)}）</figcaption></figure>"
    )


def source_text(name: str, numbers: Numbers) -> str:
    """What a cited id is, in one line."""

    entry = numbers.entries.get(name)
    if name in numbers.rows:
        levels = "；".join(f"{level['label']} {kwh_text(level['kwh'])}" for level in entry["levels"])
        return f"{name}：{entry['meter']} {numbers.meters.get(entry['meter'], {}).get('name', '')}，{entry['what']}（{entry['when']}）；{levels}"
    if name in numbers.meters:
        return f"{name} {entry['name']}：全期 {kwh_text(entry['energy_kwh'])}，数据覆盖 {entry['data_coverage']:.0%}"
    if name in numbers.receipts:
        request = entry.get("request") or {}
        where = " ".join(str(request.get(key)) for key in ("meter", "start", "end", "row") if request.get(key))
        body = entry.get("result_label") or (f"合计 {kwh_text(entry['total_kwh'])}" if entry.get("total_kwh") is not None else "")
        test = (request.get("test") or {}).get("type", "") if isinstance(request.get("test"), dict) else ""
        if request.get("table"):
            where = f"{request['table']} 的 {'、'.join([*request.get('columns', []), *request.get('group_by', []), *request.get('total', [])])}"
            body = f"{(entry.get('measured') or {}).get('rows_matched', 0)} 行"
        if not where and isinstance(entry.get("chains"), list):
            chain_purposes = [c.get("purpose", "") for c in entry["chains"] if c.get("purpose")]
            if chain_purposes:
                where = "；".join(chain_purposes[:3]) + ("…" if len(entry["chains"]) > 3 else "")
        return f"{name}：{'检验 ' + test if test else '取数'} {where}，{entry.get('state_label', '')}{'，' + body if body else ''}"
    if name in numbers.clues:
        told = f"；已经分开的：{entry['told_apart']}" if entry.get("told_apart") else ""
        return f"线索 {name}（程序画像，{entry['meter']} {numbers.meters.get(entry['meter'], {}).get('name', '')}，{entry['family']}）：{entry['text']}{told}"
    if name.startswith("REF-"):
        return f"参照 {name}：{entry['reference']}"
    if name in numbers.register:
        basis = basis_text(entry)
        return f"假设 {name}（{ORIGINS.get(entry.get('by', 'model'), '')}）：{entry['topic']}——{entry['rule']}" + (f"（依据 {basis}）" if basis else "")
    if name.startswith("KB-"):
        return f"知识库 {name}：{entry['topic']}——{entry['text']}"
    if isinstance(entry, dict) and "answer" in entry:
        return f"问卷 {name}（{entry.get('status') or ''}）：{entry.get('topic', '')}——{entry['answer']}"
    if isinstance(entry, dict) and "inference" in entry:
        return f"口径推断 {name}：{entry.get('topic', '')}——{entry['inference']}（没有确认）"
    if isinstance(entry, dict) and "quote" in entry:
        return f"对象 {name}：{'、'.join(entry.get('meters', []))} {entry.get('attribute', '')} {entry.get('value', '')}（{entry.get('ref', '')}：{entry['quote']}）"
    if name.startswith("PROD-"):
        return f"{name}：登记的产量，{entry['batches']} 批，共 {entry['total']:,}（按天在底稿里）"
    if isinstance(entry, dict) and "not_read" in entry:
        return f"{name}：{entry['file']} 里这次没读的列：{'、'.join(entry['not_read'][:12])}"
    if isinstance(entry, dict) and "text" in entry:
        return f"{name}：{entry.get('title', '')}，{entry['text']}"
    return name


def _first(report: dict[str, Any], section_id: str) -> str:
    """The first thing for this section: an action that waits for no answer, else the site question its actions wait for."""

    step = first_step(section_id, report)
    actions = {entry["id"]: entry for entry in report["actions"]}
    asks = {entry["id"]: entry for entry in report["asks"]}
    if step["step"] == "now":
        return f"{step['actions'][0]} {_short(actions[step['actions'][0]]['do'])}"
    if step["step"] == "wait":
        name = step["waits"][0]
        then = f"，再做 {'、'.join(step['actions'])}" if step["actions"] else ""
        return f"先问 {name}（{_short(asks[name]['question'])}）{then}" if name in asks else f"等 {name}（没进现场问题）{then}"
    return "—"


def _says(word: str, section_id: str, report: dict[str, Any]) -> str:
    """Kept, split by whether its first step waits for an answer."""

    return f"{SUGGESTIONS[word]}，{step_text(section_id, report)}" if word == "keep" else SUGGESTIONS.get(word, "")


def _steps(printed: list[dict[str, Any]], report: dict[str, Any], words: dict[str, str]) -> list[str]:
    """The kept sections by their first step, numbered as in the overview."""

    lines = []
    for step in ("now", "wait"):
        named = [f"{number} {section['title']}（{_first(report, section['id'])}）" for number, section in enumerate(printed, start=1) if words.get(section["id"]) == "keep" and first_step(section["id"], report)["step"] == step]
        if named:
            lines.append(f"{STEPS[step]}：" + "；".join(named))
    return lines


def _short(text: str, limit: int = 60) -> str:
    """The first clause, for a table cell; the whole sentence is in the list below."""

    first = re.split(r"[；。]", text.strip(), maxsplit=1)[0]
    return first if len(first) <= limit else first[:limit] + "…"


def _next(report: dict[str, Any], section_id: str) -> str:
    """Which actions and questions below are for this section."""

    parts = []
    for field, word in (("actions", "要做的"), ("asks", "要问的")):
        names = [entry["id"] for entry in report[field] if section_id in entry["questions"]]
        if names:
            parts.append(f"{word} {'、'.join(names)}")
    return "；".join(parts)


def _objects(section: dict[str, Any], numbers: Numbers) -> str:
    names = []
    for entry in section["rows"]:
        row = numbers.rows.get(entry["row"])
        if row and entry["use"] == "carrier" and row["meter"] not in names:
            names.append(row["meter"])
    if not names:
        names = list(dict.fromkeys(numbers.rows[entry["row"]]["meter"] for entry in section["rows"] if entry["row"] in numbers.rows))
    return "、".join(f"{name} {numbers.meters.get(name, {}).get('name', '')}".strip() for name in names[:6]) + (f" 等 {len(names)} 块表" if len(names) > 6 else "")


def _role(key: str) -> str:
    return ROLES.get(key, key or "待指定")


def _open_notes(final: dict[str, Any]) -> dict[str, list[str]]:
    notes: dict[str, list[str]] = {}
    for item in final["check"]["issues"]:
        notes.setdefault(item["key"], []).append(f"程序核对没过：{item['problem']}")
    for item in final["open_objections"]:
        notes.setdefault(item["section"], []).append(f"复核不同意“{item['quote'][:60]}”：{item['why']}" + (f"（建议写成：{item['write_instead']}）" if item.get("write_instead") else ""))
    return notes


DECIDED_BY = {"person": "人逐条定", "person（组）": "人按组定", "person（题）": "人按题定"}


def decided_by(text: str) -> str:
    return DECIDED_BY.get(text) or (f"人写的规则 {text.removeprefix('rule ')}" if text.startswith("rule ") else text)


def _conclusion_lines(section: dict[str, Any], numbers: Numbers, decision: dict[str, Any] | None) -> list[str]:
    """A section's preferred conclusion (what to do, by which mechanism), what it stands on and what is beside it; with the person's decision when there is one."""

    from .diagnosis import conclusion_text

    value = section.get("conclusion")
    check = evidence_check(section, numbers)
    lines = []
    if decision is not None:
        words = SUGGESTIONS.get(decision["decision"], "没定")
        lines.append(f"**人定：{words}**" + (f"（{decision['note']}）" if decision["note"] else "") + (f" 结论改为：{decision['conclusion']}" if decision["conclusion"] else ""))
    if not value:
        return [*lines, "**首选结论：没写。**"] if decision is None else lines
    lines.append(f"**首选结论·怎么处置{'（模型）' if decision is not None else ''}：** {conclusion_text(value)}")
    if decision is None:
        lines.append(f"建议：{SUGGESTIONS[value['suggestion']]}（模型建议，留不留由人定）；信度：{CONFIDENCE[value['confidence']]}")
    lines.append(f"**首选结论·什么机制：** {value['mechanism'].strip() or '没有分开写'}（证据状态：{state_text(check)}）")
    said = check_text(check)
    if said:
        lines.append(f"**{said}**")
    stands = [f"〔{name}〕{numbers.register[name]['rule']}" if name in numbers.register else f"{name}（没有登记）" for name in value["assumes"]]
    stands += [f"没有登记的前提：{topic}" for topic in value["unregistered"]]
    if stands:
        lines.append("用了这些假设：" + "；".join(stands))
    if value["against"].strip():
        lines.append(f"最强的反证：{value['against']}")
    if value["overturned_by"].strip():
        lines.append(f"看到这个就推翻它：{value['overturned_by']}")
    for entry in value["alternatives"]:
        told = f"；分开它们的：{entry['told_apart_by']}" if entry["told_apart_by"].strip() else ""
        suggests = f"，建议{SUGGESTIONS[entry['suggestion']]}" if entry["suggestion"] else ""
        stands = "没排除" if is_open(entry, numbers) else f"已排除〔{'、'.join(entry['excluded_by'])}〕"
        lines.append(f"另一种解释（{stands}）：{entry['explanation']}；那时的量：{entry['amount'] or '没写'}{suggests}{told}")
    if check["open"]:
        turns = turning(value, numbers)
        lines.append("处置随机制变：" + "；".join(f"若是“{_short(entry['explanation'], 30)}”，建议变成{SUGGESTIONS[entry['suggestion']]}" for entry in turns) if turns else "没排除的几种解释下，建议都不变。")
    return lines


def _table(head: tuple[str, ...], rows: list[tuple[Any, ...]], sources: _Sources, page: list[str], md: list[str], inline: tuple[int, ...] = ()) -> None:
    page.append("<div class='wrap'><table><tr>" + "".join(f"<th>{_e(cell)}</th>" for cell in head) + "</tr>")
    md += ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    for row in rows:
        page.append("<tr>" + "".join(f"<td>{_inline(str(cell or ''), sources, True) if index in inline else _e(cell)}</td>" for index, cell in enumerate(row)) + "</tr>")
        md.append("| " + " | ".join((_inline(str(cell or ""), sources, False) if index in inline else str(cell or "")).replace("|", "｜").replace("\n", " ") for index, cell in enumerate(row)) + " |")
    page.append("</table></div>")
    md.append("")


def _to_check(final: dict[str, Any], numbers: Numbers, sources: _Sources, page: list[str], md: list[str], notes: dict[str, list[str]], asks: list[dict[str, Any]]) -> None:
    """人工核实清单: the few questions only the site can answer, and every assumption with what replaces it."""

    from .diagnosis_choice import used_in

    page.append("<h2>人工核实清单</h2>")
    md += ["## 人工核实清单", ""]
    lead = "结论不等这些答复：答复之前按下面的假设定，拿到就换。"
    facts = sum(facts_asked(ask["question"]) for ask in asks)
    count = f"{len(asks)} 条" if facts == len(asks) else f"{len(asks)} 条，问了 {facts} 件"
    page.append(f"<p class='note'>{_e(lead)}</p><h3>要问现场的（{count}）</h3>")
    md += [lead, "", f"### 要问现场的（{count}）", ""]
    by_role: dict[str, list[dict[str, Any]]] = {}
    for ask in asks:
        by_role.setdefault(_role(ask["role"]), []).append(ask)
    for role in sorted(by_role, key=lambda key: -len(by_role[key])):
        page.append(f"<p><strong>{_e(role)}</strong></p><ul>")
        md += [f"**{role}**", ""]
        for ask in by_role[role]:
            parts = [f"{ask['id']} {ask['question']}" + (f"（要：{ask['record']}）" if ask["record"] else "")]
            if ask["searched"]:
                parts.append("已查过：" + "；".join(f"{entry['id']}{' ' + '、'.join(entry['columns']) if entry['columns'] else ''}，{entry['found']}" for entry in ask["searched"]))
            if ask.get("not_looked"):
                parts.append("资料里和它接近、没写查过的（答案在不在里面程序判断不了，问之前先看一眼）：" + "；".join(ask["not_looked"]))
            if ask["meanwhile"]:
                parts.append(f"答复之前按 {'、'.join(ask['meanwhile'])} 定")
            parts += [answer_text(entry) for entry in ask["answers"]] or ([f"答了以后：{ask['effect']}"] if ask["effect"] else [])
            page.append("<li>" + "<br>".join(_inline(part, sources, True) for part in parts) + "</li>")
            md.append("- [ ] " + " ".join(_inline(part, sources, False) for part in parts))
        page.append("</ul>")
        md.append("")
    for note in notes.get("asks", []):
        page.append(f"<p class='warn'>{_e(note)}</p>")
        md += [f"> {note}", ""]
    register = final.get("register") or {"assumptions": [], "unregistered": [], "refused": []}
    used = used_in(final["report"])
    page.append("<h3>这次的假设（现场确认后替换）</h3>")
    md += ["### 这次的假设（现场确认后替换）", ""]
    rows = [
        (entry["id"], entry["topic"], entry["rule"] + (f"（人改的，原来：{entry['was']}）" if entry.get("was") else ""), basis_text(entry) or ORIGINS.get(entry.get("by", ""), ""), entry["other"], entry["sensitivity"], entry["replaces_when"], "、".join(used.get(entry["id"], [])) or "没用到")
        for entry in register["assumptions"]
    ]
    if rows:
        _table(("编号", "题目", "这次按什么算", "依据", "另一种取法", "换一种会变什么", "拿到什么就换掉", "用在"), rows, sources, page, md, (2, 5))
    else:
        page.append("<p class='note'>没有登记的假设。</p>")
        md += ["没有登记的假设。", ""]
    missing = [(entry["topic"], entry.get("why", "")) for entry in register["unregistered"]] + [(entry["topic"], "；".join(entry["problems"])) for entry in register["refused"]]
    if missing:
        text = "没有依据、没有登记的：" + "；".join(f"{topic}" + (f"（{why}）" if why else "") for topic, why in missing)
        page.append(f"<p class='note'>{_e(text)}</p>")
        md += [text, ""]
    merged = final.get("merged_asks") or []
    if merged:
        page.append(f"<details><summary>排在后面、先不问的（{len(merged)} 条，照假设定，有空再核）</summary>")
        md += [f"排在后面、先不问的（{len(merged)} 条，照假设定，有空再核）：", ""]
        _table(("编号", "问题", "要什么记录", "答复之前按什么定", "为什么先不问"), [(ask["id"], ask["question"], ask["record"], "、".join(ask["meanwhile"]) or "没写", ask["merged_because"]) for ask in merged], sources, page, md, (1,))
        page.append("</details>")


def render(site: SiteData, final: dict[str, Any], numbers: Numbers, selection: dict[str, Any] | None = None) -> tuple[str, str]:
    report = final["report"]
    base = numbers.base
    sources = _Sources(numbers)
    notes = _open_notes(final)
    period = base["period"]
    chosen = {entry["row"]: entry for entry in selection["rows"]} if selection else None
    decisions = {entry["id"]: entry for entry in selection["questions"]} if selection else {}
    title = f"{base['site']} 能效诊断报告" + ("" if selection else "（待选稿）")
    caution = "电量都是数据期内和参照比的候选差额，多少能避免没有验证，不年化，不同的表不相加。"
    if selection:
        who = "、".join(part for part in (selection["verifier"], selection["verified_on"]) if part) or "没有填核实人"
        lead = f"数据期 {period['first_day']} 至 {period['last_day']}，{len(base['meters'])} 块表。取舍由人定（{who}）：{selection['counts']['keep']} 条差额保留、{selection['counts']['needs_data']} 条需补资料、{selection['counts']['drop']} 条不保留。{caution}"
        printed = step_order([section for section in report["sections"] if decisions[section["id"]]["decision"] in ("keep", "needs_data")], report, numbers, decisions, chosen)
        words = {name: entry["decision"] for name, entry in decisions.items()}
    else:
        lead = f"数据期 {period['first_day']} 至 {period['last_day']}，{len(base['meters'])} 块表。这是给人选的稿：每件事有模型的首选结论和建议的量，留不留、按什么算由人在“诊断选择表.xlsx”里定，定完才出正式报告。{caution}"
        printed = step_order(report["sections"], report, numbers)
        words = {section["id"]: (section.get("conclusion") or {}).get("suggestion", "") for section in report["sections"]}
    headline = re.sub(r"\A\s*#{1,6}[^\n]*\n+", "", report["headline"])  # the page has its own heading
    beside = first_page_notes(headline, final, numbers, draft=selection is None)
    page = [f"<h1>{_e(title)}</h1>", f"<p class='note'>{_e(lead)}</p>", "<h2>先看这一页</h2>", "<div class='box'>", _html_text(headline, sources, beside), "</div>"]
    first = [text for index, line in enumerate(headline.split("\n")) for text in (_inline(line, sources, False), *(f"   - {note}" for note in beside.get(index, [])))]
    md = [f"# {title}", "", f"> {lead}", "", "## 先看这一页", "", *first, ""]
    for note in notes.get("headline", []):
        page.append(f"<p class='warn'>{_e(note)}</p>")
        md += [f"> {note}", ""]
    steps = _steps(printed, report, words)
    if steps:
        said = "程序按第一步要不要等人回答分（" + ("人定保留的" if selection else "模型建议保留的") + "，同类按量排，编号同总表）："
        page.append(f"<div class='decide'><p>{_e(said)}</p>" + "".join(f"<p>{_e(line)}</p>" for line in steps) + "</div>")
        md += [f"> {said}", *(f"> - {line}" for line in steps), ""]
    # Overview
    page.append("<h2>总表</h2>")
    md += ["## 总表", ""]
    rows = []
    for number, section in enumerate(printed, start=1):
        amounts = _amounts(section, numbers, chosen)
        main = "；".join(f"{item['row']['meter']} {_main(item)[0]}" for item in amounts[:4]) + (f"；另 {len(amounts) - 4} 行" if len(amounts) > 4 else "") or "—"
        spans = "；".join(_main(item)[1] for item in amounts[:4]) or "—"
        value = section.get("conclusion")
        check = evidence_check(section, numbers)
        lacking = "，程序看缺条件" if check["drop_short"] else ""
        says = _says(decisions[section["id"]]["decision"], section["id"], report) if selection else (f"{_says(value['suggestion'], section['id'], report)}（信度{CONFIDENCE[value['confidence']]}{lacking}）" if value else "没写")
        rows.append((number, section["title"], _objects(section, numbers), main, spans, says, state_text(check), _first(report, section["id"])))
    _table(("#", "事情", "对象", "主数（取的参照）" if selection else "建议的量（建议的参照）", "各档 kWh", "人定" if selection else "模型建议", "证据状态", "先做"), rows, sources, page, md)
    together = "各行不相加：同一块表上看同一份电的几行只有一个主数；不同的表没有确认上下级。"
    page.append(f"<p class='note'>{together}</p>")
    md += [together, ""]
    # Sections
    page.append("<h2>逐件说明</h2>")
    md += ["## 逐件说明", ""]
    for number, section in enumerate(printed, start=1):
        state = state_text(evidence_check(section, numbers))
        page.append(f"<h3 id='{section['id']}'>{number} {_e(section['title'])}<span class='state'>{_e(state)}</span></h3>")
        md += [f"### {number} {section['title']}（{state}）", ""]
        lines = _conclusion_lines(section, numbers, decisions.get(section["id"]) if selection else None)
        if lines:
            page.append("<div class='decide'>" + "".join(f"<p>{_inline(line, sources, True)}</p>" for line in lines) + "</div>")
            md += [f"> {_inline(line, sources, False)}" for line in lines] + [""]
        page.append(_html_text(section["body"], sources))
        md += [_inline(line, sources, False) for line in section["body"].split("\n")] + [""]
        amounts = _amounts(section, numbers, chosen)
        energy = [item for item in amounts if item["row"]["energy_total"]]
        if energy:
            page.append(_chart(max(energy, key=lambda item: item["kwh"])["row"]["id"], numbers))
        if amounts:
            cells = [(f"{item['row']['meter']} {numbers.meters.get(item['row']['meter'], {}).get('name', '')}：{item['row']['what']}（{item['row']['id']}）", *_main(item), item["reference"]) for item in amounts]
            _table(("主数是哪一行", "主数（取的参照）" if selection else "建议的量（建议的参照）", "最保守–最宽 kWh", "参照是什么"), cells, sources, page, md)
        following = _next(report, section["id"])
        if following:
            page.append(f"<p class='note'>{_e(following)}</p>")
            md += [f"> {following}", ""]
        for note in notes.get(section["id"], []):
            page.append(f"<p class='warn'>{_e(note)}</p>")
            md += [f"> {note}", ""]
    if selection:
        _not_kept(report, selection, decisions, sources, page, md)
    # Actions and what is to be checked by people
    shown_ids = {section["id"] for section in printed}

    def concerns(entry: dict[str, Any]) -> bool:
        return not selection or not entry["questions"] or bool(shown_ids & set(entry["questions"]))

    actions = [entry for entry in report["actions"] if concerns(entry)]
    page.append("<h2>先做什么</h2>")
    md += ["## 先做什么", ""]
    _table(("编号", "做什么", "现场动手的", "谁", "不能动的", "怎么验证", "先等哪条现场问题"), [(entry["id"], entry["do"], entry["hands"], _role(entry["role"]), entry["keep"], entry["verify"], "、".join(entry.get("waits") or []) or "不用等") for entry in actions], sources, page, md, (1, 5))
    for note in notes.get("actions", []):
        page.append(f"<p class='warn'>{_e(note)}</p>")
        md += [f"> {note}", ""]
    _to_check(final, numbers, sources, page, md, notes, [entry for entry in report["asks"] if concerns(entry)])
    page.append("<h2>这次说不了的</h2>")
    page.append(_html_text(report["limits"] or "（没写）", sources))
    md += ["## 这次说不了的", "", *(_inline(line, sources, False) for line in (report["limits"] or "（没写）").split("\n")), ""]
    for key in ("limits", "rows", "leftovers", "clues"):
        for note in notes.get(key, []):
            page.append(f"<p class='warn'>{_e(note)}</p>")
            md += [f"> {note}", ""]
    # Appendix A: every difference and where it went
    places: dict[str, tuple[int, dict[str, Any], dict[str, Any]]] = {}
    for number, section in enumerate(report["sections"], start=1):
        for entry in section["rows"]:
            places.setdefault(entry["row"], (number, section, entry))
    left = {row: entry["why"] for entry in report["leftovers"] for row in entry["rows"]}
    rows = []
    for row in base["differences"]:
        value = next(item["kwh"] for item in row["levels"] if item["label"] == row["default"])
        if row["id"] in places:
            number, section, entry = places[row["id"]]
            where, why = section["title"], f"{USES[entry['use']]}{'：' + entry['why'] if entry['why'] else ''}"
        elif row["id"] in left:
            where, why = "不进正文", left[row["id"]]
        else:
            where, why = "没有归到任何一节", "写作时漏了，程序补列"
        line = (row["id"], row["meter"], row["what"], f"{value:,.0f}", where, why)
        if chosen is not None:
            entry = chosen[row["id"]]
            level = f"，参照改为 {entry['level']}" if entry["level_by"] == "person" else ""
            line += (f"{SUGGESTIONS.get(entry['decision'], '没定')}（{decided_by(entry['by'])}{'：' + entry['note'] if entry['note'] else ''}{level}）",)
        rows.append(line)
    page.append(f"<h2>附录 A 每一条差额去了哪里</h2><details><summary>{len(numbers.rows)} 条</summary>")
    md += ["## 附录 A 每一条差额去了哪里", ""]
    _table(("差额", "对象", "是什么", "默认参照 kWh", "归到", "怎么用、为什么", *(("人定",) if selection else ())), rows, sources, page, md, (5,))
    page.append("</details>")
    _coverage(site, report, numbers, printed, page, md, sources)
    page.append("<h2>附录 C 出处</h2><ol>" + "".join(f"<li id='s{index}'>{_e(source_text(name, numbers))}</li>" for index, name in enumerate(sources.order, start=1)) + "</ol>")
    md += ["## 附录 C 出处", "", *(f"{index}. {source_text(name, numbers)}" for index, name in enumerate(sources.order, start=1)), ""]
    body = "\n".join(page)
    return "\n".join(md) + "\n", f"<!doctype html><html lang='zh-CN'><head><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'><title>{_e(title)}</title><style>{STYLE}</style></head><body>{body}</body></html>"


def _cited_in(section: dict[str, Any]) -> list[str]:
    conclusion = section.get("conclusion") or {}
    text = " ".join([section["body"], conclusion.get("text", ""), conclusion.get("mechanism", ""), conclusion.get("against", "")])
    return [*(conclusion.get("cites") or []), *(token for group in CITE.findall(text) for token in re.split(r"[、,，;；\s]+", group.strip()) if token)]


def _coverage(site: SiteData, report: dict[str, Any], numbers: Numbers, printed: list[dict[str, Any]], page: list[str], md: list[str], sources: Any) -> None:
    """Appendix B: every meter against the seven families of comparison, and where every clue went.

    A cell with no row of the base and no clue of the profile is printed as
    such: nobody saw anything there, which is not the same as nothing there.
    """

    from .diagnosis import PLAN_FILE

    grid = numbers.base.get("search_grid")
    if not grid:
        return
    placed = clue_place(site.note(PLAN_FILE), report)
    shown = {section["id"]: number for number, section in enumerate(printed, start=1)}
    titles = {section["id"]: section["title"] for section in report["sections"]}

    def section_of(name: str) -> str:
        if name in shown:
            return f"第 {shown[name]} 节"
        return f"“{titles[name]}”（没进正文）" if name in titles else f"{name}（写作时并掉了）"

    cited: dict[str, str] = {}
    rows_in: dict[str, str] = {}
    for section in report["sections"]:
        for token in _cited_in(section):
            cited.setdefault(token, section["id"])
        for entry in section["rows"]:
            rows_in.setdefault(entry["row"], section["id"])
    left_rows = {row for entry in report["leftovers"] for row in entry["rows"]}

    def clue_where(name: str) -> tuple[str, str]:
        if name in cited:
            return section_of(cited[name]), section_of(cited[name])
        kind, value = placed.get(name, ("", ""))
        if kind == "question":
            return section_of(value), section_of(value) + "（选题时归入，正文没有引它）"
        if kind == "leftover":
            return "不进正文", f"不进正文：{value or '没写理由'}"
        return "没有归处", "没有归到任何一节，也没写不进正文的理由（程序补列）"

    counts = grid["counts"]
    lead = (
        f"程序把每块表和七类比法交叉看了一遍：格子里写底稿的差额和程序画像的线索（G-n）各去了哪一节；“不适用”写为什么；“—”是画像和底稿都没有线索，这一格没有人看出东西，不等于没有问题。"
        f"{counts['applicable']} 个适用的格子里，{counts['rows']} 个有差额，{counts['clues']} 个有线索（{counts['clues_only']} 个只有线索），{counts['empty']} 个两样都没有。线索的量是和本表自己或同类比出来的候选，不相加。"
    )
    table = []
    for row in grid["cells"]:
        meter = row["meter"]
        line = [f"{meter} {numbers.meters.get(meter, {}).get('name', '')}"]
        for cell in row["cells"]:
            parts = []
            if cell["rows"]:
                where = sorted({section_of(rows_in[name]) if name in rows_in else ("不进正文" if name in left_rows else "没有归处") for name in cell["rows"]})
                parts.append(f"差额 {len(cell['rows'])} 条→{'、'.join(where)}")
            parts += [f"{name}→{clue_where(name)[0]}" for name in cell["clues"]]
            if cell.get("na") and not parts:
                parts.append(f"不适用：{cell['na']}")
            if cell.get("hint"):
                parts.append(f"提示：{cell['hint']}")
            line.append("；".join(parts) or "—")
        table.append(tuple(line))
    page.append(f"<h2>附录 B 每块表 × 七类比法</h2><p class='note'>{_e(lead)}</p><details><summary>{len(table)} 块表，{len(grid['clues'])} 条线索</summary>")
    md += ["## 附录 B 每块表 × 七类比法", "", f"> {lead}", ""]
    _table(("表", *FAMILIES), table, sources, page, md)
    clues = [(entry["id"], f"{entry['meter']} {numbers.meters.get(entry['meter'], {}).get('name', '')}", entry["family"], entry["text"], entry["told_apart"] or "—", f"{entry['kwh']:,.0f}" if entry.get("kwh") is not None else "—", clue_where(entry["id"])[1]) for entry in grid["clues"]]
    if clues:
        _table(("线索", "表", "比法类", "程序看到的", "已经分开了什么", "kWh", "去了哪里"), clues, sources, page, md)
    page.append("</details>")


def _not_kept(report: dict[str, Any], selection: dict[str, Any], decisions: dict[str, dict[str, Any]], sources: _Sources, page: list[str], md: list[str]) -> None:
    """The questions a person did not keep: what the model said, what the person decided and why."""

    rows = []
    by_question: dict[str, list[dict[str, Any]]] = {}
    for entry in selection["rows"]:
        by_question.setdefault(entry["question"], []).append(entry)
    for section in report["sections"]:
        decision = decisions[section["id"]]
        if decision["decision"] not in ("drop", "unselected"):
            continue
        value = section.get("conclusion")
        reasons = list(dict.fromkeys(entry["note"] for entry in by_question.get(section["id"], []) if entry["note"]))
        rows.append((section["title"], value["text"] if value else "没写", decision["note"] or "；".join(reasons) or "没写理由"))
    page.append("<h2>人定不保留的</h2>")
    md += ["## 人定不保留的", ""]
    if rows:
        _table(("事情", "模型的首选结论", "人的理由"), rows, sources, page, md, (1,))
    else:
        page.append("<p class='note'>没有整题不保留的；逐条的取舍见附录 A。</p>")
        md += ["没有整题不保留的；逐条的取舍见附录 A。", ""]


def write_pages(site: SiteData, final: dict[str, Any], numbers: Numbers, selection: dict[str, Any] | None = None) -> list[str]:
    """The page and its Markdown, written into the run; their paths relative to the workspace."""

    markdown, page = render(site, final, numbers, selection)
    name = REPORT_NAME if selection else DRAFT_NAME
    return [site.deliver(f"{PAGE_DIR}/{name}.html", page.encode("utf-8")),
            site.deliver(f"{PAGE_DIR}/{name}.md", markdown.encode("utf-8"))]


__all__ = ["DRAFT_NAME", "PAGE_DIR", "REPORT_NAME", "decided_by", "render", "source_text", "write_pages"]
