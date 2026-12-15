"""LedgerStageTools — mixed into LedgerTools for the cross-module and writing stages."""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from manyselves.kernel.durable import gather_by_key
from manyselves.runtime.files import atomic_write_json

from ..domain.judgment_ledger import CrossReview, JudgmentRow, StoryLine, StoryPlan
from .context_packs import (
    ATTENTION,
    PROJECT_LEVEL,
    Sites,
    brief_row,
    compact,
    compact_row,
    cross_batches,
    project_map,
    writing_groups,
)
from .cross_module import relation_names, same_observation_rows
from .gap_entries import chief_gap_entries, gap_ids, gap_labels
from .observation_ledger import shared_labels
from .photo_reading import load_photo_readings, photo_reading_labels
from .relation_routes import ledger_index
from .report_revision import (
    SECTION_ROWS_NOTE,
    base_dir,
    chief_reading,
    chief_revision,
    kept_units,
    section_input,
)
from .research.fact_context import render_fact_packet
from .research.project_evidence import ProjectEvidenceIndex
from .review_packets import ReviewPackets

CROSS_PREFIX_CHARS = 440_000
RELATE_FACT_CHARS = 60_000
WRITING_GROUP_CHARS = 180_000
WRITING_GROUP_MAX_SECTIONS = 12

LENSES = {"module": "模块切面", "relation": "关联切面"}
_SEVERITY = {"blocking": 2, "minor": 1}


def _plain(value: Any) -> Any:
    return value.model_dump(mode="json") if hasattr(value, "model_dump") else value


def merged_finding(by_lens: Mapping[str, Mapping[str, Any]]) -> dict[str, Any]:
    """One row's findings from several lenses as one finding, each part labelled."""
    parts = [(lens, finding) for lens, finding in by_lens.items() if isinstance(finding, Mapping)]
    if len(parts) == 1:
        return dict(parts[0][1])
    severity = max((str(f.get("severity", "minor")) for _l, f in parts), key=lambda s: _SEVERITY.get(s, 0))

    def joined(field: str) -> str:
        return "；".join(f"（{LENSES.get(lens, lens)}）{f[field]}" for lens, f in parts if f.get(field))

    merged: dict[str, Any] = {"problem": joined("problem"), "severity": severity, "suggestion": joined("suggestion")}
    grounds = {k: v for _l, f in parts for k, v in (f.get("grounds") or {}).items()} if all(isinstance(f.get("grounds", {}), Mapping) for _l, f in parts) else None
    if grounds:
        merged["grounds"] = grounds
    return merged


