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

What a model may write is capped by its evidence (``evidence_check``): the
model gives its state and its suggestion, the program says beside them how
far the cited evidence goes.  The rule follows EveryMe 0.5 ``challenger``
(it graded the evidence cards until 2026-12-06): supported wants a test that
came out against shuffled data, a confirmed answer and every other
explanation excluded by something citable; an explanation nobody excluded is
open, however the state is worded (KB 6.2.2, 6.3).  The same for "not kept":
what is unexplained is not "no loss" (KB 6.1).
"""

from __future__ import annotations

import math
import re
from collections import Counter
from typing import Any

from .desk import receipt_supports
from .diagnosis_base import CITE, HANDLE, UNIT, HandleError, Numbers, matches
from .diagnosis_forms import STATES, SUGGESTIONS
from .probes import TestRequest, a_window, tests_the_line

# The S6 branches that say the difference cannot be told apart from nothing (``screen.S6_BRANCHES``).  The most
# conservative reference leaving none is a sensitivity since 2026-11-30 (知识库 993、1929), not one of them.
INDISTINCT = ("below_error", "random_as_strong")

NEAREST = 3  # the inputs nearest to a question that it is shown and must have looked at
CLOSE = 0.1  # how close (cosine of the weighted words) an input is before it counts as near; a plain default, not fitted
_CERTAIN = re.compile(r"(?<![未没无不待])(?:已经?确认|已经?证实|确认是|证实了|证明了|确定是|肯定是)")
# A settled word negated earlier in its own clause says the opposite ("此处置靠假设，不是已确认事实": run G, 2026-12-01).
# NegEx (Chapman et al. 2001): a negation cue a few tokens before the term, its scope ending at the clause;
# "not only" and the like are pseudo-negations and negate nothing.
_NEGATION = re.compile(r"不是|并非|并不|并未|尚未|还没|没有|未经|未曾|不能|不可|无法|难以|谈不上|不等于|不代表|不算")
_PSEUDO = re.compile(r"不仅|不但|不只|不光|不止")
_CLAUSE = re.compile(r"[，。；：！？,;:!?\n]")
NEGATION_SPAN = 6  # characters before the term that a cue may stand in (NegEx: five tokens; a Chinese word is about one to two characters)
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
    clue = numbers.clues.get(name)
    if clue is not None:
        return bool(clue.get("decisive"))  # the program's own comparison that already tells two explanations apart
    entry = numbers.entries.get(name)
    return isinstance(entry, dict) and entry.get("confirmed") is True


def cited_by(part: dict[str, Any]) -> list[str]:
    """Every id a section or a finding rests on: its conclusion's, and those cited in its text."""

    text = " ".join(str(part.get(field) or "") for field in ("body", "answer", "evidence", "against"))
    tokens = [token for group in CITE.findall(text) for token in re.split(r"[、,，;；\s]+", group.strip()) if token]
    return list(dict.fromkeys([*((part.get("conclusion") or {}).get("cites") or []), *tokens]))


def restates_the_row(receipt: dict[str, Any], numbers: Numbers) -> bool:
    """A test that only says again how its row was drawn (KB 6.2.2: 同一曲线的不同画法): no evidence of its own."""

    request = receipt.get("request") or {}
    test = request.get("test")
    if not test:
        return False
    measured = receipt.get("measured") or {}
    if test.get("type") == "in_selection" and measured.get("share") == 1.0 and measured.get("lift") in (None, float("inf")):
        return True
    candidate = numbers.ledger.by_id.get(request.get("row")) if numbers.ledger is not None else None
    if candidate is None:
        return False
    return bool(tests_the_line(candidate, TestRequest.model_validate(test))) or (a_window(candidate) and test.get("type") == "change_at_date")


def is_open(entry: dict[str, Any], numbers: Numbers) -> bool:
    """Whether another explanation still stands: nothing executed or confirmed is named that excludes it."""

    return not any(is_evidence(name, numbers) for name in entry.get("excluded_by") or [])


