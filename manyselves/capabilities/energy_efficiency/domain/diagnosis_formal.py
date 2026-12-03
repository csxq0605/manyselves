"""The formal report of a diagnosis: assembled by the program from what a person chose, once everything is chosen.

A section the person agreed with is printed as the draft has it, with no
model call.  A section is written again only when what the person chose
makes its text wrong: another reference for a kept amount, a main amount
taken out of a section that stays, another conclusion, or a changed
assumption the section stands on.  The writer then gets the choices as
given: it hands in words, the rows, references and decisions are not its to
change, and the program reads the text back against them.  A section not
kept is not printed as one; it is listed with the person's reason.
"""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

from .diagnosis import FINAL_FILE, FINDINGS_FILE, check_report, cites_of, compact_receipt
from .diagnosis_assume import apply_changes, numbers_of, save_register
from .diagnosis_base import HANDLE, Numbers
from .diagnosis_choice import choice_model, load_row_rules, read_choices, require_rows_chosen, select_rows, used_in
from .diagnosis_forms import SUGGESTIONS, Conclusion, DiagnosisReportRequest, SectionRewrite
from .diagnosis_ground import is_evidence, step_order, step_text
from .diagnosis_page import write_pages
from .selection import SelectionError
from .store import DATA_DIR, FROZEN_INPUTS, RunDataError, SiteData, read_json, run_dir, write_json

CHOICE_INPUTS = "energy-selection"
SELECTION_FILE = "analysis/diagnosis-selection.json"
FORMAL_FILE = "analysis/diagnosis-formal.json"


def copy_draft(workspace: Path, source_run_id: str, run_id: str) -> None:
    """Bring the draft and what it was written from into this run."""

    source, target = run_dir(workspace, source_run_id), run_dir(workspace, run_id)
    if not (source / DATA_DIR / FINAL_FILE).is_file():
        raise RunDataError(f"run {source_run_id} has no diagnosis to choose from")
    if not (target / FROZEN_INPUTS).is_dir():
        shutil.copytree(source / FROZEN_INPUTS, target / FROZEN_INPUTS)
    if not (target / DATA_DIR).is_dir():
        staging = target / f"{DATA_DIR}.partial"
        if staging.exists():
            shutil.rmtree(staging)
        shutil.copytree(source / DATA_DIR, staging)
        staging.rename(target / DATA_DIR)


def _receipts(site: SiteData) -> dict[str, dict[str, Any]]:
    path = site.path(FINDINGS_FILE)
    return dict(read_json(path)["receipts"]) if path.is_file() else {}


def load_final(site: SiteData) -> dict[str, Any]:
    """The draft's record; a conclusion written before a field existed has it empty."""

    final = read_json(site.path(FINAL_FILE))
    for section in final["report"]["sections"]:
        if section.get("conclusion"):
            section["conclusion"] = Conclusion.model_validate(section["conclusion"]).model_dump(mode="json")
    return final


def selection_of(workspace: Path, run_id: str, request: DiagnosisReportRequest) -> dict[str, Any]:
    """The person's choices on the frozen draft; refused while a difference has none."""

    site = SiteData(workspace, run_id)
    final = load_final(site)
    model = choice_model(final, numbers_of(site, _receipts(site), final["register"]))
    frozen = run_dir(workspace, run_id) / CHOICE_INPUTS
    chosen = read_choices(frozen / Path(request.marks_file).name, model) if request.marks_file else None
    rules = load_row_rules(frozen / Path(request.rules_file).name) if request.rules_file else None
    selection = select_rows(model, chosen, rules)
    require_rows_chosen(selection, model)
    return selection


def freeze_choices(workspace: Path, run_id: str, request: DiagnosisReportRequest, project_file: Any) -> None:
    """Copy the draft and the person's files into the run and check them; a problem refuses the start and leaves nothing behind."""

    target = run_dir(workspace, run_id)
    frozen = target / CHOICE_INPUTS
    names = [name for name in (request.marks_file, request.rules_file) if name]
    if len({Path(name).name for name in names}) != len(names):
        raise SelectionError("marks_file and rules_file need different file names")
    fresh = [path for path in (frozen, target / DATA_DIR, target / FROZEN_INPUTS) if not path.exists()]
    try:
        copy_draft(workspace, request.source_run_id, run_id)
        frozen.mkdir(parents=True, exist_ok=True)
        for name in names:
            if not (frozen / Path(name).name).is_file():
                shutil.copy2(project_file(name), frozen / Path(name).name)
        selection_of(workspace, run_id, request)
    except Exception:
        for path in fresh:
            shutil.rmtree(path, ignore_errors=True)
        raise


