from __future__ import annotations

import asyncio
from collections.abc import Mapping
from pathlib import Path
from typing import Any, Protocol

from manyselves.capabilities.distribution_reporting.domain.coverage import evaluate_coverage
from manyselves.capabilities.distribution_reporting.domain.taxonomy import (
    parse_report_taxonomy_workbook,
)
from manyselves.capabilities.distribution_reporting.runtime.intake import (
    manifest as manifest_runtime,
)
from manyselves.capabilities.distribution_reporting.runtime.intake.special_topics import (
    load_special_topic_plan,
)
from manyselves.capabilities.distribution_reporting.runtime.intake.wps_images import (
    canonicalize_photo_bindings,
)
from manyselves.capabilities.distribution_reporting.runtime.knowledge_index import (
    KnowledgeIndex,
    build_index,
    route_evidence,
)
from manyselves.capabilities.distribution_reporting.runtime.models.preparation import (
    FilePreparationResult,
    ManifestFile,
    PreparationContext,
    ProjectManifest,
)
from manyselves.capabilities.distribution_reporting.runtime.models.reporting import (
    EvidenceItem,
    PhotoAsset,
)
from manyselves.capabilities.distribution_reporting.runtime.preparation import prepare_manifest_file
from manyselves.capabilities.distribution_reporting.runtime.research.knowledge_context import (
    KnowledgeContextBuilder,
)
from manyselves.capabilities.distribution_reporting.runtime.research.project_evidence import (
    ProjectEvidenceIndex,
    project_evidence_locator,
)
from manyselves.capabilities.distribution_reporting.runtime.source_ledger import SourceLedger
from manyselves.capabilities.distribution_reporting.runtime.storage import ReportingStore
from manyselves.capabilities.distribution_reporting.runtime.template_skill_paths import (
    is_template_skill_path,
)


class InputSnapshotLoader(Protocol):
    """Load the already-created input snapshot projection for one run."""
    def __call__(self, run_id: str) -> Any: ...
class SnapshotContent(Protocol):
    """Expose the binding's existing content-view operation."""
    def __call__(self, source: Path, target: Path) -> tuple[Path, str, Path]: ...
class RuntimePhotoIDs(Protocol):
    """Project evidence/photo bindings through the capability asset contract."""
    def __call__(self, evidence: list[EvidenceItem], photos: list[PhotoAsset]) -> Any: ...
def _field(value: Any, name: str, default: Any = None) -> Any:
    if isinstance(value, Mapping):
        return value.get(name, default)
    return getattr(value, name, default)
def _extract_artifact_gaps(artifact: Any, fid: str) -> dict[str, Any] | None:
    if artifact.kind != "manual_required":
        return None
    return {"file_id": fid, "kind": "manual_required", **artifact.source.model_dump(mode="json", exclude_none=True), **artifact.payload, "message": f"资料提取不完整：{artifact.source.path.as_posix()} {artifact.source.sheet or ''} {artifact.source.cell or ''} {f'page={artifact.source.page}' if artifact.source.page else ''}；{artifact.payload.get('reason', 'manual_required')}"}
def _build_fact_from_artifact(artifact: Any) -> tuple[str, str] | None:
    if artifact.kind == "workbook_row":
        pairs = [f"{h}={v}" for h, v in zip(artifact.payload["headers"], artifact.payload["values"], strict=False) if v not in (None, "")]
        if not pairs:
            return None
        subject = str(artifact.payload["values"][0])
        fact = "; ".join(pairs)
        if artifact.payload.get("merged_ranges"):
            fact += "; 合并单元格范围=" + ", ".join(artifact.payload["merged_ranges"])
        return subject, fact
    elif artifact.kind in ("text", "document_paragraph", "pdf_page"):
        if (fact := str(artifact.payload.get("text", "")).strip()):
            return artifact.source.path.name, fact
        return None
    elif artifact.kind == "image_metadata":
        return artifact.source.path.name, f"图片元数据：{artifact.payload['width']}x{artifact.payload['height']}，格式={artifact.payload['format']}，模式={artifact.payload['mode']}"
    return None
