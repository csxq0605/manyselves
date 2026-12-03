"""What the mini pack's steps pass to each other."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class ReviewRequest(BaseModel):
    """Check each claim of a short document against the document."""

    document: str = Field(min_length=1)
    mode: Literal["quick", "full"] = "full"


class Claim(BaseModel):
    """One claim to check."""

    key: str
    text: str


class ClaimSet(BaseModel):
    claims: list[Claim]


class Verdict(BaseModel):
    """Whether a claim holds, with the words of the claim it rests on."""

    key: str = Field(description="照抄")
    holds: bool
    quote: str = Field(description="判断依据的原文，一字不改")


class Summary(BaseModel):
    """The review: one line per claim, the claims that could not be judged."""

    lines: list[str]
    failed: list[str]
