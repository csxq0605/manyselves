"""Write a whole diagnosis by business question instead of one card per event.

The steps, and why each is there:

1. The base (``diagnosis_base``): what the program computed, read once; every
   later request forks from that reading.  Then the register of assumptions
   (``diagnosis_assume``): what is taken as given where a fact is missing,
   each with its basis, so that a missing fact does not stop a conclusion.
2. The plan: the differences are put into business questions.  A question is
   what somebody decides; several meters and several views of one kWh may sit
   in one (KB 4.7.1), and nothing may be dropped silently (business rules
   B08, B27).
3. One investigation per question, with the read-only tools under a quota: a
   preferred conclusion always, and the program sends back once what can be
   answered from the inputs (``diagnosis_ground``).
4. One writer for the whole text (EveryMe 0.6, one call over a locked pack).
   ``direct`` skips 2 and 3, so the two can be compared.
5. The program checks what it can read back (handles, numbers, coverage, one
   carrier per kWh); a reader who did not see the reasoning checks only the
   statements that change a decision (EveryMe 0.6 review: investigator and
   reviewer apart).  The writer fixes both in one round; what is left is
   printed beside the sentence, never removed.

The model gives a preferred conclusion and a suggested amount for every
question; a person decides what is kept (``diagnosis_choice``), and the
formal report is assembled only after that (``diagnosis_formal``).  The text
here is a draft with a KB 6.3 wording state per section, and its amounts are
candidate deviations (KB 8.7, 待验证).
"""

from __future__ import annotations

import re
import shutil
from collections import defaultdict
from datetime import date
from pathlib import Path
from typing import Any

import numpy as np

from .diagnosis_assume import load_register, numbers_of, sent_register
from .diagnosis_base import CITE, HANDLE, UNIT, HandleError, Numbers, as_table, load_base, matches
from .diagnosis_forms import (
    CLAIMS,
    CONFIDENCE,
    SUGGESTIONS,
    Action,
    Ask,
    DiagnosisPatch,
    DiagnosisPlan,
    DiagnosisReport,
    DiagnosisReview,
    Finding,
    FindingPatch,
    WorkPlan,
    WorkQuestion,
    WorkRevision,
)
from .diagnosis_first import first_page_claims, first_page_items, reread
from .diagnosis_ground import Inputs, action_issues, ask_issues, carrier_issues, check_text, conclusion_issues, evidence_check, facts_asked, finding_issues, not_asked, settle_asks, state_text, worth_a_round
from .items import save_item_records
from .ledger import ROUNDS_FILE, save_spec_records
from .preparation import ROLES
from .store import DATA_DIR, FROZEN_INPUTS, RunDataError, SiteData, read_json, run_dir, write_json

BRIEFS = "analysis/briefs"
PLAN_FILE = "analysis/diagnosis-plan.json"
FINDINGS_FILE = "analysis/diagnosis-findings.json"
DRAFT_FILE = "analysis/diagnosis-draft.json"
FINAL_FILE = "analysis/diagnosis-final.json"
OPTIONS_FILE = "analysis/diagnosis-options.json"
ASK_TOOL_CALLS = 8  # read-only calls one question may make (EveryMe 0.6: four per case, the last its verdict; a question spans several rows, and the source columns are read with the same calls)
REVISE_TOOL_CALLS = 4  # more, when the program sends a finding back: what the inputs can answer is looked up, not asked
REVIEW_TOOL_CALLS = 10
REVIEW_KEY = "ask-review"
# Trial M (2026-12-01): the planner shares out P's calls (eight a question on average) and says which question waits for which.
UPSTREAM = "analysis/upstream"
WORK_CALLS = (2, 16)  # what one question may be given
WORK_DEPTH = 3  # questions in one chain, so waves, at most: every link waits for the one before
WRITE_KEY = "WRITE"
# What the program computed before any model proposed or judged anything; the model's items, cards and looks stay behind.
LEFT_BEHIND = {"register.json", "运行记录.xlsx", "选择表.xlsx", "证据卡.html", "分析偏好.xlsx"}
ANALYSIS_KEPT = {"lenses.json", "lenses.npz"}


def copy_source(workspace: Path, source_run_id: str, run_id: str) -> None:
    """Bring a finished run's inputs and program results into this run, without anything a model proposed or judged."""

    source, target = run_dir(workspace, source_run_id), run_dir(workspace, run_id)
    if not (source / DATA_DIR / "analysis" / "lenses.json").is_file():
        raise RunDataError(f"run {source_run_id} has no computed differences")
    if not (target / FROZEN_INPUTS).is_dir():
        shutil.copytree(source / FROZEN_INPUTS, target / FROZEN_INPUTS)
    if (target / DATA_DIR).is_dir():
        return
    staging = target / f"{DATA_DIR}.partial"
    if staging.exists():
        shutil.rmtree(staging)

    def skip(folder: str, names: list[str]) -> set[str]:
        if Path(folder).name == "analysis":
            return {name for name in names if name not in ANALYSIS_KEPT}
        return {name for name in names if name in LEFT_BEHIND}

    shutil.copytree(source / DATA_DIR, staging, ignore=skip)
    staging.rename(target / DATA_DIR)
    site = SiteData(workspace, run_id)
    save_spec_records(site, [])
    save_item_records(site, [], [])
    write_json(site.path(f"analysis/{ROUNDS_FILE}"), {"rounds": []})


def max_asks_of(site: SiteData) -> int:
    """How many facts the whole text may ask the site for, as the run was asked."""

    path = site.path(OPTIONS_FILE)
    return int(read_json(path)["max_asks"]) if path.is_file() else 6


def _brief(site: SiteData, key: str, limit: int) -> None:
    """The note the read-only tools look up: the key exists and how many calls it may make."""

    write_json(site.path(f"{BRIEFS}/{key}.json"), {"key": key, "run_id": site.run_id, "tool_quota": {"limit": limit}})


# 2 The questions -------------------------------------------------------------------


def plan_step(workspace: Path, run_id: str, plan: dict[str, Any]) -> dict[str, Any]:
    """Keep each difference in the first question that names it, list the ones nobody placed, and open the tools per question."""

    site = SiteData(workspace, run_id)
    base = load_base(site)
    rows = [entry["id"] for entry in base["differences"]]
    parsed = DiagnosisPlan.model_validate(plan)
    placed: dict[str, str] = {}
    problems: list[str] = []
    questions = []
    for question in parsed.questions:
        own = []
        for row in dict.fromkeys(question.rows):
            if row not in rows:
                problems.append(f"{question.id}：没有这条差额 {row}")
            elif row in placed:
                problems.append(f"{question.id}：{row} 已经归到 {placed[row]}")
            else:
                placed[row] = question.id
                own.append(row)
        key = f"ask-{question.id}"
        _brief(site, key, ASK_TOOL_CALLS)
        questions.append({"key": key, "run_id": run_id, "question": {**question.model_dump(mode="json"), "rows": own}, "tool_calls": ASK_TOOL_CALLS})
    left = {row for entry in parsed.leftovers for row in entry.rows}
    unplaced = [row for row in rows if row not in placed and row not in left]
    result = {"run_id": run_id, "questions": questions, "unplaced": unplaced, "leftovers": [entry.model_dump(mode="json") for entry in parsed.leftovers], "problems": problems, "note": parsed.note}
    write_json(site.path(PLAN_FILE), result)
    return result


def work_budget() -> dict[str, int]:
    """What the work planner is told it may share out (and the program checks)."""

    return {"average": ASK_TOOL_CALLS, "calls_min": WORK_CALLS[0], "calls_max": WORK_CALLS[1], "depth": WORK_DEPTH}


