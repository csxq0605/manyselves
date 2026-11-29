import asyncio
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from manyselves.config.schema import AgentDefaults
from manyselves.interfaces.types import SystemNotice
from manyselves.runtime.loops.agent_loop import AgentLoop
from manyselves.runtime.loops.bus import MessageBus
from manyselves.runtime.providers.base import (
    LLMProvider,
    LLMResponse,
    LLMStreamChunk,
    LLMToolCall,
    ProviderRequestDisposition,
    annotate_provider_request_failure,
)
from manyselves.runtime.tools.registry import Tool, ToolRegistry
from manyselves.runtime.usage_ledger import UsageLedger


class HttpFailureError(RuntimeError):
    def __init__(self, status_code: int, message: str):
        super().__init__(message)
        self.status_code = status_code


class EventuallySuccessfulProvider(LLMProvider):
    def __init__(self, failures: int):
        super().__init__("key", model="retry-model")
        self.failures = failures
        self.calls = 0

    async def chat(self, messages, tools=None, temperature=0.1, max_tokens=8192):
        self.calls += 1
        if self.calls <= self.failures:
            failure = HttpFailureError(429, "request limit")
            raise annotate_provider_request_failure(
                failure,
                ProviderRequestDisposition.DEFINITELY_REJECTED,
            )
        return LLMResponse(content="recovered")


class PartialStreamFailureProvider(LLMProvider):
    def __init__(self):
        super().__init__("key", model="partial-model")
        self.calls = 0

    async def chat(self, messages, tools=None, temperature=0.1, max_tokens=8192):
        raise AssertionError("streaming path should be used")

    async def chat_stream(self, messages, tools=None, temperature=0.1, max_tokens=8192):
        self.calls += 1
        yield LLMStreamChunk(delta="partial")
        raise HttpFailureError(503, "stream disconnected")


class IdleTimeoutAwareProvider(LLMProvider):
    def __init__(self):
        super().__init__("key", model="idle-timeout-aware")
        self.idle_timeouts: list[float | None] = []

    async def chat(self, messages, tools=None, temperature=0.1, max_tokens=8192):
        raise AssertionError("streaming path should be used")

    async def chat_stream(
        self,
        messages,
        tools=None,
        temperature=0.1,
        max_tokens=8192,
        stream_idle_timeout_seconds=None,
    ):
        self.idle_timeouts.append(stream_idle_timeout_seconds)
        yield LLMStreamChunk(delta=None, done=True)


class PreTokenAmbiguousFailureProvider(LLMProvider):
    def __init__(self, error: BaseException):
        super().__init__("key", model="ambiguous-model")
        self.error = error
        self.calls = 0

    async def chat(self, messages, tools=None, temperature=0.1, max_tokens=8192):
        raise AssertionError("streaming path should be used")

    async def chat_stream(self, messages, tools=None, temperature=0.1, max_tokens=8192):
        self.calls += 1
        if False:  # pragma: no cover - makes this an async generator
            yield LLMStreamChunk()
        raise annotate_provider_request_failure(
            self.error,
            ProviderRequestDisposition.ACCEPTED_OR_UNKNOWN,
        )


class BlockingTool(Tool):
    name = "blocking_tool"
    description = "Wait until cancelled."

    def __init__(self):
        self.started = asyncio.Event()

    async def __call__(self, wait: bool = True) -> dict:
        assert wait is True
        self.started.set()
        await asyncio.Event().wait()
        return {"status": "unexpected"}


class CountingTool(Tool):
    name = "counting_tool"
    description = "Count executions."

    def __init__(self):
        self.calls = 0

    async def __call__(self, value: int) -> dict:
        self.calls += 1
        return {"value": value}


class RepeatingToolProvider(LLMProvider):
    def __init__(self):
        super().__init__("key", model="progress-model")
        self.calls = 0
        self.received_messages = []

    async def chat(self, messages, tools=None, temperature=0.1, max_tokens=8192):
        self.calls += 1
        self.received_messages.append(list(messages))
        if self.calls < 3:
            return LLMResponse(
                content="",
                tool_calls=[
                    LLMToolCall(
                        id=f"repeat-{self.calls}",
                        name="counting_tool",
                        arguments={"value": 1},
                    )
                ],
            )
        return LLMResponse(content="stopped repeating")


