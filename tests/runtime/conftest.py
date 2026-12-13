import asyncio

import pytest

from manyselves.runtime.loops.bus import MessageBus


@pytest.fixture
async def bus():
    bus = MessageBus()
    worker = asyncio.create_task(bus.process_queue())
    try:
        yield bus
    finally:
        bus.shutdown()
        worker.cancel()
        await asyncio.gather(worker, return_exceptions=True)
