"""Cross-module views of the final judgment ledger, built by the program.

The joint dossiers group one object's judgments from every module.  From the
final ledger this module derives three views, without any model:

- ``object_chains``: objects that several modules judged and at least one
  flagged; the chief joins these into cross-module conclusions;
- ``see_also_by_row``: for every row on such an object, the other modules'
  rows on it, so a section can cite them ("见 2.x.x");
- ``conflict_summary``: what is still in conflict after revision (one fact
  judged differently by two modules);
- ``flagged_rows``: every flagged row (concern or undetermined) in one line,
  so an author can see what other modules found beyond its own objects;
- ``checked_relations`` and ``related_rows``: the cross-module relations a
  row records (``relations``: row, relation, reason), kept only when they
  name an existing row of another module and either follow a relation the
  knowledge base's method lists or state their own mechanism and condition
  (marked as not in the knowledge base), and their content for the writer.
  A relation marked 待核实 (pending) is kept when it says which condition is
  still missing;
- ``same_observation_rows`` and ``same_observation_findings``: rows of
  different sections that rest on the same source cells (one observation
  routed to several sections).  They are one record seen from two angles:
  not a relation, counted once, and judged at one level, the owner's.
  ``shared_observation_groups`` takes rows sharing any routed observation,
  not only the same set, for grading and for the chief.

The program only offers candidates it can tell from the fixed structure (the
same fact or object) and checks that a cited row exists.  Whether two rows
bear on each other is the author's judgment, made with the knowledge base's
own method for cross-unit relations.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from ..domain.judgment_ledger import JudgmentRow
from .joint_dossiers import object_level

ATTENTION = {"concern", "undetermined"}


def _row_index(ledger: Mapping[str, Sequence[JudgmentRow]]) -> dict[str, tuple[str, JudgmentRow]]:
    return {row.id: (module_id, row) for module_id, rows in ledger.items() for row in rows}


def _row_ids(dossier: Mapping[str, Any]) -> list[str]:
    return list(dict.fromkeys(j["row_id"] for j in dossier.get("judgments", []) if j.get("row_id")))


def _multi_module(dossier: Mapping[str, Any]) -> bool:
    return len({j["module_id"] for j in dossier.get("judgments", [])}) >= 2


def _row_dict(row: JudgmentRow, include_object: bool = False, include_basis: bool = False, include_risk: bool = True) -> dict[str, Any]:
    d = {
        "row_id": row.id,
        "submodule_id": row.submodule_id,
        "checkpoint": row.checkpoint,
        "disposition": row.disposition,
        "evidence_status": row.evidence_status,
    }
    if include_object:
        d["object"] = row.object
    if include_basis:
        d["basis"] = row.basis
    if include_risk and row.risk_level:
        d["risk_level"] = row.risk_level
    return d


def _observations(row: JudgmentRow, observation_of: Mapping[str, str]) -> frozenset[str]:
    return frozenset(observation_of.get(e, e) for e in row.evidence_ids)


def object_chains(dossiers: Sequence[Mapping[str, Any]], ledger: Mapping[str, Sequence[JudgmentRow]]) -> list[dict[str, Any]]:
    """Objects judged by two or more modules with at least one flagged row."""

    index = _row_index(ledger)
    return [{"dossier_id": d["dossier_id"], "subject": d["subject"], "level": object_level(f for f in d.get("facts") or () if f["evidence_id"] in (e for _, r in rows for e in r.evidence_ids)), "in_conflict": d.get("kind") == "conflict", "rows": [{**_row_dict(r), "module_id": m} for m, r in rows]} for d in dossiers if _multi_module(d) and (rows := [index[i] for i in _row_ids(d) if i in index]) and any(r.disposition in ATTENTION for _, r in rows)]


def see_also_by_row(dossiers: Sequence[Mapping[str, Any]], ledger: Mapping[str, Sequence[JudgmentRow]]) -> dict[str, list[dict[str, Any]]]:
    """Row id -> the other modules' rows on the same object."""

    index, found = _row_index(ledger), {}
    for dossier in dossiers:
        if _multi_module(dossier):
            rows = [index[row_id] for row_id in _row_ids(dossier) if row_id in index]
            for module_id, row in rows:
                for other_module, other in rows:
                    if other_module != module_id:
                        found.setdefault(row.id, {})[other.id] = _row_dict(other, include_object=True, include_basis=True, include_risk=False)
    return {row_id: list(others.values()) for row_id, others in found.items()}