def open_explanations(conclusion: dict[str, Any] | None, numbers: Numbers) -> list[dict[str, Any]]:
    return [entry for entry in (conclusion or {}).get("alternatives") or [] if is_open(entry, numbers)]


def turning(conclusion: dict[str, Any], numbers: Numbers) -> list[dict[str, Any]]:
    """The open explanations under which something else would be suggested: there what to do turns on the mechanism."""

    return [entry for entry in open_explanations(conclusion, numbers) if entry.get("suggestion") and entry["suggestion"] != conclusion["suggestion"]]


CAPPED = ("supported", "closed")  # the states that say something is settled


def _named(entries: list[dict[str, Any]]) -> str:
    return "；".join(entry["explanation"][:40] for entry in entries)


def evidence_check(part: dict[str, Any], numbers: Numbers) -> dict[str, Any]:
    """How far the cited evidence of a section (or finding) goes, beside what the model wrote.

    ``state`` is the model's wording or, where its evidence falls short, the
    one it goes to; ``state_short`` what is missing for the model's.
    ``drop_short`` is what a suggestion not to keep lacks (an assumption is
    not a fact, an open explanation is not excluded).
    """

    conclusion = part.get("conclusion") or {}
    cited = cited_by(part)
    evidence = [name for name in cited if is_evidence(name, numbers)]
    left = open_explanations(conclusion, numbers)
    premises = [*(conclusion.get("assumes") or []), *(conclusion.get("unregistered") or [])]
    state = part.get("state")
    short: list[str] = []
    if state in CAPPED:
        if left:
            short.append(f"没排除的另一种解释：{_named(left)}")
        if state == "supported":
            receipts = [numbers.receipts[name] for name in cited if name in numbers.receipts]
            if not any(receipt_supports(entry) and not restates_the_row(entry, numbers) for entry in receipts):
                short.append("没有和随机对照比过、结果为“是”、又不只是重复这一行定义的检验")
            if not any(name not in numbers.receipts for name in evidence):
                short.append("没有已核实的问卷或对象属性（支持要数据推断且现场证据支持）")
            screening = numbers.ledger.screening if numbers.ledger is not None else {}
            for entry in part.get("rows") or []:
                screen = screening.get(entry["row"]) or {}
                if entry["use"] == "carrier" and screen.get("rule") in ("S4", "S5"):
                    short.append(f"{entry['row']} 这块表的事实没过（{screen['rule']}：{screen.get('reason', '')}）")
        elif not evidence:
            short.append("没引检验、取数的回执或已核实的问卷")
    drop: list[str] = []
    if conclusion.get("suggestion") == "drop":
        if premises:
            drop.append(f"靠的是假设，不是事实：{'、'.join(premises)}")
        if not evidence:
            drop.append("没引检验、取数的回执或已核实的问卷")
        against = [entry for entry in left if entry.get("suggestion") != "drop"]
        if against:
            drop.append(f"没排除的另一种解释会改成别的建议：{_named(against)}")
    checked = state if not short else ("conditional" if premises else "observed")
    return {"model": state, "state": checked, "state_short": short, "drop_short": drop, "open": [entry["explanation"] for entry in left]}


def state_text(check: dict[str, Any]) -> str:
    """The state as it is printed: the program's where the evidence falls short of the model's, with the model's beside it."""

    words = STATES.get(check["state"] or "", "")
    return words if check["state"] == check["model"] else f"{words}（模型写“{STATES[check['model']]}”）"


def check_text(check: dict[str, Any]) -> str:
    """The program's view where it differs from the model's; empty where they agree."""

    parts = []
    if check["state"] != check["model"]:
        parts.append(f"机制按证据只到“{STATES[check['state']]}”，缺：" + "；".join(check["state_short"]))
    if check["drop_short"]:
        parts.append("“不保留”缺条件，只能当“按假设暂不当一件事”，信度按低：" + "；".join(check["drop_short"]))
    return "程序看证据：" + "。".join(parts) if parts else ""