class LedgerStageTools:
    """Mixed into ``LedgerTools``; uses its workspace, store and references."""

    @staticmethod
    def _read_json(path: Path) -> Any:
        return json.loads(path.read_text(encoding="utf-8"))

    @staticmethod
    def _write_json(path: Path, data: Any) -> Path:
        return atomic_write_json(path, data)

    def _run_dir(self, state: Mapping[str, Any]) -> Path:
        return self.workspace / "Work" / "runs" / str(state["run_id"])

    def _run_json(self, state: Mapping[str, Any], *parts: str) -> Any:
        return self._read_json(self._run_dir(state).joinpath(*parts))

    def _write_run_json(self, state: Mapping[str, Any], data: Any, *parts: str) -> Path:
        return self._write_json(self._run_dir(state).joinpath(*parts), data)

    @staticmethod
    def _dump_rows(rows: Sequence[JudgmentRow]) -> list[dict[str, Any]]:
        return [row.model_dump(mode="json", exclude_none=True) for row in rows]

    @staticmethod
    def _parse_rows(raw: Sequence[Any]) -> list[JudgmentRow]:
        return [JudgmentRow.model_validate(value) for value in raw]

    def _ledger(self, value: Mapping[str, Any]) -> dict[str, list[JudgmentRow]]:
        return {module_id: self._parse_rows(rows) for module_id, rows in value["ledger"].items()}

    def _sites(self, run_id: str) -> Sites:
        return Sites(ProjectEvidenceIndex(self.workspace, run_id).items())

    def _renderer(self, run_id: str, *, for_writer: bool = False, reference: Mapping[str, Any] | None = None):
        if reference is None:
            reference = self._reference(run_id)
        shared = shared_labels(self.workspace, run_id)
        readings = photo_reading_labels(self.workspace, run_id, for_writer=for_writer)
        headers = {(path, sheet): columns for path, sheet, columns in reference.get("column_headers") or []}

        def render(items: Sequence[Any]) -> str:
            if not items:
                return ""
            return render_fact_packet(list(items), "相关", shared=shared, photo_readings=readings, column_headers=headers)

        return render

    def _groups_file(self, run_id: str) -> dict[str, Any]:
        """The judging groups and which group wrote each row (written by build-ledger)."""
        path = self._run_dir({"run_id": run_id}) / "ledger" / "groups.json"
        if not path.is_file():
            return {"groups": {}, "row_groups": {}}
        return self._run_json({"run_id": run_id}, "ledger", "groups.json")

    def _checked_proposals(self, run_id: str, ledger: Mapping[str, Sequence[JudgmentRow]], results: Mapping[str, Any]) -> dict[str, dict[str, list[dict[str, Any]]]]:
        """Valid cross-module review proposals offered to both rows' authors."""
        module_of = {row.id: m for m, rows in ledger.items() for row in rows}
        index = ledger_index(ledger)
        names = set(relation_names(self._relation_method(run_id)))
        observation_of, _owners = self._observation_map(run_id)
        same = {frozenset((a.id, b.id)) for rows in same_observation_rows(ledger, observation_of) for a in rows for b in rows if a.id != b.id}
        related = {frozenset((row.id, relation.row_id)) for rows in ledger.values() for row in rows for relation in row.relations}
        row_groups = self._groups_file(run_id).get("row_groups") or {}
        offers: dict[str, dict[str, list[dict[str, Any]]]] = {}
        kept: list[dict[str, Any]] = []
        dropped: list[dict[str, Any]] = []
        seen: set[tuple[frozenset[str], str]] = set()
        for batch_id, result in results.items():
            for proposal in CrossReview.model_validate(_plain(result) or {}).proposals:
                entry = {"batch_id": batch_id, **proposal.model_dump(mode="json")}
                a, b = proposal.row_id, proposal.other_row_id
                pair = frozenset((a, b))
                if a not in module_of or b not in module_of:
                    why = "所引的行不存在"
                elif module_of[a] == module_of[b]:
                    why = "两行属于同一个模块"
                elif pair in same:
                    why = "两行引用的是同一个表格单元格（同一观测），不是关联"
                elif pair in related:
                    why = "两行已经有关联"
                elif (pair, proposal.relation.strip()) in seen:
                    why = "重复的提议"
                elif proposal.relation.strip() not in names and not (proposal.mechanism.strip() and proposal.condition.strip()):
                    why = "知识库没有收录这种关联，又没有写机理和成立条件"
                else:
                    seen.add((pair, proposal.relation.strip()))
                    kept.append(entry)
                    for own, other in ((a, b), (b, a)):
                        group_id = row_groups.get(own, module_of[own])
                        offers.setdefault(group_id, {}).setdefault(own, []).append(
                            compact({"row_id": other, "relation": proposal.relation, "reason": proposal.reason, "mechanism": proposal.mechanism, "condition": proposal.condition, "other_row": compact_row(index[other])})
                        )
                    continue
                dropped.append({**entry, "why": why})
        self._write_run_json({"run_id": run_id}, {"kept": kept, "dropped": dropped}, "ledger", "cross-proposals.json")
        return offers

    def plan_relate(self, value: dict[str, Any]) -> dict[str, Any]:
        """One relate turn per judging group with candidate rows and their records."""
        context = value["context"]
        built = value["ledger"]
        run_id = context["run_id"]
        ledger = self._ledger(built)
        module_of = {row.id: m for m, rows in ledger.items() for row in rows}
        index = ledger_index(ledger)
        names = set(relation_names(self._relation_method(run_id)))
        row_groups = self._groups_file(run_id).get("row_groups") or {}
        sites = self._sites(run_id)
        render = self._renderer(run_id)
        flagged = [row for rows in ledger.values() for row in rows if row.disposition in ATTENTION]
        items = []
        candidates: dict[str, dict[str, list[str]]] = {}
        for own_item in value.get("own_items") or []:
            group_id = own_item.get("group_id") or own_item["module_id"]
            module_id = own_item["module_id"]
            item = {**own_item, "relation_names": sorted(names) or own_item.get("relation_names", [])}
            mine = [row for row in ledger.get(module_id, []) if row_groups.get(row.id, group_id) == group_id]
            item["own_rows"] = [compact_row(row) for row in mine]
            related = list(dict.fromkeys(other["row_id"] for others in (own_item.get("related") or {}).values() for other in others if other.get("row_id") in index))
            places = {p for row in mine for p in sites.row_places(row)} - {PROJECT_LEVEL}
            seen = set(related)
            same_room = [row.id for row in flagged if module_of[row.id] != module_id and row.id not in seen and places & set(sites.row_places(row))]
            cited: list[Any] = []
            cited_ids: set[str] = set()
            kept_room: list[str] = []
            size = 0
            for own_row in mine:
                new = [sites.items[e] for e in own_row.evidence_ids if e in sites.items and e not in cited_ids]
                if new:
                    cited.extend(new)
                    cited_ids.update(record.id for record in new)
                    size += len(render(new))
            for row_id in [*related, *same_room]:
                new = [sites.items[e] for e in index[row_id].evidence_ids if e in sites.items and e not in cited_ids]
                cost = len(render(new)) if new else 0
                if row_id in same_room:
                    if size + cost > RELATE_FACT_CHARS:
                        continue
                    kept_room.append(row_id)
                cited.extend(new)
                cited_ids.update(record.id for record in new)
                size += cost
            if kept_room:
                item["same_room"] = {row_id: brief_row(index[row_id]) for row_id in kept_room}
            item["facts"] = render(cited) or "（这些行没有引用记录）"
            candidates[group_id] = {"related": related, "same_room": kept_room}
            items.append(item)
        self.store.write_json(f"Work/runs/{run_id}/ledger/relate-candidates.json", candidates)
        return {"relate_items": items}

    def plan_module_review(self, value: dict[str, Any]) -> dict[str, Any]:
        """Module review items from the built ledger and the final readings."""
        context = value["context"]
        related = value["ledger"]
        run_id = context["run_id"]
        ledger = self._ledger(related)
        reference = self._reference(run_id)
        readings = load_photo_readings(self.workspace, run_id)
        elsewhere = self._data_elsewhere(run_id, ledger)
        sites = self._sites(run_id)
        packets = ReviewPackets(self, run_id, ledger, reference, elsewhere, sites)
        stored = self._groups_file(run_id)
        groups = stored.get("groups") or {}
        row_groups = stored.get("row_groups") or {}
        review_items: list[dict[str, Any]] = []
        for module in context["modules"]:
            module_id = module["module_id"]
            module_rows = list(ledger[module_id])
            mod_groups = [gid for gid, group in groups.items() if group.get("module_id") == module_id]
            program = (related.get("program_findings") or {}).get(module_id, {})

            if len(mod_groups) <= 1:
                items_to_emit = [
                    (mod_groups[0] if mod_groups else module_id, module_rows, program, False)
                ]
            else:
                all_row_ids = {row.id for row in module_rows}
                buckets: dict[str, list] = {gid: [] for gid in mod_groups}
                for row in module_rows:
                    assigned_gid = row_groups.get(row.id, mod_groups[0])
                    if assigned_gid in buckets:
                        buckets[assigned_gid].append(row)
                items_to_emit = []
                for gid in mod_groups:
                    group_rows = buckets[gid]
                    if not group_rows:
                        continue
                    row_ids = {row.id for row in group_rows}
                    evidence_ids = {evidence for row in group_rows for evidence in row.evidence_ids}
                    group_program = {
                        target: finding
                        for target, finding in program.items()
                        if target in row_ids
                        or target in evidence_ids
                        or (not items_to_emit and target not in all_row_ids)
                    }
                    items_to_emit.append((gid, group_rows, group_program, True))
                if not items_to_emit:
                    items_to_emit = [(mod_groups[0], module_rows, program, True)]

            for gid, rows_for_item, program_for_item, pass_rows in items_to_emit:
                review_items.append(
                    {
                        "run_id": run_id,
                        "group_id": gid,
                        "module_id": module_id,
                        "title": module["title"],
                        "program_findings": program_for_item,
                        "photos": self._photos_to_check(rows_for_item, reference, readings),
                        **(packets.packet(module_id, rows=rows_for_item) if pass_rows else packets.packet(module_id)),
                    }
                )
        return {"review_items": review_items}

    def plan_cross_review(self, value: dict[str, Any]) -> dict[str, Any]:
        """Discovery and audit slices from the same ledger as module review."""
        context = value["context"]
        related = value["ledger"]
        run_id = context["run_id"]
        ledger = self._ledger(related)
        reference = self._reference(run_id)
        sites = self._sites(run_id)
        render = self._renderer(run_id, reference=reference)
        review_items = value.get("review_items") or []
        method = self._relation_method(run_id) or "（知识库没有关联方法）"
        relation_map = project_map(sites, ledger, with_relations=True)
        cross_items = [{"run_id": run_id, "map": relation_map, "relation_method": method, **batch} for batch in cross_batches(ledger, sites, render, prefix_chars=CROSS_PREFIX_CHARS)]
        lenses = {"cases": {item["group_id"]: item["cases"] for item in review_items if item.get("cases")}}
        lenses["cross"] = [{"batch_id": b["batch_id"], "relations": b["relations"], "focus_rows": b["focus_rows"]} for b in cross_items]
        self.store.write_json(f"Work/runs/{run_id}/ledger/review-lenses.json", lenses)
        return {"cross_items": cross_items}

    def plan_review(self, value: dict[str, Any]) -> dict[str, Any]:
        """Module and relation lenses from the related ledger and the final readings."""
        review_items_result = self.plan_module_review(value)
        cross_items_result = self.plan_cross_review({**value, "review_items": review_items_result.get("review_items")})
        return {"review_items": review_items_result.get("review_items"), "cross_items": cross_items_result.get("cross_items")}

    def gather_reviews(self, value: dict[str, Any]) -> dict[str, Any]:
        """Two lenses' findings merged by row; one review per judging group to settle."""
        ledger = self._ledger(value["ledger"])
        run_id = value["ledger"]["run_id"]
        base = self._run_dir(value["ledger"]) / "ledger"
        if not (base / "judgments-r1.json").exists():
            self._write_json(base / "judgments-r1.json", value["ledger"]["ledger"])
        if not (base / "relations-r1.json").exists():
            self._write_json(base / "relations-r1.json", {
                "dropped_relations": {}, "considered_not_valid": {}, "declined_proposals": {},
                "unlisted_relations": [], "routed_relations": [],
            })
        module_of = {row.id: m for m, rows in ledger.items() for row in rows}

        def findings(results: Mapping[str, Any] | None) -> dict[str, Any]:
            found: dict[str, Any] = {}
            for result in (results or {}).values():
                for target, finding in (_plain(result) or {}).get("findings", {}).items():
                    if target in found:
                        found[target] = merged_finding({"a": found[target], "b": finding})
                    else:
                        found[target] = finding
            return found

        by_row = gather_by_key({"module": findings(value.get("module_reviews")), "relation": findings(value.get("cross_reviews"))})
        per_module: dict[str, dict[str, Any]] = {}
        unplaced: dict[str, Any] = {}
        for target, by_lens in by_row.items():
            module_id = module_of.get(target)
            if module_id is None:
                unplaced[target] = by_lens
                continue
            per_module.setdefault(module_id, {})[target] = merged_finding(by_lens)
        self.store.write_json(f"Work/runs/{run_id}/ledger/review-lens-findings.json", {"by_row": by_row, "unplaced": unplaced})
        stored = self._groups_file(run_id)
        groups = stored.get("groups") or {module_id: {"module_id": module_id, "submodule_ids": [], "evidence_ids": [], "first": True} for module_id in ledger}
        row_groups = stored.get("row_groups") or {}
        program = value["ledger"].get("program_findings") or {}
        reference = self._reference(run_id)
        unassigned = set(reference.get("unassigned_evidence_ids") or ())

        defaults: dict[str, str] = {}
        first_seen: set[str] = set()
        evidence_owner: dict[tuple[str, str], str] = {}
        for gid, group in groups.items():
            module_id = group.get("module_id")
            if module_id is None:
                continue
            if module_id not in defaults:
                defaults[module_id] = gid
            if group.get("first") and module_id not in first_seen:
                defaults[module_id] = gid
                first_seen.add(module_id)
            for eid in group.get("evidence_ids") or ():
                evidence_owner.setdefault((module_id, eid), gid)

        def group_of(module_id: str, target: str) -> str:
            if target in row_groups:
                gid = row_groups[target]
                if groups.get(gid, {}).get("module_id") == module_id:
                    return gid
            owner = evidence_owner.get((module_id, target))
            if owner is not None:
                return owner
            return defaults.get(module_id, module_id)

        def in_group(module_id: str, target: str, group_id: str) -> bool:
            if target in unassigned:
                group = groups.get(group_id) or {}
                return group.get("module_id", group_id) == module_id and bool(group.get("first", True))
            return group_of(module_id, target) == group_id

        own_rows_by_group: dict[tuple[str, str], list[JudgmentRow]] = {}
        for module_id, rows in ledger.items():
            for row in rows:
                gid = group_of(module_id, row.id)
                own_rows_by_group.setdefault((module_id, gid), []).append(row)

        offers = self._checked_proposals(run_id, ledger, value.get("cross_reviews") or {})
        sites = self._sites(run_id)
        render = self._renderer(run_id, reference=reference)
        index = ledger_index(ledger)
        items = []
        for group_id, group in groups.items():
            module_id = group.get("module_id", group_id)
            if module_id not in ledger:
                continue
            own_rows = own_rows_by_group.get((module_id, group_id)) or []
            items.append(
                {
                    "run_id": run_id,
                    "module_id": module_id,
                    "group_id": group_id,
                    "submodule_ids": list(group.get("submodule_ids") or ()),
                    "rows": self._dump_rows(own_rows),
                    "program_findings": {target: finding for target, finding in (program.get(module_id) or {}).items() if in_group(module_id, target, group_id)},
                    "review": {"findings": {target: finding for target, finding in per_module.get(module_id, {}).items() if in_group(module_id, target, group_id)}},
                    **self._proposal_material(offers.get(group_id) or {}, own_rows, index, sites, render),
                }
            )
        return {"settle_items": items}

    @staticmethod
    def _proposal_material(offered: Mapping[str, Sequence[Mapping[str, Any]]], own_rows: Sequence[JudgmentRow], index: Mapping[str, JudgmentRow], sites: Sites, render: Any) -> dict[str, Any]:
        """A group's proposals with the records of the other rows it has not read."""
        if not offered:
            return {}
        own_ids = {row.id for row in own_rows}
        offered = {row_id: list(entries) for row_id, entries in offered.items() if row_id in own_ids}
        if not offered:
            return {}
        seen = {e for row in own_rows for e in row.evidence_ids}
        others = [index[o["row_id"]] for entries in offered.values() for o in entries if o["row_id"] in index]
        records = [sites.items[e] for e in dict.fromkeys(e for row in others for e in row.evidence_ids) if e in sites.items and e not in seen]
        return {"proposed": offered, "proposal_facts": render(records) or "（另一端的行没有引用别的记录）"}

    def story_input(self, run_id: str, ledger: Mapping[str, Sequence[JudgmentRow]], *, chains: Sequence[Mapping[str, Any]], same_observation: Sequence[Mapping[str, Any]], gaps: Sequence[Mapping[str, Any]] = ()) -> dict[str, Any]:
        """What the story-line planner reads: map, flagged rows, what joins them."""
        sites = self._sites(run_id)
        gap_of = gap_ids(gaps)
        return {
            "run_id": run_id,
            "map": project_map(sites, ledger, with_relations=True, gaps=gap_labels(gaps)),
            "rows": [brief_row(row, basis_chars=50, gap_id=gap_of.get(row.id)) for rows in ledger.values() for row in rows if row.disposition in ATTENTION],
            "gap_entries": chief_gap_entries(gaps),
            "object_chains": list(chains),
            "same_observation": list(same_observation),
        }

    def apply_story(self, value: dict[str, Any]) -> dict[str, Any]:
        """Story lines and writing groups planned from them."""
        final = dict(value["ledger"])
        run_id = final["run_id"]
        ledger = self._ledger(final)
        index = {row.id: (m, row) for m, rows in ledger.items() for row in rows}
        lines: list[dict[str, Any]] = []
        dropped: list[dict[str, Any]] = []
        story = value.get("story")
        planned = StoryPlan.model_validate(_plain(story)).lines if story else relation_lines(ledger)
        for number, line in enumerate(planned, start=1):
            ids = [row_id for row_id in dict.fromkeys(line.row_ids) if row_id in index]
            modules = {index[row_id][0] for row_id in ids}
            if len(ids) < 2 or len(modules) < 2:
                dropped.append({**line.model_dump(mode="json"), "why": "链上不足两个模块的已有行"})
                continue
            sections = list(dict.fromkeys(index[row_id][1].submodule_id for row_id in ids))
            lines.append({"line_id": f"L{number}", "title": line.title, "conclusion": line.conclusion, "row_ids": ids, "sections": sections, "section_notes": {k: v for k, v in line.section_notes.items() if k in sections}})
        self.store.write_json(f"Work/runs/{run_id}/ledger/story-lines.json", {"lines": lines, "dropped": dropped})
        reference = self._reference(run_id)
        skills = reference.get("author_skills") or {}
        sites = self._sites(run_id)
        render = self._renderer(run_id, for_writer=True, reference=reference)
        length_reference = reference.get("length_reference") or ""
        groups: list[dict[str, Any]] = []
        for item in final.get("writing_items") or []:
            module_id = item["module_id"]
            briefs_with_story = []
            for brief in item["sections"]:
                brief_with_story = {
                    **brief,
                    **(
                        {"story_lines": story_lines}
                        if (
                            story_lines := [
                                compact(
                                    {
                                        "title": line["title"],
                                        "conclusion": line["conclusion"],
                                        "row_ids": line["row_ids"],
                                        "other_sections": [s for s in line["sections"] if s != brief["submodule_id"]],
                                        "note": line["section_notes"].get(brief["submodule_id"], ""),
                                    }
                                )
                                for line in lines
                                if brief["submodule_id"] in line["sections"]
                            ]
                        )
                        else {}
                    ),
                }
                briefs_with_story.append(brief_with_story)
            parts = writing_groups(module_id, briefs_with_story, budget_chars=WRITING_GROUP_CHARS, max_sections=WRITING_GROUP_MAX_SECTIONS)
            for number, part in enumerate(parts):
                group_id = module_id if len(parts) == 1 else f"{module_id}#{number + 1}"
                groups.append({"group_id": group_id, "module_id": module_id, "title": item["title"], "sections": part})
        chief_input = dict(final.get("chief_input") or {})
        chief_input["story_lines"] = [{key: line[key] for key in ("line_id", "title", "conclusion", "row_ids", "sections")} for line in lines]
        topic_input = final.get("special_topic_input")
        self.store.write_json(
            f"Work/runs/{run_id}/ledger/writing-inputs.json",
            {"sections": {section["submodule_id"]: section_input(section) for group in groups for section in group["sections"]}, "chief_input": chief_reading(chief_input), "topic_input": topic_input},
        )
        groups, chief_input, kept = self._carry_over(run_id, final, groups, chief_input, topic_input)
        for group in groups:
            sections = group["sections"]
            if not sections:
                continue
            row_ids = [row["id"] for section in sections for row in section.get("rows", [])]
            row_ids.extend(entry["row_id"] for section in sections for entry in section.get("related_rows", []))
            evidence = dict.fromkeys(e for rid in row_ids if rid in index for e in index[rid][1].evidence_ids)
            cited = [sites.items[e] for e in evidence if e in sites.items]
            skill = skills.get(group["module_id"]) or "（本模块没有专家版方法）"
            blocks = [
                reference.get("numbers"), length_reference,
                f'# 专家版方法（本模块，写正文看"写法"和"范例"）\n{skill}',
                "# 本组小节所引的事实\n" + render(cited) if cited else "",
            ]
            group["pack"] = "\n\n".join(block for block in blocks if block)
        return {**final, "writing_items": groups, "chief_input": chief_input, "kept": kept}

    def _carry_over(self, run_id: str, final: Mapping[str, Any], groups: list[dict[str, Any]], chief_input: dict[str, Any], topic_input: Any) -> tuple[list[dict[str, Any]], dict[str, Any], dict[str, Any]]:
        """In a revision, take out of the writing what the base version already wrote."""
        plan = final.get("revision_plan")
        none = {"chapter1": None, "chapter3": None, "chapter4": None}
        if not plan:
            return [{**group, "kept_sections": []} for group in groups], chief_input, none
        base = base_dir(self.workspace, run_id, int(plan["base_version"]))
        kept = kept_units(plan, base=base, sections={s["submodule_id"]: s for group in groups for s in group["sections"]}, chief_input=chief_input, topic_input=topic_input)
        previous = kept.pop("previous_texts")
        carried: list[dict[str, Any]] = []
        for group in groups:
            kept_sections, to_write = [], []
            for section in group["sections"]:
                section_id = section["submodule_id"]
                if section_id in kept["sections"]:
                    kept_sections.append({"submodule_id": section_id, "text": kept["sections"][section_id]})
                    continue
                if section_id in previous:
                    section = {**section, "revision_note": section.get("revision_note") or SECTION_ROWS_NOTE, "previous_text": previous[section_id]}
                to_write.append(section)
            carried.append({**group, "sections": to_write, "kept_sections": kept_sections})
        rewritten = [c for c in ("1", "3") if kept[f"chapter{c}"] is None]
        chief_input = {k: v for k, v in chief_input.items() if k != "revision"}
        if rewritten:
            revision = chief_revision(plan, base=base, final_ledger=final["ledger"], chapters=rewritten)
            if revision is not None:
                chief_input["revision"] = revision
        self.store.write_json(f"Work/runs/{run_id}/ledger/revision-keep.json", {"sections": sorted(kept["sections"]), "chapters": [c for c in ("1", "3", "4") if kept[f"chapter{c}"] is not None]})
        return carried, chief_input, {key: kept[key] for key in ("chapter1", "chapter3", "chapter4")}

    def _photos_to_check(self, rows, reference, readings):
        from .ledger_tools import photos_to_check

        return photos_to_check(rows, reference, readings)


