"""A YAML entrypoint over a flow written in Python (``LegacyYaml.called``), and what came with it.

- ``review`` (YAML) calls ``tidy-text`` (Python) by workflow id, its text
  under the YAML's ``child_input_variable`` (``text-in``); ``tidy-direct``
  (Python) calls the same workflow;
- the YAML part's Tools get the platform's services
  (``tool_implementations(workspace, services)``) and run in its run context
  (``run_context``);
- an ``async def`` step, ``together``'s results passed on whole, and the
  knowledge base outside the workspace (``ctx.legacy.knowledge_root``);
- a step whose result is a YAML contract hands the kernel the value it
  returned: a ``Guarded``'s reading checks itself only where its step made
  it, as an evidence item checks its section against a tree bound for one
  call;
- ``ask`` and ``publish`` named by ``call_id``.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path
from typing import Any

from pydantic import BaseModel, model_validator

from manyselves.packkit import (
    Interaction,
    LegacySchema,
    LegacyYaml,
    Output,
    Pack,
    StepContext,
    ask,
    flow,
    publish,
    step,
    together,
)

Text = LegacySchema("text")
Checked = LegacySchema("guarded")

# Set by the YAML part's run context around each execution of a Run.
RUN_SCOPE: ContextVar[str | None] = ContextVar("legacy_called_run_scope", default=None)
# Set only inside the step that makes a Guarded, as a section tree bound for one call.
_MAKING: ContextVar[bool] = ContextVar("legacy_called_making", default=False)


class Reading(BaseModel):
    text: str

    @model_validator(mode="after")
    def made_by_its_step(self) -> Reading:
        if not _MAKING.get():
            raise ValueError("a reading is checked only where its step made it")
        return self


class Guarded(BaseModel):
    """A tidied text whose reading checks itself only where its step made it (as an evidence item
    checks its section against a tree bound for one call)."""

    reading: Reading
    knowledge: str | None


class Words(BaseModel):
    words: list[str]


@step(id="shout")
async def shout(text: Text) -> Words:
    """The text's words, loud (an ``async def`` step)."""

    return Words(words=[word.upper() for word in text["text"].split()])


@step(id="whisper")
def whisper(text: Text) -> Words:
    """The text's words, quiet."""

    return Words(words=[word.lower() for word in text["text"].split()])


@step(id="combine", legacy_files=True)
def combine(ctx: StepContext, parts: dict[str, Any]) -> Checked:
    """Both readings, and where the knowledge base is."""

    token = _MAKING.set(True)
    try:
        knowledge = ctx.legacy.knowledge_root
        text = " / ".join(" ".join(parts[name]["words"]) for name in sorted(parts))
        return Guarded(reading=Reading(text=text), knowledge=knowledge.name if knowledge else None)
    finally:
        _MAKING.reset(token)


@flow(id="tidy-text", input_variable="text-in")
def tidy(text: Text) -> Checked:
    """Read a text loud and quiet, side by side."""

    parts = together(loud=lambda: shout(text), quiet=lambda: whisper(text))
    return combine(parts)


@flow(id="tidy-direct")
def tidy_direct(text: Text) -> Checked:
    """The same tidying, called from Python."""

    return tidy(text)


CONFIRM = Interaction(id="confirm-text", title="Confirm the text", type=Text, kind="confirmation")
SHOWN = Output(id="shown-text", label="The text confirmed", type=Text)


@flow(id="confirm")
def confirm(text: Text) -> Text:
    """Ask a person to confirm the text, and show what they confirmed."""

    confirmed = ask(CONFIRM, call_id="confirm-it")
    publish(SHOWN, confirmed, call_id="show-it")
    return confirmed


def _tools(_workspace: Path, services: Any) -> dict[str, Any]:
    def stamp(value: Guarded) -> dict[str, Any]:
        root = services.global_knowledge_root
        return {"text": value.reading.text, "knowledge": value.knowledge, "scope": RUN_SCOPE.get(),
                "services_knowledge": Path(root).name if root else None}

    return {"stamp-run": stamp}


def _scope(_workspace: Path):
    @contextmanager
    def scope(run_id: str) -> Iterator[None]:
        token = RUN_SCOPE.set(f"run {run_id}")
        try:
            yield
        finally:
            RUN_SCOPE.reset(token)

    return scope


def _start(_workspace: Path):
    def start_input(_run_id: str, _workflow_id: str, values: Any) -> dict[str, Any]:
        return {"request": values}

    return start_input


PACK = Pack(
    id="legacy-called",
    version="1.0.0",
    description="A YAML entrypoint over a flow written in Python",
    entrypoints=[tidy_direct, confirm],
    legacy=LegacyYaml(
        "legacy.yaml",
        tool_implementations=_tools,
        start_input=_start,
        entrypoints=("review",),
        called=(tidy,),
        run_context=_scope,
    ),
)