def _number(name: str) -> int:
    return int(re.sub(r"\D", "", name) or 0)


def _settle_work(
    questions: list[WorkQuestion], rows: list[str], fixed: dict[str, str], done: set[str], pool: int, depth: int
) -> tuple[list[dict[str, Any]], list[str], dict[str, str]]:
    """The questions as they can run: ids unique, each row once, dependencies known and acyclic and not too deep, calls in range and within the pool.

    Returns the questions (own rows, kept dependencies, calls), what had to be
    changed (each a sentence the planner can act on), and where each row went.
    Rows of questions already done (``fixed``) stay where they are.
    """

    notes: list[str] = []
    taken = set(done)
    free = max([_number(name) for name in [*done, *(question.id for question in questions)]] or [0]) + 1
    named: list[tuple[str, WorkQuestion]] = []
    for question in questions:
        name = question.id
        if name in taken:
            name, free = f"Q{free}", free + 1
            notes.append(f"{question.id} 这个编号已经有了，这一题改成 {name}")
        taken.add(name)
        named.append((name, question))
    known = {name for name, _question in named} | done
    placed = dict(fixed)
    settled: dict[str, dict[str, Any]] = {}
    for name, question in named:
        own = []
        for row in dict.fromkeys(question.rows):
            if row not in rows:
                notes.append(f"{name}：没有这条差额 {row}")
            elif row in placed:
                notes.append(f"{name}：{row} 已经归到 {placed[row]}")
            else:
                placed[row] = name
                own.append(row)
        needs = []
        for other in dict.fromkeys(question.depends_on):
            if other == name:
                notes.append(f"{name}：不能依赖自己")
            elif other not in known:
                notes.append(f"{name}：依赖的 {other} 不存在")
            else:
                needs.append(other)
        settled[name] = {**question.model_dump(mode="json"), "id": name, "rows": own, "depends_on": needs}
    # A dependency that closes a loop is not kept (the first ones written stay).
    edges: dict[str, list[str]] = {name: [] for name in settled}

    def reaches(start: str, goal: str) -> bool:
        seen, stack = set(), [start]
        while stack:
            current = stack.pop()
            if current == goal:
                return True
            if current in seen or current not in edges:
                continue
            seen.add(current)
            stack.extend(edges[current])
        return False

    for name, entry in settled.items():
        for other in entry["depends_on"]:
            if other in settled and reaches(other, name):
                notes.append(f"{name} 依赖 {other}，而 {other} 又（间接）依赖 {name}：成环")
            else:
                edges[name].append(other)
    # Waves: a question runs one wave after the last of the questions it waits for.
    level: dict[str, int] = {}
    remaining = dict(edges)
    while remaining:
        ready = [name for name, needs in remaining.items() if all(other in level or other not in settled for other in needs)] or list(remaining)[:1]
        for name in ready:
            kept = []
            for other in remaining.pop(name):
                if other in settled and level.get(other, depth) + 1 > depth:
                    notes.append(f"{name} 依赖 {other} 会排到第 {level[other] + 1} 批，最多 {depth} 批")
                else:
                    kept.append(other)
            edges[name] = kept
            level[name] = 1 + max([level.get(other, 0) for other in kept if other in settled] or [0])
    for name, entry in settled.items():
        entry["depends_on"] = edges[name]
    # Calls: each in range, together within the pool.
    low, high = WORK_CALLS
    for name, entry in settled.items():
        if entry.get("calls") is None:
            notes.append(f"{name}：没写 calls")
            entry["calls"] = ASK_TOOL_CALLS
        elif not low <= entry["calls"] <= high:
            notes.append(f"{name}：calls {entry['calls']} 不在 {low} 到 {high} 之间")
            entry["calls"] = min(high, max(low, entry["calls"]))
    total = sum(entry["calls"] for entry in settled.values())
    if total > pool:
        notes.append(f"calls 合计 {total}，超过总额度 {pool}")
        fitted = [max(low, int(entry["calls"] * pool / total)) for entry in settled.values()]
        while sum(fitted) > pool and any(value > low for value in fitted):
            largest = max(range(len(fitted)), key=lambda index: fitted[index])
            fitted[largest] -= 1
        for entry, value in zip(settled.values(), fitted, strict=True):
            entry["calls"] = value
    return list(settled.values()), notes, placed


def _question_item(site: SiteData, entry: dict[str, Any]) -> dict[str, Any]:
    key = f"ask-{entry['id']}"
    _brief(site, key, entry["calls"])
    return {"key": key, "run_id": site.run_id, "question": entry, "tool_calls": entry["calls"]}


def work_plan_step(workspace: Path, run_id: str, plan: dict[str, Any], final: bool) -> dict[str, Any]:
    """Check a work plan; the first time what cannot run goes back once, the second time the program settles it by the same rules."""

    site = SiteData(workspace, run_id)
    rows = [entry["id"] for entry in load_base(site)["differences"]]
    parsed = WorkPlan.model_validate(plan)
    pool = ASK_TOOL_CALLS * len(parsed.questions)
    settled, notes, placed = _settle_work(parsed.questions, rows, {}, set(), pool, WORK_DEPTH)
    left = {row for entry in parsed.leftovers for row in entry.rows}
    unplaced = [row for row in rows if row not in placed and row not in left]
    if unplaced:
        notes.append(f"这些差额既不在问题里也不在 leftovers：{'、'.join(unplaced)}")
    if notes and not final:
        return {"run_id": run_id, "repair": {"key": "diagnosis-work-repair", "kind": "diagnosis-work-repair", "problems": notes, "budget": {**work_budget(), "pool": pool}}, "questions": []}
    questions = [_question_item(site, entry) for entry in settled]
    result = {
        "run_id": run_id,
        "mode": "work",
        "pool": pool,
        "questions": questions,
        "unplaced": unplaced,
        "leftovers": [entry.model_dump(mode="json") for entry in parsed.leftovers],
        "problems": notes,
        "settled_by_program": bool(notes),
        "repaired": final,
        "note": parsed.note,
        "waves": [],
        "repair": None,
    }
    write_json(site.path(PLAN_FILE), result)
    return result


def _spent(plan: dict[str, Any], findings: dict[str, Any], errors: dict[str, Any]) -> int:
    """Calls of the pool the finished questions used: what each made, at most what it was given (a revision round is on top, as in P)."""

    given = {entry["key"]: entry["tool_calls"] for entry in plan["questions"]}
    spent = 0
    for key in [*findings, *errors]:
        made = sum(1 for entry in (findings.get(key) or {}).get("receipts", {}).values() if entry.get("state") != "not_run") if key in findings else given.get(key, 0)
        spent += min(made, given.get(key, made))
    return spent


def _done_summary(entry: dict[str, Any]) -> dict[str, Any]:
    """A finished question as the planner rereads it: what it answered and on what, not its working."""

    finding = entry["finding"]
    conclusion = finding.get("conclusion") or {}
    kept = {key: conclusion.get(key) for key in ("text", "mechanism", "suggestion", "confidence", "overturned_by") if conclusion.get(key)}
    return {
        "question": finding.get("question"),
        "answer": finding.get("answer", ""),
        "state": finding.get("state"),
        "conclusion": kept,
        "asks": [ask.get("question", "") for ask in finding.get("asks") or []],
        "open": finding.get("open", []),
    }


