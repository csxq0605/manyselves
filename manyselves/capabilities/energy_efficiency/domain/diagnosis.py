from __future__ import annotations

import copy
import json
import re
import shutil
from collections import defaultdict
from datetime import date
from pathlib import Path
from typing import Any

import numpy as np

from manyselves.kits.review_loop import pack_batches

from .diagnosis_assume import load_register, numbers_of, sent_register
from .diagnosis_base import (
    CITE,
    HANDLE,
    UNIT,
    HandleError,
    Numbers,
    as_table,
    compact_base_for_model,
    load_base,
    matches,
    scoped_base_context,
)
from .diagnosis_first import first_page_claims, first_page_items, reread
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
    DiagnosisSynthesis,
    Finding,
    FindingPatch,
    SectionDraft,
)
from .diagnosis_ground import (
    Inputs,
    action_issues,
    ask_issues,
    carrier_issues,
    check_text,
    clue_issues,
    conclusion_issues,
    evidence_check,
    facts_asked,
    finding_issues,
    not_asked,
    settle_asks,
    state_text,
    wait_issues,
)
from .diagnosis_ground import _tokens as _terms
from .items import save_item_records
from .ledger import ROUNDS_FILE, save_spec_records
from .preparation import ROLES
from .search_grid import clue_place
from .store import DATA_DIR, FROZEN_INPUTS, RunDataError, SiteData, run_dir, write_json

PLAN_FILE = "analysis/diagnosis-plan.json"
FINDINGS_FILE = "analysis/diagnosis-findings.json"
DRAFT_FILE = "analysis/diagnosis-draft.json"
FINAL_FILE = "analysis/diagnosis-final.json"
OPTIONS_FILE = "analysis/diagnosis-options.json"
MAX_SEARCHES = 3  # questions with no difference of the base: what the model sets out to find with its own chains (each costs one investigation)
ASK_TOOL_CALLS = 8  # read-only calls one question may make (EveryMe 0.6: four per case, the last its verdict; a question spans several rows, and the source columns are read with the same calls)
REVIEW_TOOL_CALLS = 10
REVIEW_KEY = "ask-review"
WRITE_KEY = "WRITE"
WRITE_SHARD_THRESHOLD = 3
REVIEW_SHARD_SIZE = 4
FIX_SHARD_SIZE = 3
# What the program computed before any model proposed or judged anything; the model's items, cards and looks stay behind.
LEFT_BEHIND = {"register.json", "运行记录.xlsx", "选择表.xlsx", "证据卡.html", "分析偏好.xlsx"}
ANALYSIS_KEPT = {"lenses.json", "lenses.npz"}


def _context_for(site: SiteData):
    """Factory: loads base+register once, returns a callable context(row_ids, *, clue_ids, include_meters, for_writer, for_review)."""
    try:
        base = load_base(site)
    except (AttributeError, FileNotFoundError):
        return lambda *_, **__: {}
    register = sent_register(load_register(site))

    def context(row_ids: set[str], *, clue_ids: set[str] | None = None, include_meters: bool = False, for_writer: bool = False, for_review: bool = False) -> dict[str, Any]:
        meter_ids: set[str] = set()
        if include_meters:
            meter_ids = {entry.get("meter") for entry in (base.get("differences") or []) if entry.get("id") in row_ids and entry.get("meter")}
        return copy.deepcopy(scoped_base_context(base, row_ids, meter_ids, register, clue_ids=clue_ids, for_writer=for_writer, for_review=for_review))

    return context


def copy_source(workspace: Path, source_run_id: str, run_id: str) -> None:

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

    found = site.note(OPTIONS_FILE)
    return int(found["max_asks"]) if found is not None else 6


# 2 The questions -------------------------------------------------------------------


def plan_step(site: SiteData, plan: dict[str, Any]) -> dict[str, Any]:

    base = load_base(site)
    rows = [entry["id"] for entry in base["differences"]]
    clues = [entry["id"] for entry in (base.get("search_grid") or {}).get("clues", [])]
    parsed = DiagnosisPlan.model_validate(plan)
    placed: dict[str, str] = {}
    problems: list[str] = []
    questions = []
    searches = 0
    ctx_fn = _context_for(site)
    for question in parsed.questions:
        if not question.rows and not question.clues:
            searches += 1
            if searches > MAX_SEARCHES:
                problems.append(f"{question.id}：没有差额的搜索题最多 {MAX_SEARCHES} 个，这一题没有查")
                continue
        kept: dict[str, list[str]] = {"rows": [], "clues": []}
        for field, known, what in (("rows", rows, "差额"), ("clues", clues, "线索")):
            for name in dict.fromkeys(getattr(question, field)):
                if name not in known:
                    problems.append(f"{question.id}：没有这条{what} {name}")
                elif name in placed:
                    problems.append(f"{question.id}：{name} 已经归到 {placed[name]}")
                else:
                    placed[name] = question.id
                    kept[field].append(name)
        key = f"ask-{question.id}"
        questions.append({"key": key, "question": {**question.model_dump(mode="json"), **kept}, "tool_calls": ASK_TOOL_CALLS, "context": ctx_fn(set(kept["rows"]), clue_ids=set(kept["clues"]), include_meters=True)})
    left = {row for entry in parsed.leftovers for row in entry.rows}
    left_clues = {name for entry in parsed.leftovers for name in entry.clues}
    for entry in parsed.leftovers:
        if entry.clues and not entry.why.strip():
            problems.append(f"leftovers：{'、'.join(entry.clues[:5])} 没写为什么不进任何问题")
    unplaced = [row for row in rows if row not in placed and row not in left]
    unplaced_clues = [name for name in clues if name not in placed and name not in left_clues]
    result = {"run_id": site.run_id, "questions": questions, "unplaced": unplaced, "unplaced_clues": unplaced_clues, "leftovers": [entry.model_dump(mode="json") for entry in parsed.leftovers], "problems": problems, "note": parsed.note}
    site.save_json(PLAN_FILE, result)
    return result


# 3 The findings ---------------------------------------------------------------------


def _renamed(text: str, prefix: str) -> str:

    return CITE.sub(lambda found: "〔" + "、".join(f"{prefix}-{token}" if re.fullmatch(r"R\d+", token) else token for token in _tokens(found.group(1))) + "〕", text)


def _with_reader_receipts(value: Any, names: set[str]) -> Any:

    if isinstance(value, str):
        return re.sub(r"(?<![A-Za-z0-9\-])R(\d{1,2})(?!\d)", lambda found: f"V-R{found.group(1)}" if f"V-R{found.group(1)}" in names else found.group(0), value)
    if isinstance(value, dict):
        return {key: item if key in ("id", "quote") else _with_reader_receipts(item, names) for key, item in value.items()}
    if isinstance(value, list):
        return [_with_reader_receipts(item, names) for item in value]
    return value


def _tokens(text: str) -> list[str]:
    return [token for token in re.split(r"[、,，;；\s]+", text.strip()) if token]


def _prune_step(step: dict[str, Any]) -> dict[str, Any]:

    return {k: v for k, v in step.items() if not (k == "why" and v == "" or k == "use" and v == {} or k == "params" and v == {})}


