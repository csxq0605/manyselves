"""What a conclusion stands on, and what a question to the site or an action has to show before a person is asked for it.

A model may ask for a fact for free, and then it decides nothing (2026-12-01:
7 of 11 questions of a run ended "mechanism open", with 25 site questions).
So a conclusion is always there and names what it stands on; a site question
says what was already searched, what may be answered and what each answer
changes, and what is taken as given meanwhile; an action says what somebody
does with their hands (EveryMe 0.5 ``investigator``: gap locality, asks that
say how the answer changes the decision; EveryMe 0.6: a site fact only after
the base is exhausted, at most six).  Whether an answer already lies in the
inputs is looked up by the words the question shares with them: plain
retrieval, the same for every site.
"""

from __future__ import annotations

import math
import re
from collections import Counter
from typing import Any

from .diagnosis_base import HANDLE, HandleError, Numbers
from .diagnosis_forms import SUGGESTIONS

NEAREST = 3  # the inputs nearest to a question that it is shown and must have looked at
CLOSE = 0.1  # how close (cosine of the weighted words) an input is before it counts as near; a plain default, not fitted
_CERTAIN = re.compile(r"(?<![未没无不待])(?:已经?确认|已经?证实|确认是|证实了|证明了|确定是|肯定是)")
_MARKS = re.compile(r"[\s()（）%/]")


def _tokens(text: str) -> set[str]:
    found: set[str] = set()
    for run in re.findall(r"[一-鿿]+", text):
        found |= {run[index : index + 2] for index in range(len(run) - 1)}
    return found | {word.upper() for word in re.findall(r"[A-Za-z][A-Za-z0-9]+", text)}


class Inputs:
    """Everything of the base a question may already be answered by: survey rows, inferences, assumptions, columns of the source tables."""

    def __init__(self, numbers: Numbers) -> None:
        base = numbers.base
        listed: list[tuple[str, str, str, str]] = []  # id, column, what the words are matched on, what is shown
        for entry in base.get("facts") or []:
            listed.append((entry["id"], "", f"{entry.get('topic', '')} {entry.get('answer', '')}", f"{entry.get('topic', '')}：{entry.get('answer', '')}"))
        for entry in base.get("assumptions") or []:
            listed.append((entry["id"], "", f"{entry.get('topic', '')} {entry.get('inference', '')}", f"{entry.get('topic', '')}：{entry.get('inference', '')}"))
        for entry in numbers.register.values():
            listed.append((entry["id"], "", f"{entry['topic']} {entry['rule']}", f"{entry['topic']}：{entry['rule']}"))
        for table in base.get("unread_columns") or []:
            for name in [*table["read"], *table["not_read"]]:
                listed.append((table["id"], name, name, f"{table['file']} 的“{name}”列：{(table.get('examples') or {}).get(name, '')}"))
        self.listed = [(name, column, _tokens(words), text) for name, column, words, text in listed]
        counts = Counter(token for _name, _column, tokens, _text in self.listed for token in tokens)
        self.weight = {token: math.log((len(self.listed) + 1) / (count + 0.5)) for token, count in counts.items()}
        self.unseen = math.log((len(self.listed) + 1) / 0.5)

    def nearest(self, text: str, limit: int = NEAREST) -> list[dict[str, str]]:
        """The inputs closest to the text by tf-idf cosine: at most ``limit``, none much further than the first; often there is none."""

        asked = _tokens(text)
        size = self._size(asked)
        scored = []
        for name, column, tokens, shown in self.listed:
            shared = asked & tokens
            if len(shared) >= 2:
                scored.append((sum(self.weight[token] ** 2 for token in shared) / (size * self._size(tokens)), name, column, shown))
        scored.sort(key=lambda item: (-item[0], item[1], item[2]))
        return [{"id": name, "column": column, "text": shown[:200]} for score, name, column, shown in scored[:limit] if score >= max(CLOSE, scored[0][0] / 2)]

    def _size(self, tokens: set[str]) -> float:
        return math.sqrt(sum(self.weight.get(token, self.unseen) ** 2 for token in tokens)) or 1.0


