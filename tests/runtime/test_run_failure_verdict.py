"""An authentication failure stays "not retryable" from the Agent loop to the Run."""

import asyncio

import pytest

from manyselves.config.schema import AgentDefaults
from manyselves.runtime.loops.bus import MessageBus
from manyselves.runtime.providers.base import LLMProvider
from manyselves.runtime.run_failure import describe_failure


class AuthenticationError(Exception):
    status_code = 401


class RejectingProvider(LLMProvider):
    """An ordinary Provider whose key is no longer valid."""

    def __init__(self) -> None:
        super().__init__("expired-key", model="any-model")
        self.calls = 0

    async def chat(self, messages, tools=None, temperature=0.1, max_tokens=8192, **_):
        self.calls += 1
        raise AuthenticationError("Error code: 401 - invalid x-api-key")

    async def chat_stream(self, *args, **kwargs):
        self.calls += 1
        raise AuthenticationError("Error code: 401 - invalid x-api-key")
        yield  # pragma: no cover - makes this an async generator


async def _run_once(tmp_path, provider):
    from manyselves.runtime.durable import AgentSpec, DurablePack, FlowSpec
    from manyselves.runtime.services import RuntimeServicesView
    from tests.runtime.durable_helpers import CMD, RUN, Answer

    async def flow(data, ctx):
        return await ctx.ask("turn", {}, agent="writer", conversation=ctx.conversation("writer", key="c"),
                             prompt="prompt.md", output_model=Answer)

    (tmp_path / "prompt.md").write_text("Answer.", encoding="utf-8")
    bus = MessageBus()
    worker = asyncio.create_task(bus.process_queue())
    services = RuntimeServicesView(workspace=tmp_path, bus=bus, agent_defaults=AgentDefaults(),
                                   active_provider=provider, global_knowledge_root=None)
    pack = DurablePack("demo", "1", "Offline", tmp_path, [FlowSpec("flow", flow)],
                       agents=[AgentSpec("writer", "Answer.")])
    binding = pack.bind(workspace=tmp_path, services=services)
    try:
        with pytest.raises(RuntimeError):
            await asyncio.wait_for(binding.start(CMD, "flow", {}), 10)
        return binding.state_store.load(RUN)
    finally:
        await binding.close()
        bus.shutdown()
        await worker


@pytest.mark.asyncio
async def test_authentication_failure_reaches_the_run_as_not_retryable(tmp_path) -> None:
    provider = RejectingProvider()

    state = await _run_once(tmp_path, provider)

    record = state.steps["turn"]
    assert record.meta["failure"] == {"category": "authentication", "retryable": False}
    failure = describe_failure(state.model_dump(mode="json"))
    assert failure is not None
    assert (failure.category, failure.retryable) == ("provider", False)
    # The loop itself did not retry an authentication failure either.
    assert provider.calls == 1


def test_runs_recorded_without_a_verdict_still_use_the_error_text() -> None:
    from manyselves.runtime.run_failure import _classify

    assert _classify("invoke_agent", "HTTP 529 overloaded") == ("temporary", True)
    assert _classify("invoke_agent", "no usable result") == ("model", True)
    assert _classify(
        "invoke_agent", "anything", {"category": "rate_limit", "retryable": True}
    ) == ("temporary", True)
    assert _classify(
        "invoke_agent", "anything", {"category": "malformed_output", "retryable": True}
    ) == ("model", True)