def compact_receipt(entry: dict[str, Any]) -> dict[str, Any]:

    kept = {key: entry[key] for key in ("tool", "request", "state_label", "why", "result_label", "measured", "total_kwh", "unit", "purpose", "results", "diagnostics", "filter", "filters", "chains") if entry.get(key) not in (None, "")}
    request = dict(kept.get("request") or {})
    for key in ("run_id", "key"):
        request.pop(key, None)
    # Prune empty/default step keys from compute chain requests (never mutates input).
    steps = request.get("steps")
    if isinstance(steps, list) and all(isinstance(s, dict) for s in steps):
        request["steps"] = [_prune_step(s) for s in steps]
    chains_req = request.get("chains")
    if isinstance(chains_req, list):
        pruned: list[Any] = []
        for c in chains_req:
            if isinstance(c, dict) and isinstance(c.get("steps"), list):
                c = {**c, "steps": [_prune_step(s) for s in c["steps"] if isinstance(s, dict)]}
            pruned.append(c)
        request["chains"] = pruned
    kept["request"] = request
    rows = entry.get("rows")
    if rows and "t" in rows[0]:
        kept["rows"] = [[_with_weekday(row["t"]), row["kwh"], row["hours_with_data"]] for row in rows if row.get("hours_selected", 1) > 0]
        kept["rows_are"] = ["时间", "kWh", "有数据的小时"]
    elif rows:
        kept["rows"] = as_table(rows)
    if isinstance(kept.get("results"), dict):  # a chain's shown steps: each step's rows as one table
        kept["results"] = {name: ({**value, "rows": as_table(value["rows"])} if value.get("rows") else value) for name, value in kept["results"].items()}
    if isinstance(kept.get("chains"), list):
        compacted: list[dict[str, Any]] = []
        for chain in kept["chains"]:
            c = {k: v for k, v in chain.items() if k != "trace"}
            if isinstance(c.get("results"), dict):
                c["results"] = {name: ({**value, "rows": as_table(value["rows"])} if value.get("rows") else value) for name, value in c["results"].items()}
            compacted.append(c)
        kept["chains"] = compacted
    return kept


def _json_len(obj: Any) -> int:
    return len(json.dumps(obj, ensure_ascii=False, default=str))


_TRIM_PRESERVE_KEYS = frozenset({"tool", "state_label", "purpose", "why", "unit", "result_label"})
_TRIM_DROP_KEYS = frozenset({"rows", "diagnostics", "request", "filters", "filter"})


def trim_receipt_for_writer(receipt: dict[str, Any], *, max_rows: int = 12, max_chars: int = 3500) -> dict[str, Any]:

    if _json_len(receipt) <= max_chars:
        return receipt

    def _trim_rows(rows: list[Any], limit: int = max_rows) -> tuple[list[Any], int]:
        h = limit // 2
        if len(rows) <= limit:
            return rows, 0
        omitted = len(rows) - limit
        return [*rows[:h], *rows[-h:]], omitted

    def _trim_results(results: dict[str, Any], limit: int = max_rows) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for step_name, step_val in results.items():
            if isinstance(step_val, dict) and isinstance(step_val.get("rows"), list):
                trimmed_rows, omitted = _trim_rows(step_val["rows"], limit)
                entry = {**step_val, "rows": trimmed_rows}
                if omitted:
                    entry["rows_omitted"] = omitted
                out[step_name] = entry
            else:
                out[step_name] = step_val
        return out

    out = dict(receipt)
    if isinstance(out.get("rows"), list):
        rows, omitted = _trim_rows(out["rows"])
        out["rows"] = rows
        if omitted:
            out["rows_omitted"] = omitted
    if isinstance(out.get("results"), dict):
        out["results"] = _trim_results(out["results"])
    if isinstance(out.get("chains"), list):
        new_chains = []
        for chain in out["chains"]:
            c = dict(chain)
            if isinstance(c.get("results"), dict):
                c["results"] = _trim_results(c["results"])
            new_chains.append(c)
        out["chains"] = new_chains

    if _json_len(out) <= max_chars:
        return out

    # Pass 1: tighter row trim (max 4) + truncate long strings
    def _trunc_strs(d: dict[str, Any]) -> dict[str, Any]:
        r: dict[str, Any] = {}
        for k, v in d.items():
            if isinstance(v, str) and len(v) > 300 and k not in _TRIM_PRESERVE_KEYS:
                r[k] = v[:300] + "..."
            elif isinstance(v, dict):
                r[k] = _trunc_strs(v)
            elif isinstance(v, list):
                r[k] = [_trunc_strs(i) if isinstance(i, dict) else i for i in v]
            else:
                r[k] = v
        return r

    out = _trunc_strs(out)
    if isinstance(out.get("rows"), list):
        rows, omitted = _trim_rows(out["rows"], 4)
        out["rows"] = rows
        if omitted:
            out["rows_omitted"] = omitted
    if isinstance(out.get("results"), dict):
        out["results"] = _trim_results(out["results"], 4)
    if isinstance(out.get("chains"), list):
        new_chains = []
        for chain in out["chains"]:
            c = dict(chain)
            if isinstance(c.get("results"), dict):
                c["results"] = _trim_results(c["results"], 4)
            new_chains.append(c)
        out["chains"] = new_chains

    if _json_len(out) <= max_chars:
        return out

    # Pass 2: drop non-essential bulk fields, retain summary scalars
    out = {k: v for k, v in out.items() if k not in _TRIM_DROP_KEYS}
    out["truncated"] = True

    if _json_len(out) <= max_chars:
        return out

    # Hard fallback: minimal stub
    stub: dict[str, Any] = {"tool": receipt.get("tool"), "purpose": str(receipt.get("purpose", ""))[:120], "truncated": True}
    if _json_len(stub) <= max_chars:
        return stub
    return {"tool": receipt.get("tool"), "truncated": True}


def _with_weekday(stamp: str) -> str:

    try:
        day = date.fromisoformat(stamp[:10])
    except ValueError:
        return stamp
    return f"{stamp[:10]}({'一二三四五六日'[day.weekday()]}){stamp[10:]}"