def _build_photo_adjacency(evidence: list[EvidenceItem], photo_assets: list[PhotoAsset]) -> dict[str, Any]:
    p2e: dict[str, list[str]] = {asset.id: [] for asset in photo_assets}
    e2p: dict[str, list[str]] = {}
    for item in evidence:
        e2p[item.id] = list(item.photo_refs)
        for pid in item.photo_refs:
            p2e.setdefault(pid, []).append(item.id)
    return {"schema_version": 1, "photo_to_evidence": p2e, "evidence_to_photo": e2p, "primary_evidence": {asset.id: asset.primary_evidence_id for asset in photo_assets}}
def _normalize_evidence_ids(evidence: list[EvidenceItem]) -> tuple[list[EvidenceItem], dict[str, str]]:
    result, mapping = [], {}
    for idx, item in enumerate(evidence, start=1):
        if item.id in mapping:
            raise ValueError(f"duplicate pre-normalization evidence id: {item.id}")
        nid = f"E-{idx:04d}"
        mapping[item.id] = nid
        result.append(item.model_copy(update={"id": nid}))
    return result, mapping
def _normalize_photo_assets(photo_assets: list[PhotoAsset], emap: dict[str, str]) -> list[PhotoAsset]:
    result = []
    for asset in photo_assets:
        pid = asset.primary_evidence_id
        if pid is None:
            raise ValueError(f"photo {asset.id} is missing its primary evidence binding")
        if (npid := emap.get(pid)) is None:
            raise ValueError(f"photo {asset.id} references unknown primary evidence {pid}")
        result.append(asset.model_copy(update={"primary_evidence_id": npid}))
    return result
def _process_evidence_from_results(ws: Path, rid: str, results: list[FilePreparationResult], sc: Any, ki: KnowledgeIndex) -> tuple[list[EvidenceItem], list[PhotoAsset], list[dict[str, Any]]]:
    ev, pa, mg = [], [], []
    for r in sorted(results, key=lambda x: x.manifest_order):
        if r.status != "parsed":
            if not is_template_skill_path(r.source_path):
                mg.append({"file_id": r.file_id, "code": "file_parse_failed", "path": r.source_path.as_posix(), "message": f"文件解析失败：{r.source_path.as_posix()}；{r.error or '未知原因'}"})
            continue
        me = route_evidence(list(r.provisional_evidence), ki)
        if any(x.photo_refs for x in me):
            me, na = canonicalize_photo_bindings(me, r.raw_photo_assets, start_index=len(pa) + 1)
            far = ws / "Work" / "runs" / rid / "assets" / r.file_id
            for a in na:
                fp = far / a.path.name
                fp, _, _ = sc(a.path, fp)
                pa.append(a.model_copy(update={"path": fp.relative_to(ws)}))
        ev.extend(me)
        mg.extend({"file_id": r.file_id, **g} for g in r.mapping_gaps)
    return ev, pa, mg
