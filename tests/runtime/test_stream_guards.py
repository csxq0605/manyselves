"""Stream guards, provider cleanup and retry boundaries."""
import asyncio
from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from manyselves.runtime.providers.stream_guards import StreamRepetitionGuard, resolve_stream_timeouts
from manyselves.runtime.runtime_errors import MalformedModelOutputError, classify_runtime_error


# ---------------------------------------------------------------------------
# StreamRepetitionGuard
# ---------------------------------------------------------------------------

def _feed_all(guard: StreamRepetitionGuard, text: str, chunk_size: int = 128) -> None:
    for i in range(0, len(text), chunk_size):
        guard.feed(text[i : i + chunk_size])


_PREAMBLE = "".join(f"normal prose line {i} with varied content. " for i in range(80))


def test_repetition_guard_detects_8x_repeated_block() -> None:
    """8+ repetitions of a >=20-char block triggers the guard."""
    unit = '{"row_id": 42, "status": "pending", "value": 1234}\n'
    guard = StreamRepetitionGuard()
    with pytest.raises(MalformedModelOutputError, match="degenerate repetition"):
        _feed_all(guard, _PREAMBLE + unit * 8)


def test_repetition_guard_detects_400_identical_chars() -> None:
    """400+ consecutive identical chars triggers the guard."""
    guard = StreamRepetitionGuard()
    _feed_all(guard, " " * 399)
    with pytest.raises(MalformedModelOutputError, match="identical"):
        guard.feed(" ")


def test_repetition_guard_detects_newline_run() -> None:
    guard = StreamRepetitionGuard()
    with pytest.raises(MalformedModelOutputError):
        guard.feed("start" + "\n" * 400 + "end")


def test_repetition_guard_no_false_positive_markdown_table() -> None:
    """Normal Markdown tables with repeated structure must NOT trigger."""
    header = "| 序号 | 名称 | 描述 | 状态 |\n|------|------|------|------|\n"
    rows = "".join(f"| {i} | 设备{i:03d} | 配电箱{i:03d} 正常运行 | OK |\n" for i in range(1, 100))
    guard = StreamRepetitionGuard()
    _feed_all(guard, header + rows)  # should NOT raise


def test_repetition_guard_no_false_positive_json_keys() -> None:
    """Repeated JSON keys with different values must NOT trigger."""
    items = "[" + ",".join(f'{{"row_id": {i}, "status": "ok", "value": {i * 10}}}' for i in range(200)) + "]"
    guard = StreamRepetitionGuard()
    _feed_all(guard, items)  # should NOT raise


def test_repetition_guard_no_false_positive_short_text() -> None:
    """A two-character motif is below the minimum block length."""
    guard = StreamRepetitionGuard()
    guard.feed("ab" * 100)


def test_repetition_guard_no_false_positive_varied_prose() -> None:
    """Long, varied prose does not trigger even if some short phrases repeat."""
    text = "".join(f"sentence number {i}: this is unique content for line {i}.\n" for i in range(80))
    guard = StreamRepetitionGuard()
    _feed_all(guard, text)  # should NOT raise


def test_repetition_guard_exactly_7_reps_no_trigger() -> None:
    """7 repetitions of a 30-char unit must NOT trigger (need >=8)."""
    unit = "UNIT_OF_THIRTY_CHARS_XY_HERE__"  # exactly 30 chars
    assert len(unit) == 30
    guard = StreamRepetitionGuard()
    _feed_all(guard, _PREAMBLE + unit * 7)  # should NOT raise


def test_repetition_guard_exactly_8_reps_triggers() -> None:
    """8 repetitions of a 30-char unit MUST trigger."""
    unit = "UNIT_OF_THIRTY_CHARS_XY_HERE__"
    guard = StreamRepetitionGuard()
    _feed_all(guard, _PREAMBLE + unit * 7)
    with pytest.raises(MalformedModelOutputError, match="period=30"):
        guard.feed(unit)


