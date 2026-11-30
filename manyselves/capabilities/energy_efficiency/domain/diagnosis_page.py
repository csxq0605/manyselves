"""Print a diagnosis: one text for the person who decides, with every number, source and leftover behind it.

Both files come from the same final record (KB 9.7: one approved result
gives the totals, the text, the ledger and the plan of verification).  The
program writes the amounts, the sources and the appendix; the model wrote
the sentences.
"""

from __future__ import annotations

import html
import re
from pathlib import Path
from typing import Any

from .diagnosis_base import CITE, Numbers, kwh_text
from .diagnosis_forms import STATES, USES
from .preparation import ROLES
from .store import SiteData, run_dir

PAGE_DIR = "energy-diagnosis"
MARKDOWN = "能效诊断报告.md"
PAGE = "能效诊断报告.html"

STYLE = """
:root{--ink:#1d2530;--soft:#5b6675;--line:#d9dee5;--paper:#fff;--tint:#f4f6f9;--mark:#0f6b5c;--warn:#8a5a00;--bar:#b8c4d2;--over:#c2542d}
@media (prefers-color-scheme:dark){:root{--ink:#e7ebf0;--soft:#9aa6b4;--line:#333c47;--paper:#14181d;--tint:#1c2229;--mark:#5cc2ae;--warn:#e0b050;--bar:#46525f;--over:#e58a62}}
body{font-family:system-ui,-apple-system,'PingFang SC','Microsoft YaHei',sans-serif;max-width:920px;margin:0 auto;padding:24px 18px 60px;line-height:1.75;color:var(--ink);background:var(--paper)}
h1{font-size:1.6rem;line-height:1.35;margin:.2em 0}h2{font-size:1.25rem;margin:2.4em 0 .6em;padding-top:.6em;border-top:1px solid var(--line)}h3{font-size:1.08rem;margin:1.8em 0 .4em}
p{margin:.6em 0}.state{display:inline-block;font-size:.8rem;border:1px solid var(--mark);color:var(--mark);border-radius:99px;padding:0 .7em;margin-left:.5em;vertical-align:middle;white-space:nowrap}
.note{color:var(--soft);font-size:.88rem}.warn{color:var(--warn);font-size:.88rem}
.wrap{overflow-x:auto}table{border-collapse:collapse;font-size:.88rem;width:100%;margin:.8em 0}td,th{border-bottom:1px solid var(--line);padding:6px 8px;text-align:left;vertical-align:top}th{color:var(--soft);font-weight:600;white-space:nowrap}
td.n{font-variant-numeric:tabular-nums;text-align:right;white-space:nowrap}
sup a{color:var(--mark);text-decoration:none;font-size:.75em;margin-left:1px}figure{margin:1em 0}figcaption{color:var(--soft);font-size:.82rem}svg{width:100%;height:auto;display:block}
details{margin:.6em 0}summary{cursor:pointer;color:var(--soft)}
.box{background:var(--tint);border-radius:10px;padding:14px 18px;margin:1em 0}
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
    """One paragraph: handles printed, citations as numbers; HTML when ``marked``, Markdown otherwise."""

    from .diagnosis import shown

    text = _once_named(shown(text, sources.numbers))

    def cite(found: re.Match[str]) -> str:
        known = [token for token in _tokens(found.group(1)) if token in sources.numbers.entries]
        unknown = [token for token in _tokens(found.group(1)) if token not in sources.numbers.entries]
        if marked:
            links = "".join(f"<sup><a href='#s{sources.number(token)}'>[{sources.number(token)}]</a></sup>" for token in known)
            return links + (f"<sup>[{_e('、'.join(unknown))}?]</sup>" if unknown else "")
        return "".join(f"[{sources.number(token)}]" for token in known) + (f"[{'、'.join(unknown)}?]" if unknown else "")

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


def _html_text(text: str, sources: _Sources) -> str:
    """A small Markdown: paragraphs, lists, sub-headings, bold."""

    out: list[str] = []
    items: list[str] = []
    kind = ""

    def flush() -> None:
        nonlocal items, kind
        if items:
            out.append(f"<{kind}>" + "".join(f"<li>{item}</li>" for item in items) + f"</{kind}>")
        items, kind = [], ""

    for line in text.split("\n"):
        line = line.strip()
        if not line:
            flush()
            continue
        bullet = re.match(r"^[-*•]\s+(.*)$", line)
        numbered = re.match(r"^\d+[.、)]\s*(.*)$", line)
        heading = re.match(r"^#{1,6}\s*(.*)$", line)
        if bullet or numbered:
            wanted = "ul" if bullet else "ol"
            if kind and kind != wanted:
                flush()
            kind = wanted
            items.append(_inline((bullet or numbered).group(1), sources, True))
        elif heading:
            flush()
            out.append(f"<h4>{_inline(heading.group(1), sources, True)}</h4>")
        else:
            flush()
            out.append(f"<p>{_inline(line, sources, True)}</p>")
    flush()
    return "\n".join(out)


def _amounts(section: dict[str, Any], numbers: Numbers) -> list[dict[str, Any]]:
    """The section's main rows: the level the writer took, with the smallest and the largest reference beside it."""

    found = []
    for entry in section["rows"]:
        row = numbers.rows.get(entry["row"])
        if row is None or entry["use"] != "carrier":
            continue
        label = entry["level"] or row["default"]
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
        return f"{name}：{'检验 ' + test if test else '取数'} {where}，{entry.get('state_label', '')}{'，' + body if body else ''}"
    if name.startswith("REF-"):
        return f"参照 {name}：{entry['reference']}"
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
    """The first thing for this section: the action named for it alone if there is one, else the first that names it."""

    def pick(entries: list[dict[str, Any]]) -> dict[str, Any] | None:
        named = [entry for entry in entries if section_id in entry["questions"]]
        return min(named, key=lambda entry: entry["questions"].index(section_id), default=None)

    action, ask = pick(report["actions"]), pick(report["asks"])
    if action:
        return f"{action['id']} {_short(action['do'])}"
    return f"先问：{ask['id']} {_short(ask['question'])}" if ask else "—"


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


