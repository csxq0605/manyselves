import pytest

from tests.runtime.durable_helpers import CMD, RUN, Answer, bind


@pytest.mark.asyncio
async def test_provider_session_persists_in_run_state(tmp_path, bus):
    async def flow(data, ctx):
        handle = ctx.conversation("writer", key="topic")
        return await ctx.ask("answer", {}, agent="writer", conversation=handle,
                             prompt="prompt.md", output_model=Answer)

    binding = bind(tmp_path, flow, bus=bus, script=[("submit", [{"n": 1}])], loops=[])
    await binding.start(CMD, "flow", {})
    await binding.close()
    record, = binding.state_store.load(RUN).conversations.values()
    assert record.key.agent_id == "writer"
    assert record.external_session_id
    assert record.run_id == RUN


@pytest.mark.asyncio
async def test_same_key_is_isolated_by_agent(tmp_path):
    async def flow(data, ctx):
        first = ctx.conversation("writer", key="topic")
        other = ctx.conversation("reviewer", key="topic")
        assert first.conversation_id != other.conversation_id
        assert ctx.conversation("writer", key="topic").conversation_id == first.conversation_id

    binding = bind(tmp_path, flow)
    await binding.start(CMD, "flow", {})
    assert len(binding.state_store.load(RUN).conversations) == 2
