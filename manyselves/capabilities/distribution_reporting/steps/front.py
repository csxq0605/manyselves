"""The functions full-report's front half calls, made as full-report's binding made them (migration phase M).

Preparation and photo reading call the functions their YAML Tools called,
made for the run's input snapshot and content store, the photo ids and the
platform's knowledge base; each call runs in the section tree of the run it
serves.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from functools import lru_cache, partial
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from manyselves.packkit import StepContext
from manyselves.runtime.artifacts.content_store import ContentAddressedStore

from ..domain.photo_bindings import runtime_photo_ids
from ..runtime.content_snapshot import snapshot_content
from ..runtime.input_snapshot import RunInputSnapshotStore
from ..runtime.photo_reading import PhotoReadingTools
from ..runtime.preparation_snapshot import PreparationSnapshotStore
from ..runtime.preparation_tools import PreparationTools, build_preparation_tools
from ..runtime.run_taxonomy import run_taxonomy, with_run_taxonomy
from ..runtime.storage import ReportingStore


@dataclass(frozen=True)
class Front:
    preparation: PreparationTools
    snapshots: PreparationSnapshotStore
    photos: PhotoReadingTools


@lru_cache(maxsize=16)
def _front(workspace: Path, knowledge_root: Path | None) -> Front:
    store = ReportingStore(workspace)
    preparation = build_preparation_tools(
        workspace=workspace,
        input_snapshot=RunInputSnapshotStore(workspace).load,
        snapshot_content=partial(snapshot_content, workspace, ContentAddressedStore(workspace)),
        runtime_photo_ids=runtime_photo_ids,
        store=store,
        global_knowledge_root=knowledge_root,
    )
    return Front(preparation, PreparationSnapshotStore(store), PhotoReadingTools(workspace, store))


def front(ctx: StepContext) -> Front:
    """The front half's functions for the step's workspace: one set, shared by the steps."""

    files = ctx.legacy
    return _front(Path(files.workspace).resolve(), files.knowledge_root)


def call(ctx: StepContext, function: Callable[[Any], Any], value: Any, model: type[BaseModel] | None = None) -> Any:
    """Call ``function`` with the value its YAML Tool's input contract gave it.

    ``model``: the type its input contract read the value as.  The value is
    read in the tree it carries (or its run's), as the call is: reading a
    preparation reads its evidence against chapter 2's sections, and a Run
    executed again may not have written its own tree yet.
    """

    workspace = Path(ctx.legacy.workspace).resolve()
    if model is not None:
        with run_taxonomy(value, workspace):
            value = model.model_validate(value)
    return with_run_taxonomy(function, workspace)(value)