class PreparationTools:
    """The preparation steps' functions for one workspace."""
    def __init__(self, *, workspace: Path, input_snapshot: InputSnapshotLoader | Any, snapshot_content: SnapshotContent, runtime_photo_ids: RuntimePhotoIDs, store: ReportingStore, global_knowledge_root: Path | None = None) -> None:
        self.workspace, self.input_snapshot, self.snapshot_content, self.runtime_photo_ids, self.store, self.global_knowledge_root = Path(workspace).resolve(), input_snapshot, snapshot_content, runtime_photo_ids, store, global_knowledge_root
    def _knowledge_index(self, rid: str) -> KnowledgeIndex:
        try:
            docs = KnowledgeContextBuilder(self.workspace, rid, global_root=self.global_knowledge_root).freeze_sources()
        except (OSError, ValueError):
            docs = ()
        idx = build_index(d.text for d in docs)
        self.store.write_json(f"Work/runs/{rid}/knowledge-routing.json", {"sources": [{"logicalPath": d.relative_path, "sha256": d.content_sha256} for d in docs], **idx.to_json()})
        return idx
    def build_manifest(self, ctx: PreparationContext) -> PreparationContext:
        snap = self._load_snapshot(ctx.run_id)
        files = []
        for f in _field(snap, "files", ()):
            ref = Path(_field(f, "logical_ref"))
            if not ref.parts or ref.parts[0] != "Inputs" or (mt := manifest_runtime._INPUT_MEDIA_TYPES.get(ref.suffix.casefold())) is None:
                continue
            dig = str(_field(f, "sha256"))
            files.append(ManifestFile(
                id=manifest_runtime._stable_file_id(ref, dig), path=ref, sha256=dig,
                media_type=mt, purpose=manifest_runtime._purpose_for(ref),
                snapshot_ref=Path(_field(f, "snapshot_ref")) if _field(f, "snapshot_ref") else None,
            ))
        ctx.input_snapshot_ref = f"Work/runs/{ctx.run_id}/input-snapshot.json"
        ctx.input_snapshot_digest = _field(snap, "inventory_digest")
        ctx.project_manifest = ProjectManifest(files=files)
        self.store.write_json("Work/manifest.json", ctx.project_manifest.model_dump(mode="json"))
        return ctx
    def prepare_report_taxonomy(self, ctx: PreparationContext) -> PreparationContext:
        s = [x for x in self._require_manifest(ctx).files if x.purpose == "s4-6"]
        if len(s) > 1:
            raise ValueError(f"report taxonomy requires exactly one S4-6 workbook; found={[x.path.as_posix() for x in s]}")
        if not s:
            raise ValueError("report taxonomy requires the current run's S4-6 workbook snapshot")
        src = s[0]
        sref = (src.snapshot_ref or src.path).as_posix()
        ctx.report_taxonomy = parse_report_taxonomy_workbook(self.workspace / sref, source_ref=sref, source_sha256=src.sha256)
        return ctx
    async def parse_artifacts(self, ctx: PreparationContext) -> PreparationContext:
        manifest = self._require_manifest(ctx)
        indexed = list(enumerate(manifest.files))
        req = ctx.request
        async def run_one(o: int, mf: ManifestFile) -> FilePreparationResult:
            return await asyncio.to_thread(prepare_manifest_file, self.workspace, ctx.run_id, mf, o)
        if req.preparation_mode == "deterministic_workers" and len(indexed) > 1:
            sem = asyncio.Semaphore(min(req.preparation_concurrency, len(indexed)))
            async def bounded(o: int, mf: ManifestFile) -> FilePreparationResult:
                async with sem:
                    return await run_one(o, mf)
            results = await asyncio.gather(*(bounded(o, mf) for o, mf in indexed))
        else:
            results = [prepare_manifest_file(self.workspace, ctx.run_id, mf, o) for o, mf in indexed]
        results = sorted(results, key=lambda x: x.manifest_order)
        if [x.manifest_order for x in results] != list(range(len(manifest.files))):
            raise RuntimeError("preparation worker results are not a complete manifest order")
        by_id = {x.file_id: x for x in results}
        if len(by_id) != len(results):
            raise RuntimeError("preparation worker returned duplicate file identity")
        for mf in manifest.files:
            res = by_id.get(mf.id)
            if res is None or res.source_sha256 != mf.sha256:
                raise RuntimeError("preparation worker source identity mismatch")
            mf.parse_status = res.status
            mf.error = res.error
            self.store.write_run_model(ctx.run_id, f"preparation-workers/results/{res.manifest_order:04d}-{res.file_id}.json", res)
        ctx.preparation_worker_results = results
        ctx.parsed_artifacts = [a for r in results for a in r.parsed_artifacts]
        ctx.preparation_parallelism = {"mode": req.preparation_mode, "worker_count": (min(req.preparation_concurrency, len(indexed)) if req.preparation_mode == "deterministic_workers" else 1), "file_count": len(indexed), "reducer_order": [x.file_id for x in results]}
        self.store.write_json("Work/manifest.json", manifest.model_dump(mode="json"))
        return ctx
    def normalize_evidence(self, context: PreparationContext) -> PreparationContext:
        manifest = self._require_manifest(context)
        ki = self._knowledge_index(context.run_id)
        evidence, photo_assets, mapping_gaps = _process_evidence_from_results(self.workspace, context.run_id, context.preparation_worker_results, self.snapshot_content, ki)
        for art in context.parsed_artifacts:
            if is_template_skill_path(art.source.path):
                continue
            if (gap := _extract_artifact_gaps(art, art.source.file_id)):
                mapping_gaps.append(gap)
                continue
            if (fact_pair := _build_fact_from_artifact(art)):
                subj, fact = fact_pair
                evidence.append(EvidenceItem(id=f"ev-{len(evidence) + 1:04d}", subject=subj, fact=fact, source=art.source))
        if not ki.fields and any(x.checkpoint_field and x.module_id is None for x in evidence):
            mapping_gaps.append({"code": "knowledge_field_index_missing", "message": "知识库没有输入表字段到知识单元的索引；这些检查点由模块作者归属"})
        evidence, emap = _normalize_evidence_ids(evidence)
        photo_assets = _normalize_photo_assets(photo_assets, emap)
        self.runtime_photo_ids(evidence, photo_assets)
        adj = _build_photo_adjacency(evidence, photo_assets)
        context.evidence_items = evidence
        context.photo_assets = photo_assets
        context.photo_evidence_adjacency = adj
        context.mapping_gaps = mapping_gaps
        self.store.write_jsonl("Work/evidence.jsonl", [x.model_dump(mode="json") for x in evidence])
        self.store.write_json("Work/photo-manifest.json", {"assets": [x.model_dump(mode="json") for x in photo_assets]})
        self.store.write_json("Work/photo-evidence-adjacency.json", adj)
        self.store.write_json("Work/mapping-gaps.json", {"gaps": mapping_gaps})
        self.store.write_json("Work/manifest.json", manifest.model_dump(mode="json"))
        return context
    def evaluate_coverage(self, ctx: PreparationContext) -> PreparationContext:
        cov = evaluate_coverage(ctx.request, ctx.evidence_items, mapping_gaps=ctx.mapping_gaps)
        ctx.coverage_matrix = cov
        self.store.write_json("Work/coverage.json", cov.model_dump(mode="json"))
        return ctx
    def load_special_topic_plan(self, ctx: PreparationContext) -> PreparationContext:
        ctx.special_topic_plan = load_special_topic_plan(self.workspace / "Work/runs" / ctx.run_id / "frozen-project") if ctx.request.operation == "full_report" else None
        return ctx
    def finalize_preparation(self, ctx: PreparationContext) -> PreparationContext:
        ei = ProjectEvidenceIndex(self.workspace, ctx.run_id)
        ei.items()
        if (ir := ei.snapshot_manifest_ref()) is not None:
            ctx.evidence_index_ref = ir.as_posix()
            ctx.preparation_refs = {**ctx.preparation_refs, "evidence_index": ir.as_posix()}
        ledger = SourceLedger(self.workspace, ctx.run_id)
        ledger.register_many([{"kind": "project_evidence", "evidence_id": x.id, "title": x.subject, "locator": project_evidence_locator(x), "content": x.model_dump_json()} for x in ctx.evidence_items])
        if not ledger.path.is_file():
            self.store.write_json(ledger.path.relative_to(self.workspace).as_posix(), [])
        ctx.source_ledger_ref = ledger.path.relative_to(self.workspace).as_posix()
        ctx.preparation_refs = {**ctx.preparation_refs, "source_ledger": ctx.source_ledger_ref}
        return ctx
    def _load_snapshot(self, rid: str) -> Any:
        return self.input_snapshot(rid) if callable(self.input_snapshot) else self.input_snapshot
    @staticmethod
    def _require_manifest(ctx: PreparationContext) -> ProjectManifest:
        if ctx.project_manifest is None:
            raise ValueError("preparation context has no project manifest")
        return ctx.project_manifest
def build_preparation_tools(*, workspace: Path, input_snapshot: InputSnapshotLoader | Any, snapshot_content: SnapshotContent, runtime_photo_ids: RuntimePhotoIDs, store: ReportingStore, global_knowledge_root: Path | None = None) -> PreparationTools:
    return PreparationTools(workspace=workspace, input_snapshot=input_snapshot, snapshot_content=snapshot_content, runtime_photo_ids=runtime_photo_ids, store=store, global_knowledge_root=global_knowledge_root)
__all__ = ["InputSnapshotLoader", "PreparationTools", "RuntimePhotoIDs", "SnapshotContent", "build_preparation_tools"]