_DISPOSITION_WORDS = {"concern": "关注", "undetermined": "不能判定", "no_concern": "正常", "not_applicable": "不适用"}


def row_line(row: JudgmentRow) -> str:
    """One row in one line: section, object, checkpoint, how it was judged and what it found."""

    finding = row.hazard if row.disposition == "concern" else (row.gap.missing if row.gap else "")
    level = f"，{row.risk_level}" if row.risk_level else ""
    return f"{row.submodule_id}｜{row.object}｜{row.checkpoint}（{_DISPOSITION_WORDS.get(row.disposition, row.disposition)}{level}）" + (f"：{finding}" if finding else "")


def flagged_rows(ledger: Mapping[str, Sequence[JudgmentRow]]) -> list[dict[str, str]]:
    """Every flagged row in one line: what it found and on which object."""

    return [{"row_id": row.id, "module_id": module_id, "line": row_line(row)} for module_id, rows in ledger.items() for row in rows if row.disposition in ATTENTION]


def relation_names(method: str) -> list[str]:
    """The candidate relations a relation method lists: the first column of its tables."""

    names, table = [], []
    for line in [*method.splitlines(), ""]:
        if line.strip().startswith("|"):
            table.append([cell.strip() for cell in line.strip().strip("|").split("|")])
        else:
            for cells in table[2:]:
                if cells and cells[0] and cells[0] not in names:
                    names.append(cells[0])
            table = []
    return names


def in_knowledge_base(relation: Any, names: Sequence[str]) -> bool:
    """Whether a relation is one the knowledge base's relation method lists."""

    return relation.relation.strip() in set(names)


def same_observation_rows(ledger: Mapping[str, Sequence[JudgmentRow]], observation_of: Mapping[str, str]) -> list[list[JudgmentRow]]:
    """Groups of rows in different sections resting on exactly the same observations.

    Only observations routed to several sections count: two rows citing the
    same plain fact are left to the relation step.
    """

    shared = set(observation_of.values())
    groups: dict[frozenset[str], list[JudgmentRow]] = {}
    for row in (r for rows in ledger.values() for r in rows):
        key = _observations(row, observation_of)
        if key and key <= shared:
            groups.setdefault(key, []).append(row)
    return [rows for rows in groups.values() if len({row.submodule_id for row in rows}) > 1]


def shared_observation_groups(ledger: Mapping[str, Sequence[JudgmentRow]], observation_of: Mapping[str, str]) -> list[list[JudgmentRow]]:
    """For every routed observation, the rows of different sections that cite it.

    A row that cites one copy of a source cell rests on that cell, whatever
    else it also cites, so rows sharing any routed observation are one record
    seen from several sections.  Groups with the same rows are given once.
    """

    by_observation: dict[str, dict[str, JudgmentRow]] = {}
    for row in (r for rows in ledger.values() for r in rows):
        for evidence_id in row.evidence_ids:
            if (obs := observation_of.get(evidence_id)) is not None:
                by_observation.setdefault(obs, {})[row.id] = row
    groups: dict[frozenset[str], list[JudgmentRow]] = {}
    for row_dict in by_observation.values():
        if len({r.submodule_id for r in row_dict.values()}) > 1:
            groups.setdefault(frozenset(row_dict), list(row_dict.values()))
    return list(groups.values())