UPSTREAM_NOTE = (
    "upstream 是这一题等的那几题已经查到的：它们的发现和回执。回执编号写作 Qx-Ry，可以像自己的回执一样引用，不用再取一遍同样的数；"
    "自己取的仍是 R1、R2…。上游的结论是它们在各自假设下的首选，不是已证实的事实：用之前看它的 state、confidence 和 overturned_by。"
)


def wave_step(workspace: Path, run_id: str, findings: dict[str, Any], errors: dict[str, Any]) -> dict[str, Any]:
    """The next wave: the questions whose questions are done, with what those found; once, after the first wave, the planner may revise."""

    site = SiteData(workspace, run_id)
    plan = read_json(site.path(PLAN_FILE))
    done = set(findings) | set(errors)
    pending = [entry for entry in plan["questions"] if entry["key"] not in done]
    left = plan["pool"] - _spent(plan, findings, errors)
    if done and "revision" not in plan and (pending or left >= WORK_CALLS[0]):
        finished = [entry for entry in plan["questions"] if entry["key"] in done]
        taken = [entry["question"]["id"] for entry in plan["questions"]]
        request = {
            "key": "diagnosis-work-revise",
            "kind": "diagnosis-work-revise",
            "done": [_done_summary(findings[entry["key"]]) if entry["key"] in findings else {"question": entry["question"]["id"], "failed": str(errors[entry["key"]])[:300]} for entry in finished],
            "pending": [entry["question"] for entry in pending],
            "leftovers": plan["leftovers"],
            "unplaced": plan["unplaced"],
            "budget": {**work_budget(), "left": left, "depth": max(1, WORK_DEPTH - len(plan["waves"]))},
            "free_ids": f"Q{max(_number(name) for name in taken) + 1}",
        }
        return {"run_id": run_id, "next": "revise", "request": request, "questions": []}
    if not pending:
        return {"run_id": run_id, "next": "done", "questions": []}
    finished_ids = {entry["question"]["id"] for entry in plan["questions"] if entry["key"] in done}
    ready = [entry for entry in pending if all(other in finished_ids for other in entry["question"].get("depends_on", []))]
    if not ready:  # the settled plan has no loops; this only guards a plan file changed by hand
        ready = pending
    by_id = {entry["question"]["id"]: entry["key"] for entry in plan["questions"]}
    items = []
    for entry in ready:
        item = dict(entry)
        needs = entry["question"].get("depends_on", [])
        if needs:
            upstream, receipts = [], {}
            for other in needs:
                key = by_id[other]
                if key in findings:
                    own = findings[key].get("receipts") or {}
                    receipts.update(own)
                    upstream.append({"question": other, "finding": findings[key]["finding"], "receipts": {name: compact_receipt(value) for name, value in own.items()}})
                else:
                    upstream.append({"question": other, "failed": str(errors.get(key, ""))[:300]})
            write_json(site.path(f"{UPSTREAM}/{entry['key']}.json"), {"key": entry["key"], "receipts": receipts})
            item["upstream"] = upstream
            item["upstream_note"] = UPSTREAM_NOTE
        items.append(item)
    keys = [entry["key"] for entry in ready]
    if keys not in plan["waves"]:
        plan["waves"].append(keys)
        write_json(site.path(PLAN_FILE), plan)
    return {"run_id": run_id, "next": "run", "questions": items, "wave": plan["waves"].index(keys) + 1}


def revise_step(workspace: Path, run_id: str, revision: dict[str, Any] | None, findings: dict[str, Any], errors: dict[str, Any]) -> dict[str, Any]:
    """Apply the one revision: the questions not started, rewritten or added to, within what is left of the pool; the questions done stay as they are."""

    site = SiteData(workspace, run_id)
    plan = read_json(site.path(PLAN_FILE))
    if "revision" in plan:
        return {"run_id": run_id, "revision": plan["revision"]}
    done = set(findings) | set(errors)
    finished = [entry for entry in plan["questions"] if entry["key"] in done]
    pending = [entry for entry in plan["questions"] if entry["key"] not in done]
    if revision is None:
        plan["revision"] = {"applied": False, "why": "没交回修订，照原计划"}
        write_json(site.path(PLAN_FILE), plan)
        return {"run_id": run_id, "revision": plan["revision"]}
    parsed = WorkRevision.model_validate(revision)
    rows = [entry["id"] for entry in load_base(site)["differences"]]
    fixed = {row: entry["question"]["id"] for entry in finished for row in entry["question"]["rows"]}
    done_ids = {entry["question"]["id"] for entry in finished}
    left = plan["pool"] - _spent(plan, findings, errors)
    depth = max(1, WORK_DEPTH - len(plan["waves"]))
    asked = list(parsed.pending)
    before = {entry["question"]["id"] for entry in pending}
    cut: list[str] = []
    while True:
        settled, notes, placed = _settle_work(asked, rows, fixed, done_ids, left, depth)
        if sum(entry["calls"] for entry in settled) <= left or not asked:
            break
        # Not even the fewest calls fit: the last question written goes (a new one first, never one that was planned before).
        added = [index for index, question in enumerate(asked) if question.id not in before]
        cut.append(f"{asked.pop(added[-1] if added else len(asked) - 1).id}：额度不够，没有查")
    notes = [*notes, *cut]
    old = {entry["question"]["id"]: entry["question"] for entry in pending}
    new = {entry["id"]: entry for entry in settled}
    changed = sorted((name for name in new if old.get(name) != new[name]), key=_number)
    dropped_ids = sorted((name for name in old if name not in new), key=_number)
    leftovers = [*plan["leftovers"], *(entry.model_dump(mode="json") for entry in parsed.leftovers)]
    leftovers = [{**entry, "rows": [row for row in entry["rows"] if row not in placed]} for entry in leftovers]
    leftovers = [entry for entry in leftovers if entry["rows"]]
    left_rows = {row for entry in leftovers for row in entry["rows"]}
    plan["questions"] = [*finished, *(_question_item(site, entry) for entry in settled)]
    plan["leftovers"] = leftovers
    plan["unplaced"] = [row for row in rows if row not in placed and row not in left_rows]
    plan["revision"] = {"applied": True, "note": parsed.note, "changed": changed, "dropped": dropped_ids, "problems": notes, "left": left}
    write_json(site.path(PLAN_FILE), plan)
    return {"run_id": run_id, "revision": plan["revision"]}


def _upstream_receipts(site: SiteData, key: str) -> dict[str, dict[str, Any]]:
    """The receipts of the questions this one waited for (Q1-R2 …), which it may cite as its own (trial M; none in P)."""

    path = site.path(f"{UPSTREAM}/{key}.json")
    return dict(read_json(path).get("receipts") or {}) if path.is_file() else {}


def _allotted(site: SiteData, key: str) -> int:
    path = site.path(PLAN_FILE)
    if path.is_file():
        for entry in read_json(path).get("questions") or []:
            if entry.get("key") == key:
                return int(entry.get("tool_calls", ASK_TOOL_CALLS))
    return ASK_TOOL_CALLS


# 3 The findings ---------------------------------------------------------------------


def _renamed(text: str, prefix: str) -> str:
    """Receipt numbers count within one question; in the whole text they carry the question (R2 → Q1-R2)."""

    return CITE.sub(lambda found: "〔" + "、".join(f"{prefix}-{token}" if re.fullmatch(r"R\d+", token) else token for token in _tokens(found.group(1))) + "〕", text)


