"""An entry whose start makes the request the flow reads, and whose Runs are executed again as revisions.

- ``Pack.start`` turns the public form into the request the flow reads
  (the note trimmed, the operation added), as distribution's full-report
  projects its public form; executed again, it reads the saved request;
- the entry's keyword-only parameter ``revision`` is a variable of the
  Run, None until ``Pack.rerun`` gives it for a version;
- ``Pack.rerun`` makes a revision of the version just archived from what
  the person asks, refuses one when that version wrote nothing to revise,
  and keeps the previous revision when the Run is merely executed again;
- ``Pack.run_context`` is around every execution of a Run.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from manyselves.packkit import (
    BusinessError,
    Pack,
    RerunContext,
    StartContext,
    StepContext,
    flow,
    step,
)


class Form(BaseModel):
    note: str


class Revision(BaseModel):
    ask: str
    base_version: int


class Echo(BaseModel):
    note: str
    operation: str
    ask: str | None
    base_version: int | None
    scope: str


_SCOPE: ContextVar[str] = ContextVar("rerun_pack_scope", default="")


@step(id="echo")
def echo(request: dict[str, Any], revision: Revision | None) -> Echo:
    """The request and the revision as the flow read them, and the run context it ran in."""

    return Echo(note=request["note"], operation=request["operation"],
                ask=revision.ask if revision is not None else None,
                base_version=revision.base_version if revision is not None else None, scope=_SCOPE.get())


@step(id="write-note", legacy_files=True)
def write_note(ctx: StepContext, echoed: Echo) -> Echo:
    """What a version wrote, for the next version to revise."""

    path = Path(ctx.legacy.run_dir) / "note.txt"
    path.write_text(echoed.note, encoding="utf-8")
    return echoed


@flow(id="echo-note")
def echo_note(form: Form, *, revision: Revision | None = None) -> Echo:
    """Echo the note, revised when a version asks."""

    return write_note(echo(form, revision))


def start(ctx: StartContext, request: Any) -> Any:
    if ctx.again:
        return {**dict(request), "operation": "echo"}
    form = Form.model_validate(request)
    if not form.note.strip():
        raise BusinessError("没有要记的话")
    return {"note": form.note.strip(), "operation": "echo"}


def rerun(ctx: RerunContext, values: Any) -> dict[str, Any]:
    if values is None:
        return {"revision": ctx.previous.get("revision")}
    if not (ctx.archive / "note.txt").is_file():
        raise BusinessError("上一版没有写出要修改的内容")
    return {"revision": Revision(ask=str(values["ask"]), base_version=ctx.base_version).model_dump()}


def _context(_workspace: Path):
    @contextmanager
    def scope(run_id: str) -> Iterator[None]:
        token = _SCOPE.set(f"run {run_id}")
        try:
            yield
        finally:
            _SCOPE.reset(token)

    return scope


PACK = Pack(
    id="rerun-pack",
    version="1.0.0",
    description="An entry executed again as revisions",
    entrypoints=[echo_note],
    start=start,
    rerun=rerun,
    run_context=_context,
)
