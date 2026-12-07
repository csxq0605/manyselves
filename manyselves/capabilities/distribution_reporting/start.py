"""What starting an entrypoint, and executing a Run of it again, do besides its flow: the YAML bindings' start
and rerun input, moved as they were.

full-report's public form becomes the report request its flow reads, and
the project's files are frozen for the Run; executed again in place, the
Run reads the request it saved and keeps its frozen inputs.  A version
executed as a revision of the previous one gets the revision (the flow's
``revision``), read only by the ledger; executed again without one, it
stays the revision it was (``runtime/ledger_report.py``).

render-existing refuses a request that is not a render of an existing
Markdown report (``PublicRenderExistingRequest``, then the internal
``RenderExistingRequest``); the writing-method entrypoints refuse a
request field they do not know.  Executed again in place, the saved
request is checked the same way.
"""

from __future__ import annotations

from typing import Any

from manyselves.packkit import RerunContext, StartContext

from .runtime.ledger_report import PROJECT_SCOPES, report_request, report_revision
from .runtime.models.entrypoint import PublicRenderExistingRequest
from .runtime.render_existing import RenderExistingRequest
from .steps import plain

_INPUT_FIELDS = {
    "extract-template-skills": {"template_ref", "roles"},
    "triage-writing-lessons": {"source_run_id", "notes_ref"},
}


def start(ctx: StartContext, request: Any) -> Any:
    # The request as its form's data (the entry's type has read it): what the YAML bindings were given.
    request = plain(request)
    if ctx.entry == "full-report":
        return report_request(ctx.run_id, request, lambda: ctx.freeze_project(*PROJECT_SCOPES), again=ctx.again)
    if ctx.entry == "render-existing":
        public = PublicRenderExistingRequest.model_validate(request)
        RenderExistingRequest.model_validate(public.model_dump(mode="python"))
        return None
    if ctx.entry in _INPUT_FIELDS:
        unknown = set(request or {}) - _INPUT_FIELDS[ctx.entry]
        if unknown:
            raise ValueError("unknown template extraction input: " + ", ".join(sorted(unknown)))
    return None


def rerun(ctx: RerunContext, values: Any) -> dict[str, Any]:
    """full-report's revision for the version executed now (its only run variable)."""

    return {"revision": report_revision(ctx.workspace, ctx.run_id, values, ctx.previous.get("revision"),
                                        ctx.archive, lambda: ctx.freeze_project(*PROJECT_SCOPES))}
