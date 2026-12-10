from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar

_ON_FIRST_RESPONSE: ContextVar[Callable[[], None] | None] = ContextVar("prefix_lead_on_first_response", default=None)


def notify_first_response() -> None:

    callback = _ON_FIRST_RESPONSE.get()
    if callback is not None:
        callback()


@contextmanager
def watching_first_response(callback: Callable[[], None]) -> Iterator[None]:

    outer = _ON_FIRST_RESPONSE.get()

    def both() -> None:
        callback()
        if outer is not None:
            outer()

    token = _ON_FIRST_RESPONSE.set(both)
    try:
        yield
    finally:
        _ON_FIRST_RESPONSE.reset(token)
