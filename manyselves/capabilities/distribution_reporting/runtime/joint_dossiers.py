"""Per-object dossiers for the joint (Cross) review.

One observed object (a cabinet, a circuit, a transformer) is often used by
several modules, each from its own angle.  Instead of handing the joint
review the full text of five modules, the program gathers, per object, the
facts and every module's judgments with a short prose excerpt, and sends the
joint review only the objects that need a joint look.

Everything here follows the fixed input structure, not one run's data: the
object is the room/cabinet identity the mappers read from fixed columns
(normalized so spelling variants align), a quantity is a mapper-declared
measurement, and the keep rules carry no tuned thresholds.  Missing objects
are never merged; when in doubt a dossier is kept rather than dropped.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .models.agentic import ModuleSubmission
from .observation_ledger import build_observation_ledger
from .photo_reading import load_photo_readings, reading_label
from .research.project_evidence import ProjectEvidenceIndex

EXCERPT_CHARS = 240
ATTENTION = {"concern", "undetermined"}
CONFLICT_REASONS = {"same_quantity_differs", "photo_conflicts_record"}
JUDGED_DIFFERENTLY = "same_fact_differs"
UNIDENTIFIED_PREFIXES = ("未注明",)

def object_key(subject: str) -> str:
    """Normalized object identity; spelling variants of one cabinet align.

    Width, spaces and "1号"/"1#" are unified.  A subject without a stated room
    keeps its raw text, so unidentified objects are never merged together.
    """
    text = unicodedata.normalize("NFKC", subject).strip()
    if text.startswith(UNIDENTIFIED_PREFIXES):
        return f"raw:{subject}"
    text = re.sub(r"\s+", "", text)
    text = re.sub(r"(\d)号", r"\1#", text)
    return text.lower()

SAME_RECORD_ROW = "同一记录行"
SAME_NAME = "同一对象名称"

def object_level(facts: Iterable[Mapping[str, Any]]) -> str:
    """How far facts grouped under one object name are known to be one unit.

    Facts on one record row of the table describe one unit; facts that only
    share the object's name (different sheets or rows) may be one unit or only
    entries of one place with the same name.
    """
    rows = {fact.get("record_row") for fact in facts}
    return SAME_RECORD_ROW if len(rows) == 1 and None not in rows else SAME_NAME

@dataclass
class _Dossier:
    subject: str
    facts: dict[str, dict] = field(default_factory=dict)
    judgments: list[dict] = field(default_factory=list)
    subjects: set[str] = field(default_factory=set)
    quantities: dict[tuple[str, str], dict[str, set[float]]] = field(default_factory=dict)

def _get_module_dispositions(judgments: list[dict]) -> dict[str, set[str]]:
    m = {}
    for j in judgments:
        m.setdefault(j["module_id"], set()).add(j["disposition"])
    return m

def _differing_quantities(found: _Dossier) -> list[dict]:
    """Same quantity read from two sheets with different values: state the basis."""
    differing = []
    for (q, u), by_sheet in sorted(found.quantities.items()):
        vals = {v for sv in by_sheet.values() for v in sv}
        if len(by_sheet) >= 2 and len(vals) >= 2:
            differing.append({"quantity": q, "unit": u, "values_by_sheet": {s: sorted(v) for s, v in sorted(by_sheet.items())}})
    return differing

def _facts_judged_differently(found: _Dossier) -> list[dict]:
    """One fact judged by two or more modules with different dispositions.

    These are laid side by side for the reviewers, who decide whether they
    contradict.  Different modules judging different facts of one object
    differently is normal: each looks at its own checkpoint, and those
    judgments complement each other.
    """
    conflicting = []
    for eid in sorted(found.facts):
        cited = [j for j in found.judgments if eid in j["evidence_ids"]]
        by_m = _get_module_dispositions(cited)
        if len(by_m) >= 2 and len({frozenset(v) for v in by_m.values()}) > 1:
            conflicting.append({"evidence_id": eid, "judgments": [{k: j[k] for k in ("module_id", "row_id", "disposition") if k in j} for j in cited]})
    return conflicting

def _excerpt(narrative: str, anchor: str) -> str:
    if not anchor:
        return ""
    start = narrative.find(anchor)
    if start < 0:
        return ""
    half = max(0, (EXCERPT_CHARS - len(anchor)) // 2)
    begin = max(0, start - half)
    end = min(len(narrative), start + len(anchor) + half)
    return ("…" if begin else "") + narrative[begin:end].strip() + ("…" if end < len(narrative) else "")

def _get_dossier_reasons(found: _Dossier, judged_diff: list[dict], differing: list[dict], photo_confl: list[dict]) -> list[str]:
    by_m = _get_module_dispositions(found.judgments)
    r = []
    if len(by_m) >= 2 and len({frozenset(v) for v in by_m.values()}) > 1:
        r.append("modules_disagree")
    if sum(1 for v in by_m.values() if v & ATTENTION) >= 2:
        r.append("several_modules_raise_attention")
    if judged_diff:
        r.append(JUDGED_DIFFERENTLY)
    if differing:
        r.append("same_quantity_differs")
    if photo_confl:
        r.append("photo_conflicts_record")
    return r

def build_joint_dossiers(workspace: Path, run_id: str, modules: Mapping[str, ModuleSubmission]) -> list[dict]:
    """Dossiers from module submissions; see ``build_dossiers``."""
    judgments = []
    for module_id, module in modules.items():
        for part_id, part in module.assessments.items():
            narrative = module.submodule_narratives.get(part_id, "")
            for record in part.records or []:
                judgment = {"module_id": module_id, "submodule_id": part_id, "evidence_ids": list(record.evidence_ids), "disposition": record.disposition, "excerpt": _excerpt(narrative, record.narrative_anchor)}
                if record.action_anchor:
                    judgment["action_excerpt"] = _excerpt(narrative, record.action_anchor)
                judgments.append(judgment)
    return build_dossiers(workspace, run_id, judgments)

def build_dossiers(workspace: Path, run_id: str, judgments: list[dict]) -> list[dict]:
    """Objects used by two or more modules whose judgments need a joint look.

    ``judgments`` are per-judgment records with ``module_id``,
    ``submodule_id``, ``evidence_ids`` and ``disposition``; other keys (an
    excerpt, a row id) are carried into the dossier as they are.

    Kept when the judgments from different modules differ, when two or more
    modules raise a concern or leave the object undetermined (their actions and
    explanations must fit together), or when one quantity is read with
    different values from two sheets (the report must state each basis), or
    when a photo read in this run conflicts with the record it is bound to.
    """
    index = ProjectEvidenceIndex(workspace, run_id)
    if not index.path.is_file():
        return []
    items = {item.id: item for item in index.items()}
    ledger = build_observation_ledger(workspace, run_id)
    labels = ledger.shared_labels() if ledger is not None else {}
    photo_readings = load_photo_readings(workspace, run_id)
    dossiers: dict[str, _Dossier] = {}
    def dossier_for(eid: str) -> _Dossier | None:
        item = items.get(eid)
        if not item:
            return None
        found = dossiers.setdefault(object_key(item.subject), _Dossier(item.subject))
        found.subjects.add(item.subject)
        if eid in found.facts:
            return found
        sheet = item.source.sheet or item.source.path.as_posix()
        for m in item.measurements:
            if m.value is not None:
                found.quantities.setdefault((m.quantity, m.unit), {}).setdefault(sheet, set()).add(m.value)
        fact = {"evidence_id": eid, "module_id": item.module_id, "submodule_id": item.submodule_id, "fact": item.fact, "sheet": sheet}
        if item.value is not None:
            fact.update({"value": item.value, "unit": item.unit})
        if item.observed_at:
            fact["observed_at"] = item.observed_at
        if item.source.row:
            fact["record_row"] = f"{item.source.file_id}:{sheet}!{item.source.row}"
        if item.photo_refs:
            fact["photo_ids"] = list(item.photo_refs)
            read = [photo_readings[ref] for ref in item.photo_refs if ref in photo_readings]
            if read:
                fact["photo_readings"] = [reading_label(r) for r in read]
                if any(r.record_match == "conflicts" for r in read):
                    fact["photo_conflicts"] = True
        if eid in labels:
            fact["shared"] = labels[eid]
        found.facts[eid] = fact
        return found
    for item in items.values():
        if item.module_id:
            dossier_for(item.id)
    for record in judgments:
        touched = {id(found): found for eid in record["evidence_ids"] if (found := dossier_for(eid)) is not None}
        for found in touched.values():
            judgment = {**record, "evidence_ids": [e for e in record["evidence_ids"] if e in found.facts]}
            found.judgments.append(judgment)
    selected: list[dict] = []
    for _key, found in sorted(dossiers.items()):
        judged_diff = _facts_judged_differently(found)
        differing = _differing_quantities(found)
        photo_confl = [f for f in found.facts.values() if f.get("photo_conflicts")]
        reasons = _get_dossier_reasons(found, judged_diff, differing, photo_confl)
        if not reasons:
            continue
        fact_mods = {f["module_id"] for f in found.facts.values() if f["module_id"]}
        judged_mods = {j["module_id"] for j in found.judgments}
        submods = {(j["module_id"], j["submodule_id"]) for j in found.judgments}
        if differing:
            submods |= {(f["module_id"], f["submodule_id"]) for f in found.facts.values() if f["module_id"] and f["submodule_id"]}
        submods |= {(f["module_id"], f["submodule_id"]) for f in photo_confl if f["module_id"] and f["submodule_id"]}
        confl_mods = {f["module_id"] for f in photo_confl if f["module_id"]}
        dossier = {
            "subject": found.subject,
            "reasons": reasons,
            "module_ids": sorted(judged_mods | (fact_mods if differing else set()) | confl_mods),
            "submodules": [{"module_id": m, "submodule_id": s} for m, s in sorted(submods)],
            "facts": sorted(found.facts.values(), key=lambda x: x["evidence_id"]),
            "judgments": found.judgments,
            "kind": "conflict" if set(reasons) & CONFLICT_REASONS else "judged_differently" if judged_diff else "complement",
            "level": object_level(found.facts.values()),
        }
        if judged_diff:
            dossier["facts_judged_differently"] = judged_diff
        if len(found.subjects) > 1:
            dossier["subject_spellings"] = sorted(found.subjects)
        if differing:
            dossier["differing_quantities"] = differing
        selected.append(dossier)
    for number, dossier in enumerate(selected, start=1):
        dossier["dossier_id"] = f"D-{number:03d}"
    return selected

__all__ = ["JUDGED_DIFFERENTLY", "SAME_NAME", "SAME_RECORD_ROW", "object_level", "CONFLICT_REASONS", "build_dossiers", "build_joint_dossiers", "object_key"]
