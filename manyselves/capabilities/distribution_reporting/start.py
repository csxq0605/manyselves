"""Validate entrypoint forms and preserve the original request across report revisions."""

from __future__ import annotations

from typing import Any

from manyselves.runtime.durable import RerunContext, StartContext
from manyselves.runtime.durable import _to_json as plain

from .runtime.ledger_report import PROJECT_SCOPES, report_request, report_revision
from .runtime.models.entrypoint import PublicRenderExistingRequest
from .runtime.render_existing import RenderExistingRequest

_INPUT_FIELDS = {"extract-template-skills": {"template_ref", "roles"}, "triage-writing-lessons": {"source_run_id", "notes_ref"}}


def start(ctx: StartContext, request: Any) -> Any:
    request = plain(request)
    if ctx.entry == "full-report":
        request.pop("revision", None)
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
    """Durable reruns replace the entire input, so carry the saved request forward."""

    if ctx.entry != "full-report":
        request = ctx.previous if values is None else plain(values)
        start(StartContext(ctx.workspace, ctx.run_id, ctx.entry, again=True), request)
        return request
    revision = report_revision(
        ctx.workspace, ctx.run_id, values, ctx.previous.get("revision"), ctx.archive,
        lambda: ctx.freeze_project(*PROJECT_SCOPES),
    )
    return {**ctx.previous, "revision": revision}