def _rows_of(section: dict[str, Any], selection: dict[str, Any]) -> list[dict[str, Any]]:
    by_row = {entry["row"]: entry for entry in selection["rows"]}
    return [by_row[entry["row"]] for entry in section["rows"]]


def rewrite_reasons(section: dict[str, Any], selection: dict[str, Any], used: list[str]) -> list[str]:
    """Why a printed section cannot stand as the draft has it; empty when it can."""

    decision = next(entry for entry in selection["questions"] if entry["id"] == section["id"])
    if decision["decision"] not in ("keep", "needs_data"):
        return []
    reasons = []
    rows = _rows_of(section, selection)
    for entry in rows:
        if entry["use"] != "carrier":
            continue
        if entry["decision"] == "drop":
            reasons.append(f"{entry['row']} 这个主数人定不保留" + (f"（{entry['note']}）" if entry["note"] else ""))
        elif entry["level_by"] == "person":
            reasons.append(f"{entry['row']} 的参照人改为“{entry['level']}”")
    if decision["conclusion"]:
        reasons.append(f"结论人改为：{decision['conclusion']}")
    changed = {change["id"]: change for change in selection["assumptions"]}
    for name in used:
        if name in changed:
            reasons.append(f"用到的假设 {name} 人改为：{changed[name]['rule']}")
    without = (section.get("conclusion") or {}).get("unregistered", [])
    reasons += [f"原来没有登记的“{change['topic']}”人定为：{change['rule']}" for change in selection["assumptions"] if change["id"] not in used and change["topic"] in without]
    return reasons


def _rewrite_request(section: dict[str, Any], selection: dict[str, Any], reasons: list[str], numbers: Numbers, used: list[str]) -> dict[str, Any]:
    """Everything one section is written again from: its text, the choices as given, the rows, what it cites."""

    rows = []
    for entry in _rows_of(section, selection):
        row = numbers.rows[entry["row"]]
        rows.append(
            {
                "row": entry["row"],
                "use": entry["use"],
                "decision": SUGGESTIONS[entry["decision"]],
                "why": entry["note"],
                **({"reference": entry["level"], "handle": f"{{{{{entry['row']}@{entry['level']}}}}}"} if entry["use"] == "carrier" and entry["decision"] != "drop" else {}),
                "meter": row["meter"],
                "name": numbers.meters.get(row["meter"], {}).get("name", ""),
                "what": row["what"],
                "when": row["when"],
                "levels": row["levels"],
            }
        )
    cited = dict.fromkeys([*cites_of(section["body"]), *((section.get("conclusion") or {}).get("cites") or [])])
    sources = {}
    for name in cited:
        entry = numbers.entries.get(name)
        if name in numbers.receipts:
            sources[name] = compact_receipt(numbers.receipts[name])
        elif isinstance(entry, dict) and name not in numbers.rows and name not in numbers.register:
            sources[name] = {key: value for key, value in entry.items() if key in ("name", "topic", "answer", "confirmed", "inference", "quote", "attribute", "value", "energy_kwh", "reference", "text", "total", "batches")}
    decision = next(entry for entry in selection["questions"] if entry["id"] == section["id"])
    return {
        "key": f"rewrite-{section['id']}",
        "reasons": reasons,
        "decision": SUGGESTIONS[decision["decision"]],
        "conclusion_by_person": decision["conclusion"],
        "note": decision["note"],
        "section": {key: section[key] for key in ("id", "title", "state", "conclusion", "body")},
        "rows": rows,
        "assumptions": [numbers.register[name] for name in used if name in numbers.register],
        "sources": sources,
    }


def choose_step(workspace: Path, run_id: str, request: dict[str, Any]) -> dict[str, Any]:
    """Keep the selection and the register as the person left it, and list the sections to be written again."""

    site = SiteData(workspace, run_id)
    asked = DiagnosisReportRequest.model_validate(request)
    selection = selection_of(workspace, run_id, asked)
    final = load_final(site)
    register = apply_changes(final["register"], selection["assumptions"])
    save_register(site, register)
    write_json(site.path(SELECTION_FILE), selection)
    numbers = numbers_of(site, _receipts(site), register)
    by_section: dict[str, list[str]] = {}
    for name, sections in used_in(final["report"]).items():
        for section in sections:
            by_section.setdefault(section, []).append(name)
    requests = []
    for section in final["report"]["sections"]:
        used = by_section.get(section["id"], [])
        reasons = rewrite_reasons(section, selection, used)
        without = (section.get("conclusion") or {}).get("unregistered", [])
        used += [entry["id"] for entry in register["assumptions"] if entry.get("by") == "person" and entry["topic"] in without and entry["id"] not in used]
        if reasons:
            requests.append(_rewrite_request(section, selection, reasons, numbers, used))
    return {"run_id": run_id, "counts": selection["counts"], "requests": requests, "warnings": selection["warnings"]}