@pytest.mark.parametrize("size", [20, 137, 400])
def test_repetition_in_arbitrary_chunks(size):
    unit = "".join(chr(0x4e00 + i) for i in range(size))
    guard = StreamRepetitionGuard()
    _feed_all(guard, (unit * 8)[:-1], chunk_size=1)
    with pytest.raises(MalformedModelOutputError, match=f"period={size}"):
        guard.feed(unit[-1] + _PREAMBLE)


@pytest.mark.parametrize("size", [19, 401])
def test_period_outside_range(size):
    unit = "".join(chr(0x4e00 + i) for i in range(size))
    StreamRepetitionGuard().feed(unit * 9)


# ---------------------------------------------------------------------------
# resolve_stream_timeouts
# ---------------------------------------------------------------------------

def test_resolve_timeouts_explicit_overrides_all() -> None:
    assert resolve_stream_timeouts(42.0, reasoning_effort="none", reasoning_enabled=None) == (42.0, 42.0)
    assert resolve_stream_timeouts(99.5, reasoning_effort=None, reasoning_enabled=False) == (99.5, 99.5)
    assert resolve_stream_timeouts(10.0, reasoning_effort="high", reasoning_enabled=True) == (10.0, 10.0)


def test_resolve_timeouts_none_effort_fast() -> None:
    first, inter = resolve_stream_timeouts(None, reasoning_effort="none", reasoning_enabled=None)
    assert (first, inter) == (60.0, 45.0)


def test_resolve_timeouts_disabled_reasoning_fast() -> None:
    first, inter = resolve_stream_timeouts(None, reasoning_effort=None, reasoning_enabled=False)
    assert (first, inter) == (60.0, 45.0)


def test_resolve_timeouts_thinking_generous() -> None:
    for effort in ("low", "medium", "high", None):
        first, inter = resolve_stream_timeouts(None, reasoning_effort=effort, reasoning_enabled=None)
        assert (first, inter) == (180.0, 90.0), f"effort={effort!r}"
    first, inter = resolve_stream_timeouts(None, reasoning_effort=None, reasoning_enabled=True)
    assert (first, inter) == (180.0, 90.0)


# ---------------------------------------------------------------------------
# AgentLoop._output_limit_for_request respects task_max_output_tokens
# ---------------------------------------------------------------------------

def _make_agent_loop(tmp_path, *, task_max_output_tokens=None, provider_max_output=None):
    from manyselves.config.schema import AgentDefaults
    from manyselves.runtime.loops.agent_loop import AgentLoop
    from manyselves.runtime.loops.bus import MessageBus
    from manyselves.runtime.providers.base import LLMProvider, LLMResponse
    from manyselves.runtime.tools.registry import ToolRegistry

    class _FakeProvider(LLMProvider):
        def __init__(self):
            super().__init__("key", model="fake")
            if provider_max_output is not None:
                self.max_output_tokens = provider_max_output

        async def chat(self, messages, tools=None, temperature=0.1, max_tokens=8192,
                       reasoning_enabled=None, reasoning_effort=None):
            return LLMResponse(content="done", stop_reason="end_turn")

    return AgentLoop(
        agent_type="test",
        workspace=tmp_path,
        tools=ToolRegistry(),
        bus=MessageBus(),
        config=AgentDefaults(),
        llm_provider=_FakeProvider(),
        task_max_output_tokens=task_max_output_tokens,
        system_prompt="Test assistant",
    )


def test_output_limit_respects_task_cap(tmp_path) -> None:
    loop = _make_agent_loop(tmp_path, task_max_output_tokens=4096, provider_max_output=65536)
    assert loop._output_limit_for_request() == 4096


def test_output_limit_no_cap_uses_provider(tmp_path) -> None:
    loop = _make_agent_loop(tmp_path, task_max_output_tokens=None, provider_max_output=16384)
    assert loop._output_limit_for_request() == 16384


def test_output_limit_cap_larger_than_provider_uses_provider(tmp_path) -> None:
    # task cap larger than provider limit → provider limit wins
    loop = _make_agent_loop(tmp_path, task_max_output_tokens=99999, provider_max_output=8192)
    assert loop._output_limit_for_request() == 8192


def test_task_cap_cannot_exceed_provider_even_with_config_override(tmp_path):
    loop = _make_agent_loop(tmp_path, task_max_output_tokens=16384, provider_max_output=8192)
    loop.config.max_tokens = 32768
    assert loop._output_limit_for_request() == 8192