def _loop(tmp_path: Path, provider: LLMProvider) -> AgentLoop:
    return AgentLoop(
        agent_type="main",
        workspace=tmp_path,
        tools=ToolRegistry(),
        bus=MessageBus(),
        config=AgentDefaults(),
        llm_provider=provider,
    )


@pytest.mark.parametrize("action", ["stop", "fail"])
@pytest.mark.asyncio
async def test_provider_recovery_can_only_tighten_an_existing_retry(
    tmp_path: Path,
    action: str,
) -> None:
    provider = EventuallySuccessfulProvider(failures=1)
    decisions: list[dict] = []

    async def decide(detail: dict) -> str:
        decisions.append(detail)
        return action

    loop = AgentLoop(
        agent_type="main",
        workspace=tmp_path,
        tools=ToolRegistry(),
        bus=MessageBus(),
        config=AgentDefaults(),
        llm_provider=provider,
        provider_recovery_decider=decide,
    )

    with pytest.raises(RuntimeError, match="request limit"):
        await loop._chat_with_retries([], None, "message-1")

    assert provider.calls == 1
    assert len(decisions) == 1
    assert decisions[0]["can_retry"] is True
    row = UsageLedger(tmp_path, "main").rows()[0]
    assert row["retry"] is False
    assert row["retry_decision"] == f"recovery_{action}"


@pytest.mark.asyncio
async def test_provider_recovery_continue_cannot_loosen_non_retryable_failure(
    tmp_path: Path,
) -> None:
    provider = PreTokenAmbiguousFailureProvider(
        HttpFailureError(409, "request id already exists")
    )
    decisions: list[dict] = []

    async def decide(detail: dict) -> str:
        decisions.append(detail)
        return "continue"

    loop = AgentLoop(
        agent_type="main",
        workspace=tmp_path,
        tools=ToolRegistry(),
        bus=MessageBus(),
        config=AgentDefaults(),
        llm_provider=provider,
        provider_recovery_decider=decide,
    )

    with pytest.raises(RuntimeError, match="409"):
        await loop._chat_with_retries([], None, "message-1")

    assert provider.calls == 1
    assert len(decisions) == 1
    assert decisions[0]["can_retry"] is False
    row = UsageLedger(tmp_path, "main").rows()[0]
    assert row["retry"] is False
    assert row["retry_decision"] == "stop_non_retryable"


@pytest.mark.asyncio
async def test_provider_retry_is_bounded_and_announced(tmp_path: Path, monkeypatch):
    provider = EventuallySuccessfulProvider(failures=2)
    loop = _loop(tmp_path, provider)

    async def no_wait(_delay: float) -> bool:
        return False

    monkeypatch.setattr(loop, "_wait_before_retry", no_wait)

    response = await loop._chat_with_retries([], None, "message-1")

    assert response.content == "recovered"
    assert provider.calls == 3
    rows = [
        json.loads(line)
        for line in (tmp_path / ".manyselves/usage/main.jsonl")
        .read_text(encoding="utf-8")
        .splitlines()
    ]
    assert [row["attempt"] for row in rows] == [1, 2, 3]
    assert [row["status"] for row in rows] == ["error", "error", "success"]
    assert [row["attempt_disposition"] for row in rows] == [
        "definitely_rejected",
        "definitely_rejected",
        "completed",
    ]
    assert [row["retry_decision"] for row in rows] == [
        "automatic_retry",
        "automatic_retry",
        "completed",
    ]
    notices = [item for item in list(loop.bus._queue._queue) if isinstance(item, SystemNotice)]
    assert len(notices) == 2
    assert "自动重试（1/2）" in notices[0].content
    assert "自动重试（2/2）" in notices[1].content


@pytest.mark.asyncio
async def test_provider_retry_stops_after_two_retries(tmp_path: Path, monkeypatch):
    provider = EventuallySuccessfulProvider(failures=10)
    loop = _loop(tmp_path, provider)

    async def no_wait(_delay: float) -> bool:
        return False

    monkeypatch.setattr(loop, "_wait_before_retry", no_wait)

    with pytest.raises(RuntimeError, match="已自动重试2次仍失败"):
        await loop._chat_with_retries([], None, "message-1")

    assert provider.calls == 3


