"""A pack without YAML whose item flow keeps its own workflow id (``Pack.named_flows``).

``mark-all`` marks each word of a text with ``each`` over ``mark-word``
and joins the marks with ``join-marks``.  Both are named flows: compiled
once under their own id, which the map and the subworkflow call reach,
as a pack written from YAML keeps the ids its runs know them by.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel

from manyselves.packkit import Pack, each, flow, step


class Text(BaseModel):
    text: str


class Marked(BaseModel):
    key: str
    word: str


class JoinedMarks(BaseModel):
    text: str
    marks: list[str]


class SplitWords(BaseModel):
    items: list[dict[str, Any]]


@step(id="split-text")
def split_text(text: Text) -> SplitWords:
    """The text's words as items keyed by position."""

    return SplitWords(items=[{"id": f"w{number}", "word": word}
                             for number, word in enumerate(text.text.split(), start=1)])


@step(id="mark")
def mark(item: dict[str, Any], key: str) -> Marked:
    """One word, upper case, with the key it was given."""

    return Marked(key=key, word=item["word"].upper())


@flow(id="mark-word")
def mark_word(item: dict[str, Any], item_key: str) -> Marked:
    """One word, marked by the key its map gives it."""

    return mark(item=item, key=item_key)


@step(id="join")
def join(marks: dict[str, Any], request: Text) -> JoinedMarks:
    """The marks in key order, with the text they came from."""

    return JoinedMarks(text=request.text, marks=[f"{key}:{marks[key]['word']}" for key in sorted(marks)])


@flow(id="join-marks")
def join_marks(marks: dict[str, Any], request: Text) -> JoinedMarks:
    """Join a map's marks."""

    return join(marks=marks, request=request)


@flow(id="mark-all")
def mark_all(text: Text) -> JoinedMarks:
    """Mark each word by its key, then join the marks."""

    words = split_text(text)
    marks = each(words.items, mark_word, key="id", call_id="mark")
    return join_marks(marks.results, text)


PACK = Pack(
    id="named-flows",
    version="1.0.0",
    description="An item flow kept under its own workflow id",
    entrypoints=[mark_all],
    named_flows=(mark_word, join_marks),
)