def _with_reader_receipts(value: Any, names: set[str]) -> Any:
    """The reader's own receipts (R1, counted within the review) as V-R1, wherever the reader wrote them."""

    if isinstance(value, str):
        return re.sub(r"(?<![A-Za-z0-9\-])R(\d{1,2})(?!\d)", lambda found: f"V-R{found.group(1)}" if f"V-R{found.group(1)}" in names else found.group(0), value)
    if isinstance(value, dict):
        return {key: item if key in ("id", "quote") else _with_reader_receipts(item, names) for key, item in value.items()}
    if isinstance(value, list):
        return [_with_reader_receipts(item, names) for item in value]
    return value


def _tokens(text: str) -> list[str]:
    return [token for token in re.split(r"[、,，;；\s]+", text.strip()) if token]


def compact_receipt(entry: dict[str, Any]) -> dict[str, Any]:
    """A receipt as the writer and the reviewer read it: what was asked, what came back, without the raw-record trace."""

    kept = {key: entry[key] for key in ("tool", "request", "state_label", "why", "result_label", "measured", "total_kwh", "unit") if entry.get(key) not in (None, "")}
    request = dict(kept.get("request") or {})
    for key in ("run_id", "key"):
        request.pop(key, None)
    kept["request"] = request
    rows = entry.get("rows")
    if rows and "t" in rows[0]:
        kept["rows"] = [[_with_weekday(row["t"]), row["kwh"], row["hours_with_data"]] for row in rows if row.get("hours_selected", 1) > 0]
        kept["rows_are"] = ["时间", "kWh", "有数据的小时"]
    elif rows:
        kept["rows"] = as_table(rows)
    return kept


def _with_weekday(stamp: str) -> str:
    """2026-08-30 02:00 → 2026-08-30(日) 02:00: a writer names the weekday, and should not have to work it out."""

    try:
        day = date.fromisoformat(stamp[:10])
    except ValueError:
        return stamp
    return f"{stamp[:10]}({'一二三四五六日'[day.weekday()]}){stamp[10:]}"


