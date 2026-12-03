"""A model step with a tool budget taken from its input, and a fix round with its own."""

from __future__ import annotations

from pydantic import BaseModel, Field


class Ask(BaseModel):
    key: str
    calls: int = Field(description="这一回合最多调几次工具")


class Probe(BaseModel):
    n: int


class Count(BaseModel):
    key: str
    note: str = ""
