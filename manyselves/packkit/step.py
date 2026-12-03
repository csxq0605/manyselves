"""``@step``: one deterministic thing the program does."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import Any

from .context import StepContext
from .declared import Declared


class Step(Declared):
    kind = "step"

    def __init__(
        self,
        fn: Callable[..., Any],
        *,
        id: str | None,  # noqa: A002
        publishes: str | None,
        reads: Sequence[str],
        version: str | None,
        legacy_files: bool,
    ) -> None:
        super().__init__(fn, id=id)
        self.publishes = publishes
        self.reads = tuple(reads)
        self.version = version
        self.legacy_files = legacy_files

    def __call__(self, *args: Any, **kwargs: Any) -> Any:
        from .compiler.trace import current_trace

        trace = current_trace()
        if trace is None:
            return self.fn(*args, **kwargs)
        return trace.call(self, args, kwargs)


def step(
    fn: Callable[..., Any] | None = None,
    *,
    id: str | None = None,  # noqa: A002
    publishes: str | None = None,
    reads: Sequence[str] = (),
    version: str | None = None,
    legacy_files: bool = False,
) -> Any:
    def wrap(target: Callable[..., Any]) -> Step:
        return Step(target, id=id, publishes=publishes, reads=reads, version=version, legacy_files=legacy_files)

    return wrap(fn) if fn is not None else wrap


__all__ = ["Step", "StepContext", "step"]