def _rewritten(section: dict[str, Any], rewrite: dict[str, Any], selection: dict[str, Any]) -> dict[str, Any]:
    """The section with the new words and the person's choices: rows, references and uses are the program's to write."""

    value = SectionRewrite.model_validate(rewrite)
    conclusion = dict(section["conclusion"]) if section.get("conclusion") else None
    if conclusion is not None:
        conclusion["text"] = value.conclusion_text
        if value.mechanism.strip():
            conclusion["mechanism"] = value.mechanism
    rows = [{**entry, "level": chosen["level"]} for entry, chosen in zip(section["rows"], _rows_of(section, selection), strict=True)]
    return {**section, "title": value.title, "state": value.state, "conclusion": conclusion, "body": value.body.replace("\\n", "\n"), "rows": rows, "claims": []}


def _handles(text: str) -> list[str]:
    return [handle.strip() for handle in HANDLE.findall(text)]


def _read_back(section: dict[str, Any], asks: list[dict[str, Any]], selection: dict[str, Any], numbers: Numbers) -> list[str]:
    """The program's check of one section by itself, without the main amounts the person took out."""

    chosen = {entry["row"]: entry["decision"] for entry in selection["rows"]}
    rows = [entry for entry in section["rows"] if chosen[entry["row"]] != "drop"]
    report = {"headline": "", "sections": [{**section, "rows": rows}], "limits": "", "asks": asks, "actions": [], "leftovers": []}
    return [item["problem"] for item in check_report(report, numbers)[0] if item["key"] == section["id"]]


def rewrite_issues(section: dict[str, Any], draft: dict[str, Any], asks: list[dict[str, Any]], selection: dict[str, Any], numbers: Numbers) -> list[str]:
    """What the program cannot read back in a section written again and could in the draft, and where it left the person's choices."""

    before_issues = _read_back(draft, asks, selection, numbers)
    found = [problem for problem in _read_back(section, asks, selection, numbers) if problem not in before_issues]
    written = _handles(section["body"])
    for entry in _rows_of(section, selection):
        mentions = [handle for handle in written if handle.split("@")[0].split(".")[0].strip() == entry["row"]]
        if entry["use"] == "carrier" and entry["decision"] != "drop":
            wanted = f"{entry['row']}@{entry['level']}"
            default = numbers.rows[entry["row"]]["default"] == entry["level"]
            if wanted not in [handle.replace(" ", "") for handle in written] and not (default and entry["row"] in written):
                found.append(f"正文没用人定的参照写 {entry['row']}：写 {{{{{wanted}}}}}")
        if entry["decision"] == "drop" and entry["use"] == "carrier" and mentions:
            found.append(f"{entry['row']} 人定不保留，正文里不再用它的数")
    before = {token for token in cites_of(draft["body"])} | {token for token in (draft.get("conclusion") or {}).get("cites", [])}
    added = [token for token in cites_of(section["body"]) if token not in before and token not in numbers.rows and token not in numbers.register and is_evidence(token, numbers)]
    if added:
        found.append(f"加了原来没有的证据 {'、'.join(dict.fromkeys(added))}：只按人定的改写，不添新的证据")
    if draft["state"] != section["state"]:
        found.append("证据状态不随人的选择变：照原来的写")
    return found


def rewrite_problems(workspace: Path, run_id: str, key: str, rewrite: dict[str, Any]) -> list[str]:
    """What the program finds in one section written again (``key`` is its request's)."""

    site = SiteData(workspace, run_id)
    final, selection = load_final(site), read_json(site.path(SELECTION_FILE))
    name = key.removeprefix("rewrite-")
    draft = next(section for section in final["report"]["sections"] if section["id"] == name)
    return rewrite_issues(_rewritten(draft, rewrite, selection), draft, final["report"]["asks"], selection, numbers_of(site, _receipts(site)))


def rewrite_step(workspace: Path, run_id: str, key: str, rewrite: dict[str, Any]) -> dict[str, Any]:
    """Check one section written again; what is wrong goes back once."""

    issues = rewrite_problems(workspace, run_id, key, rewrite)
    return {"key": key, "ok": not issues, "issues": issues, "requests": [{"key": key, "run_id": run_id, "issues": issues}] if issues else []}