# ---------------------------------------------------------------------------
# MalformedModelOutputError is retryable and doesn't pollute history
# ---------------------------------------------------------------------------

def test_malformed_output_error_is_retryable() -> None:
    exc = MalformedModelOutputError("degenerate repetition detected", raw_output="...")
    policy = classify_runtime_error(exc, retry_number=1)
    assert policy.retryable is True
    assert policy.delay_seconds <= 2.0
    assert policy.max_retries >= 2


def test_malformed_output_error_carries_raw_output() -> None:
    raw = "abc" * 100
    exc = MalformedModelOutputError("test", raw_output=raw)
    assert exc.raw_output == raw


class _OpenAIStream:
    def __init__(self, *parts):
        self.parts = iter(parts)
        self.close = AsyncMock()

    def __aiter__(self):
        return self

    async def __anext__(self):
        part = next(self.parts, None)
        if part is None:
            raise StopAsyncIteration
        delta = SimpleNamespace(content=part, tool_calls=None)
        return SimpleNamespace(choices=[SimpleNamespace(delta=delta, finish_reason=None)])


def _openai(*streams):
    from manyselves.runtime.providers.openai_provider import OpenAICompatProvider

    provider = OpenAICompatProvider.__new__(OpenAICompatProvider)
    provider.model = "fake"
    provider.provider_type = "openai"
    provider.client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=AsyncMock(side_effect=streams))))
    return provider


@pytest.mark.asyncio
async def test_repetition_retries_without_committing_partial_history(tmp_path):
    from manyselves.interfaces.types import UserMessage

    bad = _OpenAIStream("discard me", "!" * 400)
    provider = _openai(bad, _OpenAIStream("recovered"))
    loop = _make_agent_loop(tmp_path, task_max_output_tokens=4096)
    loop.llm_provider = provider
    loop._wait_before_retry = AsyncMock(return_value=False)
    await loop._process_message(UserMessage(content="hello", agent_type="test"))
    bad.close.assert_awaited_once()
    loop._wait_before_retry.assert_awaited_once_with(1.0)
    first, retry = provider.client.chat.completions.create.await_args_list
    assert first.kwargs == retry.kwargs
    assert retry.kwargs["max_tokens"] == 4096
    assert "discard me" not in str(retry.kwargs["messages"])
    assert [(m.role, m.content) for m in loop.conversation_messages()] == [
        ("user", "hello"), ("assistant", "recovered")
    ]


@pytest.mark.asyncio
async def test_openai_timeouts_cover_open_first_chunk_and_later_reads(monkeypatch):
    provider = _openai(_OpenAIStream("one", "two"))
    wait = AsyncMock(wraps=asyncio.wait_for)
    monkeypatch.setattr(asyncio, "wait_for", wait)
    async for _ in provider.chat_stream([], reasoning_effort="none"):
        pass
    assert [call.kwargs["timeout"] for call in wait.await_args_list] == [60, 60, 45, 45]


@pytest.mark.asyncio
@pytest.mark.parametrize("kind,field", [("text_delta", "text"), ("thinking_delta", "thinking"), ("input_json_delta", "partial_json")])
async def test_anthropic_repetition_closes_stream(kind, field):
    from manyselves.runtime.providers.anthropic_provider import AnthropicProvider

    closed = False

    async def events():
        delta = SimpleNamespace(type=kind, **{field: "x" * 400})
        yield SimpleNamespace(type="content_block_delta", index=0, delta=delta)

    @asynccontextmanager
    async def stream(**kwargs):
        nonlocal closed
        try:
            yield events()
        finally:
            closed = True

    provider = AnthropicProvider.__new__(AnthropicProvider)
    provider.model = "fake"
    provider.client = SimpleNamespace(messages=SimpleNamespace(stream=stream))
    with pytest.raises(MalformedModelOutputError) as caught:
        async for _ in provider.chat_stream([]):
            pytest.fail("degenerate chunk escaped")
    assert closed
    assert classify_runtime_error(caught.value).retryable
