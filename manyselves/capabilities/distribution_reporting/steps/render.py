"""render-existing's program steps: the existing render functions (migration phase M).

Each step calls the render function (``runtime/render_existing.py``) with the
value its YAML Tool took, in the section tree of the run, so what is frozen,
rendered and returned stays as it was.
"""

from __future__ import annotations

from functools import partial
from pathlib import Path
from typing import Any

from manyselves.packkit import StepContext, step

from ..runtime import render_existing as rendering
from ..runtime.models.entrypoint import PublicRenderExistingRequest
from ..runtime.render_existing import RenderExistingRequest
from ..runtime.run_taxonomy import with_run_taxonomy
from ..types import RenderContext, RenderResult
from . import plain


def _call(ctx: StepContext, function: Any, value: Any) -> Any:
    workspace = Path(ctx.legacy.workspace).resolve()
    return with_run_taxonomy(partial(function, workspace=workspace), workspace)(value)


# The request is the entry's as the Run saved it, its ``operation`` included, which the form's schema
# (RenderRequest's) hides; the step reads it as the public request.
@step(id="prepare-render-existing", legacy_files=True)
def prepare_render_existing(ctx: StepContext, request: Any) -> RenderContext:
    """Freeze the source and materialize the selected report template."""

    public = PublicRenderExistingRequest.model_validate(plain(request))
    internal = RenderExistingRequest.model_validate(public.model_dump(mode="python"))
    return _call(ctx, rendering.prepare_step, {"request": internal, "run_id": ctx.run_id})


@step(id="render-existing", legacy_files=True)
def render_existing(ctx: StepContext, context: RenderContext) -> RenderResult:
    """Render the approved Markdown through the packaged deterministic DOCX core."""

    return _call(ctx, rendering.render_step, plain(context))