def relation_lines(ledger: Mapping[str, Sequence[JudgmentRow]]) -> list[StoryLine]:
    """Rows joined by relations that hold, one line per connected set across modules."""
    module_of = {row.id: m for m, rows in ledger.items() for row in rows}
    index = ledger_index(ledger)
    parent: dict[str, str] = {}

    def find(row_id: str) -> str:
        while parent.setdefault(row_id, row_id) != row_id:
            parent[row_id] = parent[parent[row_id]]
            row_id = parent[row_id]
        return row_id

    names: dict[frozenset[str], list[str]] = {}
    for rows in ledger.values():
        for row in rows:
            for relation in row.relations:
                if relation.pending or relation.row_id not in index:
                    continue
                parent[find(row.id)] = find(relation.row_id)
                names.setdefault(frozenset((row.id, relation.row_id)), []).append(relation)
    sets: dict[str, list[str]] = {}
    for row_id in list(parent):
        sets.setdefault(find(row_id), []).append(row_id)
    lines = []
    for members in sets.values():
        ordered = sorted(members, key=lambda rid: (index[rid].submodule_id, rid))
        if len({module_of[rid] for rid in ordered}) < 2:
            continue
        relations = [relation for pair, found in names.items() if pair <= set(ordered) for relation in found]
        titles = list(dict.fromkeys(r.relation for r in relations))
        lines.append(StoryLine(title="；".join(titles), conclusion="；".join(dict.fromkeys(r.reason for r in relations)), row_ids=ordered))
    return lines


__all__ = ["LENSES", "CROSS_PREFIX_CHARS", "LedgerStageTools", "merged_finding", "relation_lines"]
