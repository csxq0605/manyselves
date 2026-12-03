"""``@tool``: a read-only function a model calls during its turn."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import Any

from .context import ToolContext
from .declared import Declared


class Tool(Declared):
    kind = "tool"

    def __init__(
        self,
        fn: Callable[..., Any],
        *,
        id: str | None,  # noqa: A002
        reads: Sequence[str],
        parallel_safe: bool,
        reuse_result: bool,
        instructions: str | None,
    ) -> None:
        super().__init__(fn, id=id)
        self.reads = tuple(reads)
        self.parallel_safe = parallel_safe
        self.reuse_result = reuse_result
        self._instructions = instructions

    @property
    def instructions(self) -> str | None:
        return self._instructions if self._instructions is not None else (self.doc_body or None)

    @property
    def request_type(self) -> Any:
        return next(iter(self.params.values()), None)

    def __call__(self, *args: Any, **kwargs: Any) -> Any:
        return self.fn(*args, **kwargs)


def tool(
    fn: Callable[..., Any] | None = None,
    *,
    id: str | None = None,  # noqa: A002
    reads: Sequence[str] = (),
    parallel_safe: bool = True,
    reuse_result: bool = True,
    instructions: str | None = None,
) -> Any:
    def wrap(target: Callable[..., Any]) -> Tool:
        return Tool(target, id=id, reads=reads, parallel_safe=parallel_safe,
                    reuse_result=reuse_result, instructions=instructions)

    return wrap(fn) if fn is not None else wrap


__all__ = ["Tool", "ToolContext", "tool"]
