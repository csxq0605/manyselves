"""The types a pack's steps pass to each other, and the ones packkit adds.

A step's parameters and return value are Python types; the compiler turns
each into a contract (``compiler/contracts.py``).  This module holds the
types every pack can use: keyed tables, the problems rules find, the result
of a checked model step, conversation references and the two exceptions a
step or Tool raises on purpose.
"""

from __future__ import annotations

from functools import lru_cache
from typing import Any, Generic, Literal, TypeVar

from pydantic import BaseModel, ConfigDict, Field

from manyselves.runtime.run_failure import BusinessError
from manyselves.runtime.tool_journal import RejectedCall

T = TypeVar("T")

Keyed = dict[str, T]
"""A keyed table: the key names the item (Q3, meter-12), the value is its record.
The same shape as a kernel map's results."""


class Stored(BaseModel):
    """A large value kept in the Run's store, its reference in the flow state.

    Until the Run store exists (S2) a Stored value is passed like any other
    model; a model step cannot take one (PK031): what a model reads is
    first made into a small request by a program step.
    """


class Problem(BaseModel):
    """One problem a rule found."""

    model_config = ConfigDict(extra="forbid")
    rule: str = Field(description="规则编号，例如 DX-CITE")
    severity: Literal["hard", "soft"]
    message: str = Field(min_length=1, description="写给模型和人的一句话")
    where: str = Field(default="", description="出在哪里：字段路径、条目编号或句柄")


class Checked(BaseModel, Generic[T]):
    """The result of a model step with rules."""

    value: T
    draft: T | None = None
    problems: list[Problem] = Field(default_factory=list)
    fixed: bool = False
    fix_error: str | None = None


class Conversation(BaseModel):
    """A conversation record, as the conversation actions give it; only passed along."""

    model_config = ConfigDict(extra="allow")


class JournalEntry(BaseModel):
    """One Tool call a model made in a conversation (a receipt)."""

    model_config = ConfigDict(extra="allow")
    receipt: str
    seq: int
    tool: str
    arguments: dict[str, Any] = Field(default_factory=dict)
    state: str
    result: Any = None
    free: bool = False


class LegacyValue:
    """A value whose contract is an existing YAML contract.

    Migration phase M keeps every contract a model sees as it is; a step or
    flow names it with ``LegacySchema("diagnosis-found")`` instead of a type.
    The compiler checks no fields of it, and generates no contract for it.
    """

    __contract__: str = ""


@lru_cache(maxsize=None)
def LegacySchema(contract_id: str) -> type[LegacyValue]:  # noqa: N802 - used like a type
    """The type of a value whose contract is the existing ``contract_id``."""

    name = "Legacy_" + "".join(part.capitalize() for part in contract_id.replace("_", "-").split("-"))
    return type(name, (LegacyValue,), {"__contract__": contract_id, "__module__": __name__})


def is_legacy(annotation: Any) -> bool:
    return isinstance(annotation, type) and issubclass(annotation, LegacyValue)


__all__ = [
    "BusinessError",
    "Checked",
    "Conversation",
    "JournalEntry",
    "Keyed",
    "LegacySchema",
    "LegacyValue",
    "Problem",
    "RejectedCall",
    "Stored",
    "is_legacy",
]
