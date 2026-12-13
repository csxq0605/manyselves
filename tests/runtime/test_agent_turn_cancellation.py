"""Cancelling the caller of an Agent turn stops that turn's model and tool work."""

import asyncio

import pytest

from manyselves.config.schema import AgentDefaults
from manyselves.runtime.agent_execution import AgentExecutionService, AgentTurnRequest
from manyselves.runtime.loops.agent_loop import AgentLoop
from manyselves.runtime.loops.bus import MessageBus
from manyselves.runtime.providers.base import LLMProvider, LLMResponse, LLMToolCall
from manyselves.runtime.tools.registry import Tool, ToolRegistry


class SlowToolCallProvider(LLMProvider):
    """Answers after a delay with a call to the file-writing tool."""

    def __init__(self) -> None:
        super().__init__("key", model="slow-model")
        self.calls = 0

    async def chat(self, messages, tools=None, temperature=0.1, max_tokens=8192):
        self.calls += 1
        await asyncio.sleep(0.2)
        if self.calls == 1:
            return LLMResponse(
                content="",
                tool_calls=[LLMToolCall(id="write-1", name="write_marker", arguments={})],
            )
        return LLMResponse(content="done")


class WriteMarkerTool(Tool):
    name = "write_marker"
    description = "Write a marker file."

    def __init__(self, path) -> None:
        self.path = path

    async def __call__(self) -> dict:
        self.path.write_text("written", encoding="utf-8")
        return {"status": "ok"}


@pytest.mark.asyncio
async def test_cancelled_turn_does_not_run_tools_afterwards(tmp_path) -> None:
    bus = MessageBus()
    bus_task = asyncio.create_task(bus.process_queue())
    marker = tmp_path / "marker.txt"
    tools = ToolRegistry()
    tools.register(WriteMarkerTool(marker))
    provider = SlowToolCallProvider()
    service = AgentExecutionService(bus)
    try:
        session = await service.start_or_restore(
            workflow_id="wf",
            conversation_key="conv",
            runtime_id="agent-a",
            session_id="session-a",
            session_factory=lambda: AgentLoop(
                agent_type="agent-a", workspace=tmp_path, tools=tools, bus=bus,
                config=AgentDefaults(), llm_provider=provider,
            ),
        )
        turn = asyncio.create_task(service.dispatch_turn(session, AgentTurnRequest(
            content="write the marker", message_id="m1", workflow_id="wf",
            run_id="run", task_id="task", task_attempt_id="attempt",
        )))
        await asyncio.sleep(0.05)
        turn.cancel()
        with pytest.raises(asyncio.CancelledError):
            await turn
        await asyncio.sleep(0.6)
        assert not marker.exists()
    finally:
        await service.close_workflow("wf")
        bus.shutdown()
        await bus_task


@pytest.mark.asyncio
async def test_one_run_cancel_stops_parallel_agent_turns_through_the_host(tmp_path) -> None:
    """Run cancel from the lifecycle owner reaches every branch's Agent turn."""

    from manyselves.runtime import run_lifecycle
    from tests.runtime.durable_helpers import CMD, RUN, bind

    bus = MessageBus()
    bus_task = asyncio.create_task(bus.process_queue())
    service = AgentExecutionService(bus)
    markers = {name: tmp_path / f"{name}.txt" for name in ("left", "right")}
    started = asyncio.Event()

    active = set()

    async def turn(name):
        tools = ToolRegistry()
        tools.register(WriteMarkerTool(markers[name]))
        provider = SlowToolCallProvider()
        session = await service.start_or_restore(
            workflow_id="wf", conversation_key=name, runtime_id=f"agent-{name}",
            session_id=f"session-{name}",
            session_factory=lambda: AgentLoop(
                agent_type=f"agent-{name}", workspace=tmp_path, tools=tools, bus=bus,
                config=AgentDefaults(), llm_provider=provider,
            ),
        )
        active.add(name)
        if active == set(markers):
            started.set()
        await service.dispatch_turn(session, AgentTurnRequest(
            content="write the marker", message_id=f"{name}-m1", workflow_id="wf",
            run_id=RUN, task_id=name, task_attempt_id=name,
        ))

    async def flow(data, ctx):
        await ctx.parallel(**{name: turn(name) for name in markers})

    binding = bind(tmp_path, flow)
    original = run_lifecycle._CANCEL_REPEAT_SECONDS
    # A single cancel must be enough: a repeat would only come after this.
    run_lifecycle._CANCEL_REPEAT_SECONDS = 30.0
    try:
        await binding.start_detached(CMD, "flow", {})
        await asyncio.wait_for(started.wait(), 5)
        await asyncio.sleep(0.05)
        settled = binding.cancel(RUN)
        assert settled is not None
        await asyncio.wait_for(settled, 10)
        await asyncio.sleep(0.6)

        state = binding.state_store.load(RUN)
        assert state.status.value == "cancelled"
        assert not any(marker.exists() for marker in markers.values())
    finally:
        run_lifecycle._CANCEL_REPEAT_SECONDS = original
        await service.close_workflow("wf")
        bus.shutdown()
        await bus_task


class BlockingNonStreamingProvider(LLMProvider):
    """No streaming support; the plain request never answers on its own."""

    def __init__(self) -> None:
        super().__init__("key", model="blocking-model")
        self.started = asyncio.Event()
        self.cancelled = False

    async def chat_stream(self, *args, **kwargs):
        raise NotImplementedError

    async def chat(self, messages, tools=None, temperature=0.1, max_tokens=8192):
        self.started.set()
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            self.cancelled = True
            raise


@pytest.mark.asyncio
async def test_interrupt_stops_a_non_streaming_request(tmp_path) -> None:
    from manyselves.runtime.providers.base import Message

    provider = BlockingNonStreamingProvider()
    loop = AgentLoop(
        agent_type="agent-a", workspace=tmp_path, tools=ToolRegistry(), bus=MessageBus(),
        config=AgentDefaults(), llm_provider=provider,
    )
    request = asyncio.create_task(
        loop._chat_followup([Message(role="user", content="hi")], None, None)  # noqa: SLF001
    )
    await asyncio.wait_for(provider.started.wait(), timeout=2)

    loop.cancel_current()
    response = await asyncio.wait_for(request, timeout=2)

    assert response.content == ""
    assert response.tool_calls == []
    assert provider.cancelled is True
