"""A pack whose item workflow is still YAML (``LegacyFlow``), with the other things migration phase M needed.

- ``each(..., LegacyFlow(...))``: a map over the YAML workflow by its id;
- ``each(..., on_error="fail")``: an item that fails fails the Run;
- ``value({...})`` holding flow values: a record the kernel puts together;
- a step that reads only its Run (no parameters).
"""

from typing import Any

from pydantic import BaseModel

from manyselves.packkit import (
    LegacyFlow,
    LegacySchema,
    LegacyYaml,
    Pack,
    StepContext,
    each,
    flow,
    step,
    value,
)

Note = LegacySchema("note")
NOTE_ITEM = LegacyFlow("note-item", key="note_key")


class Batch(BaseModel):
    texts: list[str]


class Requests(BaseModel):
    items: list[dict[str, Any]]


class Stamp(BaseModel):
    run: str


class Gathered(BaseModel):
    stamp: str
    notes: dict[str, Any]
    errors: dict[str, str]


@step(id="split-texts")
def split(batch: Batch) -> Requests:
    """One note request per text."""

    return Requests(items=[{"key": f"T{number}", "text": text} for number, text in enumerate(batch.texts, start=1)])


@step(id="stamp-run")
def stamp(ctx: StepContext) -> Stamp:
    """What the Run is called; the step reads nothing else."""

    return Stamp(run=ctx.run_id)


@step(id="gather-notes")
def gather(notes: dict[str, Any]) -> Gathered:
    """The notes and the failed texts, with the Run's name."""

    return Gathered(stamp=notes["stamp"]["run"], notes=notes["written"], errors=notes.get("failed") or {})


def _gathered(written: Any, failed: Any) -> Gathered:
    record = {"stamp": stamp(), "written": written}
    if failed is not None:
        record["failed"] = failed
    return gather(value(record, type=dict[str, Any]))


@flow(id="notes")
def notes(batch: Batch) -> Gathered:
    """A note on every text; a text whose note fails is named."""

    found = each(split(batch).items, NOTE_ITEM, key="key", concurrency=2, prefix="N-")
    return _gathered(found.results, found.errors)


@flow(id="notes-strict")
def notes_strict(batch: Batch) -> Gathered:
    """A note on every text, or none: a note that fails fails the Run."""

    found = each(split(batch).items, NOTE_ITEM, key="key", on_error="fail")
    return _gathered(found.results, None)


PACK = Pack(
    id="legacy-items",
    version="1.0.0",
    description="Notes on texts, the item workflow still in YAML",
    entrypoints=[notes, notes_strict],
    legacy=LegacyYaml("legacy.yaml", tool_implementations=lambda _root, _services: {}),
)