@pytest.mark.asyncio
async def test_partial_stream_failure_is_retried_with_fresh_physical_attempt(tmp_path: Path, monkeypatch):
    provider = PartialStreamFailureProvider()
    loop = _loop(tmp_path, provider)

    async def no_wait(_delay: float) -> bool:
        return False

    monkeypatch.setattr(loop, "_wait_before_retry", no_wait)

    with pytest.raises(RuntimeError, match="已自动重试5次仍失败"):
        await loop._chat_with_retries([], None, "message-1")

    assert provider.calls == 6
    rows = UsageLedger(tmp_path, "main").rows()
    assert [row["retry_decision"] for row in rows] == ["automatic_retry"] * 5 + [
        "stop_retry_limit"
    ]


@pytest.mark.parametrize(
    "error",
    [
        ConnectionError("connection reset before first token"),
        asyncio.TimeoutError("timeout before first token"),
    ],
    ids=["connection", "timeout"],
)
@pytest.mark.asyncio
async def test_pre_token_unknown_acceptance_is_physically_retried(
    tmp_path: Path,
    error: BaseException,
    monkeypatch,
):
    provider = PreTokenAmbiguousFailureProvider(error)
    loop = _loop(tmp_path, provider)

    async def no_wait(_delay: float) -> bool:
        return False

    monkeypatch.setattr(loop, "_wait_before_retry", no_wait)

    with pytest.raises(RuntimeError, match="已自动重试5次仍失败") as exc_info:
        await loop._chat_with_retries([], None, "message-1")

    assert provider.calls == 6
    assert exc_info.value.ambiguous is True
    assert exc_info.value.partial_output is False
    rows = UsageLedger(tmp_path, "main").rows()
    assert len(rows) == 6
    assert all(row["attempt_disposition"] == "accepted_or_unknown" for row in rows)
    assert [row["retry_decision"] for row in rows] == ["automatic_retry"] * 5 + [
        "stop_retry_limit"
    ]


@pytest.mark.asyncio
async def test_conflict_409_is_not_retried_without_reconciliation(
    tmp_path: Path,
    monkeypatch,
):
    provider = PreTokenAmbiguousFailureProvider(
        HttpFailureError(409, "request id already exists")
    )
    loop = _loop(tmp_path, provider)

    async def should_not_wait(_delay: float) -> bool:
        raise AssertionError("409 requires reconciliation, not retry")

    monkeypatch.setattr(loop, "_wait_before_retry", should_not_wait)

    with pytest.raises(RuntimeError, match="409"):
        await loop._chat_with_retries([], None, "message-1")

    assert provider.calls == 1
    row = UsageLedger(tmp_path, "main").rows()[0]
    assert row["attempt_disposition"] == "accepted_or_unknown"
    assert row["retry_decision"] == "stop_non_retryable"
    assert row["retry"] is False


@pytest.mark.asyncio
async def test_provider_round_propagates_request_idle_timeout(tmp_path: Path):
    provider = IdleTimeoutAwareProvider()
    loop = _loop(tmp_path, provider)

    await loop._chat_with_retries(
        [],
        None,
        "message-1",
        stream_idle_timeout_seconds=600.0,
    )

    assert provider.idle_timeouts == [600.0]


@pytest.mark.asyncio
async def test_cancel_current_cancels_active_long_running_tool(tmp_path: Path):
    provider = EventuallySuccessfulProvider(failures=0)
    tool = BlockingTool()
    registry = ToolRegistry()
    registry.register(tool)
    loop = AgentLoop(
        agent_type="main",
        workspace=tmp_path,
        tools=registry,
        bus=MessageBus(),
        config=AgentDefaults(),
        llm_provider=provider,
    )
    response = SimpleNamespace(
        content="",
        thinking=None,
        usage=None,
        tool_calls=[LLMToolCall(id="tool-1", name="blocking_tool", arguments={"wait": True})],
    )

    task = asyncio.create_task(loop._handle_tool_calls(response, "message-1"))
    await asyncio.wait_for(tool.started.wait(), timeout=1)
    loop.cancel_current()
    await asyncio.wait_for(task, timeout=1)

    assert loop._active_tool_task is None