def row_short(entry: dict[str, Any], section: dict[str, Any] | None, numbers: Numbers) -> str:
    """What a difference suggested not to be kept lacks; empty where nothing is missing or it is not suggested so."""

    conclusion = (section or {}).get("conclusion")
    if entry["use"] in ("leftover", "unplaced") or row_suggestion(entry, conclusion) != "drop":
        return ""
    screen = (numbers.ledger.screening.get(entry["row"]) or {}) if numbers.ledger is not None else {}
    if any(branch in INDISTINCT for branch in (screen.get("measured") or {}).get("s6", [])):
        return ""  # the program itself finds it too small to tell apart
    if conclusion and conclusion["suggestion"] == "drop":
        return "同这一题：见选择表“程序看证据”" if evidence_check(section or {}, numbers)["drop_short"] else ""
    named = [name for name in [*numbers.receipts, *(key for key, value in numbers.entries.items() if isinstance(value, dict) and value.get("confirmed") is True)] if is_evidence(name, numbers)]
    if any(re.search(rf"(?<![A-Za-z0-9\-]){re.escape(name)}(?![A-Za-z0-9\-])", entry.get("why") or "") for name in named):
        return ""
    return "分不出不等于不保留" if entry["use"] == "cannot_tell" else "理由没引检验、取数的回执或已核实的问卷"


def carrier_issues(rows: list[dict[str, Any]], conclusion: dict[str, Any] | None) -> list[str]:
    """A main row whose own suggestion says otherwise than the section it carries."""

    if not conclusion:
        return []
    said = conclusion["suggestion"]
    return [
        f"{entry['row']} 写了 carrier（这一节的主数），自己的建议却是“{SUGGESTIONS[entry['suggest']]}”，这一节的建议是“{SUGGESTIONS[said]}”：建议不同的不是这一节的主数，换一行，或者改建议"
        for entry in rows
        if entry["use"] == "carrier" and entry.get("suggest") and entry["suggest"] != said
    ]


def amount_value(text: str, numbers: Numbers) -> float | None:
    """The amount written as one handle, as 0, or as a number copied from a receipt or a clue it cites (〔R3〕 the model's own computation, 〔G3〕 the program's); None when it is none of these."""

    handles = HANDLE.findall(text)
    if handles:
        return round(float(numbers.read(handles[0])["value"]), 1)
    if re.fullmatch(r"\s*0(?:\.0+)?\s*(?:kWh|度|元)?\s*", text):
        return 0.0
    cited = [token for group in CITE.findall(text) for token in re.split(r"[、,，;；\s]+", group.strip()) if token in numbers.receipts or token in numbers.clues]
    found = UNIT.search(CITE.sub(" ", text))
    if cited and found and matches(found["number"], set().union(*(numbers.pool(name) for name in cited))):
        return round(float(found["number"].replace(",", "")), 1)
    return None


def cap_issues(part: dict[str, Any], numbers: Numbers) -> list[str]:
    """Where the model wrote more than its evidence carries: the program caps and prints these by itself."""

    conclusion = part.get("conclusion")
    if not conclusion:
        return []
    found = []
    check = evidence_check(part, numbers)
    if check["state_short"]:
        found.append(f"证据状态写了“{STATES[check['model']]}”，引到的证据只到“{STATES[check['state']]}”，缺：{'；'.join(check['state_short'])}。降到这一级，或者把缺的补上（排除另一种解释的写 excluded_by）")
    if check["drop_short"] and conclusion["confidence"] != "low":
        found.append(f"建议“不保留”缺条件（{'；'.join(check['drop_short'])}）：信度只能写 low，或者把缺的补上")
    return found


def _claims_settled(conclusion: dict[str, Any], numbers: Numbers) -> str:
    """The words that say something is settled; "已确认的……" about what a cited answer confirms is none."""

    answered = any(is_evidence(name, numbers) and name not in numbers.receipts for name in conclusion["cites"])
    text = HANDLE.sub(" ", f"{conclusion['text']} {conclusion['mechanism']}")
    return next((found.group(0) for found in _CERTAIN.finditer(text) if not (answered and text[found.end() : found.end() + 1] == "的") and not negated(text, found.start())), "")