def columns_read(receipts: dict[str, dict[str, Any]]) -> set[tuple[str, str]]:
    """The source columns some executed call read: (COL-n, column)."""

    found = set()
    for entry in receipts.values():
        request = entry.get("request") or {}
        if entry.get("state", "ran") != "ran" or not request.get("table"):
            continue
        names = [*request.get("columns", []), *(name.split("@")[0] for name in request.get("group_by", [])), *request.get("total", []), *(item.get("column", "") for item in request.get("where", []))]
        found |= {(request["table"], name) for name in names}
    return found


def is_evidence(name: str, numbers: Numbers) -> bool:
    """An executed receipt or a confirmed answer: what may settle something by itself."""

    receipt = numbers.receipts.get(name)
    if receipt is not None:
        return receipt.get("state", "ran") == "ran"
    entry = numbers.entries.get(name)
    return isinstance(entry, dict) and entry.get("confirmed") is True


def amount_value(text: str, numbers: Numbers) -> float | None:
    """The amount written as one handle or as 0; None when it is neither."""

    handles = HANDLE.findall(text)
    if handles:
        return round(float(numbers.read(handles[0])["value"]), 1)
    return 0.0 if re.fullmatch(r"\s*0(?:\.0+)?\s*(?:kWh|度|元)?\s*", text) else None


def conclusion_issues(conclusion: dict[str, Any] | None, state: str, numbers: Numbers, asked: bool) -> list[str]:
    """What a section's preferred conclusion still lacks; ``asked`` says a site question names the section."""

    if not conclusion:
        return ["没有首选结论（conclusion）：每题都要定案。证据分不开的在登记的假设下定，另一种解释和那时的量写在 alternatives"]
    found = []
    unknown = [name for name in conclusion["assumes"] if name not in numbers.register]
    if unknown:
        found.append(f"首选结论用了没有登记的假设 {'、'.join(unknown)}：登记过的有 {'、'.join(numbers.register) or '（没有）'}；没有依据的前提写进 unregistered")
    strange = [name for name in conclusion["cites"] if name not in numbers.entries]
    if strange:
        found.append(f"首选结论引的编号没有：{'、'.join(strange[:6])}")
    evidence = [name for name in conclusion["cites"] if is_evidence(name, numbers)]
    if not evidence and not conclusion["assumes"] and not conclusion["unregistered"]:
        found.append("首选结论没写站在什么上：写检验回执或已核实的问卷（cites）、用了哪条假设（assumes），或者还靠了哪个没有登记的前提（unregistered）")
    if conclusion["unregistered"] and conclusion["confidence"] != "low":
        found.append("首选结论靠了没有登记的前提，信度只能写 low")
    if conclusion["confidence"] == "high" and not evidence:
        found.append("信度写了 high，却没有引检验回执或已核实的问卷")
    if state != "supported":
        certain = _CERTAIN.search(HANDLE.sub(" ", conclusion["text"]))
        if certain:
            found.append(f"首选结论写了“{certain.group(0)}”，这一题的证据状态不是“机制获范围内支持”：在假设下定的写“按〔AS-n〕……”")
        if not conclusion["alternatives"]:
            found.append("机制没有证据定下来，alternatives 要写另一种说得通的解释和那时的量")
    if not conclusion["against"].strip():
        found.append("没写最强的反证（against）")
    if not conclusion["overturned_by"].strip():
        found.append("没写看到什么就推翻它（overturned_by）")
    for entry in conclusion["alternatives"]:
        try:
            value = amount_value(entry["amount"], numbers)
        except HandleError as exc:
            found.append(f"另一种解释“{entry['explanation'][:24]}”的量读不出来：{exc}")
            continue
        if value is None:
            found.append(f"另一种解释“{entry['explanation'][:24]}”要写那时的量：一个句柄，或 0")
    if conclusion["suggestion"] == "needs_data" and not asked:
        found.append("建议写了“需补资料”，却没有一条现场问题写缺的是哪一个事实：在假设下定成 keep 或 drop，或者写清那一条问题")
    return found


