"""The functions full-report's front half calls, bound as its YAML Tools were (migration phase M).

Preparation, evidence readiness and photo reading call the implementations
their YAML Tools called, built as full-report's binding built them (the
run's input snapshot and content store, the photo ids, the platform's
knowledge base) and bound to the section tree of the run each call serves.
"""

from __future__ import annotations

from functools import lru_cache, partial
from pathlib import Path
from typing import Any

from manyselves.packkit import StepContext
from manyselves.runtime.artifacts.content_store import ContentAddressedStore

from ..domain.photo_bindings import runtime_photo_ids
from ..runtime.content_snapshot import snapshot_content
from ..runtime.evidence_readiness import build_evidence_readiness_tool_implementations
from ..runtime.input_snapshot import RunInputSnapshotStore
from ..runtime.photo_reading import build_photo_reading_tool_implementations
from ..runtime.preparation_tools import build_preparation_tool_implementations
from ..runtime.run_taxonomy import bind_run_taxonomy
from ..runtime.storage import ReportingStore


@lru_cache(maxsize=16)
def _bound(workspace: Path, knowledge_root: Path | None) -> dict[str, Any]:
    store = ReportingStore(workspace)
    # Every call reads chapter 2's tree from the run it serves.
    return bind_run_taxonomy({
        **build_preparation_tool_implementations(
            workspace=workspace,
            input_snapshot=RunInputSnapshotStore(workspace).load,
            snapshot_content=partial(snapshot_content, workspace, ContentAddressedStore(workspace)),
            runtime_photo_ids=runtime_photo_ids,
            store=store,
            global_knowledge_root=knowledge_root,
        ),
        **build_evidence_readiness_tool_implementations(),
        **build_photo_reading_tool_implementations(workspace, store),
    }, workspace)


def call(ctx: StepContext, tool: str, value: Any) -> Any:
    """Call the implementation of the YAML Tool ``tool`` with the value its input contract gave it."""

    files = ctx.legacy
    return _bound(Path(files.workspace).resolve(), files.knowledge_root)[tool](value)