def negated(text: str, at: int) -> bool:
    """Whether a negation cue stands before ``at`` in the same clause, within ``NEGATION_SPAN`` characters."""

    start = max((found.end() for found in _CLAUSE.finditer(text, 0, at)), default=0)
    before = _PSEUDO.sub("  ", text[max(start, at - NEGATION_SPAN) : at])
    return bool(_NEGATION.search(before))


def conclusion_issues(part: dict[str, Any], numbers: Numbers, asked: bool) -> list[str]:
    """What the preferred conclusion of a section or a finding still lacks; ``asked`` says a site question names it."""

    conclusion = part.get("conclusion")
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
    found += cap_issues(part, numbers)
    if not conclusion["mechanism"].strip():
        found.append("没写什么机制（mechanism）：证据说到哪一步写到哪一步，分不开写“机制未决”，候选写在 alternatives")
    if evidence_check(part, numbers)["state"] != "supported":
        certain = _claims_settled(conclusion, numbers)
        if certain:
            found.append(f"首选结论写了“{certain}”，证据没有到“机制获范围内支持”：在假设下定的写“按〔AS-n〕……”，没定的机制写“机制未决”")
    if not conclusion["assumes"] and not conclusion["unregistered"]:
        turns = turning(conclusion, numbers)
        if turns:
            found.append(f"没排除的解释下建议不同（{_named(turns)}）：怎么处置靠的就是其中一种，写明按哪条假设定（assumes），或者还靠哪个没有登记的前提（unregistered）")
    if not conclusion["alternatives"]:
        found.append("alternatives 要写另外说得通的解释和那时的量；已经排除的也写，excluded_by 写凭什么排除")
    for entry in conclusion["alternatives"]:
        wrong = [name for name in entry["excluded_by"] if not is_evidence(name, numbers)]
        if wrong:
            found.append(f"另一种解释“{entry['explanation'][:24]}”的 excluded_by 里 {'、'.join(wrong[:4])} 不是执行过的回执或已核实的问卷：没有证据排除的不写")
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
            found.append(f"另一种解释“{entry['explanation'][:24]}”要写那时的量：一个句柄，或 0，或照抄自己计算回执里的数并引它（如 12,345 kWh〔R3〕）")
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


_ASKING = re.compile(r"什么|哪|多少|是否|是不是|有没有|有无|能不能|能否|可不可以|可否|要不要|谁|怎么|怎样|如何|何时|何种|为什么|还是|吗|几(?=[台点个次块条天小家批种])")


PACKED = "一条问了"


def facts_asked(question: str) -> int:
    """How many facts a question asks for (EveryMe 0.6 ``contract.py``: ``open_facts`` is one string per fact).

    Counted by its interrogative clauses; "A or B" is one, what stands in
    brackets is none, and a sentence that only tells somebody what to bring
    is none.
    """

    plain = re.sub(r"（[^（）]*）|\([^()]*\)", "", question)
    count = 0
    for sentence in re.split(r"[？?；;。\n]", plain):
        clauses = [clause.strip() for clause in re.split(r"[，,、：:]", sentence)]
        count += max(sum(1 for clause in clauses if _ASKING.search(clause) and not clause.startswith("还是")), 1 if "还是" in sentence else 0)
    return max(count, 1)


