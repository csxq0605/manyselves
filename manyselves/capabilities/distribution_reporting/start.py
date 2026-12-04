"""What starting a Python entrypoint does before its Run starts: the YAML bindings' start input, moved as it was.

render-existing refuses a request that is not a render of an existing
Markdown report (``PublicRenderExistingRequest``, then the internal
``RenderExistingRequest``); the writing-method entrypoints refuse a
request field they do not know.  Executed again in place, the saved
request is checked the same way.  full-report starts in its own binding
(``runtime/ledger_report.py``).
"""

from __future__ import annotations

from typing import Any

from manyselves.packkit import StartContext

from .runtime.models.entrypoint import PublicRenderExistingRequest
from .runtime.render_existing import RenderExistingRequest

_INPUT_FIELDS = {
    "extract-template-skills": {"template_ref", "roles"},
    "triage-writing-lessons": {"source_run_id", "notes_ref"},
}


def start(ctx: StartContext, request: Any) -> None:
    if ctx.entry == "render-existing":
        public = PublicRenderExistingRequest.model_validate(request)
        RenderExistingRequest.model_validate(public.model_dump(mode="python"))
        return
    if ctx.entry in _INPUT_FIELDS:
        unknown = set(request or {}) - _INPUT_FIELDS[ctx.entry]
        if unknown:
            raise ValueError("unknown template extraction input: " + ", ".join(sorted(unknown)))
