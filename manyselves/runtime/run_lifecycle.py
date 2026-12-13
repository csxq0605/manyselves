from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from typing import Any, Protocol

from manyselves.kernel.durable import RunState

RUN_CANCEL_REQUESTED = "run cancelled by user"
_CANCEL_REPEAT_SECONDS = 1.0


class StartNotifications(Protocol):
    def register_started(self, run_id: str, callback: Callable[[RunState], None]) -> None: ...

    def unregister_started(self, run_id: str) -> None: ...


class DetachedRunTaskOwner:
    def __init__(self) -> None:
        self._tasks: set[asyncio.Task[Any]] = set()
        self._tasks_by_run: dict[str, asyncio.Task[Any]] = {}

    @property
    def active(self) -> bool:
        return any(not task.done() for task in self._tasks)

    def is_active(self, run_id: str) -> bool:

        task = self._tasks_by_run.get(run_id)
        return task is not None and not task.done()

    async def accept_after_persisted_state(self, *, run_id: str, state_store: StartNotifications, operation: Awaitable[dict[str, Any]]) -> dict[str, Any]:

        if self.is_active(run_id):
            return {"run_id": run_id, "task_id": None}

        started = asyncio.Event()
        state_store.register_started(run_id, lambda _state: started.set())
        task = asyncio.create_task(operation)
        self._tasks.add(task)
        self._tasks_by_run[run_id] = task
        task.add_done_callback(lambda completed: self._discard_task(run_id, completed))
        started_waiter = asyncio.create_task(started.wait())
        try:
            done, _pending = await asyncio.wait({task, started_waiter}, return_when=asyncio.FIRST_COMPLETED)
            if started_waiter in done:
                return {"run_id": run_id, "task_id": None}

            # Failures before the first save remain synchronous API errors.
            if not started.is_set():
                return task.result()
            try:
                return task.result()
            except BaseException:
                return {"run_id": run_id, "task_id": None}
        finally:
            started_waiter.cancel()
            if not started.is_set():
                state_store.unregister_started(run_id)

    def cancel(self, run_id: str) -> Awaitable[Any] | None:

        task = self._tasks_by_run.get(run_id)
        if task is None or task.done():
            return None
        task.cancel(RUN_CANCEL_REQUESTED)
        return self._settle_cancel(task)

    @staticmethod
    async def _settle_cancel(task: asyncio.Task[Any]) -> None:
        # Code that turns BaseException into a result would absorb one
        # cancel; repeat the labelled cancel until the task stops.
        while not task.done():
            await asyncio.wait({task}, timeout=_CANCEL_REPEAT_SECONDS)
            if not task.done():
                task.cancel(RUN_CANCEL_REQUESTED)

    def _discard_task(self, run_id: str, task: asyncio.Task[Any]) -> None:
        self._tasks.discard(task)
        if self._tasks_by_run.get(run_id) is task:
            self._tasks_by_run.pop(run_id, None)
        if task.cancelled():
            return
        # Consume background exceptions after the runtime saves the failure.
        task.exception()

    async def close(self) -> None:

        tasks = tuple(self._tasks)
        if tasks:
            # Let accepted runs persist their terminal state on shutdown.
            await asyncio.gather(*tasks, return_exceptions=True)


__all__ = ["DetachedRunTaskOwner", "RUN_CANCEL_REQUESTED"]