def ask_issues(ask: dict[str, Any], numbers: Numbers, inputs: Inputs, conclusions: dict[str, dict[str, Any] | None], drafting: bool = True) -> list[str]:
    """Why a site question is not (yet) one: what the inputs may already answer and several facts in one (``drafting``), answers that change nothing, nothing decided meanwhile."""

    found = []
    facts = facts_asked(ask["question"])
    if drafting and facts > 1:
        found.append(f"{PACKED} {facts} 件：一条只问一件，拆开写，或者只留最会改变建议的那一件")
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
    left = not_looked_at(ask, numbers, inputs) if drafting else []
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
    found = conclusion_issues(finding, numbers, bool(finding["asks"])) + carrier_issues(finding["rows"], finding["conclusion"])
    for entry in finding["rows"]:
        if entry["use"] == "cannot_tell" and not entry["suggest"]:
            found.append(f"{entry['row']} 写了分不出，也要写建议（suggest）：按现有证据和假设更该怎么定")
    conclusions = {finding["question"]: finding["conclusion"]}
    for ask in finding["asks"]:
        found += [f"{ask['id']}：{problem}" for problem in ask_issues({**ask, "questions": [finding["question"]]}, numbers, inputs, conclusions)]
    asked = {ask["id"] for ask in finding["asks"]}
    for action in finding["actions"]:
        found += [f"{action['id']}：{problem}" for problem in [*action_issues(action, numbers), *wait_issues(action, asked)]]
    return found


_NOT_KEPT = ("drop", "needs_data")
_PASSED_OVER = ("explained", "data_issue", "cannot_tell")


def _finding_sentences(finding: dict[str, Any]) -> list[str]:
    """Every sentence the finding wrote; an alternative is one, with what excludes it."""

    conclusion = finding.get("conclusion") or {}
    texts = [finding.get(field) or "" for field in ("answer", "evidence", "against", "not_read")]
    texts += [conclusion.get(field) or "" for field in ("text", "mechanism", "against", "overturned_by")]
    texts += [entry.get("why") or "" for entry in finding.get("rows") or []]
    sentences = [part for text in texts for part in re.split(r"[。；;\n]", text) if part.strip()]
    for entry in conclusion.get("alternatives") or []:
        sentences.append(f"{entry.get('explanation', '')} {entry.get('told_apart_by', '')}〔{'、'.join(entry.get('excluded_by') or [])}〕")
    return sentences


def _names(text: str) -> set[str]:
    return set(re.findall(r"(?<![A-Za-z0-9\-])(?:Q\d{1,2}-)?[A-Z][A-Za-z0-9.\-]*\d", text))


def clue_issues(finding: dict[str, Any], own: list[str], near: list[str], numbers: Numbers) -> list[str]:
    """The clues of a question the finding passes over, and decisive ones it overrules with nothing that was run.

    ``own`` are the clues the plan put into this question: each is answered
    (cited, and said what it shows or why it does not hold).  ``near`` are
    decisive clues nobody placed, on the meters of the question's rows.  A
    decisive clue already tells the explanations apart (the same clock hours
    a day before and half a day before; the meter's own rest days that did
    drop; a served unit while its main unit is off): a finding that calls the
    energy normal, or waits for records, by an assumption goes back unless a
    receipt that ran, or a confirmed answer, says in the same sentence why the
    clue does not hold.
    """

    found: list[str] = []
    sentences = _finding_sentences(finding)
    conclusion = finding.get("conclusion") or {}
    mentioned = {name for sentence in sentences for name in _names(sentence)} | set(conclusion.get("cites") or [])
    rows = {entry["row"]: entry for entry in finding.get("rows") or []}
    for name in dict.fromkeys([*own, *near]):
        clue = numbers.clues.get(name)
        if clue is None:
            continue
        said = f"{name}（{clue['meter']} {clue['family']}：{clue['text'][:48]}…）"
        if name in own and name not in mentioned:
            found.append(f"线索 {said} 归到了这一题，没有回应：引〔{name}〕说它说明了什么；不成立的说凭哪张执行过的回执")
            continue
        if not clue.get("decisive"):
            continue
        on_meter = [entry for row, entry in rows.items() if (numbers.rows.get(row) or {}).get("meter") == clue["meter"]]
        suggestion = conclusion.get("suggestion")
        passed_rows = [entry["row"] for entry in on_meter if entry["use"] in _PASSED_OVER or entry.get("suggest") in _NOT_KEPT]
        if suggestion not in _NOT_KEPT and not passed_rows:
            continue
        refuted = any(name in _names(sentence) and any(other not in numbers.clues and is_evidence(other, numbers) for other in _names(sentence)) for sentence in sentences)
        if refuted:
            continue
        if suggestion in _NOT_KEPT:
            how = "等记录" if suggestion == "needs_data" else ("按假设" if conclusion.get("assumes") or conclusion.get("unregistered") else "没有执行过的回执")
            what = f"这一题{how}定成“{SUGGESTIONS[suggestion]}”"
        else:
            what = f"这一题把 {'、'.join(passed_rows[:4])} 写成了正常、记录问题、分不出或不保留"
        found.append(f"线索 {said} 已经把几种解释分开了：{clue['told_apart']}。{what}：要么用执行过的回执或已核实的问卷说明它为什么不成立，和〔{name}〕写在同一句；要么按它改结论")
    return found