def _columns_looked(ask: dict[str, Any], numbers: Numbers) -> set[tuple[str, str]]:
    read = columns_read(numbers.receipts)
    tables = {table["id"]: table for table in numbers.base.get("unread_columns") or []}
    return {(entry["id"], name) for entry in ask["searched"] if entry["id"] in tables for name in entry["columns"] if name in tables[entry["id"]]["read"] or (entry["id"], name) in read}


def not_looked_at(ask: dict[str, Any], numbers: Numbers, inputs: Inputs) -> list[str]:
    """The inputs closest to a question that it does not say it looked at.

    The program sees which are close, not whether one answers it: they go
    back to whoever asks, and to the person beside the question; by
    themselves they take no question away.
    """

    looked = _columns_looked(ask, numbers)
    known = {entry["id"] for entry in ask["searched"]} | set(ask["meanwhile"])
    near = inputs.nearest(f"{ask['question']} {ask['record']}")
    left = [entry for entry in near if ((entry["id"], entry["column"]) not in looked if entry["column"] else entry["id"] not in known)]
    return [f"{entry['id']}{' ' + entry['column'] if entry['column'] else ''}（{entry['text'][:90]}）" for entry in left]


def ask_issues(ask: dict[str, Any], numbers: Numbers, inputs: Inputs, conclusions: dict[str, dict[str, Any] | None], near: bool = True) -> list[str]:
    """Why a site question is not (yet) one: what the inputs may already answer (``near``), answers that change nothing, nothing decided meanwhile."""

    found = []
    read = columns_read(numbers.receipts)
    tables = {table["id"]: table for table in numbers.base.get("unread_columns") or []}
    names = {entry["id"] for entry in ask["searched"]}
    if not names:
        found.append("没写问之前查过哪些资料（searched）")
    strange = sorted(name for name in names if name not in numbers.entries)
    if strange:
        found.append(f"searched 里没有这些编号：{'、'.join(strange[:6])}")
    for entry in ask["searched"]:
        table = tables.get(entry["id"])
        if table is None:
            continue
        if not entry["columns"]:
            found.append(f"写了查过 {entry['id']}，没写是哪几列")
        for name in entry["columns"]:
            if name not in table["read"] and name not in table["not_read"]:
                found.append(f"{entry['id']} 没有“{name}”列")
            elif name in table["not_read"] and (entry["id"], name) not in read:
                found.append(f"写了查过 {entry['id']} 的“{name}”列，没有读它的回执")
    left = not_looked_at(ask, numbers, inputs) if near else []
    if left:
        found.append("资料里和它最接近的这几条没写查过、为什么不够；能答的就按它定，不问：" + "；".join(left))
    outcomes = set()
    for answer in ask["answers"]:
        amount = None
        if answer["amount"].strip():
            try:
                amount = amount_value(answer["amount"], numbers)
            except HandleError as exc:
                found.append(f"答复“{answer['answer'][:20]}”的量读不出来：{exc}")
        outcomes.add((answer["suggestion"], amount))
    if len(ask["answers"]) < 2 or len(outcomes) < 2:
        found.append("answers 要写至少两种可能的答复，而且建议（suggestion）或主数（amount）随答复变；不变的不用问")
    unknown = [name for name in ask["meanwhile"] if name not in numbers.register]
    if unknown:
        found.append(f"meanwhile 写了没有登记的假设 {'、'.join(unknown)}")
    if not ask["meanwhile"]:
        related = [conclusions.get(name) for name in ask["questions"]]
        if not any(entry and (entry["unregistered"] or entry["suggestion"] == "needs_data") for entry in related):
            found.append("没写答复之前按哪条假设定的（meanwhile）；没有可用的，在那一题的 unregistered 里写明")
    return found