def same_observation_findings(ledger: Mapping[str, Sequence[JudgmentRow]], observation_of: Mapping[str, str], owner_sections: Mapping[str, str]) -> dict[str, dict[str, dict[str, str]]]:
    """Module -> row -> finding: one observation judged at two levels."""

    by_observation, module_of, owner_set = {}, {}, set(owner_sections)
    for m, rows in ledger.items():
        for row in rows:
            module_of[row.id] = m
            for obs in _observations(row, observation_of) & owner_set:
                if row not in by_observation.setdefault(obs, []):
                    by_observation[obs].append(row)
    findings: dict[str, dict[str, dict[str, str]]] = {}
    for obs, rows in by_observation.items():
        owner_section, owner_rows = owner_sections.get(obs), [r for r in rows if r.submodule_id == owner_sections.get(obs)]
        if not owner_rows or len({r.submodule_id for r in rows}) < 2 or owner_rows[0].disposition != "concern":
            continue
        owner, owner_level = owner_rows[0], (owner_rows[0].risk_level, owner_rows[0].action.priority if owner_rows[0].action else None)
        for row in rows:
            if row.submodule_id == owner_section or row.disposition != "concern":
                continue
            row_level = (row.risk_level, row.action.priority if row.action else None)
            if row_level == owner_level or row.id in findings.get(module_of[row.id], {}):
                continue
            findings.setdefault(module_of[row.id], {})[row.id] = {
                "problem": f"本行与 {owner.submodule_id} 的 {owner.id} 引用了同一个表格单元格（同一观测），那里定为风险{owner.risk_level}、{owner_level[1]}，本行定为风险{row.risk_level}、{row_level[1]}；同一观测在报告里只能有一个当前定级",
                "severity": "blocking",
                "suggestion": f"risk_level 和优先级改成与 {owner.id} 一致，本行只写本节的视角；本行另有事实使定级不同、或认为负责小节定级不对的，在 responses 写明理由和会改变定级的条件",
            }
    return findings


def _relation_drop_reason(relation: Any, owner: dict[str, str], row_id: str, module_id: str, memberships: dict[str, set[int]], names: set[str]) -> str | None:
    if owner.get(relation.row_id) is None:
        return "所引的行不存在"
    if owner[relation.row_id] == module_id:
        return "所引的是本模块的行"
    if row_id != relation.row_id and not memberships.get(row_id, set()).isdisjoint(memberships.get(relation.row_id, ())):
        return "两行引用的是同一个表格单元格（同一观测），是同一记录的两个视角，不是关联"
    if names and relation.relation.strip() not in names and not (relation.mechanism.strip() and relation.condition.strip()):
        return "知识库没有收录这种关联，又没有写机理和成立条件"
    if relation.pending and not relation.missing.strip():
        return "标为待核实，却没有写缺哪项条件"
    return None


def checked_relations(ledger: Mapping[str, Sequence[JudgmentRow]], names: Sequence[str] = (), observation_of: Mapping[str, str] | None = None) -> tuple[dict[str, list[JudgmentRow]], dict[str, list[dict[str, str]]]]:
    """Keep only relations to an existing row of another module, with their grounds."""

    owner = {row.id: module_id for module_id, rows in ledger.items() for row in rows}
    memberships: dict[str, set[int]] = {}
    for gi, group in enumerate(same_observation_rows(ledger, observation_of or {})):
        for row in group:
            memberships.setdefault(row.id, set()).add(gi)
    listed, kept, dropped = set(names), {}, {}
    for module_id, rows in ledger.items():
        kept[module_id] = []
        for row in rows:
            good, dropped_rels = [], []
            for rel in row.relations:
                why = _relation_drop_reason(rel, owner, row.id, module_id, memberships, listed)
                if why is None:
                    good.append(rel)
                else:
                    dropped_rels.append({"row_id": rel.row_id, "relation": rel.relation, "why": why})
            if dropped_rels:
                dropped.setdefault(row.id, []).extend(dropped_rels)
            if len(good) != len(row.relations):
                row = row.model_copy(update={"relations": good})
            kept[module_id].append(row)
    return kept, dropped


