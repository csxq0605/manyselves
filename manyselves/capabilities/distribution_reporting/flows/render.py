"""render-existing: the flow, as the YAML wrote it (migration phase M).

The program freezes the approved Markdown and the report template in the
Run, then renders the DOCX; no model is asked.  The request keeps the
YAML's state variable (``render-request``), so a Run the YAML started is
executed again in place from its saved start input.
"""

from __future__ import annotations

from manyselves.packkit import flow

from ..steps.render import prepare_render_existing
from ..steps.render import render_existing as render_document
from ..types import RenderRequest, RenderResult


@flow(id="render-existing", input_variable="render-request")
def render_existing(request: RenderRequest) -> RenderResult:
    """Render one existing project Markdown report as DOCX."""

    context = prepare_render_existing(request)
    return render_document(context)