def _own_receipts(receipts: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    return {entry["receipt"]: entry for entry in receipts}


def _cited_in_finding(value: Any) -> set[str]:

    import json as _json

    return set(re.findall(r"Q\d+-R\d+", _json.dumps(value, ensure_ascii=False, default=str)))


def _uncited_receipt_stub(item: dict[str, Any]) -> dict[str, Any]:

    stub = {k: item[k] for k in ("tool", "state_label", "purpose", "why") if item.get(k) not in (None, "")}
    stub["uncited"] = True
    if isinstance(item.get("rows"), list):
        stub["rows_count"] = len(item["rows"])
    return stub


def question_clues(site: SiteData, key: str, numbers: Numbers) -> tuple[list[str], list[str]]:

    plan = site.note(PLAN_FILE)
    if plan is None:
        return [], []
    question = next((entry["question"] for entry in plan["questions"] if entry["key"] == key), None)
    if question is None:
        return [], []
    meters = {numbers.rows[row]["meter"] for row in question.get("rows") or [] if row in numbers.rows}
    near = [name for name in plan.get("unplaced_clues") or [] if name in numbers.clues and numbers.clues[name]["decisive"] and numbers.clues[name]["meter"] in meters]
    return list(question.get("clues") or []), near


def _finding_issues(site: SiteData, key: str, finding: dict[str, Any], numbers: Numbers) -> list[str]:
    return finding_issues(finding, numbers) + clue_issues(finding, *question_clues(site, key, numbers), numbers)


def patched_finding(finding: dict[str, Any], patch: dict[str, Any] | None) -> dict[str, Any]:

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


_TEXTS = ("answer", "evidence", "against", "not_read", "text", "overturned_by", "mechanism", "explanation", "told_apart_by", "effect", "found", "then", "why", "do", "verify", "amount")
_IDS = ("cites", "meanwhile", "excluded_by")


def _under(value: Any, prefix: str) -> Any:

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


def finding_step(site: SiteData, key: str, finding: dict[str, Any], patches: dict[str, Any], patch_errors: dict[str, Any], receipts: list[dict[str, Any]]) -> dict[str, Any]:

    name = key.removeprefix("ask-")
    value = patched_finding(finding, next(iter(patches.values()), None))
    left = _finding_issues(site, key, value, numbers_of(site, _own_receipts(receipts)))
    value = {**_under(value, name), "question": name}
    if left:
        value["open"] = left
    if patch_errors:
        value["revision_failed"] = str(next(iter(patch_errors.values())))[:300]
    return {"key": key, "finding": value, "receipts": {f"{name}-{entry['receipt']}": entry for entry in receipts}}


# 4 What the writer reads ---------------------------------------------------------------


def write_step(site: SiteData, plan: dict[str, Any] | None, findings: dict[str, Any], errors: dict[str, Any]) -> dict[str, Any]:

    receipts: dict[str, dict[str, Any]] = {}
    listed = []
    for key in sorted(findings, key=lambda name: int(re.sub(r"\D", "", name) or 0)):
        entry = findings[key]
        receipts.update(entry.get("receipts") or {})
        cited_names = _cited_in_finding(entry.get("finding") or {})
        listed.append({**entry["finding"], "receipts": {name: trim_receipt_for_writer(compact_receipt(item)) if name in cited_names else _uncited_receipt_stub(item) for name, item in (entry.get("receipts") or {}).items()}})
    kept = {"findings": listed, "receipts": receipts, "errors": errors}
    site.save_json(FINDINGS_FILE, kept)
    request: dict[str, Any] = {"key": WRITE_KEY, "kind": "direct" if plan is None else "questions"}
    request["max_asks"] = max_asks_of(site)
    if plan is None:
        request["register"] = sent_register(load_register(site))
        request["base"] = compact_base_for_model(load_base(site))
    if plan is not None:
        # The plan itself is in the conversation the writer forks from; here what the program kept of it.
        request["questions"] = [{key: entry["question"].get(key, []) for key in ("id", "question", "rows", "clues")} for entry in plan["questions"]]
        request["unplaced"] = plan["unplaced"]
        request["unplaced_clues"] = plan.get("unplaced_clues", [])
        request["leftovers"] = plan["leftovers"]
        request["findings"] = listed
        if errors:
            request["failed"] = {key: str(value)[:300] for key, value in errors.items()}
    sharded = bool(plan is not None)
    section_requests: list[dict[str, Any]] = []
    if sharded:
        by_question = {entry.get("question"): entry for entry in listed if isinstance(entry, dict)}
        questions = request.get("questions") or []
        # Precompute sibling summary dicts once; each question receives shallow copies so
        # mutations to one question's sibling list cannot affect another's.  Sibling output
        # size is inherently quadratic in the number of questions.
        sibling_base = [{"id": q["id"], "question": q["question"], "rows": q.get("rows", []), "conclusion_text": ((by_question.get(q["id"]) or {}).get("conclusion") or {}).get("text", ""), "carriers": [entry.get("row") for entry in ((by_question.get(q["id"]) or {}).get("rows") or []) if entry.get("use") == "carrier"]} for q in questions]
        ctx = _context_for(site)
        for question in questions:
            qid = question["id"]
            finding = by_question.get(qid) or {"question": qid, "failed": errors.get(f"ask-{qid}", "调查未返回结果")}
            siblings = [{**s, "carriers": list(s["carriers"])} for s in sibling_base if s["id"] != qid]
            q_rows = set(question.get("rows") or ()) | {entry["row"] for entry in (finding.get("rows") or ()) if isinstance(entry, dict) and entry.get("row")}
            q_clues = set(question.get("clues") or ())
            section_requests.append({"key": f"write-{qid}", "question": question, "finding": finding, "sibling_questions": siblings, "max_asks": request["max_asks"], "context": ctx(q_rows, clue_ids=q_clues, for_writer=True)})
    return {"run_id": site.run_id, "request": request, "kept": site.note(FINDINGS_FILE), "sharded": sharded, "section_requests": section_requests}


def _section_value(value: Any) -> dict[str, Any]:
    if isinstance(value, SectionDraft):
        return value.model_dump(mode="json")
    if isinstance(value, dict):
        return value
    return {}


def synth_request_step(site: SiteData, written: dict[str, Any], sections: dict[str, Any], section_errors: dict[str, Any]) -> dict[str, Any]:
    written_req = written.get("request") if isinstance(written, dict) and isinstance(written.get("request"), dict) else (written if isinstance(written, dict) else {})
    planned_questions = [entry for entry in written_req.get("questions") or [] if isinstance(entry, dict) and entry.get("id")]
    by_finding = {entry.get("question"): entry for entry in written_req.get("findings") or [] if isinstance(entry, dict) and entry.get("question")}
    section_values = {str(key): _section_value(value) for key, value in (sections or {}).items()}
    summaries: list[dict[str, Any]] = []
    asks: list[dict[str, Any]] = []
    actions: list[dict[str, Any]] = []
    leftovers: list[dict[str, Any]] = []
    seen_keys: set[str] = set()
    for question in planned_questions:
        qid = str(question["id"])
        key = f"write-{qid}"
        if key in section_values:
            value = section_values[key]
            section = value.get("section") or {}
            body = section.get("body", "")
            summaries.append({"id": qid, "title": section.get("title", ""), "state": section.get("state", "undecided"), "conclusion": section.get("conclusion"), "rows": section.get("rows", []), "handles": re.findall(r"\{\{([^{}]+)\}\}", body), "cites": cites_of(body), "excerpt": body[:360]})
            asks.extend({**item, "source_section": qid} for item in value.get("asks", []))
            actions.extend({**item, "source_section": qid} for item in value.get("actions", []))
            leftovers.extend({**item, "source_section": qid} for item in value.get("leftovers", []))
            seen_keys.add(key)
        else:
            finding = by_finding.get(qid) or {}
            fallback = _fallback_section(question, finding)
            body = fallback["body"]
            summaries.append({"id": qid, "title": fallback["title"], "state": fallback["state"], "conclusion": fallback["conclusion"], "rows": fallback["rows"], "handles": re.findall(r"\{\{([^{}]+)\}\}", body), "cites": cites_of(body), "excerpt": body[:360], "fallback": True})
            asks.extend({**item, "source_section": qid} for item in finding.get("asks") or [])
            actions.extend({**item, "source_section": qid} for item in finding.get("actions") or [])
    for key in sorted(k for k in section_values if k not in seen_keys):
        value = section_values[key]
        section = value.get("section") or {}
        body = section.get("body", "")
        summaries.append({"id": section.get("id", key.removeprefix("write-")), "title": section.get("title", ""), "state": section.get("state", "undecided"), "conclusion": section.get("conclusion"), "rows": section.get("rows", []), "handles": re.findall(r"\{\{([^{}]+)\}\}", body), "cites": cites_of(body), "excerpt": body[:360]})
        asks.extend({**item, "source_section": section.get("id")} for item in value.get("asks", []))
        actions.extend({**item, "source_section": section.get("id")} for item in value.get("actions", []))
        leftovers.extend({**item, "source_section": section.get("id")} for item in value.get("leftovers", []))
    request = {"key": "SYNTH", "sections": summaries, "candidate_asks": asks, "candidate_actions": actions, "candidate_leftovers": leftovers, "unplaced": written_req.get("unplaced", []), "unplaced_clues": written_req.get("unplaced_clues", []), "leftovers": written_req.get("leftovers", []), "max_asks": written_req.get("max_asks", max_asks_of(site))}
    row_ids = {row for question in planned_questions for row in question.get("rows", [])}
    request["context"] = _context_for(site)(row_ids, include_meters=True, for_review=True)
    if section_errors:
        request["failed_sections"] = {key: str(value)[:300] for key, value in section_errors.items()}
    return {"run_id": site.run_id, "request": request}


def _fallback_section(question: dict[str, Any], finding: dict[str, Any] | None) -> dict[str, Any]:
    qid = str(question.get("id") or "")
    title = str(question.get("question") or qid).strip() or qid
    found = finding or {}
    parts = [str(found.get(field) or "").strip() for field in ("answer", "evidence", "against")]
    body = _lines("\n\n".join(part for part in parts if part)) or f"{title}（待补充完整正文）。"
    rows = list(found.get("rows") or [])
    if not rows:
        rows = [{"row": row, "use": "cannot_tell", "suggest": "needs_data", "why": "单节未返回，暂按原调查待定保留"} for row in question.get("rows") or []]
    return {"id": qid, "title": title, "state": found.get("state") or "undecided", "conclusion": found.get("conclusion"), "body": body, "rows": rows, "claims": []}


_MA_TOKEN = re.compile(r"(?<![\w-])([AM][1-9]\d?)(?![\w-])", re.ASCII)
_MA_LIST = rf"{_MA_TOKEN.pattern}(?:\s*[/、]\s*{_MA_TOKEN.pattern})*"
_MA_GROUP = re.compile(
    rf"〔[^〔〕]*〕|\{{\{{[^{{}}]*\}}\}}|[（(]\s*{_MA_LIST}\s*[）)]|等待?\s*{_MA_LIST}\s*答复|{_MA_LIST}", re.ASCII
)


def _build_id_maps(qid: str, draft: SectionDraft, synth: DiagnosisSynthesis) -> tuple[dict[str, str | None], dict[str, str | None]]:
    def match(local, canonical, field, detail):
        pending = {item.id: item for item in local}
        available = {item.id: item for item in canonical if qid in item.questions}
        result: dict[str, str | None] = dict.fromkeys(pending)

        def features(item):
            text = getattr(item, field)
            return re.sub(r"\W+", "", text).casefold(), _terms(f"{text} {getattr(item, detail)}")

        # Reserve exact matches first, then take the strongest remaining bigram overlaps.
        targets = {key: features(item) for key, item in available.items()}
        candidates = []
        for left, item in pending.items():
            text, a = features(item)
            for right, (other, b) in targets.items():
                score = 2 if text == other else 2 * len(a & b) / max(1, len(a) + len(b))
                if score >= 0.25:
                    candidates.append((score, left, right))
        for _, left, right in sorted(candidates, key=lambda pair: -pair[0]):
            if left in pending and right in available:
                result[left] = right
                del pending[left], available[right]
        if pending and len(pending) == len(available):
            result.update(zip(pending, available, strict=True))
        return result

    return match(draft.asks, synth.asks, "question", "record"), match(draft.actions, synth.actions, "do", "hands")


def _remap_ids(text: str, mapping: dict[str, str | None]) -> str:
    def replace(group: re.Match[str]) -> str:
        phrase = group[0]
        if phrase.startswith(("〔", "{{")):
            return phrase
        ids = _MA_TOKEN.findall(phrase)
        kept = [mapping.get(token, token) for token in ids]
        if None not in kept:
            return _MA_TOKEN.sub(lambda m: mapping.get(m[1], m[1]), phrase)
        remaining = "/".join(token for token in kept if token)
        if remaining:
            return phrase[:phrase.index(ids[0])] + remaining + phrase[phrase.rindex(ids[-1]) + len(ids[-1]):]
        if phrase.startswith(("（", "(")):
            return ""
        if phrase.startswith("等"):
            return "等待后续补问结果"
        return "待后续补问" if ids[0].startswith("A") else "后续措施"

    return _MA_GROUP.sub(replace, text)


def _section_prose(section):
    yield section, "body"
    conclusion = section.get("conclusion") or {}
    for field in ("text", "mechanism", "against", "overturned_by"):
        if conclusion.get(field):
            yield conclusion, field
    for i in range(len(conclusion.get("unregistered", []))):
        yield conclusion["unregistered"], i
    for alt in conclusion.get("alternatives", []):
        for field in ("explanation", "told_apart_by"):
            if alt.get(field):
                yield alt, field


def _remap_section(section: dict[str, Any], ask_map: dict[str, str | None], action_map: dict[str, str | None]) -> dict[str, Any]:
    mapping = {**ask_map, **action_map}
    if mapping:
        for obj, key in _section_prose(section):
            obj[key] = _remap_ids(obj[key], mapping) or "待后续确认"
        for claim in section.get("claims", []):
            claim["quote"] = _remap_ids(claim["quote"], mapping) or "待后续确认"
    return section


def assemble_step(site: SiteData, written: dict[str, Any], sections: dict[str, Any], section_errors: dict[str, Any], synthesis: dict[str, Any]) -> dict[str, Any]:
    written_req = written.get("request") if isinstance(written, dict) and isinstance(written.get("request"), dict) else (written if isinstance(written, dict) else {})
    synth = DiagnosisSynthesis.model_validate(synthesis)
    values = {str(key): SectionDraft.model_validate(value) for key, value in (sections or {}).items()}
    planned_questions = [entry for entry in written_req.get("questions") or [] if isinstance(entry, dict) and entry.get("id")]
    by_finding = {entry.get("question"): entry for entry in written_req.get("findings") or [] if isinstance(entry, dict) and entry.get("question")}
    assembled = []
    for question in planned_questions:
        qid = str(question["id"])
        key = f"write-{qid}"
        draft = values.pop(key, None)
        if draft is None:
            finding = by_finding.get(qid) or {}
            draft = SectionDraft(key=key, section=_fallback_section(question, finding),
                                 asks=finding.get("asks") or [], actions=finding.get("actions") or [])
        section = draft.section.model_dump(mode="json")
        section["id"] = qid
        assembled.append(_remap_section(section, *_build_id_maps(qid, draft, synth)))
    for key in sorted(values):
        draft = values[key]
        section = draft.section.model_dump(mode="json")
        assembled.append(_remap_section(section, *_build_id_maps(section["id"], draft, synth)))
    report = {"key": WRITE_KEY, "headline": synth.headline, "sections": assembled, "limits": synth.limits, "asks": [item.model_dump(mode="json") for item in synth.asks], "actions": [item.model_dump(mode="json") for item in synth.actions], "leftovers": [item.model_dump(mode="json") for item in synth.leftovers]}
    return _report_dump(report)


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


def section_draft_issues(site: SiteData, draft: dict[str, Any], question: dict[str, Any]) -> list[str]:
    """Validate a single SectionDraft right after write-diagnosis-section."""
    section = draft.get("section") if isinstance(draft.get("section"), dict) else draft
    conclusion = section.get("conclusion") or {}
    issues: list[str] = []
    if conclusion.get("unregistered") and conclusion.get("confidence") != "low":
        issues.append("conclusion.unregistered 非空，未登记前提的 confidence 只能写 low")
    try:
        numbers = numbers_of(site, _receipts(site))
        body_text = (section.get("body") or "") + conclusion_text(conclusion)

        for handle in HANDLE.findall(body_text):
            try:
                numbers.read(handle)
            except HandleError as exc:
                issues.append(f"句柄 {{{{{handle}}}}} 读不出来：{exc}")

        unknown = sorted({token for token in cites_of(body_text) if token not in numbers.entries})
        if unknown:
            issues.append(f"引用的编号没有：{'、'.join(unknown[:8])}")

        first_day = numbers.base["period"]["first_day"]
        last_day = numbers.base["period"]["last_day"]
        for problem in wrong_weekdays(body_text, first_day, last_day):
            issues.append(problem)

        process = sorted(set(_PROCESS.findall(HANDLE.sub(" ", body_text))))
        if process:
            issues.append(f"正文里有过程话（{'、'.join(process)}）：写缺什么资料，不写怎么写出来的")

        for paragraph in _paragraphs(body_text):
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
                    issues.append(f"\"…{quoted}…\"里的 {found['number']} {found['unit']} 在这一段引用的编号里找不到：电量和金额用句柄写，或者引它的出处")

            for sentence in _sentences(paragraph):
                if _SAME_OUTPUT.search(sentence) and not any(token.startswith("PROD-") for token in cites_of(paragraph)):
                    issues.append(f'"{sentence.strip()[:60]}"说到产量的高低，要引登记的产量（PROD-机台）；电量不能代替产量')
                if _YEARLY.search(sentence) and (HANDLE.search(sentence) or _UNIT.search(sentence)):
                    issues.append(f'"{sentence.strip()[:60]}"把数据期的量说成一年的量：不年化')
                if _SAVING.search(sentence) and HANDLE.search(sentence) and not _HEDGE.search(sentence):
                    issues.append(f'"{sentence.strip()[:60]}"把候选差额说成能省的量：差额是和参照比的，多少可避免没有验证')

    except Exception:
        # Keep the structural finding even when the evidence snapshot is unavailable.
        pass
    return issues


def _parts(report: dict[str, Any]) -> list[tuple[str, str]]:
    return [("headline", report["headline"]), *[(section["id"], section["body"]) for section in report["sections"]], ("limits", report["limits"])]


def conclusion_text(conclusion: dict[str, Any] | None) -> str:

    if not conclusion:
        return ""
    said = cites_of(conclusion["text"])
    cited = "、".join(name for name in dict.fromkeys([*conclusion["cites"], *conclusion["assumes"]]) if name not in said)
    return conclusion["text"].strip() + (f"〔{cited}〕" if cited else "")


def _conclusions(report: dict[str, Any]) -> list[tuple[str, str]]:

    found = []
    for section in report["sections"]:
        value = section.get("conclusion")
        if not value:
            continue
        cited = "、".join(dict.fromkeys([*value["cites"], *value["assumes"]]))
        rest = [value["mechanism"], value["against"], value["overturned_by"], *(entry["explanation"] for entry in value["alternatives"])]
        found += [(section["id"], f"{text}〔{cited}〕" if cited else text) for text in (value["text"], *rest) if text.strip()]
    return found


def check_report(report: dict[str, Any], numbers: Numbers, max_asks: int = 6, placed: dict[str, tuple[str, str]] | None = None) -> tuple[list[dict[str, str]], list[dict[str, str]]]:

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
    # Every clue in a question, cited in a section, or left out with why.
    if numbers.clues:
        cited = {token for _where, text in [*_parts(report), *_conclusions(report)] for token in cites_of(text)}
        left = {name for entry in report["leftovers"] for name in entry.get("clues") or []}
        strange = sorted(name for name in left if name not in numbers.clues)
        if strange:
            issue("leftovers", f"leftovers 里没有这些线索：{'、'.join(strange[:10])}")
        missing = [name for name in numbers.clues if name not in cited and name not in left and name not in (placed or {})]
        if missing:
            issue("clues", f"这些线索没有归到任何一节，也不在 leftovers：{'、'.join(missing)}：写进相关的一节（引〔G-n〕说它说明了什么），或者放 leftovers 写为什么（不适用、看过不值得、要现场确认什么）")
        for entry in report["leftovers"]:
            if entry.get("clues") and not entry["rows"] and not entry["why"].strip():
                issue("leftovers", f"{'、'.join(entry['clues'][:5])} 没写为什么不进任何一节")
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
    asked = {ask["id"] for ask in report["asks"]}
    for action in report["actions"]:
        for problem in [*action_issues(action, numbers), *wait_issues(action, asked)]:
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
    action_qs = {a["id"]: set(a.get("questions") or []) for a in report["actions"]}
    ask_qs = {a["id"]: set(a.get("questions") or []) for a in report["asks"]}
    for section in report["sections"]:
        sid = section["id"]
        tokens = {token for obj, key in _section_prose(section)
                  for token in _MA_TOKEN.findall(CITE.sub(" ", HANDLE.sub(" ", obj[key])))}
        for token in sorted(tokens - numbers.meters.keys()):
            owners = (action_qs if token.startswith("M") else ask_qs).get(token)
            if owners is None or (owners and sid not in owners):
                hint(sid, f"正文或结论中的 {token} 已失效或属于别节，请核对编号")
    return issues, hints


def _lines(text: str) -> str:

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
    found = site.note(FINDINGS_FILE)
    return dict(found["receipts"]) if found is not None else {}


def _findings(site: SiteData) -> list[dict[str, Any]]:
    found = site.note(FINDINGS_FILE)
    return list(found["findings"]) if found is not None else []


def _placed(site: SiteData) -> dict[str, tuple[str, str]]:

    found = site.note(PLAN_FILE)
    return clue_place(found) if found is not None else {}


def check_step(site: SiteData, draft: dict[str, Any]) -> dict[str, Any]:

    receipts = _receipts(site)
    numbers = numbers_of(site, receipts)
    report = _report_dump(draft)
    site.save_json(DRAFT_FILE, report)
    issues, hints = check_report(report, numbers, max_asks_of(site), _placed(site))
    first = first_page_claims(report["headline"], numbers, FIRST_KIND)
    claims = [*number_claims(report), *first]
    quota = REVIEW_TOOL_CALLS + len(first)

    all_section_ids = {section["id"] for section in report["sections"]}
    ctx = _context_for(site)

    shards = []
    batches = pack_batches(report["sections"], max_units=REVIEW_SHARD_SIZE)
    # An empty slice owns global material when it would overload the first batch.
    if len(batches) > 1:
        batches.insert(0, [])
    for index, section_slice in enumerate(batches):
        shard_key = f"{REVIEW_KEY}-global" if not section_slice else f"{REVIEW_KEY}-{index or 1}"
        ids = {section["id"] for section in section_slice}
        include_global = index == 0
        local_claims = [claim for claim in claims if claim.get("section") in ids or (include_global and (claim.get("kind") == FIRST_KIND or claim.get("section") not in all_section_ids))]
        cited_local = {token for item in local_claims for token in cites_of(item.get("quote", ""))}
        for section in section_slice:
            conclusion = section.get("conclusion") or {}
            cited_local.update(token for obj, key in _section_prose(section) for token in cites_of(obj[key]))
            cited_local.update(conclusion.get("cites", []) + conclusion.get("assumes", []))
        if include_global:
            cited_local.update(token for text in (report["headline"], report["limits"]) for token in cites_of(text))
        text = [{"section": section["id"], "title": section["title"], "state": state_text(evidence_check(section, numbers)), "text": shown(section["body"], numbers)} for section in section_slice]
        if include_global:
            global_text = []
            if report["headline"].strip():
                global_text.append({"section": "headline", "title": "", "state": "", "text": shown(report["headline"], numbers)})
            if report["limits"].strip():
                global_text.append({"section": "limits", "title": "", "state": "", "text": shown(report["limits"], numbers)})
            text = [*global_text, *text]
        local_hints = [hint for hint in hints if hint.get("key") in ids or (include_global and hint.get("key") not in all_section_ids)]
        local_actions = report["actions"] if include_global else [item for item in report["actions"] if ids.intersection(item.get("questions", []))]
        local_asks = report["asks"] if include_global else [item for item in report["asks"] if ids.intersection(item.get("questions", []))]
        row_ids = {entry.get("row") for section in section_slice for entry in section.get("rows", []) if entry.get("row")}
        context = ctx(row_ids, include_meters=True, for_review=True)
        shards.append({"key": shard_key, "tool_calls": quota if include_global else max(6, len(section_slice) * 2), "kinds": CONCLUSION_KINDS, "text": text, "claims": [{**claim, "quote": shown(claim["quote"], numbers)} for claim in local_claims], "conclusions": [{"section": section["id"], **_shown_conclusion(section, numbers)} for section in section_slice], "uses": [{"section": section["id"], "row": entry["row"], "use": entry["use"], "why": entry["why"]} for section in section_slice for entry in section["rows"] if entry["use"] in ("explained", "data_issue", "carrier")], "actions": local_actions, "asks": local_asks, "receipts": {name: trim_receipt_for_writer(compact_receipt(entry)) for name, entry in receipts.items() if name in cited_local}, "hints": local_hints, "context": context})
    return {"run_id": site.run_id, "ok": not issues, "issues": issues, "hints": hints, "claims": claims, "review_requests": shards, "sharded": True}


def _dx_sections_issues(draft: Any, request: dict[str, Any]) -> list[dict[str, str]]:

    if request.get("kind") != "questions":
        return []
    if hasattr(draft, "model_dump"):
        d: dict[str, Any] = draft.model_dump(mode="json")
        sections: list[Any] = d.get("sections") or []
        draft_leftovers: list[Any] = d.get("leftovers") or []
    elif isinstance(draft, dict):
        sections = draft.get("sections") or []
        draft_leftovers = draft.get("leftovers") or []
    else:
        sections = getattr(draft, "sections", [])
        draft_leftovers = getattr(draft, "leftovers", [])
    section_ids: set[str] = set()
    for s in sections:
        sid = s["id"] if isinstance(s, dict) else getattr(s, "id", None)
        if sid:
            section_ids.add(sid)
    covered_rows: set[str] = set()
    for s in sections:
        rows = s.get("rows") if isinstance(s, dict) else getattr(s, "rows", [])
        for entry in rows or []:
            if isinstance(entry, dict) and entry.get("row"):
                covered_rows.add(entry["row"])
    for lv in draft_leftovers:
        if isinstance(lv, dict):
            for r in lv.get("rows") or []:
                if r:
                    covered_rows.add(r)
            if lv.get("row"):
                covered_rows.add(lv["row"])
    for lv in request.get("leftovers") or []:
        if isinstance(lv, dict) and lv.get("row"):
            covered_rows.add(lv["row"])
    sections_json = json.dumps([s for s in sections if isinstance(s, dict)])
    dl_json = json.dumps([lv for lv in draft_leftovers if isinstance(lv, dict)])
    combined = sections_json + dl_json
    covered_clues: set[str] = {m.group(0) for m in re.finditer(r"G-\d+", combined)}
    cited_q_receipts: set[str] = {m.group(1) for m in re.finditer(r"\b(Q\d+)-R\d+\b", sections_json)}
    request_leftover_ids: set[str] = set()
    for x in request.get("leftovers") or []:
        if isinstance(x, str):
            request_leftover_ids.add(x)
        elif isinstance(x, dict) and x.get("id"):
            request_leftover_ids.add(x["id"])
    missing = []
    for q in request.get("questions") or []:
        qid = q.get("id")
        if not qid:
            continue
        if qid in section_ids or qid in request_leftover_ids:
            continue
        q_rows = set(q.get("rows") or [])
        q_clues = set(q.get("clues") or [])
        if q_rows or q_clues:
            if q_rows <= covered_rows and q_clues <= covered_clues:
                continue
        elif qid in cited_q_receipts:
            continue
        missing.append(qid)
    if not missing:
        return []
    missing_str = "、".join(missing)
    return [{"key": "DX-SECTIONS", "problem": f"以下计划问题既未独立落节，其差额或线索也未被合并覆盖：{missing_str}，请补齐对应章节或将其差额与线索合并入相关章节后再提交。"}]


def _remap_reader_receipts(value: Any, mapping: dict[str, str]) -> Any:
    if isinstance(value, str):
        return re.sub(r"(?<![A-Za-z0-9\-])R(\d{1,2})(?!\d)", lambda found: mapping.get(f"R{found.group(1)}", found.group(0)), value)
    if isinstance(value, dict):
        return {key: item if key in ("id", "quote") else _remap_reader_receipts(item, mapping) for key, item in value.items()}
    if isinstance(value, list):
        return [_remap_reader_receipts(item, mapping) for item in value]
    return value


def _named_fix_sections(issues: list[dict[str, Any]], objections: list[dict[str, Any]], missing: list[str]) -> set[str]:
    text = json.dumps([*issues, *objections, *missing], ensure_ascii=False, default=str)
    return {section for section in re.findall(r"Q\d{1,2}", text)} | {item.get("key") for item in issues if re.fullmatch(r"Q\d{1,2}", str(item.get("key", "")))} | {item.get("section") for item in objections if re.fullmatch(r"Q\d{1,2}", str(item.get("section", "")))}


_FULL_SECTION_KEYS = ("id", "title", "state", "conclusion", "body", "rows")
_ABBR_SECTION_KEYS = ("id", "title", "state")


def fix_step(site: SiteData, check: dict[str, Any], draft: dict[str, Any], reviews: dict[str, Any], errors: dict[str, Any], read: list[dict[str, Any]] | dict[str, list[dict[str, Any]]] | None = None) -> dict[str, Any]:

    receipts: dict[str, dict[str, Any]] = {}
    if isinstance(read, dict):
        verdicts: list[dict[str, Any]] = []
        missing: list[str] = []
        seq = 1
        for shard_key in sorted(set(reviews) | set(read), key=lambda key: (int(match.group(1)) if (match := re.search(r"(\d+)$", key)) else 0, key)):
            review = reviews.get(shard_key)
            parsed_shard = DiagnosisReview.model_validate(review).model_dump(mode="json") if review else {"key": shard_key, "verdicts": [], "missing": []}
            local_map: dict[str, str] = {}
            for entry in read.get(shard_key) or []:
                local = str(entry.get("receipt", ""))
                global_name = f"V-R{seq}"
                seq += 1
                local_map[local] = global_name
                receipts[global_name] = {key: value for key, value in entry.items() if key != "quota"}
            parsed_shard = _remap_reader_receipts(parsed_shard, local_map)
            for verdict in parsed_shard["verdicts"]:
                item = dict(verdict)
                if re.fullmatch(r"N\d+", item.get("id", "")):
                    item["id"] = f"N{sum(1 for old in verdicts if re.fullmatch(r'N\d+', old.get('id', ''))) + 1}"
                verdicts.append(item)
            for item in parsed_shard["missing"]:
                if item not in missing:
                    missing.append(item)
        parsed = {"key": REVIEW_KEY, "verdicts": verdicts, "missing": missing}
    else:
        review = next(iter(reviews.values()), None)
        parsed = DiagnosisReview.model_validate(review).model_dump(mode="json") if review else {"key": REVIEW_KEY, "verdicts": [], "missing": []}
        receipts = {f"V-{entry['receipt']}": {key: value for key, value in entry.items() if key != "quota"} for entry in read or []}
        parsed = _with_reader_receipts(parsed, set(receipts))
    if receipts:
        kept = site.note(FINDINGS_FILE) or {"findings": [], "receipts": {}, "errors": {}}
        site.save_json(FINDINGS_FILE, {**kept, "receipts": {**kept["receipts"], **receipts}})
    claims = {claim["id"]: claim for claim in check.get("claims", [])}
    objections = []
    for verdict in parsed["verdicts"]:
        if verdict["verdict"] == "holds":
            continue
        claim = claims.get(verdict["id"], {})
        objections.append({**verdict, "section": claim.get("section") or verdict["section"], "quote": claim.get("quote") or verdict["quote"]})
    result = {"run_id": site.run_id, "review": parsed, "review_error": {key: str(value)[:300] for key, value in errors.items()}, "objections": objections, "requests": [], "sharded": False}
    if check.get("issues") or objections or parsed["missing"]:
        draft = _report_dump(draft) if draft else {}
        to_fix = _to_fix(draft, check.get("issues", []), objections, parsed["missing"])
        import json as _json

        all_fix_content = _json.dumps({"draft": to_fix, "program": check.get("issues", []), "reader": objections, "missing": parsed["missing"]}, ensure_ascii=False, default=str)
        cited_finding_names = set(re.findall(r"Q\d+-R\d+", all_fix_content))
        all_finding_receipts = _receipts(site)
        finding_receipts = {name: trim_receipt_for_writer(compact_receipt(entry)) for name, entry in all_finding_receipts.items() if name in cited_finding_names}
        base_receipts = {**finding_receipts, **{name: trim_receipt_for_writer(compact_receipt(entry)) for name, entry in receipts.items()}}
        section_targeted = {item.get("key") for item in check.get("issues", [])} | {item.get("section") for item in objections}
        named_sections = [section["id"] for section in draft.get("sections", []) if section["id"] in section_targeted]
        leftover_rows = {row for entry in draft.get("leftovers", []) for row in entry.get("rows", []) if isinstance(row, str)}
        all_draft_rows = {entry.get("row") for section in draft.get("sections", []) for entry in section.get("rows", []) if entry.get("row")} | leftover_rows
        ctx = _context_for(site)

        def _build_fix(row_ids: set[str]) -> dict[str, Any]:
            req: dict[str, Any] = {"key": "FIX", "program": check.get("issues", []), "reader": objections, "missing": parsed["missing"], "receipts": base_receipts, "draft": to_fix, "context": ctx(row_ids, for_review=True)}
            return req

        if not draft or len(named_sections) <= FIX_SHARD_SIZE:
            target_rows = ({entry.get("row") for section in draft.get("sections", []) if section["id"] in section_targeted for entry in section.get("rows", []) if entry.get("row")} | leftover_rows) if draft else set()
            result["requests"] = [_build_fix(target_rows or all_draft_rows)]
            result["sharded"] = bool(result["requests"])
        else:
            named_set = set(named_sections)
            requests: list[dict[str, Any]] = []
            section_chunks = pack_batches(named_sections, max_units=FIX_SHARD_SIZE, max_items=FIX_SHARD_SIZE)
            for shard_idx, chunk in enumerate(section_chunks, start=1):
                chunk_set = set(chunk)
                shard_program = [item for item in check.get("issues", []) if item.get("key") in chunk_set]
                shard_reader = [item for item in objections if item.get("section") in chunk_set]
                shard_draft = {**to_fix, "sections": [{key: section[key] for key in (_FULL_SECTION_KEYS if section["id"] in chunk_set else _ABBR_SECTION_KEYS)} for section in draft["sections"]]}
                payload = {"program": shard_program, "reader": shard_reader, "missing": [], "draft": shard_draft}
                cited = set(re.findall(r"(?:Q\d+-R\d+|V-R\d+)", json.dumps(payload, ensure_ascii=False)))
                if shard_program or shard_reader:
                    row_ids = {entry.get("row") for section in draft["sections"] if section["id"] in chunk for entry in section.get("rows", []) if entry.get("row")}
                    requests.append({"key": f"FIX-S{shard_idx}", "scope": "sections", "target_sections": chunk, **payload, "receipts": {name: value for name, value in base_receipts.items() if name in cited}, "context": ctx(row_ids, for_review=True)})
            global_program = [item for item in check.get("issues", []) if item.get("key") not in named_set]
            global_reader = [item for item in objections if item.get("section") not in named_set]
            if global_program or global_reader or parsed["missing"]:
                global_section_ids = _named_fix_sections(global_program, global_reader, parsed["missing"])
                exclusive_global_ids = global_section_ids - named_set
                global_draft = {**to_fix, "leftovers": draft.get("leftovers", []), "sections": [{key: section[key] for key in (_FULL_SECTION_KEYS if section["id"] in exclusive_global_ids else _ABBR_SECTION_KEYS)} for section in draft["sections"]]}
                payload = {"program": global_program, "reader": global_reader, "missing": parsed["missing"], "draft": global_draft}
                cited = set(re.findall(r"(?:Q\d+-R\d+|V-R\d+)", json.dumps(payload, ensure_ascii=False)))
                global_rows = {entry.get("row") for section in draft["sections"] if section["id"] in exclusive_global_ids for entry in section.get("rows", []) if entry.get("row")} | leftover_rows
                requests.append({"key": "FIX-G", "scope": "global", **payload, "receipts": {name: value for name, value in base_receipts.items() if name in cited}, "context": ctx(global_rows, for_review=True)})
            if requests:
                result["requests"] = requests
                result["sharded"] = True
            else:
                result["requests"] = [_build_fix(all_draft_rows)]
                result["sharded"] = bool(result["requests"])
    result["reader_receipts"] = receipts
    site.save_json("analysis/diagnosis-fix.json", result)
    return result


def _to_fix(draft: dict[str, Any], issues: list[dict[str, str]], objections: list[dict[str, Any]], missing: list[str]) -> dict[str, Any]:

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
        "sections": [{key: section[key] for key in (_FULL_SECTION_KEYS if section["id"] in named else _ABBR_SECTION_KEYS)} for section in draft["sections"]],
        "asks": draft["asks"],
        "actions": draft["actions"],
    }