def _own_receipts(receipts: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    return {entry["receipt"]: entry for entry in receipts}


def finding_check_step(workspace: Path, run_id: str, key: str, finding: dict[str, Any], receipts: list[dict[str, Any]]) -> dict[str, Any]:
    """The program's check of a finding; what it finds goes back once, into the same conversation, with a few more calls."""

    site = SiteData(workspace, run_id)
    parsed = Finding.model_validate(finding).model_dump(mode="json")
    numbers = numbers_of(site, {**_upstream_receipts(site, key), **_own_receipts(receipts)})
    issues = finding_issues(parsed, numbers)
    requests = []
    if worth_a_round(parsed, issues, numbers):
        limit = _allotted(site, key) + REVISE_TOOL_CALLS
        _brief(site, key, limit)
        used = sum(1 for entry in receipts if entry.get("state") != "not_run")
        requests = [{"key": key, "run_id": run_id, "issues": issues, "tool_calls": max(0, limit - used)}]
    return {"key": key, "ok": not issues, "issues": issues, "requests": requests}


def patched_finding(finding: dict[str, Any], patch: dict[str, Any] | None) -> dict[str, Any]:
    """The finding with what the revision handed in."""

    value = Finding.model_validate(finding).model_dump(mode="json")
    if not patch:
        return value
    change = FindingPatch.model_validate(patch).model_dump(mode="json")
    for field in ("state", "conclusion", "asks", "actions"):
        if change[field] is not None:
            value[field] = change[field]
    for field in ("answer", "evidence", "against"):
        if change[field].strip():
            value[field] = change[field]
    new = {entry["row"]: entry for entry in change["rows"]}
    value["rows"] = [new.pop(entry["row"], entry) for entry in value["rows"]] + list(new.values())
    return value


_TEXTS = ("answer", "evidence", "against", "not_read", "text", "overturned_by", "mechanism", "explanation", "told_apart_by", "effect", "found", "then", "why", "do", "verify")
_IDS = ("cites", "meanwhile", "excluded_by")


def _under(value: Any, prefix: str) -> Any:
    """A finding's own receipt numbers (R2) as the whole text names them (Q1-R2), wherever the finding writes them."""

    if isinstance(value, list):
        return [_under(entry, prefix) for entry in value]
    if not isinstance(value, dict):
        return value
    found: dict[str, Any] = {}
    for key, entry in value.items():
        if key in _TEXTS and isinstance(entry, str):
            found[key] = _renamed(entry, prefix)
        elif key in _IDS and isinstance(entry, list):
            found[key] = [_named(token, prefix) for token in entry]
        elif key == "searched" and isinstance(entry, list):
            found[key] = [{**_under(item, prefix), "id": _named(item["id"], prefix)} for item in entry]
        else:
            found[key] = _under(entry, prefix)
    return found


def _named(token: str, prefix: str) -> str:
    return f"{prefix}-{token}" if re.fullmatch(r"R\d+", token) else token


def finding_step(workspace: Path, run_id: str, key: str, finding: dict[str, Any], patches: dict[str, Any], patch_errors: dict[str, Any], receipts: list[dict[str, Any]]) -> dict[str, Any]:
    """Keep one question's finding, revised, with its receipts under the question's own numbers and what the program still finds."""

    site = SiteData(workspace, run_id)
    name = key.removeprefix("ask-")
    value = patched_finding(finding, next(iter(patches.values()), None))
    left = finding_issues(value, numbers_of(site, {**_upstream_receipts(site, key), **_own_receipts(receipts)}))
    value = {**_under(value, name), "question": name}
    if left:
        value["open"] = left
    if patch_errors:
        value["revision_failed"] = str(next(iter(patch_errors.values())))[:300]
    return {"key": key, "finding": value, "receipts": {f"{name}-{entry['receipt']}": entry for entry in receipts}}


# 4 What the writer reads ---------------------------------------------------------------


def write_step(workspace: Path, run_id: str, plan: dict[str, Any] | None, findings: dict[str, Any], errors: dict[str, Any]) -> dict[str, Any]:
    """The writer's request: nothing more than the base (direct), or the questions with their findings."""

    site = SiteData(workspace, run_id)
    if plan is not None and site.path(PLAN_FILE).is_file():
        plan = read_json(site.path(PLAN_FILE))  # what the program kept, revised once in a work plan; the same file in P
    receipts: dict[str, dict[str, Any]] = {}
    listed = []
    for key in sorted(findings, key=lambda name: int(re.sub(r"\D", "", name) or 0)):
        entry = findings[key]
        receipts.update(entry.get("receipts") or {})
        listed.append({**entry["finding"], "receipts": {name: compact_receipt(item) for name, item in (entry.get("receipts") or {}).items()}})
    write_json(site.path(FINDINGS_FILE), {"findings": listed, "receipts": receipts, "errors": errors})
    for key in (WRITE_KEY, "ask-write"):
        _brief(site, key, 0)
    _brief(site, REVIEW_KEY, REVIEW_TOOL_CALLS)
    request: dict[str, Any] = {"key": WRITE_KEY, "run_id": run_id, "kind": "direct" if plan is None else "questions"}
    request["max_asks"] = max_asks_of(site)
    if plan is None:
        request["register"] = sent_register(load_register(site))  # with questions it is in the plan's request, in the conversation the writer forks from
    if plan is not None:
        # The plan itself is in the conversation the writer forks from; here what the program kept of it.
        request["questions"] = [{key: entry["question"][key] for key in ("id", "question", "rows")} for entry in plan["questions"]]
        request["unplaced"] = plan["unplaced"]
        request["leftovers"] = plan["leftovers"]
        request["findings"] = listed
        if errors:
            request["failed"] = {key: str(value)[:300] for key, value in errors.items()}
    return {"run_id": run_id, "request": request}


# 5 The checks ---------------------------------------------------------------------------

_UNIT = UNIT
_LOCKED = ("kWh", "千瓦时", "度电", "度", "万元", "元")
_YEARLY = re.compile(r"年化|每年|全年|一年(能|可|要|多)|年节")
_SAVING = re.compile(r"可节约|可以节约|可省|能省|节电量|节约量|可避免|可以避免|白白|浪费了")
_HEDGE = re.compile(r"不|未|没|待|若|如果|假如|能否|是否|多少|上限")
_SAME_OUTPUT = re.compile(r"产量[^。；\n]{0,14}(平稳|相同|同等|相当|不变|没变|没有变|稳定|接近|一样)|(同等|相同|一样|差不多)的?产量")
_PROCESS = re.compile(r"说明包|取数工具|检验工具|工具不可用|没有工具|调用工具|工具额度|写作阶段|提示词|句柄")
_DATE = r"(?:(?P<year>\d{4})[-年/.])?(?P<month>\d{1,2})[-月/](?P<day>\d{1,2})日?"
_DATE_THEN_WEEKDAY = re.compile(r"(?<![\d.\-])" + _DATE + r"\s?[（(]?\s?(?:周|星期)(?P<weekday>[一二三四五六日天])(?!\s?[到至～~\-–—、和及或])")
_WEEKDAY_THEN_DATE = re.compile(r"(?<![到至～~\-–—、和及或])(?:周|星期)(?P<weekday>[一二三四五六日天])\s?[（(]?\s?" + _DATE + r"(?!\d)")
_EMPTY_ACTION = re.compile(r"^(加强|提高|强化|优化)(管理|意识|排产|巡检|培训)[。；]?$")


def _paragraphs(text: str) -> list[str]:
    return [line.strip() for line in re.split(r"\n+", text) if line.strip()]


def _sentences(text: str) -> list[str]:
    return [part for part in re.split(r"(?<=[。；！？])", text) if part.strip()]


def cites_of(text: str) -> list[str]:
    return [token for group in CITE.findall(text) for token in _tokens(group)]


def rows_of_handles(text: str, numbers: Numbers) -> list[str]:
    rows = []
    for handle in HANDLE.findall(text):
        try:
            rows += numbers.read(handle)["rows"]
        except HandleError:
            continue
    return rows


def wrong_weekdays(text: str, first_day: str, last_day: str) -> list[str]:
    """Dates of the period written with a weekday that is not theirs."""

    first, last = date.fromisoformat(first_day), date.fromisoformat(last_day)
    found = []
    for pattern in (_DATE_THEN_WEEKDAY, _WEEKDAY_THEN_DATE):
        for match in pattern.finditer(text):
            years = [int(match["year"])] if match["year"] else range(first.year, last.year + 1)
            for year in years:
                try:
                    day = date(year, int(match["month"]), int(match["day"]))
                except ValueError:
                    continue
                if first <= day <= last and "一二三四五六日".index(match["weekday"].replace("天", "日")) != day.weekday():
                    found.append(f"“{match.group(0).strip()}”：{day.isoformat()} 是周{'一二三四五六日'[day.weekday()]}")
    return found


def _parts(report: dict[str, Any]) -> list[tuple[str, str]]:
    return [("headline", report["headline"]), *[(section["id"], section["body"]) for section in report["sections"]], ("limits", report["limits"])]


def conclusion_text(conclusion: dict[str, Any] | None) -> str:
    """A preferred conclusion as a paragraph, with what it rests on cited at its end."""

    if not conclusion:
        return ""
    said = cites_of(conclusion["text"])
    cited = "、".join(name for name in dict.fromkeys([*conclusion["cites"], *conclusion["assumes"]]) if name not in said)
    return conclusion["text"].strip() + (f"〔{cited}〕" if cited else "")


def _conclusions(report: dict[str, Any]) -> list[tuple[str, str]]:
    """The conclusions' own sentences: read back like the text."""

    found = []
    for section in report["sections"]:
        value = section.get("conclusion")
        if not value:
            continue
        cited = "、".join(dict.fromkeys([*value["cites"], *value["assumes"]]))
        rest = [value["mechanism"], value["against"], value["overturned_by"], *(entry["explanation"] for entry in value["alternatives"])]
        found += [(section["id"], f"{text}〔{cited}〕" if cited else text) for text in (value["text"], *rest) if text.strip()]
    return found


def check_report(report: dict[str, Any], numbers: Numbers, max_asks: int = 6) -> tuple[list[dict[str, str]], list[dict[str, str]]]:
    """What the program can read back: issues the writer must fix, hints a reader should look at."""

    issues: list[dict[str, str]] = []
    hints: list[dict[str, str]] = []

    def issue(where: str, problem: str) -> None:
        issues.append({"key": where, "problem": problem})

    def hint(where: str, problem: str) -> None:
        hints.append({"key": where, "problem": problem})

    for where, text in [*_parts(report), *_conclusions(report)]:
        for handle in HANDLE.findall(text):
            try:
                numbers.read(handle)
            except HandleError as exc:
                issue(where, f"句柄 {{{{{handle}}}}} 读不出来：{exc}")
        unknown = sorted({token for token in cites_of(text) if token not in numbers.entries})
        if unknown:
            issue(where, f"引用的编号没有：{'、'.join(unknown[:8])}")
        for problem in wrong_weekdays(text, numbers.base["period"]["first_day"], numbers.base["period"]["last_day"]):
            issue(where, problem)
        process = sorted(set(_PROCESS.findall(HANDLE.sub(" ", text))))
        if process:
            issue(where, f"正文里有过程话（{'、'.join(process)}）：写缺什么资料，不写怎么写出来的")
        for paragraph in _paragraphs(text):
            cited = [token for token in [*cites_of(paragraph), *rows_of_handles(paragraph, numbers)] if token in numbers.entries]
            pool: set[float] = set(numbers.pool("PERIOD"))
            for name in dict.fromkeys(cited):
                pool |= numbers.pool(name)
                meter = (numbers.rows.get(name) or {}).get("meter")
                if meter in numbers.meters:
                    pool |= numbers.pool(meter)
            plain = CITE.sub(" ", HANDLE.sub(" ", paragraph))
            for found in _UNIT.finditer(plain):
                if matches(found["number"], pool):
                    continue
                quoted = plain[max(0, found.start() - 14) : found.end() + 4].strip()
                if found["unit"] in _LOCKED:
                    issue(where, f"“…{quoted}…”里的 {found['number']} {found['unit']} 在这一段引用的编号里找不到：电量和金额用句柄写，或者引它的出处")
                else:
                    hint(where, f"“…{quoted}…”里的 {found['number']} {found['unit']} 在这一段引用的编号里找不到")
            for sentence in _sentences(paragraph):
                if _SAME_OUTPUT.search(sentence) and not any(token.startswith("PROD-") for token in cites_of(paragraph)):
                    issue(where, f"“{sentence.strip()[:60]}”说到产量的高低，要引登记的产量（PROD-机台）；电量不能代替产量")
                if _YEARLY.search(sentence) and (HANDLE.search(sentence) or _UNIT.search(sentence)):
                    issue(where, f"“{sentence.strip()[:60]}”把数据期的量说成一年的量：不年化")
                if _SAVING.search(sentence) and HANDLE.search(sentence) and not _HEDGE.search(sentence):
                    issue(where, f"“{sentence.strip()[:60]}”把候选差额说成能省的量：差额是和参照比的，多少可避免没有验证")
    # Every difference in one place, and one carrier for each kWh.
    uses: dict[str, list[tuple[str, dict[str, Any]]]] = defaultdict(list)
    for section in report["sections"]:
        for entry in section["rows"]:
            uses[entry["row"]].append((section["id"], entry))
    for entry in report["leftovers"]:
        for row in entry["rows"]:
            uses[row].append(("leftovers", {"row": row, "use": "leftover", "why": entry["why"], "level": ""}))
    unknown_rows = sorted(row for row in uses if row not in numbers.rows)
    if unknown_rows:
        issue("rows", f"rows 里没有这些差额：{'、'.join(unknown_rows[:10])}")
    missing = [row for row in numbers.rows if row not in uses]
    if missing:
        issue("rows", f"这些差额没有归到任何一节，也不在 leftovers：{'、'.join(missing)}")
    twice = {row: [where for where, _entry in places] for row, places in uses.items() if len(places) > 1}
    if twice:
        issue("rows", "这些差额写了两处，只留一处：" + "；".join(f"{row}（{'、'.join(where)}）" for row, where in list(twice.items())[:12]))
    for entry in report["leftovers"]:
        if entry["rows"] and not entry["why"].strip():
            issue("leftovers", f"{'、'.join(entry['rows'][:5])} 没写为什么不进任何一节")
    carriers = [(where, entry) for row, places in uses.items() for where, entry in places[:1] if entry["use"] == "carrier" and row in numbers.rows]
    bodies = {section["id"]: set(rows_of_handles(section["body"], numbers)) for section in report["sections"]}
    for where, entry in carriers:
        if where in bodies and entry["row"] not in bodies[where]:
            issue(where, f"{entry['row']} 写了 carrier，正文里却没有用它的句柄：正文论证的那个数和主数要是同一行，把主数写进正文，或者换成正文里用的那一行")
        level = entry.get("level") or ""
        row = numbers.rows[entry["row"]]
        if level and level not in [item["label"] for item in row["levels"]]:
            issue(where, f"{entry['row']} 没有“{level}”这一档，有 {'、'.join(item['label'] for item in row['levels'])}")
        elif any(item["label"] == level and item.get("favourable") for item in row["levels"]) and any(not item.get("favourable") for item in row["levels"]):
            hint(where, f"{entry['row']} 的主数取了对本表有利的参照“{level}”：它假设没高出它的都必要，正文要写为什么取它、换成别的档是多少")
    share = float(numbers.base["parameters"]["P13"])
    differences = numbers.ledger.difference_by_id
    for position, (first_where, first) in enumerate(carriers):
        for second_where, second in carriers[position + 1 :]:
            a, b = differences[first["row"]], differences[second["row"]]
            if a.meter != b.meter or not (a.in_union and b.in_union):
                continue
            shared = float(np.minimum(a.cells, b.cells).sum())
            if shared >= share * min(a.excess, b.excess):
                issue(first_where, f"{a.id}（{first_where}）和 {b.id}（{second_where}）都写了 carrier，默认参照下共用 {shared:,.0f} kWh：一份电只能有一个主数，另一个写 other_view 或 support，正文说清是同一份电")
    # Every section decided, every row with a suggestion, the questions and the actions earned.
    inputs = Inputs(numbers)
    conclusions = {section["id"]: section.get("conclusion") for section in report["sections"]}
    for section in report["sections"]:
        asked = any(section["id"] in ask["questions"] for ask in report["asks"])
        for problem in [*conclusion_issues(section, numbers, asked), *carrier_issues(section["rows"], section.get("conclusion"))]:
            issue(section["id"], problem)
        for entry in section["rows"]:
            if entry["use"] == "cannot_tell" and not entry.get("suggest"):
                issue(section["id"], f"{entry['row']} 写了分不出，也要写建议（suggest）：按现有证据和假设更该怎么定")
    for ask in report["asks"]:
        for problem in ask_issues(ask, numbers, inputs, conclusions):
            issue("asks", f"{ask['id']}：{problem}")
    facts = sum(facts_asked(ask["question"]) for ask in report["asks"])
    if facts > max_asks:
        issue("asks", f"现场问题按件数最多 {max_asks} 件，现在 {len(report['asks'])} 条问了 {facts} 件：只留会改变建议或主数、别处查不到的，别的去掉（写进 drop），让它按假设定")
    for action in report["actions"]:
        for problem in action_issues(action, numbers):
            issue("actions", f"{action['id']}：{problem}")
    # Claims, and what names a role or a section.
    for section in report["sections"]:
        body = re.sub(r"\s+", "", section["body"])
        for claim in section["claims"]:
            if re.sub(r"\s+", "", claim["quote"]) not in body:
                hint(section["id"], f"claims 里的“{claim['quote'][:40]}”不是正文里的原句")
    known = {section["id"] for section in report["sections"]}
    for field in ("asks", "actions"):
        seen: set[str] = set()
        for entry in report[field]:
            if entry["id"] in seen:
                issue(field, f"{entry['id']} 编号重了")
            seen.add(entry["id"])
            if entry["role"] and entry["role"] not in ROLES:
                issue(field, f"{entry['id']} 的 role 要从 {'、'.join(ROLES)} 里选")
    for entry in report["actions"]:
        if _EMPTY_ACTION.match(entry["do"].strip()):
            issue("actions", f"{entry['id']}“{entry['do']}”没有对象和动作")
        for name in entry["questions"]:
            if name not in known:
                hint("actions", f"{entry['id']} 写的 {name} 不是正文里的节")
    return issues, hints


def _lines(text: str) -> str:
    """A line break handed in as the two characters \\n is a line break."""

    return text.replace("\\n", "\n")


def _report_dump(value: dict[str, Any]) -> dict[str, Any]:
    report = DiagnosisReport.model_validate(value).model_dump(mode="json")
    report["headline"], report["limits"] = _lines(report["headline"]), _lines(report["limits"])
    for section in report["sections"]:
        section["body"] = _lines(section["body"])
    return report


# The statements the program adds to the author's own list: both halves of every preferred conclusion are read by the second reader.
CONCLUSION_KIND = "conclusion"
MECHANISM_KIND = "mechanism"
FIRST_KIND = "first_page"
CONCLUSION_KINDS = {
    **CLAIMS,
    CONCLUSION_KIND: "首选结论的怎么处置：站不站得住、假设用得对不对、量和建议跟不跟得上；机制没定时这样处置说不说得通",
    MECHANISM_KIND: "首选结论的什么机制：引的证据撑不撑得住说到的这一步，有没有漏掉的候选、写成排除却没有证据的候选",
    FIRST_KIND: "首页这一条：自己重取它说的数（那块表、那几天前后、那几个小时），和它说的比；program 是程序取的数",
}


def number_claims(report: dict[str, Any]) -> list[dict[str, Any]]:
    claims = []
    for section in report["sections"]:
        value = section.get("conclusion")
        if value:
            for kind, quote in ((CONCLUSION_KIND, value["text"]), (MECHANISM_KIND, value["mechanism"])):
                if quote.strip():
                    claims.append({"id": f"C{len(claims) + 1}", "section": section["id"], "quote": quote, "kind": kind, "cites": [*value["cites"], *value["assumes"]]})
        for claim in section["claims"]:
            claims.append({"id": f"C{len(claims) + 1}", "section": section["id"], **claim})
    return claims


def _shown_conclusion(section: dict[str, Any], numbers: Numbers) -> dict[str, Any]:
    """A conclusion as the second reader sees it: amounts printed, choices in words, how far the program finds its evidence to go."""

    value = section["conclusion"]
    if not value:
        return {}
    program = check_text(evidence_check(section, numbers))
    return {
        **value,
        **({"program": program} if program else {}),
        "text": shown(value["text"], numbers),
        "mechanism": shown(value["mechanism"], numbers),
        "against": shown(value["against"], numbers),
        "overturned_by": shown(value["overturned_by"], numbers),
        "suggestion": SUGGESTIONS[value["suggestion"]],
        "confidence": CONFIDENCE[value["confidence"]],
        "alternatives": [{**entry, "explanation": shown(entry["explanation"], numbers), "amount": shown(entry["amount"], numbers), "suggestion": SUGGESTIONS.get(entry["suggestion"] or "", "")} for entry in value["alternatives"]],
    }


_SAME_UNIT = {"kWh": "kWh|千瓦时|度电|度", "小时": "个?小时|h", "天": "天", "kW": "kW|千瓦", "元": "元"}
_HANDLE_AND_UNIT = re.compile(HANDLE.pattern + r"(\s*(?:kWh|千瓦时|度电|度(?![量数假])|个?小时|h(?![a-zA-Z])|天|kW(?!h)|千瓦(?!时)|元(?![/／])))?")


def shown(text: str, numbers: Numbers) -> str:
    """The text with every handle printed; one the program cannot read stays visible as it is."""

    def put(found: re.Match[str]) -> str:
        try:
            value = numbers.read(found.group(1))
        except HandleError:
            return found.group(0)
        after = found.group(2) or ""
        # The handle prints its unit: the same unit written again after it is dropped.
        return value["text"] + ("" if after and re.fullmatch(_SAME_UNIT.get(value["unit"], "$^"), after.strip()) else after)

    # … and its reference: "（底功率参照）（底功率档）" names it once.
    return re.sub(r"（([^（）]{1,16})参照）\s?（\1(?:档|参照|口径|参照档)?）", r"（\1参照）", _HANDLE_AND_UNIT.sub(put, text))


def _receipts(site: SiteData) -> dict[str, dict[str, Any]]:
    path = site.path(FINDINGS_FILE)
    return dict(read_json(path)["receipts"]) if path.is_file() else {}


def _findings(site: SiteData) -> list[dict[str, Any]]:
    path = site.path(FINDINGS_FILE)
    return list(read_json(path)["findings"]) if path.is_file() else []


def check_step(workspace: Path, run_id: str, draft: dict[str, Any]) -> dict[str, Any]:
    """The program's check of the draft and the request of the one who reads the decisive statements."""

    site = SiteData(workspace, run_id)
    receipts = _receipts(site)
    numbers = numbers_of(site, receipts)
    report = _report_dump(draft)
    write_json(site.path(DRAFT_FILE), report)
    issues, hints = check_report(report, numbers, max_asks_of(site))
    first = first_page_claims(report["headline"], numbers, FIRST_KIND)
    claims = [*number_claims(report), *first]
    quota = REVIEW_TOOL_CALLS + len(first)  # each item of the first page is fetched again
    _brief(site, REVIEW_KEY, quota)
    cited = {token for _where, text in [*_parts(report), *_conclusions(report)] for token in cites_of(text)}
    request = {
        "key": REVIEW_KEY,
        "run_id": run_id,
        "tool_calls": quota,
        "kinds": CONCLUSION_KINDS,
        "text": [{"section": where, "title": next((s["title"] for s in report["sections"] if s["id"] == where), ""), "state": next((state_text(evidence_check(s, numbers)) for s in report["sections"] if s["id"] == where), ""), "text": shown(text, numbers)} for where, text in _parts(report) if text.strip()],
        "claims": [{**claim, "quote": shown(claim["quote"], numbers)} for claim in claims],
        "conclusions": [{"section": section["id"], **_shown_conclusion(section, numbers)} for section in report["sections"]],
        "uses": [{"section": section["id"], "row": entry["row"], "use": entry["use"], "why": entry["why"]} for section in report["sections"] for entry in section["rows"] if entry["use"] in ("explained", "data_issue", "carrier")],
        "actions": report["actions"],
        "asks": report["asks"],
        "receipts": {name: compact_receipt(entry) for name, entry in receipts.items() if name in cited},
        "hints": hints,
    }
    return {"run_id": run_id, "ok": not issues, "issues": issues, "hints": hints, "claims": claims, "review_requests": [request]}


def fix_step(workspace: Path, run_id: str, check: dict[str, Any], reviews: dict[str, Any], errors: dict[str, Any], read: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """One list for the writer: what the program cannot read back and what the reader does not accept, with the reader's own receipts."""

    site = SiteData(workspace, run_id)
    review = next(iter(reviews.values()), None)
    parsed = DiagnosisReview.model_validate(review).model_dump(mode="json") if review else {"key": REVIEW_KEY, "verdicts": [], "missing": []}
    receipts = {f"V-{entry['receipt']}": {key: value for key, value in entry.items() if key != "quota"} for entry in read or []}
    parsed = _with_reader_receipts(parsed, set(receipts))
    if receipts:
        kept = read_json(site.path(FINDINGS_FILE)) if site.path(FINDINGS_FILE).is_file() else {"findings": [], "receipts": {}, "errors": {}}
        write_json(site.path(FINDINGS_FILE), {**kept, "receipts": {**kept["receipts"], **receipts}})
    claims = {claim["id"]: claim for claim in check.get("claims", [])}
    objections = []
    for verdict in parsed["verdicts"]:
        if verdict["verdict"] == "holds":
            continue
        claim = claims.get(verdict["id"], {})
        objections.append({**verdict, "section": claim.get("section") or verdict["section"], "quote": claim.get("quote") or verdict["quote"]})
    result = {"run_id": run_id, "review": parsed, "review_error": {key: str(value)[:300] for key, value in errors.items()}, "objections": objections, "requests": []}
    if check.get("issues") or objections or parsed["missing"]:
        draft = read_json(site.path(DRAFT_FILE)) if site.path(DRAFT_FILE).is_file() else {}
        result["requests"] = [
            {
                "key": "FIX",
                "run_id": run_id,
                "program": check.get("issues", []),
                "reader": objections,
                "missing": parsed["missing"],
                "receipts": {name: compact_receipt(entry) for name, entry in receipts.items()},
                "draft": _to_fix(draft, check.get("issues", []), objections, parsed["missing"]),
            }
        ]
    write_json(site.path("analysis/diagnosis-fix.json"), result)
    return result


def _to_fix(draft: dict[str, Any], issues: list[dict[str, str]], objections: list[dict[str, Any]], missing: list[str]) -> dict[str, Any]:
    """The writer's own text (handles unprinted) of the sections something was said about; the others by title."""

    if not draft:
        return {}
    said = " ".join([*(item["problem"] for item in issues), *missing, *(objection["why"] for objection in objections)])
    named = {item["key"] for item in issues} | {objection["section"] for objection in objections} | set(re.findall(r"(?<![A-Za-z0-9\-])Q\d{1,2}(?![\d\-])", said))
    for section in draft["sections"]:
        if any(entry["row"] in " ".join(missing) for entry in section["rows"]):
            named.add(section["id"])
    return {
        "headline": draft["headline"],
        "limits": draft["limits"],
        "sections": [{key: section[key] for key in ("id", "title", "state", "conclusion", "body", "rows")} if section["id"] in named else {key: section[key] for key in ("id", "title", "state")} for section in draft["sections"]],
        "asks": draft["asks"],
        "actions": draft["actions"],
    }


def apply_patch(report: dict[str, Any], patch: dict[str, Any]) -> dict[str, Any]:
    """The draft with the sections the writer handed in again; everything else stays as it was."""

    parsed = DiagnosisPatch.model_validate(patch)
    report = {**report, "sections": [dict(section) for section in report["sections"]]}
    by_id = {section["id"]: section for section in report["sections"]}
    for change in parsed.sections:
        if change.id in ("headline", "limits"):
            if change.body.strip():
                report[change.id] = _lines(change.body)
            continue
        section = by_id.get(change.id)
        if section is None:
            continue
        if change.title.strip():
            section["title"] = change.title
        if change.state is not None:
            section["state"] = change.state
        if change.conclusion is not None:
            section["conclusion"] = change.conclusion.model_dump(mode="json")
        if change.body.strip():
            section["body"] = _lines(change.body)
            section["claims"] = [claim.model_dump(mode="json") for claim in change.claims] or section["claims"]
        elif change.claims:
            section["claims"] = [claim.model_dump(mode="json") for claim in change.claims]
        if change.rows:
            new = {entry.row: entry.model_dump(mode="json") for entry in change.rows}
            section["rows"] = [new.pop(entry["row"], entry) for entry in section["rows"]] + list(new.values())
    # A row a patched section now claims leaves the other places it was written in.
    moved = {entry.row: change.id for change in parsed.sections for entry in change.rows}
    for section in report["sections"]:
        section["rows"] = [entry for entry in section["rows"] if moved.get(entry["row"], section["id"]) == section["id"]]
    left = [entry.model_dump(mode="json") for entry in parsed.leftovers]
    newly_left = {row for entry in left for row in entry["rows"]}
    report["leftovers"] = [{**entry, "rows": [row for row in entry["rows"] if row not in moved and row not in newly_left]} for entry in report["leftovers"]] + left
    report["leftovers"] = [entry for entry in report["leftovers"] if entry["rows"]]
    for section in report["sections"]:
        section["rows"] = [entry for entry in section["rows"] if entry["row"] not in newly_left]
    for field, entries in (("asks", parsed.asks), ("actions", parsed.actions)):
        new = {entry.id: entry.model_dump(mode="json") for entry in entries}
        report[field] = [entry for entry in [new.pop(entry["id"], entry) for entry in report[field]] + list(new.values()) if entry["id"] not in parsed.drop]
    return report


def _units(report: dict[str, Any], numbers: Numbers) -> list[str]:
    """The text in the pieces a fix changes: paragraphs, titles, the fields of actions and questions."""

    pieces = [paragraph for _where, text in _parts(report) for paragraph in _paragraphs(text)]
    pieces += [section["title"] for section in report["sections"]]
    pieces += [text for _where, text in _conclusions(report)]
    pieces += [str(value) for field in ("actions", "asks") for entry in report[field] for value in entry.values() if isinstance(value, str)]
    return [re.sub(r"\s+", "", shown(piece, numbers)) for piece in pieces]


def still_open(objections: list[dict[str, Any]], before: dict[str, Any], after: dict[str, Any], numbers: Numbers) -> list[dict[str, Any]]:
    """The objections whose sentence stands in a piece of text the fix left as it was."""

    old, new = _units(before, numbers), set(_units(after, numbers))
    found = []
    for objection in objections:
        quote = re.sub(r"\s+", "", shown(objection["quote"], numbers))
        if quote and any(quote in piece and piece in new for piece in old):
            found.append(objection)
    return found


def settle_step(workspace: Path, run_id: str, draft: dict[str, Any], check: dict[str, Any], fix: dict[str, Any], patches: dict[str, Any], patch_errors: dict[str, Any], written: dict[str, Any]) -> dict[str, Any]:
    """The final draft: the text with the writer's fixes, checked once more; what is left is listed beside it, and the choice book is made from it."""

    from .diagnosis_choice import write_choice_book
    from .diagnosis_page import write_pages

    site = SiteData(workspace, run_id)
    numbers = numbers_of(site, _receipts(site))
    report = _report_dump(draft)
    before = [{"key": item["key"], "problem": item["problem"]} for item in check.get("issues", [])]
    patch = next(iter(patches.values()), None)
    kept: list[str] = []
    if patch:
        report = apply_patch(report, patch)
        kept = DiagnosisPatch.model_validate(patch).kept
    for section in report["sections"]:
        section["rows"] = [entry for entry in section["rows"] if entry["row"] in numbers.rows]
    # A question the inputs may answer, or one too many, is no longer asked: it stands in the register as what would replace an assumption.
    limit = max_asks_of(site)
    report["asks"], merged = settle_asks(report, numbers, limit)
    merged += not_asked(_findings(site), [*report["asks"], *merged], limit)
    issues, hints = check_report(report, numbers, limit)
    open_objections = still_open(fix.get("objections", []), _report_dump(draft), report, numbers)
    verdicts = {entry["id"]: entry["verdict"] for entry in (fix.get("review") or {}).get("verdicts", [])}
    final = {
        "run_id": run_id,
        "kind": written.get("kind") or "direct",
        "report": report,
        "merged_asks": merged,
        "register": load_register(site),
        "evidence": {section["id"]: evidence_check(section, numbers) for section in report["sections"]},
        "check": {"before": before, "issues": issues, "hints": hints},
        "review": fix.get("review") or {},
        "objections": fix.get("objections", []),
        "open_objections": open_objections,
        "first_page": [{"id": entry["id"], "quote": entry["quote"], "verdict": verdicts.get(entry["id"], "")} for entry in check.get("claims", []) if entry["kind"] == FIRST_KIND],
        "not_followed": kept,
        "errors": {**fix.get("review_error", {}), **{key: str(value)[:300] for key, value in patch_errors.items()}},
    }
    write_json(site.path(FINAL_FILE), final)
    paths = [*write_pages(site, final, numbers), write_choice_book(site, final, numbers)]
    files = [path.resolve().relative_to(Path(workspace).resolve()).as_posix() for path in paths]
    counts = {
        "sections": len(report["sections"]),
        "concluded": sum(1 for section in report["sections"] if section["conclusion"]),
        "states_capped": sum(1 for value in final["evidence"].values() if value["state"] != value["model"]),
        "drops_short": sum(1 for value in final["evidence"].values() if value["drop_short"]),
        "assumptions": len(final["register"]["assumptions"]),
        "asks": len(report["asks"]),
        "asked_facts": sum(facts_asked(ask["question"]) for ask in report["asks"]),
        "merged_asks": len(merged),
        "actions": len(report["actions"]),
        "claims": len(check.get("claims", [])),
        "issues_before": len(before),
        "issues_after": len(issues),
        "hints": len(hints),
        "objections": len(fix.get("objections", [])),
        "open_objections": len(open_objections),
        "first_page": len(final["first_page"]),
        "first_page_not_reread": sum(1 for item in first_page_items(report["headline"], numbers) if item["objects"] and not reread(item, numbers).startswith("复核员")),
    }
    return {"run_id": run_id, "counts": counts, "files": files, "output_artifacts": [{"path": path} for path in files]}


__all__ = [
    "ASK_TOOL_CALLS",
    "FINAL_FILE",
    "OPTIONS_FILE",
    "REVIEW_TOOL_CALLS",
    "Action",
    "Ask",
    "apply_patch",
    "check_report",
    "check_step",
    "cites_of",
    "compact_receipt",
    "conclusion_text",
    "copy_source",
    "finding_check_step",
    "finding_step",
    "fix_step",
    "max_asks_of",
    "number_claims",
    "patched_finding",
    "plan_step",
    "revise_step",
    "settle_step",
    "shown",
    "still_open",
    "wave_step",
    "work_budget",
    "work_plan_step",
    "write_step",
]