def sent_back(issues: list[str], capped: set[str]) -> list[str]:
    """What the check found in a finding that goes back to the model; the rest goes only along to the writer.

    What the program caps (a state, a confidence: ``capped``, from
    ``cap_issues``) or counts (facts in one question) by itself costs no
    round of its own.
    """

    return [problem for problem in issues if problem not in capped and PACKED not in problem]


def settle_asks(report: dict[str, Any], numbers: Numbers, max_asks: int) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """The site questions that stay, in the writer's order, and the ones taken into the register with why.

    Only what the program can settle takes one away (nothing looked up,
    answers that change nothing, nothing decided meanwhile, beyond the
    limit); the inputs close to it that it does not name stand beside it.
    The limit counts facts, not lines: several packed into one line are several.
    """

    inputs = Inputs(numbers)
    conclusions = {section["id"]: section["conclusion"] for section in report["sections"]}
    kept: list[dict[str, Any]] = []
    merged: list[dict[str, Any]] = []
    for ask in report["asks"]:
        ask = {**ask, "not_looked": not_looked_at(ask, numbers, inputs)}
        problems = ask_issues(ask, numbers, inputs, conclusions, drafting=False)
        facts = facts_asked(ask["question"])
        if problems:
            merged.append({**ask, "merged_because": "没过程序核对：" + "；".join(problems)})
        elif sum(facts_asked(entry["question"]) for entry in kept) + facts > max_asks:
            merged.append({**ask, "merged_because": f"现场问题按件数最多 {max_asks} 件，这条（{facts} 件）排在后面"})
        else:
            kept.append(ask)
    return kept, merged


def not_asked(findings: list[dict[str, Any]], asked: list[dict[str, Any]], max_asks: int) -> list[dict[str, Any]]:
    """What the investigations wanted to ask and the text does not: listed for checking, so that the limit loses nothing.

    Without those the program's check sent back; a question of the text counts
    for every section it names.
    """

    found = []
    for finding in findings:
        wanted = [ask for ask in finding["asks"] if not any(problem.startswith(f"{ask['id']}：") and PACKED not in problem for problem in finding.get("open", []))]
        there = sum(facts_asked(ask["question"]) for ask in asked if finding["question"] in ask["questions"])
        total = sum(facts_asked(ask["question"]) for ask in wanted)
        if there < total:
            why = f"调查时这一题想问 {total} 件，整篇{f'只问了 {there} 件' if there else '没有问'}：现场问题按件数最多 {max_asks} 件，排在后面，答复之前照假设定"
            found += [{**ask, "id": f"{finding['question']}-{ask['id']}", "questions": [finding["question"]], "merged_because": why} for ask in wanted]
    return found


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



# The first step of each section ------------------------------------------------
# The model says which site question an action waits for; the program checks the
# numbers, sorts the sections and orders them.  An audit lists what can be done
# now (no-cost, reversible: ASHRAE level 2) apart from what waits for one more
# fact (level 3); what is worth waiting for is the value of that fact.

STEPS = {"now": "现在就动手", "wait": "等确认一个事实再动手", "none": "没写现场要做的"}


def wait_issues(action: dict[str, Any], asks: set[str]) -> list[str]:
    """A site question an action says it waits for that is not among the questions."""

    return [f"waits 写的 {name} 不是现场问题里的编号：第一步要等的问题写进 asks，不用等就空着" for name in action.get("waits") or [] if name not in asks]