@pytest.mark.asyncio
async def test_tool_round_executes_only_the_configured_batch(tmp_path: Path):
    provider = EventuallySuccessfulProvider(failures=0)
    tool = CountingTool()
    registry = ToolRegistry()
    registry.register(tool)
    loop = AgentLoop(
        agent_type="main",
        workspace=tmp_path,
        tools=registry,
        bus=MessageBus(),
        config=AgentDefaults(max_tool_calls_per_round=2),
        llm_provider=provider,
    )
    response = SimpleNamespace(
        content="",
        thinking=None,
        usage=None,
        tool_calls=[
            LLMToolCall(
                id=f"tool-{index}",
                name="counting_tool",
                arguments={"value": index},
            )
            for index in range(3)
        ],
    )

    await loop._handle_tool_calls(response, "message-1")

    assert tool.calls == 2


class ReadingTool(CountingTool):
    name = "reading_tool"
    side_effect = "pure_read"
    parallel_safe = True


@pytest.mark.asyncio
async def test_read_only_calls_past_the_batch_still_run(tmp_path: Path):
    provider = EventuallySuccessfulProvider(failures=0)
    tool = ReadingTool()
    registry = ToolRegistry()
    registry.register(tool)
    loop = AgentLoop(
        agent_type="main",
        workspace=tmp_path,
        tools=registry,
        bus=MessageBus(),
        config=AgentDefaults(max_tool_calls_per_round=2),
        llm_provider=provider,
    )
    response = SimpleNamespace(
        content="",
        thinking=None,
        usage=None,
        tool_calls=[
            LLMToolCall(id=f"tool-{index}", name="reading_tool", arguments={"value": index})
            for index in range(3)
        ],
    )

    await loop._handle_tool_calls(response, "message-1")

    assert tool.calls == 3
    assert "每轮最多发起 2 个工具调用" in await loop._get_system_prompt()


class SubmittingTool(CountingTool):
    name = "submitting_tool"
    side_effect = "terminal"


@pytest.mark.asyncio
async def test_a_submission_past_the_batch_still_runs(tmp_path: Path):
    # The batch limit still holds for the other calls: a call past it that
    # changes something waits, a read-only one runs; the submission runs.
    provider = EventuallySuccessfulProvider(failures=0)
    counting, reading, submitting = CountingTool(), ReadingTool(), SubmittingTool()
    registry = ToolRegistry()
    for tool in (counting, reading, submitting):
        registry.register(tool)
    loop = AgentLoop(
        agent_type="main",
        workspace=tmp_path,
        tools=registry,
        bus=MessageBus(),
        config=AgentDefaults(max_tool_calls_per_round=2),
        llm_provider=provider,
    )
    names = [
        "counting_tool",
        "counting_tool",
        "counting_tool",
        "reading_tool",
        "submitting_tool",
    ]
    response = SimpleNamespace(
        content="",
        thinking=None,
        usage=None,
        tool_calls=[
            LLMToolCall(id=f"tool-{index}", name=name, arguments={"value": index})
            for index, name in enumerate(names)
        ],
    )

    await loop._handle_tool_calls(response, "message-1")

    assert (counting.calls, reading.calls, submitting.calls) == (2, 1, 1)
    skipped = [
        message.tool_call_id
        for message in loop.conversation_messages()
        if message.is_tool_result
        and "exceeded the maximum batch" in (message.content or "")
    ]
    assert skipped == ["tool-2"]
    # The prompt tells the model the submission is not held by the batch.
    assert (
        "提交最终结果不受这个批次上限限制，但仍要通过结果校验。"
        in await loop._get_system_prompt()
    )


@pytest.mark.asyncio
async def test_repeated_tool_results_inject_replan_into_real_tool_loop(tmp_path: Path):
    provider = RepeatingToolProvider()
    tool = CountingTool()
    registry = ToolRegistry()
    registry.register(tool)
    loop = AgentLoop(
        agent_type="main",
        workspace=tmp_path,
        tools=registry,
        bus=MessageBus(),
        config=AgentDefaults(),
        llm_provider=provider,
    )
    loop._progress_monitor.replan_after = 2
    response = SimpleNamespace(
        content="",
        thinking=None,
        usage=None,
        tool_calls=[
            LLMToolCall(
                id="repeat-initial",
                name="counting_tool",
                arguments={"value": 1},
            )
        ],
    )

    await loop._handle_tool_calls(response, "message-1")

    assert tool.calls == 3
    assert any(
        "<progress_check>" in message.content
        for messages in provider.received_messages
        for message in messages
    )
    notices = [item for item in list(loop.bus._queue._queue) if isinstance(item, SystemNotice)]
    assert any("重新规划" in notice.content for notice in notices)


