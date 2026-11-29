"""A process-wide cap on the model requests in flight (``agents.defaults.max_concurrent_requests``).

Workflows fan out: a map of segments, each with a map of events, can put many
requests in flight at once.  The gateway in front of the model has its own
limit; past it, requests come back 429 and wait.  The cap is taken by the Agent
loop's provider admission hook right before a request is sent and released
when the reply ends, so it bounds physical requests only: a task waiting for a
slot holds nothing else, and a retry's backoff does not hold a slot.  Empty
(the default) leaves requests unbounded, as before.
"""

from __future__ import annotations

import asyncio
from typing import Any

_LIMITS: dict[tuple[int, int], "RequestLimit"] = {}


class _Lease:
    def __init__(self, semaphore: asyncio.Semaphore) -> None:
        self._semaphore: asyncio.Semaphore | None = semaphore

    async def release(self, error: BaseException | None = None) -> None:
        semaphore, self._semaphore = self._semaphore, None
        if semaphore is not None:
            semaphore.release()


class RequestLimit:
    """At most ``limit`` requests in flight across every Agent loop of this event loop."""

    def __init__(self, limit: int) -> None:
        if limit < 1:
            raise ValueError("the request limit is at least 1")
        self.limit = limit
        self._semaphore = asyncio.Semaphore(limit)

    @property
    def in_flight(self) -> int:
        return self.limit - self._semaphore._value  # noqa: SLF001 - read only, for tests and logs

    async def acquire(self, provider: Any = None, model: Any = None, **_: Any) -> _Lease:
        await self._semaphore.acquire()
        return _Lease(self._semaphore)


def request_limit(limit: int | None) -> RequestLimit | None:
    """The shared cap for ``limit`` on the running event loop (``None`` when there is no cap)."""

    if not limit:
        return None
    loop = asyncio.get_running_loop()
    key = (id(loop), int(limit))
    found = _LIMITS.get(key)
    if found is None:
        found = _LIMITS[key] = RequestLimit(int(limit))
    return found


__all__ = ["RequestLimit", "request_limit"]