def action_issues(action: dict[str, Any], numbers: Numbers) -> list[str]:
    """Why an action is not one for a person: nothing done by hand, or a source column that was never read does it."""

    found = []
    if not action["hands"].strip():
        found.append("没写现场要动手的是什么（hands）：只要看已有的数就能做的，自己做完写进正文，不写成让人做")
    read = columns_read(numbers.receipts)
    said = _MARKS.sub("", action["do"])
    for table in numbers.base.get("unread_columns") or []:
        named = [name for name in table["not_read"] if len(re.sub(r"\W|\d", "", name)) >= 3 and _MARKS.sub("", name) in said and (table["id"], name) not in read]
        if named:
            found.append(f"里面说的“{'、'.join(named[:3])}”资料里就有（{table['id']}），没有读过：先自己读")
    return found


def finding_issues(finding: dict[str, Any], numbers: Numbers) -> list[str]:
    """The program's check of one investigated question: the conclusion, the rows nobody leaned on, the questions, the actions."""

    inputs = Inputs(numbers)
    found = conclusion_issues(finding["conclusion"], finding["state"], numbers, bool(finding["asks"]))
    for entry in finding["rows"]:
        if entry["use"] == "cannot_tell" and not entry["suggest"]:
            found.append(f"{entry['row']} 写了分不出，也要写建议（suggest）：按现有证据和假设更该怎么定")
    conclusions = {finding["question"]: finding["conclusion"]}
    for ask in finding["asks"]:
        found += [f"{ask['id']}：{problem}" for problem in ask_issues({**ask, "questions": [finding["question"]]}, numbers, inputs, conclusions)]
    for action in finding["actions"]:
        found += [f"{action['id']}：{problem}" for problem in action_issues(action, numbers)]
    return found


def settle_asks(report: dict[str, Any], numbers: Numbers, max_asks: int) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """The site questions that stay, in the writer's order, and the ones taken into the register with why.

    Only what the program can settle takes one away (nothing looked up,
    answers that change nothing, nothing decided meanwhile, beyond the
    limit); the inputs close to it that it does not name stand beside it.
    """

    inputs = Inputs(numbers)
    conclusions = {section["id"]: section["conclusion"] for section in report["sections"]}
    kept: list[dict[str, Any]] = []
    merged: list[dict[str, Any]] = []
    for ask in report["asks"]:
        ask = {**ask, "not_looked": not_looked_at(ask, numbers, inputs)}
        problems = ask_issues(ask, numbers, inputs, conclusions, near=False)
        if problems:
            merged.append({**ask, "merged_because": "没过程序核对：" + "；".join(problems)})
        elif len(kept) >= max_asks:
            merged.append({**ask, "merged_because": f"现场问题最多留 {max_asks} 条，这条排在后面"})
        else:
            kept.append(ask)
    return kept, merged


def answer_text(answer: dict[str, Any]) -> str:
    """One answer a question may get, and what each then comes to."""

    parts = [answer["then"].strip(), f"建议{SUGGESTIONS[answer['suggestion']]}" if answer["suggestion"] else "", f"主数 {answer['amount']}" if answer["amount"].strip() else ""]
    return f"答“{answer['answer']}”：" + "，".join(part for part in parts if part)


def row_suggestion(entry: dict[str, Any], conclusion: dict[str, Any] | None) -> str | None:
    """What the model suggests for one difference: its own word, else what its use and the section's conclusion come to."""

    if entry.get("suggest"):
        return entry["suggest"]
    if entry["use"] in ("carrier", "other_view", "support"):
        return conclusion["suggestion"] if conclusion else None
    return {"explained": "drop", "data_issue": "needs_data", "leftover": "drop"}.get(entry["use"])


__all__ = [
    "Inputs",
    "action_issues",
    "amount_value",
    "answer_text",
    "ask_issues",
    "columns_read",
    "conclusion_issues",
    "finding_issues",
    "is_evidence",
    "not_looked_at",
    "row_suggestion",
    "settle_asks",
]
