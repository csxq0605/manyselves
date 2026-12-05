"""render-existing's program steps: the existing render functions (migration phase M).

Each step builds the request its YAML Tool took and calls the same
implementation (``runtime/render_existing.py``), so what is frozen, rendered
and returned stays as it was.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Any

from manyselves.packkit import StepContext, step

from ..runtime.models.entrypoint import PublicRenderExistingRequest
from ..runtime.render_existing import (
    RenderExistingRequest,
    build_render_existing_tool_implementations,
)
from ..types import RenderContext, RenderResult
from . import plain


@lru_cache(maxsize=16)
def _bound(workspace: Path) -> dict[str, Any]:
    return build_render_existing_tool_implementations(workspace)


def _call(ctx: StepContext, tool: str, value: Any) -> Any:
    return _bound(Path(ctx.legacy.workspace).resolve())[tool](value)


# The request is the entry's as the Run saved it, its ``operation`` included, which the form's schema
# (RenderRequest's) hides; the step reads it as the public request.
@step(id="prepare-render-existing", legacy_files=True)
def prepare_render_existing(ctx: StepContext, request: Any) -> RenderContext:
    """Freeze the source and materialize the selected report template."""

    public = PublicRenderExistingRequest.model_validate(plain(request))
    internal = RenderExistingRequest.model_validate(public.model_dump(mode="python"))
    return _call(ctx, "prepare-render-existing", {"request": internal, "run_id": ctx.run_id})


@step(id="render-existing", legacy_files=True)
def render_existing(ctx: StepContext, context: RenderContext) -> RenderResult:
    """Render the approved Markdown through the packaged deterministic DOCX core."""

    return _call(ctx, "render-existing", plain(context))