def rewritten_step(workspace: Path, run_id: str, key: str, rewrite: dict[str, Any], patches: dict[str, Any]) -> dict[str, Any]:
    """The section as it was handed in last."""

    del workspace, run_id
    return {"key": key, "rewrite": next(iter(patches.values()), None) or rewrite}


def _program_headline(report: dict[str, Any], selection: dict[str, Any], numbers: Numbers) -> str:
    """The first page when the person's choices differ from the draft: the kept conclusions, those that can start now first, by amount."""

    decisions = {entry["id"]: entry for entry in selection["questions"]}
    chosen = {entry["row"]: entry for entry in selection["rows"]}
    parts = []
    for word in ("keep", "needs_data"):
        own = step_order([section for section in report["sections"] if decisions[section["id"]]["decision"] == word], report, numbers, decisions, chosen)
        if not own:
            continue
        parts.append(f"**人定{SUGGESTIONS[word]}的（{len(own)} 件）**")
        lines = []
        for number, section in enumerate(own, start=1):
            said = decisions[section["id"]]["conclusion"] or (section["conclusion"]["text"] if section.get("conclusion") else "")
            step = f"（{step_text(section['id'], report)}）" if word == "keep" else ""
            lines.append(f"{number}. **{section['title']}**{step}" + (f"：{said}" if said else ""))
        parts.append("\n".join(lines))
    return "\n\n".join(parts) or "人没有保留任何一件。"


def formal_step(workspace: Path, run_id: str, choice: dict[str, Any], rewrites: dict[str, Any], errors: dict[str, Any]) -> dict[str, Any]:
    """Assemble and print the formal report: the draft's sections, the ones written again, and the person's decisions."""

    site = SiteData(workspace, run_id)
    final, selection = load_final(site), read_json(site.path(SELECTION_FILE))
    numbers = numbers_of(site, _receipts(site))
    report = {**final["report"], "sections": [dict(section) for section in final["report"]["sections"]]}
    asked = {entry["key"].removeprefix("rewrite-"): entry["reasons"] for entry in choice.get("requests", [])}
    issues: list[dict[str, str]] = []
    written: list[str] = []
    failed: list[str] = []
    for position, section in enumerate(report["sections"]):
        if section["id"] not in asked:
            continue
        draft = section
        result = rewrites.get(f"rewrite-{section['id']}")
        new = _rewritten(draft, result["rewrite"], selection) if result else None
        left = rewrite_issues(new, draft, final["report"]["asks"], selection, numbers) if new else ["没有写成"]
        if new and not left:
            report["sections"][position] = new
            written.append(section["id"])
            continue
        # The draft's words no longer fit what was chosen: only the person's decision and the program's numbers are printed.
        failed.append(section["id"])
        rows = [{**entry, "level": chosen["level"]} for entry, chosen in zip(draft["rows"], _rows_of(draft, selection), strict=True)]
        report["sections"][position] = {**draft, "rows": rows, "conclusion": None, "body": f"这一节要按人的选择改写（{'；'.join(asked[section['id']])}），改写没有通过程序核对，正文没有印；主数和参照按人定的列在下面。", "claims": []}
        issues += [{"key": section["id"], "problem": problem} for problem in left]
    differs = [entry for entry in selection["rows"] if entry["decision"] != entry["suggestion"]]
    if asked or any(entry["decision"] not in ("keep",) for entry in selection["questions"] if entry["id"].startswith("Q")):
        report["headline"] = _program_headline(report, selection, numbers)
    formal = {**final, "run_id": run_id, "source_run_id": selection["source_run_id"], "report": report, "register": apply_changes(final["register"], selection["assumptions"]), "check": {"before": [], "issues": issues, "hints": []}, "open_objections": [item for item in final["open_objections"] if item["section"] not in written], "rewritten": written, "rewrite_failed": failed}
    write_json(site.path(FORMAL_FILE), formal)
    paths = write_pages(site, formal, numbers, selection)
    files = [path.resolve().relative_to(Path(workspace).resolve()).as_posix() for path in paths]
    counts = {**selection["counts"], "differs_from_suggestion": len(differs), "rewritten": len(written), "rewrite_failed": len(failed), "as_drafted": sum(1 for section in report["sections"] if section["id"] not in asked)}
    if errors:
        counts["rewrite_errors"] = len(errors)
    return {"run_id": run_id, "counts": counts, "files": files, "output_artifacts": [{"path": path} for path in files]}


__all__ = [
    "CHOICE_INPUTS",
    "FORMAL_FILE",
    "SELECTION_FILE",
    "choose_step",
    "copy_draft",
    "formal_step",
    "freeze_choices",
    "rewrite_issues",
    "rewrite_reasons",
    "rewrite_step",
    "rewritten_step",
    "selection_of",
]