def apply_patch(report: dict[str, Any], patch: dict[str, Any]) -> dict[str, Any]:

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
    report["leftovers"] = [entry for entry in report["leftovers"] if entry["rows"] or entry.get("clues")]
    for section in report["sections"]:
        section["rows"] = [entry for entry in section["rows"] if entry["row"] not in newly_left]
    for field, entries in (("asks", parsed.asks), ("actions", parsed.actions)):
        new = {entry.id: entry.model_dump(mode="json") for entry in entries}
        report[field] = [entry for entry in [new.pop(entry["id"], entry) for entry in report[field]] + list(new.values()) if entry["id"] not in parsed.drop]
    return report


def _units(report: dict[str, Any], numbers: Numbers) -> list[str]:

    pieces = [paragraph for _where, text in _parts(report) for paragraph in _paragraphs(text)]
    pieces += [section["title"] for section in report["sections"]]
    pieces += [text for _where, text in _conclusions(report)]
    pieces += [str(value) for field in ("actions", "asks") for entry in report[field] for value in entry.values() if isinstance(value, str)]
    return [re.sub(r"\s+", "", shown(piece, numbers)) for piece in pieces]


def still_open(objections: list[dict[str, Any]], before: dict[str, Any], after: dict[str, Any], numbers: Numbers) -> list[dict[str, Any]]:

    old, new = _units(before, numbers), set(_units(after, numbers))
    found = []
    for objection in objections:
        quote = re.sub(r"\s+", "", shown(objection["quote"], numbers))
        if quote and any(quote in piece and piece in new for piece in old):
            found.append(objection)
    return found