def first_step(section_id: str, report: dict[str, Any]) -> dict[str, Any]:
    """What a section's first step waits on: an action no answer holds up, else the site questions its actions wait for (without actions, the ones asked for it)."""

    def named(entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
        return sorted((entry for entry in entries if section_id in entry["questions"]), key=lambda entry: entry["questions"].index(section_id))

    actions = named(report["actions"])
    free = [entry["id"] for entry in actions if not entry.get("waits")]
    if free:
        return {"step": "now", "actions": free, "waits": []}
    waits = list(dict.fromkeys(name for entry in actions for name in entry.get("waits") or [])) or [entry["id"] for entry in named(report["asks"])]
    return {"step": "wait" if waits else "none", "actions": [entry["id"] for entry in actions], "waits": waits}


def step_text(section_id: str, report: dict[str, Any]) -> str:
    """The step in words, with the actions that can start or the questions waited for."""

    step = first_step(section_id, report)
    asked = {entry["id"] for entry in report["asks"]}
    if step["step"] == "now":
        return f"{STEPS['now']}（{'、'.join(step['actions'])}）"
    if step["step"] == "wait":
        return f"{STEPS['wait']}（等 {'、'.join(name if name in asked else name + ' 没进现场问题' for name in step['waits'])}）"
    return STEPS["none"]


def main_kwh(section: dict[str, Any], numbers: Numbers, chosen: dict[str, dict[str, Any]] | None = None) -> float:
    """The largest main amount of a section in kWh at the reference taken (the writer's, or the person's); amounts of different meters are not added.

    A row of money only (energy at a dearer hour, none above a reference) has no amount of energy to weigh.
    """

    best = 0.0
    for entry in section["rows"]:
        row = numbers.rows.get(entry["row"])
        if row is None or entry["use"] != "carrier" or (row.get("money") is not None and not row["energy_total"]):
            continue
        if chosen is not None and chosen[entry["row"]]["decision"] == "drop":
            continue
        label = (chosen[entry["row"]]["level"] if chosen is not None else entry.get("level")) or row["default"]
        levels = {item["label"]: item["kwh"] for item in row["levels"]}
        best = max(best, float(levels.get(label, levels[row["default"]])))
    return best


def step_order(sections: list[dict[str, Any]], report: dict[str, Any], numbers: Numbers, decisions: dict[str, dict[str, Any]] | None = None, chosen: dict[str, dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    """Sections in the order a person takes them up.

    Kept ones that can start now, kept ones that wait for a fact, kept ones
    with nothing to do on site, then those that need data, then those not
    kept; within each the largest main amount first, ties in the writer's order.
    Kept is the person's word where there is one, else the model's suggestion.
    """

    def key(section: dict[str, Any]) -> tuple[int, float]:
        word = decisions[section["id"]]["decision"] if decisions is not None else (section.get("conclusion") or {}).get("suggestion")
        rank = list(STEPS).index(first_step(section["id"], report)["step"]) if word == "keep" else {"needs_data": 3, "drop": 4}.get(word or "", 5)
        return rank, -main_kwh(section, numbers, chosen)

    return sorted(sections, key=key)

__all__ = [
    "STEPS",
    "Inputs",
    "action_issues",
    "amount_value",
    "answer_text",
    "ask_issues",
    "cap_issues",
    "carrier_issues",
    "check_text",
    "cited_by",
    "clue_issues",
    "columns_read",
    "conclusion_issues",
    "evidence_check",
    "facts_asked",
    "finding_issues",
    "first_step",
    "is_evidence",
    "is_open",
    "main_kwh",
    "not_asked",
    "not_looked_at",
    "open_explanations",
    "restates_the_row",
    "row_short",
    "row_suggestion",
    "sent_back",
    "settle_asks",
    "state_text",
    "step_order",
    "step_text",
    "turning",
    "wait_issues",
]