def render(site: SiteData, final: dict[str, Any], numbers: Numbers) -> tuple[str, str]:
    report = final["report"]
    base = numbers.base
    sources = _Sources(numbers)
    notes = _open_notes(final)
    title = f"{base['site']} 能效诊断报告"
    period = base["period"]
    headline = re.sub(r"\A\s*#{1,6}[^\n]*\n+", "", report["headline"])  # the page has its own heading
    lead = f"数据期 {period['first_day']} 至 {period['last_day']}，{len(base['meters'])} 块表。这是待审草稿：电量都是数据期内和参照比的候选差额，多少能避免没有验证，不年化，不同的表不相加。"
    page = [f"<h1>{_e(title)}</h1>", f"<p class='note'>{_e(lead)}</p>", "<h2>先看这一页</h2>", "<div class='box'>", _html_text(headline, sources), "</div>"]
    md = [f"# {title}", "", f"> {lead}", "", "## 先看这一页", "", *(_inline(line, sources, False) for line in headline.split("\n")), ""]
    for note in notes.get("headline", []):
        page.append(f"<p class='warn'>{_e(note)}</p>")
        md += [f"> {note}", ""]
    # Overview
    head = ("#", "事情", "对象", "主数（取的参照）", "各档 kWh", "说到哪一步", "先做")
    page.append("<h2>总表</h2><div class='wrap'><table><tr>" + "".join(f"<th>{cell}</th>" for cell in head) + "</tr>")
    md += ["## 总表", "", "| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    for number, section in enumerate(report["sections"], start=1):
        amounts = _amounts(section, numbers)
        main = "；".join(f"{item['row']['meter']} {_main(item)[0]}" for item in amounts[:4]) + (f"；另 {len(amounts) - 4} 行" if len(amounts) > 4 else "") or "—"
        spans = "；".join(_main(item)[1] for item in amounts[:4]) or "—"
        first = _first(report, section["id"])
        cells = (str(number), section["title"], _objects(section, numbers), main, spans, STATES[section["state"]], first)
        page.append("<tr>" + "".join(f"<td>{_e(cell)}</td>" for cell in cells) + "</tr>")
        md.append("| " + " | ".join(str(cell).replace("|", "｜").replace("\n", " ") for cell in cells) + " |")
    page.append("</table></div>")
    page.append("<p class='note'>各行不相加：同一块表上看同一份电的几行只有一个主数；不同的表没有确认上下级。</p>")
    md += ["", "各行不相加：同一块表上看同一份电的几行只有一个主数；不同的表没有确认上下级。", ""]
    # Sections
    page.append("<h2>逐件说明</h2>")
    md += ["## 逐件说明", ""]
    for number, section in enumerate(report["sections"], start=1):
        page.append(f"<h3 id='{section['id']}'>{number} {_e(section['title'])}<span class='state'>{_e(STATES[section['state']])}</span></h3>")
        md += [f"### {number} {section['title']}（{STATES[section['state']]}）", ""]
        page.append(_html_text(section["body"], sources))
        md += [_inline(line, sources, False) for line in section["body"].split("\n")] + [""]
        amounts = _amounts(section, numbers)
        energy = [item for item in amounts if item["row"]["energy_total"]]
        if energy:
            page.append(_chart(max(energy, key=lambda item: item["kwh"])["row"]["id"], numbers))
        if amounts:
            page.append("<div class='wrap'><table><tr><th>主数是哪一行</th><th>主数（取的参照）</th><th>最保守–最宽 kWh</th><th>参照是什么</th></tr>")
            md += ["| 主数是哪一行 | 主数（取的参照） | 最保守–最宽 kWh | 参照是什么 |", "|---|---|---|---|"]
            for item in amounts:
                row = item["row"]
                cells = (f"{row['meter']} {numbers.meters.get(row['meter'], {}).get('name', '')}：{row['what']}（{row['id']}）", *_main(item), item["reference"])
                page.append("<tr>" + "".join(f"<td{' class=n' if index == 2 else ''}>{_e(cell)}</td>" for index, cell in enumerate(cells)) + "</tr>")
                md.append("| " + " | ".join(cell.replace("|", "｜") for cell in cells) + " |")
            page.append("</table></div>")
            md.append("")
        following = _next(report, section["id"])
        if following:
            page.append(f"<p class='note'>{_e(following)}</p>")
            md += [f"> {following}", ""]
        for note in notes.get(section["id"], []):
            page.append(f"<p class='warn'>{_e(note)}</p>")
            md += [f"> {note}", ""]
    # Actions and questions
    page.append("<h2>先做什么</h2><div class='wrap'><table><tr><th>编号</th><th>做什么</th><th>谁</th><th>不能动的</th><th>怎么验证</th></tr>")
    md += ["## 先做什么", "", "| 编号 | 做什么 | 谁 | 不能动的 | 怎么验证 |", "|---|---|---|---|---|"]
    for action in report["actions"]:
        cells = (action["id"], action["do"], _role(action["role"]), action["keep"], action["verify"])
        page.append("<tr>" + "".join(f"<td>{_e(cell)}</td>" for cell in cells) + "</tr>")
        md.append("| " + " | ".join((cell or "").replace("|", "｜").replace("\n", " ") for cell in cells) + " |")
    page.append("</table></div>")
    page.append("<h2>要问现场的</h2>")
    md += ["", "## 要问现场的", ""]
    by_role: dict[str, list[dict[str, Any]]] = {}
    for ask in report["asks"]:
        by_role.setdefault(_role(ask["role"]), []).append(ask)
    for role in sorted(by_role, key=lambda key: -len(by_role[key])):
        page.append(f"<h3>{_e(role)}</h3><ul>")
        md += [f"**{role}**", ""]
        for ask in by_role[role]:
            line = f"{ask['id']} {ask['question']}" + (f"（要：{ask['record']}）" if ask["record"] else "") + (f" 答了以后：{ask['effect']}" if ask["effect"] else "")
            page.append(f"<li>{_inline(line, sources, True)}</li>")
            md.append(f"- [ ] {_inline(line, sources, False)}")
        page.append("</ul>")
        md.append("")
    page.append("<h2>这次说不了的</h2>")
    page.append(_html_text(report["limits"] or "（没写）", sources))
    md += ["## 这次说不了的", "", *(_inline(line, sources, False) for line in (report["limits"] or "（没写）").split("\n")), ""]
    for key in ("limits", "rows", "leftovers", "asks", "actions"):
        for note in notes.get(key, []):
            page.append(f"<p class='warn'>{_e(note)}</p>")
            md += [f"> {note}", ""]
    # Appendix A: every difference and where it went
    places = {entry["row"]: (number, section, entry) for number, section in enumerate(report["sections"], start=1) for entry in section["rows"]}
    left = {row: entry["why"] for entry in report["leftovers"] for row in entry["rows"]}
    page.append(f"<h2>附录 A 每一条差额去了哪里</h2><details><summary>{len(numbers.rows)} 条</summary><div class='wrap'><table><tr><th>差额</th><th>对象</th><th>是什么</th><th>默认参照 kWh</th><th>归到</th><th>怎么用、为什么</th></tr>")
    md += ["## 附录 A 每一条差额去了哪里", "", "| 差额 | 对象 | 是什么 | 默认参照 kWh | 归到 | 怎么用、为什么 |", "|---|---|---|---|---|---|"]
    for row in base["differences"]:
        value = next(item["kwh"] for item in row["levels"] if item["label"] == row["default"])
        if row["id"] in places:
            number, section, entry = places[row["id"]]
            where, why = f"{number} {section['title']}", f"{USES[entry['use']]}{'：' + entry['why'] if entry['why'] else ''}"
        elif row["id"] in left:
            where, why = "不进正文", left[row["id"]]
        else:
            where, why = "没有归到任何一节", "写作时漏了，程序补列"
        cells = (row["id"], row["meter"], row["what"], f"{value:,.0f}", where, why)
        page.append("<tr>" + "".join(f"<td>{_inline(cell, sources, True) if index == 5 else _e(cell)}</td>" for index, cell in enumerate(cells)) + "</tr>")
        md.append("| " + " | ".join((_inline(cell, sources, False) if index == 5 else cell).replace("|", "｜").replace("\n", " ") for index, cell in enumerate(cells)) + " |")
    page.append("</table></div></details>")
    page.append(f"<h2>附录 B 出处</h2><ol>" + "".join(f"<li id='s{index}'>{_e(source_text(name, numbers))}</li>" for index, name in enumerate(sources.order, start=1)) + "</ol>")
    md += ["", "## 附录 B 出处", "", *(f"{index}. {source_text(name, numbers)}" for index, name in enumerate(sources.order, start=1)), ""]
    body = "\n".join(page)
    return "\n".join(md) + "\n", f"<!doctype html><html lang='zh-CN'><head><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'><title>{_e(title)}</title><style>{STYLE}</style></head><body>{body}</body></html>"


def write_pages(site: SiteData, final: dict[str, Any], numbers: Numbers) -> list[Path]:
    markdown, page = render(site, final, numbers)
    folder = run_dir(site.workspace, site.run_id) / PAGE_DIR
    folder.mkdir(parents=True, exist_ok=True)
    paths = [folder / PAGE, folder / MARKDOWN]
    paths[0].write_text(page, encoding="utf-8")
    paths[1].write_text(markdown, encoding="utf-8")
    return paths


__all__ = ["render", "source_text", "write_pages"]