def settle_step(site: SiteData, draft: dict[str, Any], check: dict[str, Any], fix: dict[str, Any], patches: dict[str, Any], patch_errors: dict[str, Any], written: dict[str, Any]) -> dict[str, Any]:

    from .diagnosis_choice import write_choice_book
    from .diagnosis_page import write_pages

    # The reader's receipts as the fix kept them with the findings' (the same ones again when it wrote them there).
    numbers = numbers_of(site, {**_receipts(site), **(fix.get("reader_receipts") or {})})
    report = _report_dump(draft)
    before = [{"key": item["key"], "problem": item["problem"]} for item in check.get("issues", [])]
    kept: list[str] = []
    section_patches = sorted(((key, value) for key, value in patches.items() if value and str(key).startswith("FIX-S")), key=lambda item: (int(re.sub(r"\D", "", str(item[0])) or 0), str(item[0])))
    other_patches = sorted((key, value) for key, value in patches.items() if value and not str(key).startswith("FIX-S"))
    for _key, patch in [*other_patches, *section_patches]:
        report = apply_patch(report, patch)
        kept.extend(DiagnosisPatch.model_validate(patch).kept)
    for section in report["sections"]:
        section["rows"] = [entry for entry in section["rows"] if entry["row"] in numbers.rows]
    # A question the inputs may answer, or one too many, is no longer asked: it stands in the register as what would replace an assumption.
    limit = max_asks_of(site)
    report["asks"], merged = settle_asks(report, numbers, limit)
    if merged:
        dropped = {ask["id"]: None for ask in merged}
        for section in report["sections"]:
            _remap_section(section, dropped, {})
    merged += not_asked(_findings(site), [*report["asks"], *merged], limit)
    issues, hints = check_report(report, numbers, limit, _placed(site))
    req = written.get("request") if isinstance(written, dict) and isinstance(written.get("request"), dict) else (written if isinstance(written, dict) else {})
    issues = [*issues, *_dx_sections_issues(report, req)]
    open_objections = still_open(fix.get("objections", []), _report_dump(draft), report, numbers)
    verdicts = {entry["id"]: entry["verdict"] for entry in (fix.get("review") or {}).get("verdicts", [])}
    final = {"run_id": site.run_id, "kind": written.get("kind") or "direct", "report": report, "merged_asks": merged, "register": load_register(site), "evidence": {section["id"]: evidence_check(section, numbers) for section in report["sections"]}, "check": {"before": before, "issues": issues, "hints": hints}, "review": fix.get("review") or {}, "objections": fix.get("objections", []), "open_objections": open_objections, "first_page": [{"id": entry["id"], "quote": entry["quote"], "verdict": verdicts.get(entry["id"], "")} for entry in check.get("claims", []) if entry["kind"] == FIRST_KIND], "not_followed": kept, "errors": {**fix.get("review_error", {}), **{key: str(value)[:300] for key, value in patch_errors.items()}}}
    site.save_json(FINAL_FILE, final)
    files = [*write_pages(site, final, numbers), write_choice_book(site, final, numbers)]
    counts = {"sections": len(report["sections"]), "concluded": sum(1 for section in report["sections"] if section["conclusion"]), "states_capped": sum(1 for value in final["evidence"].values() if value["state"] != value["model"]), "drops_short": sum(1 for value in final["evidence"].values() if value["drop_short"]), "assumptions": len(final["register"]["assumptions"]), "asks": len(report["asks"]), "asked_facts": sum(facts_asked(ask["question"]) for ask in report["asks"]), "merged_asks": len(merged), "actions": len(report["actions"]), "claims": len(check.get("claims", [])), "issues_before": len(before), "issues_after": len(issues), "hints": len(hints), "objections": len(fix.get("objections", [])), "open_objections": len(open_objections), "first_page": len(final["first_page"]), "first_page_not_reread": sum(1 for item in first_page_items(report["headline"], numbers) if item["objects"] and not reread(item, numbers).startswith("复核员"))}
    return {"run_id": site.run_id, "counts": counts, "files": files, "output_artifacts": [{"path": path} for path in files]}


__all__ = [
    "ASK_TOOL_CALLS",
    "FINAL_FILE",
    "OPTIONS_FILE",
    "REVIEW_TOOL_CALLS",
    "WRITE_SHARD_THRESHOLD",
    "REVIEW_SHARD_SIZE",
    "FIX_SHARD_SIZE",
    "Action",
    "Ask",
    "apply_patch",
    "check_report",
    "check_step",
    "cites_of",
    "compact_receipt",
    "conclusion_text",
    "copy_source",
    "finding_step",
    "fix_step",
    "max_asks_of",
    "number_claims",
    "patched_finding",
    "plan_step",
    "section_draft_issues",
    "settle_step",
    "synth_request_step",
    "assemble_step",
    "shown",
    "still_open",
    "write_step",
]
