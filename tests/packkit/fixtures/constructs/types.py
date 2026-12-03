"""The constructs pack: together, cases, in_order, repeat / again and stop in one flow."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class Request(BaseModel):
    text: str = Field(min_length=1)
    route: Literal["a", "b", "c"] = "a"
    rounds: int = Field(default=2, ge=1, le=5)
    give_up: bool = False


class Item(BaseModel):
    key: str
    text: str


class Items(BaseModel):
    items: list[Item]


class Count(BaseModel):
    n: int
    round: int = 0
    done: bool = False


class Label(BaseModel):
    text: str


class Note(BaseModel):
    """A note on one item."""

    key: str
    note: str


class Result(BaseModel):
    words: int
    first: str
    route: str
    notes: list[str]
