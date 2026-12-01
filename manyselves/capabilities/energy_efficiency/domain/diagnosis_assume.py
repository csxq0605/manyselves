"""The register of assumptions a diagnosis stands on while the facts are missing.

A diagnosis that waits for every fact decides nothing.  Where the data and
the confirmed answers do not settle a point, it is decided under a
registered assumption: what is taken as given, where that comes from, what
changes if it is not so, and which record replaces it (the columns of
EveryMe 0.6 ``foundation_config`` ``assumptions``; its values are not
copied).  The model drafts the register once, right after the reading; the
program keeps an entry only when its basis is there: a confirmed survey
answer or an excerpt of the knowledge base quoted word for word, or
something the program computed.  What has no basis is listed as not
registered and never filled in.

A person may change an entry once in the choice book (sheet 假设表): a new
run takes the changed register as it is, and the formal report writes the
sections that stand on a changed entry again.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import openpyxl
import yaml

from .diagnosis_base import BASE_KEY, HANDLE, UNIT, Numbers, load_base, matches
from .diagnosis_forms import RegisterDraft
from .ledger import compose
from .specs import quote_found
from .store import SiteData, read_json, write_json

REGISTER_FILE = "analysis/diagnosis-assumptions.json"
REGISTER_KEY = "DIAG-AS"
PERSON_REGISTER = "energy-assumptions"  # the folder of the run a person's changed register is frozen into
SHEET = "假设表"
ID, TOPIC, ABOUT, RULE, OTHER, BASIS, SENSITIVITY, REPLACES, USED, BY, CHANGE, WHY = (
    "编号",
    "题目",
    "对象",
    "这次按什么算",
    "另一种取法",
    "依据",
    "换一种取法会变什么",
    "拿到什么就换掉",
    "用在哪几题",
    "谁定的",
    "改成",
    "改的理由",
)
COLUMNS = (ID, TOPIC, ABOUT, RULE, OTHER, BASIS, SENSITIVITY, REPLACES, USED, BY, CHANGE, WHY)
UNREGISTERED = "未登记"
ORIGINS = {"model": "模型起草", "person": "人改的"}
_BASIS = re.compile(r"([^「」；]+?)\s*(?:「([^」]*)」)?(?:；|$)")


def knowledge() -> list[dict[str, Any]]:
    """The knowledge-base excerpts this pack carries, as entries an assumption may rest on (KB-…): verbatim, never a value of a site."""

    folder = Path(__file__).parent
    competing = yaml.safe_load((folder / "kb_competing.yaml").read_text(encoding="utf-8"))
    categories = yaml.safe_load((folder / "kb_categories.yaml").read_text(encoding="utf-8"))
    found = [{"id": f"KB-{row['id']}", "topic": row["phenomenon"], "text": f"必须保留的竞争解释：{row['competing']}。最小鉴别记录或试验：{row['minimal']}"} for row in competing["rows"]]
    found += [{"id": f"KB-{entry['id']}", "topic": entry["title"], "text": f"辨识范围：{entry['scope']} 常见误判：{entry['pitfalls']}"} for entry in categories["categories"]]
    return found


def _words(entry: dict[str, Any]) -> str:
    """What a quote of this entry is checked against."""

    return " ".join(str(entry.get(key) or "") for key in ("topic", "answer", "quote", "text"))


def _basis_problem(source: dict[str, Any], numbers: Numbers) -> str | None:
    entry = numbers.entries.get(source["id"])
    if entry is None:
        return f"依据 {source['id']} 没有这个编号"
    if not isinstance(entry, dict):
        return None
    if "answer" in entry or "attribute" in entry:
        if entry.get("confirmed") is not True:
            return f"依据 {source['id']} 还没核实，不能拿来登记假设"
        if not quote_found(source["quote"], _words(entry)):
            return f"依据 {source['id']} 的原话对不上：照抄答复里的话"
    elif source["id"].startswith("KB-") and not quote_found(source["quote"], _words(entry)):
        return f"依据 {source['id']} 的原话对不上：照抄知识库里的话"
    return None


def check_register(draft: dict[str, Any], numbers: Numbers) -> dict[str, Any]:
    """The entries whose basis is there; the others are listed with what is wrong, never repaired."""

    parsed = RegisterDraft.model_validate(draft)
    kept: list[dict[str, Any]] = []
    refused: list[dict[str, Any]] = []
    for entry in parsed.assumptions:
        value = entry.model_dump(mode="json")
        problems = [problem for source in value["basis"] if (problem := _basis_problem(source, numbers))]
        if not value["basis"]:
            problems.append("没有写依据")
        if any(other["id"] == value["id"] for other in kept):
            problems.append(f"{value['id']} 编号重了")
        pool = set(numbers.pool("PERIOD"))
        for source in value["basis"]:
            pool |= numbers.pool(source["id"])
        loose = [found.group(0) for found in UNIT.finditer(HANDLE.sub(" ", value["rule"])) if not matches(found["number"], pool)]
        if loose:
            problems.append(f"“按什么算”里的 {'、'.join(loose[:3])} 不在它的依据里")
        if problems:
            refused.append({**value, "problems": problems})
        else:
            kept.append({**value, "by": "model"})
    return {"assumptions": kept, "unregistered": [entry.model_dump(mode="json") for entry in parsed.unregistered], "refused": refused}


def load_register(site: SiteData) -> dict[str, Any]:
    path = site.path(REGISTER_FILE)
    return read_json(path) if path.is_file() else {"assumptions": [], "unregistered": [], "refused": []}


def save_register(site: SiteData, register: dict[str, Any]) -> None:
    write_json(site.path(REGISTER_FILE), register)


def numbers_of(site: SiteData, receipts: dict[str, dict[str, Any]] | None = None, register: dict[str, Any] | None = None) -> Numbers:
    return Numbers(load_base(site), compose(site), receipts, register if register is not None else load_register(site))


def assume_step(workspace: Path, run_id: str, draft: dict[str, Any] | None, person_file: Path | None = None) -> dict[str, Any]:
    """Keep the register (a person's as it is, the model's after the check) and make the request the questions are planned from."""

    site = SiteData(workspace, run_id)
    if person_file is not None:
        register = register_from_book(person_file)
    elif draft is not None:
        register = check_register(draft, numbers_of(site, register={}))
    else:
        register = {"assumptions": [], "unregistered": [], "refused": []}
    save_register(site, register)
    base = load_base(site)
    plan_request = {
        "key": BASE_KEY,
        "kind": "diagnosis-plan",
        # The plan is made in a conversation that read the base: its request names the base without sending it again.
        "base": {"differences": len(base["differences"]), "note": "底稿就是上面读过的那一份"},
        "register": sent_register(register),
    }
    counts = {"assumptions": len(register["assumptions"]), "unregistered": len(register["unregistered"]), "refused": len(register["refused"])}
    from .diagnosis import work_budget

    # Trial M (mode work) plans from the same request, with the calls it may share out.
    work_request = {**plan_request, "kind": "diagnosis-work-plan", "budget": work_budget()}
    return {"run_id": run_id, "plan_request": plan_request, "work_request": work_request, "counts": counts}


def sent_register(register: dict[str, Any]) -> dict[str, Any]:
    """The register as the model reads it: what may be used (AS-n), what may not and why."""

    return {
        "assumptions": [{key: value for key, value in entry.items() if value not in ("", [], None)} for entry in register["assumptions"]],
        "unregistered": [*register["unregistered"], *({"topic": entry["topic"], "why": "；".join(entry["problems"])} for entry in register["refused"])],
    }


# The sheet a person reads and may change ---------------------------------------------


def basis_text(entry: dict[str, Any]) -> str:
    return "；".join(source["id"] + (f"「{source['quote']}」" if source["quote"] else "") for source in entry.get("basis", []))


def sheet_rows(register: dict[str, Any], used: dict[str, list[str]]) -> list[list[str]]:
    rows = [
        [
            entry["id"],
            entry["topic"],
            "、".join(entry["about"]),
            entry["rule"],
            entry["other"],
            basis_text(entry),
            entry["sensitivity"],
            entry["replaces_when"],
            "、".join(used.get(entry["id"], [])),
            ORIGINS.get(entry.get("by", "model"), ""),
            "",
            "",
        ]
        for entry in register["assumptions"]
    ]
    missing = [(entry["topic"], entry.get("why", "")) for entry in register["unregistered"]]
    missing += [(entry["topic"], "；".join(entry["problems"])) for entry in register["refused"]]
    for number, (topic, why) in enumerate(missing, start=1):
        rows.append([f"{UNREGISTERED}-{number}", topic, "", "", "", "没有依据，没有登记" + (f"：{why}" if why else ""), "", "", "", "", "", ""])
    return rows


def read_sheet(path: Path) -> list[dict[str, str]]:
    """The register sheet of a choice book, line by line (empty when the book has none)."""

    try:
        book = openpyxl.load_workbook(path, read_only=True, data_only=True)
    except Exception as exc:  # openpyxl raises several kinds for a file that is no workbook
        raise ValueError(f"假设表读不出来（要 .xlsx）：{exc}") from exc
    if SHEET not in book.sheetnames:
        book.close()
        return []
    lines = [[str(cell).strip() if cell is not None else "" for cell in row] for row in book[SHEET].iter_rows(values_only=True)]
    book.close()
    head = next((number for number, line in enumerate(lines) if ID in line and RULE in line), None)
    if head is None:
        raise ValueError(f"{SHEET} 页没有表头（{ID}、{RULE} 等）")
    names = lines[head]
    return [dict(zip(names, line, strict=False)) for line in lines[head + 1 :] if any(line)]


def changes_in(lines: list[dict[str, str]]) -> list[dict[str, str]]:
    """The entries a person wrote something else for."""

    return [{"id": line.get(ID, ""), "topic": line.get(TOPIC, ""), "rule": line[CHANGE], "why": line.get(WHY, "")} for line in lines if line.get(CHANGE)]


def apply_changes(register: dict[str, Any], changes: list[dict[str, str]]) -> dict[str, Any]:
    """The register with the person's words in place: theirs need no basis of the program's."""

    entries = [dict(entry) for entry in register["assumptions"]]
    by_id = {entry["id"]: entry for entry in entries}
    unregistered = [dict(entry) for entry in register["unregistered"]]
    refused = [dict(entry) for entry in register["refused"]]
    taken = [int(re.sub(r"\D", "", entry["id"]) or 0) for entry in entries]
    for change in changes:
        entry = by_id.get(change["id"])
        if entry is not None:
            entry.update({"was": entry["rule"], "rule": change["rule"], "by": "person", "changed_why": change["why"]})
            continue
        number = max(taken, default=0) + 1
        taken.append(number)
        entries.append(
            {
                "id": f"AS-{number}",
                "topic": change["topic"] or "人补的假设",
                "about": [],
                "rule": change["rule"],
                "other": "",
                "basis": [],
                "sensitivity": "",
                "replaces_when": "拿到现场记录就换",
                "by": "person",
                "changed_why": change["why"],
            }
        )
        unregistered = [item for item in unregistered if item["topic"] != change["topic"]]
        refused = [item for item in refused if item["topic"] != change["topic"]]
    return {**register, "assumptions": entries, "unregistered": unregistered, "refused": refused}


def register_from_book(path: Path) -> dict[str, Any]:
    """A register read back from a choice book, with what the person changed in place."""

    lines = read_sheet(path)
    register: dict[str, Any] = {"assumptions": [], "unregistered": [], "refused": []}
    for line in lines:
        if line.get(ID, "").startswith("AS-"):
            basis = [{"id": found.group(1).strip(), "quote": found.group(2) or ""} for found in _BASIS.finditer(line.get(BASIS, "")) if found.group(1).strip()]
            register["assumptions"].append(
                {
                    "id": line[ID],
                    "topic": line.get(TOPIC, ""),
                    "about": [name for name in line.get(ABOUT, "").split("、") if name],
                    "rule": line.get(RULE, ""),
                    "other": line.get(OTHER, ""),
                    "basis": basis,
                    "sensitivity": line.get(SENSITIVITY, ""),
                    "replaces_when": line.get(REPLACES, ""),
                    "by": "person" if line.get(BY) == ORIGINS["person"] else "model",
                }
            )
        elif line.get(TOPIC):
            register["unregistered"].append({"topic": line[TOPIC], "why": line.get(BASIS, "")})
    return apply_changes(register, changes_in(lines))


__all__ = [
    "COLUMNS",
    "PERSON_REGISTER",
    "REGISTER_FILE",
    "REGISTER_KEY",
    "SHEET",
    "apply_changes",
    "assume_step",
    "basis_text",
    "changes_in",
    "check_register",
    "knowledge",
    "load_register",
    "numbers_of",
    "read_sheet",
    "register_from_book",
    "save_register",
    "sent_register",
    "sheet_rows",
]