def related_rows(rows: Sequence[JudgmentRow], ledger: Mapping[str, Sequence[JudgmentRow]], names: Sequence[str] = ()) -> list[dict[str, Any]]:
    """The other modules' rows joined to this section's rows by a relation, either way."""

    index, own, found = _row_index(ledger), {row.id for row in rows}, {}

    def entry_for(other: JudgmentRow) -> dict[str, Any]:
        d = _row_dict(other, include_object=True, include_basis=True)
        return found.setdefault(other.id, {**d, "for_rows": []})

    for row in rows:
        for relation in row.relations:
            if relation.row_id in index:
                _module, other = index[relation.row_id]
                rel_item = {"row_id": row.id, "relation": relation.relation, "reason": relation.reason}
                if relation.pending:
                    rel_item.update({"status": relation.status, "missing": relation.missing})
                if names and not in_knowledge_base(relation, names):
                    rel_item["in_knowledge_base"] = False
                entry_for(other)["for_rows"].append(rel_item)
    outbound = {(row.id, rel.row_id) for row in rows for rel in row.relations}
    for _m, other in index.values():
        if other.id not in own:
            for rel in other.relations:
                if rel.row_id in own and (rel.row_id, other.id) not in outbound:
                    item = {"row_id": rel.row_id, "relation": rel.relation, "reason": rel.reason, "inbound": True}
                    if rel.pending:
                        item.update({"status": rel.status, "missing": rel.missing})
                    entry_for(other)["for_rows"].append(item)
    return list(found.values())


def unlisted_relations(ledger: Mapping[str, Sequence[JudgmentRow]], names: Sequence[str]) -> list[dict[str, Any]]:
    """Relations the authors drew that the knowledge base's method does not list."""

    index, found = _row_index(ledger), []
    for row in (r for rows in ledger.values() for r in rows):
        for rel in row.relations:
            if not in_knowledge_base(rel, names) and rel.row_id in index:
                _m, other = index[rel.row_id]
                found.append({
                    "relation": rel.relation,
                    "mechanism": rel.mechanism,
                    "condition": rel.condition,
                    "reason": rel.reason,
                    "from": {"row_id": row.id, "submodule_id": row.submodule_id, "checkpoint": row.checkpoint, "rule_refs": list(row.rule_refs)},
                    "to": {"row_id": other.id, "submodule_id": other.submodule_id, "checkpoint": other.checkpoint, "rule_refs": list(other.rule_refs)},
                })
    return found


# Lenses that read the dossiers of facts judged differently.
DOSSIER_LENSES = ("module",)


def unresolved_conflicts(dossiers: Sequence[Mapping[str, Any]], findings_by_row: Mapping[str, Mapping[str, Mapping[str, Any]]]) -> list[Mapping[str, Any]]:
    """The conflicts still open after revision.

    The ones the table shows (a quantity read twice with two values, a photo
    against its record) always count.  Facts several modules still judge
    differently count only when a reviewer reading them raised a blocking
    finding on one of the rows that judge them.
    """

    def has_blocking(row_id: str) -> bool:
        by_lens = findings_by_row.get(row_id) or {}
        return any((by_lens.get(lens) or {}).get("severity") == "blocking" for lens in DOSSIER_LENSES)

    return [d for d in dossiers if d["kind"] == "conflict" or (d["kind"] == "judged_differently" and any(has_blocking(j["row_id"]) for f in d.get("facts_judged_differently") or () for j in f["judgments"] if j.get("row_id")))]


def conflict_summary(dossier: Mapping[str, Any]) -> dict[str, Any]:
    d = {"dossier_id": dossier["dossier_id"], "subject": dossier["subject"], "reasons": list(dossier.get("reasons", []))}
    if dossier.get("facts_judged_differently"):
        d["facts_judged_differently"] = dossier["facts_judged_differently"]
    if dossier.get("differing_quantities"):
        d["differing_quantities"] = dossier["differing_quantities"]
    return d


__all__ = [
    "checked_relations",
    "flagged_rows",
    "in_knowledge_base",
    "unlisted_relations",
    "relation_names",
    "conflict_summary",
    "unresolved_conflicts",
    "object_chains",
    "related_rows",
    "row_line",
    "same_observation_findings",
    "same_observation_rows",
    "shared_observation_groups",
    "see_also_by_row",
]