class MalformedThenGoodProvider(LLMProvider):
    """The first stream breaks in the middle of a tool argument."""

    def __init__(self):
        super().__init__("key", model="malformed-model")
        self.calls = 0

    async def chat(self, messages, tools=None, temperature=0.1, max_tokens=8192):
        raise AssertionError("streaming path should be used")

    async def chat_stream(self, messages, tools=None, temperature=0.1, max_tokens=8192):
        from manyselves.runtime.runtime_errors import MalformedModelOutputError

        self.calls += 1
        if self.calls == 1:
            raise MalformedModelOutputError(
                "模型返回的工具参数不是合法 JSON：expected `:`",
                raw_output='<tool_use name="submit_result">{"a"</tool_use>',
            )
        yield LLMStreamChunk(delta="recovered", done=True)


@pytest.mark.asyncio
async def test_malformed_model_output_is_retried_and_its_raw_text_kept(
    tmp_path: Path, monkeypatch
):
    provider = MalformedThenGoodProvider()
    loop = _loop(tmp_path, provider)

    async def no_wait(_delay: float) -> bool:
        return False

    monkeypatch.setattr(loop, "_wait_before_retry", no_wait)

    response = await loop._chat_with_retries([], None, "message-1")

    assert response.content == "recovered"
    assert provider.calls == 2
    rows = UsageLedger(tmp_path, "main").rows()
    assert [row["retry_decision"] for row in rows] == ["automatic_retry", "completed"]
    assert rows[0]["raw_output"] == '<tool_use name="submit_result">{"a"</tool_use>'
    assert "raw_output" not in rows[1]


class APIError(RuntimeError):
    """Shaped like the OpenAI SDK's error for an error event in an open stream."""

    def __init__(self, message: str, body: dict):
        super().__init__(message)
        self.body = body
        self.code = body.get("code")
        self.type = body.get("type")


class StreamErrorEventProvider(LLMProvider):
    """Streams some thinking, then the server reports an error in the stream."""

    def __init__(self, failures: int, body: dict):
        super().__init__("key", model="stream-error-model")
        self.failures = failures
        self.body = body
        self.calls = 0

    async def chat(self, messages, tools=None, temperature=0.1, max_tokens=8192):
        raise AssertionError("streaming path should be used")

    async def chat_stream(self, messages, tools=None, temperature=0.1, max_tokens=8192):
        self.calls += 1
        if self.calls <= self.failures:
            yield LLMStreamChunk(thinking="reading the brief")
            raise APIError("upstream returned only thinking", self.body)
        yield LLMStreamChunk(delta="recovered")
        yield LLMStreamChunk(delta=None, done=True)


@pytest.mark.asyncio
async def test_stream_that_breaks_off_after_thinking_is_retried(tmp_path: Path, monkeypatch):
    provider = StreamErrorEventProvider(
        failures=3, body={"message": "only thinking", "type": "upstream_empty_response", "code": 0}
    )
    loop = _loop(tmp_path, provider)
    waits: list[float] = []

    async def record_wait(delay: float) -> bool:
        waits.append(delay)
        return False

    monkeypatch.setattr(loop, "_wait_before_retry", record_wait)

    response = await loop._chat_with_retries([], None, "message-1")

    assert response.content == "recovered"
    assert provider.calls == 4
    assert waits == [2.0, 5.0, 15.0]
    rows = UsageLedger(tmp_path, "main").rows()
    assert [row["retry_decision"] for row in rows] == ["automatic_retry"] * 3 + ["completed"]


@pytest.mark.asyncio
async def test_stream_error_naming_a_bad_request_is_not_retried(tmp_path: Path, monkeypatch):
    provider = StreamErrorEventProvider(
        failures=10, body={"message": "content rejected", "type": "content_policy_rejected", "code": 400}
    )
    loop = _loop(tmp_path, provider)

    async def no_wait(_delay: float) -> bool:
        return False

    monkeypatch.setattr(loop, "_wait_before_retry", no_wait)

    with pytest.raises(RuntimeError, match="400"):
        await loop._chat_with_retries([], None, "message-1")

    assert provider.calls == 1
