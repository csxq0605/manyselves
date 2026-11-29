"""The process-wide cap on model requests in flight: fanned-out workflows stay under the gateway's limit."""

from __future__ import annotations

import asyncio

import pytest

from manyselves.config.schema import AgentDefaults
from manyselves.runtime.definition_agent import _admission
from manyselves.runtime.request_limit import request_limit


@pytest.mark.asyncio
async def test_no_more_requests_in_flight_than_the_cap() -> None:
    limit = request_limit(2)
    assert limit is request_limit(2) and request_limit(None) is None
    peak = 0

    async def one() -> None:
        nonlocal peak
        lease = await limit.acquire("openai", "m", estimated_tokens=10)
        peak = max(peak, limit.in_flight)
        await asyncio.sleep(0.01)
        await lease.release()
        await lease.release()  # a second release is a no-op

    await asyncio.gather(*(one() for _ in range(7)))
    assert peak == 2 and limit.in_flight == 0


@pytest.mark.asyncio
async def test_the_cap_is_installed_only_when_the_defaults_set_one() -> None:
    assert _admission(AgentDefaults()) == {}
    assert _admission(AgentDefaults(max_concurrent_requests=12))["provider_admission"].limit == 12
