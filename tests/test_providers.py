"""Tests for LLM provider base classes, conversion, and factory."""

import asyncio
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from manyselves.runtime.providers.base import (
    LLMProvider,
    LLMResponse,
    LLMToolCall,
    Message,
    ProviderRequestDisposition,
    build_provider_request_metrics,
    provider_request_disposition,
    provider_retry_after,
)
from manyselves.runtime.providers.defaults import DEFAULT_MODELS
from manyselves.runtime.providers.factory import (
    ProviderFactory,
    ProviderManager,
)
from manyselves.runtime.providers.openai_provider import OpenAICompatProvider

# ── Base dataclass tests ────────────────────────────────────────────────


def test_tool_call_dataclass():
    tc = LLMToolCall(id="call_1", name="read", arguments={"path": "test.txt"})
    assert tc.id == "call_1"
    assert tc.name == "read"
    assert tc.arguments["path"] == "test.txt"


def test_message_dataclass():
    msg = Message(role="user", content="Hello")
    assert msg.role == "user"
    assert msg.content == "Hello"
    assert msg.tool_calls is None
    assert msg.tool_call_id is None
    assert msg.is_tool_result is False


def test_anthropic_provider_uses_explicit_connect_timeout():
    from manyselves.runtime.providers.anthropic_provider import (
        ANTHROPIC_CONNECT_TIMEOUT_SECONDS,
        ANTHROPIC_STREAM_IDLE_TIMEOUT_SECONDS,
        AnthropicProvider,
    )

    provider = AnthropicProvider(
        api_key="test-key",
        api_base="https://example.invalid",
        model="test-model",
    )

    assert provider.client.timeout.connect == ANTHROPIC_CONNECT_TIMEOUT_SECONDS
    assert provider.client.timeout.read == ANTHROPIC_STREAM_IDLE_TIMEOUT_SECONDS


def test_message_with_tool_calls():
    tc = LLMToolCall(id="call_1", name="read", arguments={})
    msg = Message(role="assistant", content="", tool_calls=[tc])
    assert msg.tool_calls is not None
    assert len(msg.tool_calls) == 1


def test_message_tool_result():
    msg = Message(role="tool", content="result", tool_call_id="call_1", is_tool_result=True)
    assert msg.is_tool_result is True


def test_llm_response():
    resp = LLMResponse(content="Hello!", tool_calls=[], usage={"input_tokens": 10, "output_tokens": 5})
    assert resp.content == "Hello!"
    assert resp.usage["input_tokens"] == 10


def test_llm_response_defaults():
    resp = LLMResponse(content="Hi")
    assert resp.tool_calls == []
    assert resp.usage is None


def test_provider_retry_after_reads_adapter_header_hint():
    error = RuntimeError("rate limited")
    error.response = SimpleNamespace(headers={"retry-after": "2.5"})  # type: ignore[attr-defined]
    assert provider_retry_after(error) == 2.5


def test_provider_request_metrics_hash_only_canonical_payload():
    payload = {
        "model": "test-model",
        "messages": [{"role": "user", "content": "hello"}],
        "tools": [{"name": "submit_result", "input_schema": {"type": "object"}}],
    }

    first = build_provider_request_metrics(
        payload,
        representation="test_payload_v1",
    )
    second = build_provider_request_metrics(
        dict(reversed(list(payload.items()))),
        representation="test_payload_v1",
    )

    assert first == second
    assert first["representation"] == "test_payload_v1"
    assert len(first["request_fingerprint"]) == 64
    assert first["request_chars"] > first["message_chars"]
    assert first["tool_schema_chars"] > 0


@pytest.mark.asyncio
async def test_openai_adapter_exposes_definitive_429_rejection():
    class HttpFailureError(RuntimeError):
        status_code = 429

    class Completions:
        async def create(self, **kwargs):
            raise HttpFailureError("request limit")

    provider = OpenAICompatProvider.__new__(OpenAICompatProvider)
    provider.model = "gpt-test"
    provider.provider_type = "openai"
    provider.client = SimpleNamespace(
        chat=SimpleNamespace(completions=Completions())
    )

    with pytest.raises(HttpFailureError) as exc_info:
        await provider.chat([Message(role="user", content="audit")])

    assert provider_request_disposition(exc_info.value) == (
        ProviderRequestDisposition.DEFINITELY_REJECTED
    )


@pytest.mark.asyncio
async def test_openai_adapter_treats_409_as_accepted_or_unknown():
    class HttpFailureError(RuntimeError):
        status_code = 409

    class Completions:
        async def create(self, **kwargs):
            raise HttpFailureError("request id already exists")

    provider = OpenAICompatProvider.__new__(OpenAICompatProvider)
    provider.model = "gpt-test"
    provider.provider_type = "openai"
    provider.client = SimpleNamespace(
        chat=SimpleNamespace(completions=Completions())
    )

    with pytest.raises(HttpFailureError) as exc_info:
        await provider.chat([Message(role="user", content="audit")])

    assert provider_request_disposition(exc_info.value) == (
        ProviderRequestDisposition.ACCEPTED_OR_UNKNOWN
    )


# ── Anthropic provider conversion tests ─────────────────────────────────


def test_anthropic_convert_simple_messages():
    from manyselves.runtime.providers.anthropic_provider import AnthropicProvider

    provider = AnthropicProvider.__new__(AnthropicProvider)
    messages = [
        Message(role="system", content="You are helpful."),
        Message(role="user", content="Hello"),
        Message(role="assistant", content="Hi there!"),
    ]

    system, anthropic_msgs = provider._convert_messages(messages)

    assert system == "You are helpful."
    assert len(anthropic_msgs) == 2
    assert anthropic_msgs[0]["role"] == "user"
    assert anthropic_msgs[1]["role"] == "assistant"


def test_anthropic_convert_tool_calls():
    from manyselves.runtime.providers.anthropic_provider import AnthropicProvider

    provider = AnthropicProvider.__new__(AnthropicProvider)
    tc = LLMToolCall(id="call_1", name="read", arguments={"path": "test.txt"})
    messages = [
        Message(role="user", content="Read file"),
        Message(role="assistant", content="", tool_calls=[tc]),
        Message(role="tool", content="file content", tool_call_id="call_1", is_tool_result=True),
    ]

    _, anthropic_msgs = provider._convert_messages(messages)

    # User message comes first
    assert anthropic_msgs[0]["role"] == "user"
    assert anthropic_msgs[0]["content"] == "Read file"

    # Assistant with tool_use
    assistant_msg = anthropic_msgs[1]
    assert assistant_msg["role"] == "assistant"
    assert any(b["type"] == "tool_use" for b in assistant_msg["content"])

    # Tool result grouped into user message
    tool_result_msg = anthropic_msgs[2]
    assert tool_result_msg["role"] == "user"
    assert any(b["type"] == "tool_result" for b in tool_result_msg["content"])


def test_anthropic_convert_never_emits_null_content():
    from manyselves.runtime.providers.anthropic_provider import AnthropicProvider

    provider = AnthropicProvider.__new__(AnthropicProvider)
    messages = [
        Message(role="user", content=None),  # type: ignore[arg-type]
        Message(role="assistant", content="ok"),
    ]

    _, anthropic_msgs = provider._convert_messages(messages)

    assert anthropic_msgs[0]["content"] == ""
    assert anthropic_msgs[1]["content"] == "ok"


def test_anthropic_convert_merges_consecutive_text_as_string():
    """Consecutive same-role *text* messages must merge into a plain string.

    Native Anthropic accepts array-form content, but Anthropic-compatible
    endpoints (DeepSeek, MiniMax) reject a text-only array with
    ``invalid type: null, expected a string``. The merge must collapse
    text-only results back to a string while keeping tool blocks as an array.
    """
    from manyselves.runtime.providers.anthropic_provider import AnthropicProvider

    provider = AnthropicProvider.__new__(AnthropicProvider)
    messages = [
        Message(role="user", content="first turn"),
        Message(role="assistant", content="reply one"),
        Message(role="assistant", content="reply two"),
        Message(role="user", content="second turn"),
        Message(role="user", content="third turn"),
    ]

    _, anthropic_msgs = provider._convert_messages(messages)

    # user, assistant(merged), user(merged) — alternating, 3 turns total.
    assert [m["role"] for m in anthropic_msgs] == ["user", "assistant", "user"]
    # Merged text content is a plain string, not a list of text blocks.
    assert isinstance(anthropic_msgs[1]["content"], str)
    assert anthropic_msgs[1]["content"] == "reply one\nreply two"
    assert isinstance(anthropic_msgs[2]["content"], str)
    assert anthropic_msgs[2]["content"] == "second turn\nthird turn"


def test_anthropic_convert_merges_text_with_tool_use_keeps_array():
    """A merged turn that still carries a tool_use block must stay a list."""
    from manyselves.runtime.providers.anthropic_provider import AnthropicProvider

    provider = AnthropicProvider.__new__(AnthropicProvider)
    tc = LLMToolCall(id="call_1", name="read", arguments={"path": "x"})
    messages = [
        Message(role="user", content="hi"),
        Message(role="assistant", content="thinking", tool_calls=[tc]),
        Message(role="assistant", content="more text"),
    ]

    _, anthropic_msgs = provider._convert_messages(messages)

    assistant = anthropic_msgs[1]
    assert assistant["role"] == "assistant"
    assert isinstance(assistant["content"], list)
    types = [b["type"] for b in assistant["content"]]
    assert "tool_use" in types
    assert types.count("text") == 2


def test_anthropic_convert_drops_thinking_blocks_on_replay():
    """Thinking blocks must NOT be replayed — the streaming path loses the
    API's encrypted ``signature``, so re-sending a fabricated thinking block
    makes the next request fail to deserialize (root cause of the
    "messages[0].content: invalid type: null" error on the second turn)."""
    from manyselves.runtime.providers.anthropic_provider import AnthropicProvider

    provider = AnthropicProvider.__new__(AnthropicProvider)
    tc = LLMToolCall(id="call_1", name="read", arguments={"path": "x"})
    messages = [
        Message(role="user", content="hi"),
        Message(
            role="assistant",
            content="",
            thinking="reasoning trace",
            tool_calls=[tc],
        ),
        Message(role="user", content="r", tool_call_id="call_1", is_tool_result=True),
        Message(role="user", content="next turn"),
    ]

    _, anthropic_msgs = provider._convert_messages(messages)

    assistant_msg = anthropic_msgs[1]
    assert assistant_msg["role"] == "assistant"
    # The assistant turn still carries its tool_use, but no thinking block.
    types = [b["type"] for b in assistant_msg["content"]]
    assert "thinking" not in types
    assert "tool_use" in types
    # No block anywhere carries a thinking type.
    for m in anthropic_msgs:
        if isinstance(m["content"], list):
            assert not any(b.get("type") == "thinking" for b in m["content"])


def test_anthropic_convert_flattens_historical_tool_replay_for_compatible_endpoints():
    """Historical tool_use/tool_result pairs should not be replayed as blocks.

    Anthropic-compatible endpoints accept structured tool exchange during the
    immediate follow-up round, but re-sending that old structured pair on a
    later user turn can fail. Once the assistant has already produced a normal
    follow-up reply, replay the plain-text assistant turns only.
    """
    from manyselves.runtime.providers.anthropic_provider import AnthropicProvider

    provider = AnthropicProvider.__new__(AnthropicProvider)
    provider._supports_cache = False
    tc = LLMToolCall(id="call_1", name="send_to_agent", arguments={"agent_type": "theory"})
    messages = [
        Message(role="user", content="dispatch task"),
        Message(role="assistant", content="", tool_calls=[tc]),
        Message(
            role="user",
            content="{'status': 'success', 'response': 'done'}",
            tool_call_id="call_1",
            is_tool_result=True,
        ),
        Message(role="assistant", content="task completed"),
        Message(role="user", content="next turn"),
    ]

    _, anthropic_msgs = provider._convert_messages(messages)

    assert [m["role"] for m in anthropic_msgs] == ["user", "assistant", "user"]
    assert anthropic_msgs[0]["content"] == "dispatch task"
    assert anthropic_msgs[1]["content"] == "task completed"
    assert anthropic_msgs[2]["content"] == "next turn"


def test_anthropic_convert_tools():
    from manyselves.runtime.providers.anthropic_provider import AnthropicProvider

    provider = AnthropicProvider.__new__(AnthropicProvider)
    tools = [{"name": "read", "description": "Read a file or inspect a directory", "input_schema": {"type": "object"}}]

    result = provider._convert_tools(tools)
    assert len(result) == 1
    assert result[0]["name"] == "read"
    assert "input_schema" in result[0]


def test_anthropic_compatible_retains_entire_active_tool_chain():
    from manyselves.runtime.providers.anthropic_provider import AnthropicProvider

    provider = AnthropicProvider.__new__(AnthropicProvider)
    provider._supports_cache = False
    messages = [Message(role="user", content="Research then write")]
    for index in range(3):
        messages.extend([
            Message(role="assistant", content="Checking another source", tool_calls=[
                LLMToolCall(id=f"call_{index}", name="read", arguments={"id": index})]),
            Message(role="user", content=f"Evidence {index}", is_tool_result=True,
                    tool_call_id=f"call_{index}"),
        ])
    _, payload = provider._convert_messages(messages)
    assert len(payload) == 7
    assert [payload[index]["content"][-1]["id"] for index in (1, 3, 5)] == [
        "call_0", "call_1", "call_2"]
    assert [payload[index]["content"][0]["content"] for index in (2, 4, 6)] == [
        "Evidence 0", "Evidence 1", "Evidence 2"]


# ── OpenAI provider conversion tests ────────────────────────────────────


def test_openai_convert_simple_messages():
    provider = OpenAICompatProvider.__new__(OpenAICompatProvider)
    messages = [
        Message(role="system", content="System prompt"),
        Message(role="user", content="Hello"),
    ]

    result = provider._convert_messages(messages)
    assert len(result) == 2
    assert result[0] == {"role": "system", "content": "System prompt"}
    assert result[1] == {"role": "user", "content": "Hello"}


def test_openai_convert_tool_calls():
    provider = OpenAICompatProvider.__new__(OpenAICompatProvider)
    tc = LLMToolCall(id="call_1", name="read", arguments={"path": "test.txt"})
    messages = [
        Message(role="user", content="Read"),
        Message(role="assistant", content="", tool_calls=[tc]),
        Message(role="tool", content="data", tool_call_id="call_1", is_tool_result=True),
    ]

    result = provider._convert_messages(messages)

    # Assistant with tool_calls field
    assistant_msg = result[1]
    assert assistant_msg["role"] == "assistant"
    assert "tool_calls" in assistant_msg
    assert assistant_msg["tool_calls"][0]["function"]["name"] == "read"

    # Tool result
    tool_msg = result[2]
    assert tool_msg["role"] == "tool"
    assert tool_msg["tool_call_id"] == "call_1"


def test_mimo_replays_reasoning_content_for_tool_call_history():
    provider = OpenAICompatProvider.__new__(OpenAICompatProvider)
    provider.model = "mimo-v2.5"
    tc = LLMToolCall(id="call_1", name="read", arguments={"path": "test.txt"})

    result = provider._convert_messages(
        [Message(role="assistant", content="", tool_calls=[tc], thinking="reasoning")]
    )

    assert result[0]["reasoning_content"] == "reasoning"


def test_mimo_request_enables_thinking_and_omits_unsupported_temperature():
    provider = OpenAICompatProvider.__new__(OpenAICompatProvider)
    provider.model = "mimo-v2.5-pro"

    params = provider._completion_params(
        [Message(role="user", content="audit")],
        tools=None,
        temperature=0.1,
        max_tokens=4096,
        stream=False,
    )

    assert params["extra_body"] == {"thinking": {"type": "enabled"}}
    assert params["max_completion_tokens"] == 4096
    assert "temperature" not in params
    assert "max_tokens" not in params


@pytest.mark.asyncio
async def test_mimo_structured_output_uses_json_mode_and_returns_reasoning():
    captured = {}

    class Completions:
        async def create(self, **kwargs):
            captured.update(kwargs)
            return SimpleNamespace(
                choices=[SimpleNamespace(
                    message=SimpleNamespace(
                        content='{"status":"ok"}',
                        reasoning_content="checked schema",
                    ),
                    finish_reason="stop",
                )],
                usage=None,
            )

    provider = OpenAICompatProvider.__new__(OpenAICompatProvider)
    provider.model = "mimo-v2.5"
    provider.provider_type = "openai"
    provider.client = SimpleNamespace(chat=SimpleNamespace(completions=Completions()))

    response = await provider.chat_structured(
        [Message(role="user", content="Return only JSON with a status field.")]
    )

    assert captured["response_format"] == {"type": "json_object"}
    assert response.content == '{"status":"ok"}'
    assert response.thinking == "checked schema"


def test_openai_convert_tools():
    provider = OpenAICompatProvider.__new__(OpenAICompatProvider)
    tools = [{"name": "exec", "description": "Execute", "input_schema": {"type": "object"}}]

    result = provider._convert_tools(tools)
    assert len(result) == 1
    assert result[0]["type"] == "function"
    assert result[0]["function"]["name"] == "exec"


def test_openai_parse_arguments():
    provider = OpenAICompatProvider.__new__(OpenAICompatProvider)
    assert provider._parse_arguments('{"path": "test.txt"}') == {"path": "test.txt"}


def test_openai_parse_arguments_invalid():
    provider = OpenAICompatProvider.__new__(OpenAICompatProvider)
    assert provider._parse_arguments("invalid json") == {}


@pytest.mark.asyncio
async def test_openai_stream_has_application_level_idle_timeout(monkeypatch):
    class NeverProducesChunk:
        def __aiter__(self):
            return self

        async def __anext__(self):
            await asyncio.Event().wait()

    class Completions:
        async def create(self, **kwargs):
            return NeverProducesChunk()

    provider = OpenAICompatProvider.__new__(OpenAICompatProvider)
    provider.model = "glm-5"
    provider.provider_type = "custom"
    provider.client = SimpleNamespace(
        chat=SimpleNamespace(completions=Completions())
    )
    monkeypatch.setattr(
        "manyselves.runtime.providers.openai_provider.OPENAI_STREAM_IDLE_TIMEOUT_SECONDS",
        0.01,
    )

    with pytest.raises(TimeoutError, match="provider stream idle timeout") as exc_info:
        async for _ in provider.chat_stream([Message(role="user", content="audit")]):
            pass

    assert provider_request_disposition(exc_info.value) == (
        ProviderRequestDisposition.ACCEPTED_OR_UNKNOWN
    )


@pytest.mark.asyncio
async def test_openai_chat_preserves_cached_usage_and_provider_payload_metrics():
    captured = {}

    class Completions:
        async def create(self, **kwargs):
            captured.update(kwargs)
            return SimpleNamespace(
                choices=[
                    SimpleNamespace(
                        message=SimpleNamespace(content="done", tool_calls=None),
                        finish_reason="stop",
                    )
                ],
                usage=SimpleNamespace(
                    prompt_tokens=120,
                    completion_tokens=8,
                    total_tokens=128,
                    prompt_tokens_details=SimpleNamespace(cached_tokens=45),
                ),
            )

    provider = OpenAICompatProvider.__new__(OpenAICompatProvider)
    provider.model = "gpt-test"
    provider.provider_type = "openai"
    provider.client = SimpleNamespace(
        chat=SimpleNamespace(completions=Completions())
    )

    response = await provider.chat(
        [Message(role="user", content="audit")],
        tools=[
            {
                "name": "submit_result",
                "description": "submit",
                "input_schema": {"type": "object"},
            }
        ],
    )

    assert response.usage == {
        "input_tokens": 120,
        "cached_input_tokens": 45,
        "cache_write_input_tokens": 0,
        "output_tokens": 8,
        "total_tokens": 128,
    }
    assert response.request_metrics["representation"] == (
        "openai_chat_completions_payload_v1"
    )
    assert response.request_metrics["tool_schema_chars"] > 2
    assert captured["messages"][0]["content"] == "audit"


@pytest.mark.asyncio
async def test_openai_stream_waits_for_usage_only_chunk_and_normalizes_cache():
    captured = {}
    chunks = [
        SimpleNamespace(
            choices=[
                SimpleNamespace(
                    delta=SimpleNamespace(content="done", tool_calls=None),
                    finish_reason=None,
                )
            ],
            usage=None,
        ),
        SimpleNamespace(
            choices=[
                SimpleNamespace(
                    delta=SimpleNamespace(content=None, tool_calls=None),
                    finish_reason="stop",
                )
            ],
            usage=None,
        ),
        SimpleNamespace(
            choices=[],
            usage=SimpleNamespace(
                prompt_tokens=200,
                completion_tokens=12,
                total_tokens=212,
                prompt_tokens_details=SimpleNamespace(cached_tokens=80),
            ),
        ),
    ]

    class Stream:
        def __aiter__(self):
            return self

        async def __anext__(self):
            if not chunks:
                raise StopAsyncIteration
            return chunks.pop(0)

    class Completions:
        async def create(self, **kwargs):
            captured.update(kwargs)
            return Stream()

    provider = OpenAICompatProvider.__new__(OpenAICompatProvider)
    provider.model = "gpt-test"
    provider.provider_type = "openai"
    provider.client = SimpleNamespace(
        chat=SimpleNamespace(completions=Completions())
    )

    streamed = [
        chunk
        async for chunk in provider.chat_stream(
            [Message(role="user", content="audit")],
            reasoning_enabled=False,
        )
    ]

    assert captured["stream_options"] == {"include_usage": True}
    assert streamed[0].delta == "done"
    terminal = streamed[-1]
    assert terminal.done is True
    assert terminal.stop_reason == "stop"
    assert terminal.usage == {
        "input_tokens": 200,
        "cached_input_tokens": 80,
        "cache_write_input_tokens": 0,
        "output_tokens": 12,
        "total_tokens": 212,
    }
    assert terminal.request_metrics["representation"] == (
        "openai_chat_completions_stream_payload_v1"
    )
    assert "thinking" not in captured


@pytest.mark.asyncio
async def test_anthropic_stream_surfaces_final_stop_reason_and_usage():
    from manyselves.runtime.providers.anthropic_provider import AnthropicProvider

    captured = {}

    class StreamContext:
        def __aiter__(self):
            return self

        async def __anext__(self):
            raise StopAsyncIteration

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, traceback):
            return False

        async def get_final_message(self):
            return SimpleNamespace(
                content=[
                    SimpleNamespace(
                        type="thinking",
                        thinking="unfinished audit reasoning",
                    )
                ],
                stop_reason="max_tokens",
                usage=SimpleNamespace(
                    input_tokens=100,
                    cache_creation_input_tokens=20,
                    cache_read_input_tokens=30,
                    output_tokens=8192,
                ),
            )

    class Messages:
        def stream(self, **kwargs):
            captured.update(kwargs)
            return StreamContext()

    provider = AnthropicProvider.__new__(AnthropicProvider)
    provider.model = "mimo-v2.5-pro"
    provider._supports_cache = False
    provider.client = SimpleNamespace(messages=Messages())

    chunks = [
        chunk
        async for chunk in provider.chat_stream(
            [Message(role="user", content="audit")]
        )
    ]

    assert len(chunks) == 1
    assert chunks[0].done is True
    assert chunks[0].stop_reason == "max_tokens"
    assert chunks[0].usage == {
        "input_tokens": 150,
        "cached_input_tokens": 30,
        "cache_write_input_tokens": 20,
        "output_tokens": 8192,
        "total_tokens": 8342,
    }
    assert chunks[0].request_metrics["representation"] == (
        "anthropic_messages_stream_payload_v1"
    )
    assert "thinking" not in captured


@pytest.mark.asyncio
async def test_anthropic_stream_uses_per_request_idle_timeout(monkeypatch):
    from manyselves.runtime.providers.anthropic_provider import AnthropicProvider

    class NeverProducesEvent:
        def __aiter__(self):
            return self

        async def __anext__(self):
            await asyncio.Event().wait()

    class StreamContext:
        async def __aenter__(self):
            return NeverProducesEvent()

        async def __aexit__(self, exc_type, exc, traceback):
            return False

    class Messages:
        def stream(self, **kwargs):
            return StreamContext()

    provider = AnthropicProvider.__new__(AnthropicProvider)
    provider.model = "glm-5"
    provider._supports_cache = False
    provider.client = SimpleNamespace(messages=Messages())
    monkeypatch.setattr(
        "manyselves.runtime.providers.anthropic_provider.ANTHROPIC_STREAM_IDLE_TIMEOUT_SECONDS",
        0.01,
    )

    with pytest.raises(TimeoutError, match="idle timeout after 0.02s") as exc_info:
        async for _ in provider.chat_stream(
            [Message(role="user", content="audit")],
            stream_idle_timeout_seconds=0.02,
        ):
            pass

    assert provider_request_disposition(exc_info.value) == (
        ProviderRequestDisposition.ACCEPTED_OR_UNKNOWN
    )


# ── ProviderFactory tests ───────────────────────────────────────────────


def test_factory_unknown_type():
    with pytest.raises(ValueError, match="Unknown provider type"):
        ProviderFactory.create_provider("unknown_type", "key")


def test_factory_default_models():
    assert "anthropic" in DEFAULT_MODELS
    assert "openai" in DEFAULT_MODELS
    assert "deepseek" in DEFAULT_MODELS


# ── ProviderManager tests ───────────────────────────────────────────────


def test_provider_manager_register():
    manager = ProviderManager()
    mock_provider = MagicMock(spec=LLMProvider)
    manager.register_provider("test", mock_provider)
    assert manager.has_provider("test")


def test_provider_manager_first_registered_becomes_active():
    manager = ProviderManager()
    mock1 = MagicMock(spec=LLMProvider)
    mock2 = MagicMock(spec=LLMProvider)

    manager.register_provider("first", mock1)
    manager.register_provider("second", mock2)

    assert manager.get_active_provider() is mock1


def test_provider_manager_set_active():
    manager = ProviderManager()
    mock1 = MagicMock(spec=LLMProvider)
    mock2 = MagicMock(spec=LLMProvider)

    manager.register_provider("a", mock1)
    manager.register_provider("b", mock2)
    manager.set_active_provider("b")

    assert manager.get_active_provider() is mock2


def test_provider_manager_set_active_unknown():
    manager = ProviderManager()
    with pytest.raises(ValueError, match="Provider not registered"):
        manager.set_active_provider("nonexistent")


def test_provider_manager_no_active():
    manager = ProviderManager()
    with pytest.raises(ValueError, match="No active provider"):
        manager.get_active_provider()


def test_provider_manager_get_available():
    manager = ProviderManager()
    manager.register_provider("a", MagicMock(spec=LLMProvider))
    manager.register_provider("b", MagicMock(spec=LLMProvider))

    available = manager.get_available_providers()
    assert "a" in available
    assert "b" in available


def _png(tmp_path):
    path = tmp_path / "photo.png"
    path.write_bytes(b"\x89PNG\r\n\x1a\nfake")
    return path


def test_anthropic_user_message_sends_images_before_text(tmp_path):
    import base64

    from manyselves.runtime.providers.anthropic_provider import AnthropicProvider
    from manyselves.runtime.providers.base import ImageInput

    provider = AnthropicProvider.__new__(AnthropicProvider)
    provider._supports_cache = False
    path = _png(tmp_path)
    tc = LLMToolCall(id="call_1", name="submit", arguments={})
    messages = [
        Message(role="user", content="读这张图", images=(ImageInput(str(path), "image/png"),)),
        Message(role="assistant", content="", tool_calls=[tc]),
        Message(role="user", content="ok", tool_call_id="call_1", is_tool_result=True),
    ]

    _, payload = provider._convert_messages(messages)

    first = payload[0]["content"]
    assert first[0] == {
        "type": "image",
        "source": {
            "type": "base64",
            "media_type": "image/png",
            "data": base64.b64encode(path.read_bytes()).decode("ascii"),
        },
    }
    assert first[-1] == {"type": "text", "text": "读这张图"}


def test_openai_user_message_sends_images_as_data_urls(tmp_path):
    from manyselves.runtime.providers.base import ImageInput

    provider = OpenAICompatProvider.__new__(OpenAICompatProvider)
    path = _png(tmp_path)
    result = provider._convert_messages([
        Message(role="user", content="读这张图", images=(ImageInput(str(path), "image/png"),)),
    ])
    content = result[0]["content"]
    assert content[0]["type"] == "image_url"
    assert content[0]["image_url"]["url"].startswith("data:image/png;base64,")
    assert content[1] == {"type": "text", "text": "读这张图"}


def test_openai_provider_uses_explicit_connect_timeout():
    from manyselves.runtime.providers.openai_provider import (
        OPENAI_CONNECT_TIMEOUT_SECONDS,
        OPENAI_STREAM_IDLE_TIMEOUT_SECONDS,
        OpenAICompatProvider,
    )

    provider = OpenAICompatProvider(
        api_key="test-key",
        api_base="https://example.invalid",
        model="test-model",
    )

    assert provider.client.timeout.connect == OPENAI_CONNECT_TIMEOUT_SECONDS
    assert provider.client.timeout.read == OPENAI_STREAM_IDLE_TIMEOUT_SECONDS


def _make_tc_delta(index: int, id: str = "", name: str = "", arguments: str = "") -> SimpleNamespace:
    function = SimpleNamespace(name=name or None, arguments=arguments or None)
    return SimpleNamespace(index=index, id=id or None, function=function)


def _build_accumulated(deltas: list[SimpleNamespace]) -> dict:
    """Simulate the OpenAI streaming accumulation for a single tool call."""
    accumulated: dict[int, dict] = {}
    for tc_delta in deltas:
        idx = tc_delta.index
        if idx not in accumulated:
            accumulated[idx] = {"id": "", "name": "", "args_buffer": ""}
        entry = accumulated[idx]
        if tc_delta.id:
            _id = tc_delta.id
            if not entry["id"]:
                entry["id"] = _id
            elif _id == entry["id"]:
                pass
            elif _id.startswith(entry["id"]):
                entry["id"] = _id
            elif entry["id"].startswith(_id):
                pass
            else:
                entry["id"] += _id
        if tc_delta.function:
            if tc_delta.function.name:
                _name = tc_delta.function.name
                if not entry["name"]:
                    entry["name"] = _name
                elif _name == entry["name"]:
                    pass
                elif _name.startswith(entry["name"]):
                    entry["name"] = _name
                elif entry["name"].startswith(_name):
                    pass
                else:
                    entry["name"] += _name
            if tc_delta.function.arguments:
                entry["args_buffer"] += tc_delta.function.arguments
    return accumulated


def test_openai_streaming_deduplicates_repeated_tool_call_id():
    """Gateway that repeats the full id on every SSE frame must yield a single clean id."""
    full_id = "call_abc123xyz"
    deltas = [_make_tc_delta(0, id=full_id, name="submit_result") for _ in range(8)]
    deltas[0] = _make_tc_delta(0, id=full_id, name="submit_result", arguments='{"')
    for i in range(1, 8):
        deltas[i] = _make_tc_delta(0, id=full_id, name="submit_result", arguments="x")
    result = _build_accumulated(deltas)
    assert result[0]["id"] == full_id
    assert result[0]["name"] == "submit_result"


def test_openai_streaming_deduplicates_repeated_function_name():
    """Gateway that repeats the full function name on every chunk must yield a single clean name."""
    full_id = "call_xyz"
    deltas = [_make_tc_delta(0, id=full_id if i == 0 else "", name="my_function") for i in range(5)]
    result = _build_accumulated(deltas)
    assert result[0]["name"] == "my_function"


def test_openai_streaming_handles_normal_incremental_id_and_name():
    """Normal OpenAI streaming (id and name arrive only on chunk 0) still works identically."""
    deltas = [
        _make_tc_delta(0, id="call_abc", name="read_file", arguments='{"p'),
        _make_tc_delta(0, arguments='ath":'),
        _make_tc_delta(0, arguments='"test"}'),
    ]
    result = _build_accumulated(deltas)
    assert result[0]["id"] == "call_abc"
    assert result[0]["name"] == "read_file"
    assert result[0]["args_buffer"] == '{"path":"test"}'


def test_openai_streaming_handles_incremental_prefix_id():
    """Some gateways send growing prefixes: call_ → call_ab → call_abc123."""
    deltas = [
        _make_tc_delta(0, id="call_", name="fn"),
        _make_tc_delta(0, id="call_ab"),
        _make_tc_delta(0, id="call_abc123"),
    ]
    result = _build_accumulated(deltas)
    assert result[0]["id"] == "call_abc123"


# ── replays_thinking property ────────────────────────────────────────────


def test_llm_provider_replays_thinking_defaults_false():
    from manyselves.runtime.providers.anthropic_provider import AnthropicProvider

    provider = AnthropicProvider.__new__(AnthropicProvider)
    assert provider.replays_thinking is False


def test_openai_non_mimo_does_not_replay_thinking():
    provider = OpenAICompatProvider.__new__(OpenAICompatProvider)
    provider.model = "gpt-4o"
    assert provider.replays_thinking is False


def test_openai_mimo_replays_thinking():
    provider = OpenAICompatProvider.__new__(OpenAICompatProvider)
    provider.model = "mimo-v2.5"
    assert provider.replays_thinking is True


# ── Cache boundary marker split in _convert_messages ─────────────────────


def test_openai_convert_splits_user_message_on_cache_boundary():
    from manyselves.runtime.providers.openai_provider import CACHE_BOUNDARY_MARKER

    provider = OpenAICompatProvider.__new__(OpenAICompatProvider)
    provider.model = "gpt-4o"
    content = "shared ledger block" + CACHE_BOUNDARY_MARKER + "per-batch block"
    messages = [Message(role="user", content=content)]

    result = provider._convert_messages(messages)

    assert len(result) == 2
    assert result[0] == {"role": "user", "content": "shared ledger block"}
    assert result[1] == {"role": "user", "content": "per-batch block"}


def test_openai_convert_does_not_split_non_user_messages():
    from manyselves.runtime.providers.openai_provider import CACHE_BOUNDARY_MARKER

    provider = OpenAICompatProvider.__new__(OpenAICompatProvider)
    provider.model = "gpt-4o"
    content = "assistant reply" + CACHE_BOUNDARY_MARKER + "continued"
    messages = [Message(role="assistant", content=content)]

    result = provider._convert_messages(messages)

    assert len(result) == 1
    assert CACHE_BOUNDARY_MARKER in result[0]["content"]


def test_openai_convert_preserves_messages_without_boundary():
    provider = OpenAICompatProvider.__new__(OpenAICompatProvider)
    provider.model = "gpt-4o"
    messages = [
        Message(role="system", content="system"),
        Message(role="user", content="hello"),
    ]

    result = provider._convert_messages(messages)

    assert len(result) == 2


def test_anthropic_convert_splits_cache_boundary_into_ephemeral_blocks_with_cache_control():
    """With _supports_cache_control=True, CACHE_BOUNDARY_MARKER is split into ephemeral
    prefix blocks + final block; no sentinel leaks into output."""
    from manyselves.runtime.providers.anthropic_provider import AnthropicProvider
    from manyselves.runtime.providers.base import CACHE_BOUNDARY_MARKER

    provider = AnthropicProvider.__new__(AnthropicProvider)
    provider._supports_cache = True
    content = "shared prefix" + CACHE_BOUNDARY_MARKER + "per-batch suffix"
    messages = [Message(role="user", content=content)]

    _, result = provider._convert_messages(messages)

    assert len(result) == 1
    msg = result[0]
    assert msg["role"] == "user"
    assert isinstance(msg["content"], list)
    assert all(CACHE_BOUNDARY_MARKER not in str(b) for b in msg["content"])
    assert msg["content"][0] == {
        "type": "text",
        "text": "shared prefix",
        "cache_control": {"type": "ephemeral"},
    }
    assert msg["content"][-1]["type"] == "text"
    assert msg["content"][-1]["text"] == "per-batch suffix"
    assert "cache_control" not in msg["content"][-1]


def test_anthropic_convert_strips_cache_boundary_without_cache_control():
    """With _supports_cache_control=False, CACHE_BOUNDARY_MARKER is stripped
    entirely; no sentinel leaks into output."""
    from manyselves.runtime.providers.anthropic_provider import AnthropicProvider
    from manyselves.runtime.providers.base import CACHE_BOUNDARY_MARKER

    provider = AnthropicProvider.__new__(AnthropicProvider)
    provider._supports_cache = False
    content = "shared prefix" + CACHE_BOUNDARY_MARKER + "per-batch suffix"
    messages = [Message(role="user", content=content)]

    _, result = provider._convert_messages(messages)

    assert len(result) == 1
    msg_content = result[0]["content"]
    assert CACHE_BOUNDARY_MARKER not in str(msg_content)
    assert isinstance(msg_content, str)
    assert "shared prefix" in msg_content
    assert "per-batch suffix" in msg_content


def test_anthropic_convert_cache_boundary_respects_4_breakpoint_limit():
    """When 4 messages already exhaust cache_control budget, CACHE_BOUNDARY_MARKER
    prefix chunks must not add extra cache_control blocks; sentinel is stripped cleanly."""
    from manyselves.runtime.providers.anthropic_provider import AnthropicProvider
    from manyselves.runtime.providers.base import CACHE_BOUNDARY_MARKER

    provider = AnthropicProvider.__new__(AnthropicProvider)
    provider._supports_cache = True
    messages = [
        Message(role="system", content="system prompt", cache_control=True),
        Message(role="user", content="turn 1", cache_control=True),
        Message(role="assistant", content="reply 1", cache_control=True),
        Message(role="user", content="turn 2", cache_control=True),
        Message(role="user", content="shared" + CACHE_BOUNDARY_MARKER + "per-batch"),
    ]

    system_msg, anthropic_msgs = provider._convert_messages(messages)

    def count_cache_controls(payload):
        if isinstance(payload, list):
            return sum(1 for b in payload if isinstance(b, dict) and "cache_control" in b)
        return 0

    total = count_cache_controls(system_msg)
    for m in anthropic_msgs:
        total += count_cache_controls(m.get("content"))

    assert total <= 4
    assert CACHE_BOUNDARY_MARKER not in str(system_msg) + str(anthropic_msgs)


def test_openai_provider_forwards_reasoning_effort():
    from manyselves.runtime.providers.factory import ProviderFactory

    p_default = ProviderFactory.create_provider("openai", "test-key", "http://127.0.0.1:8790/v1", "Qwen3.8-Flash")
    params_default = p_default._completion_params([Message(role="user", content="hi")], tools=None, temperature=0.1, max_tokens=1024, stream=False)
    assert "reasoning_effort" not in params_default

    p_low = ProviderFactory.create_provider("openai", "test-key", "http://127.0.0.1:8790/v1", "Qwen3.8-Flash", reasoning_effort="low")
    params_low = p_low._completion_params([Message(role="user", content="hi")], tools=None, temperature=0.1, max_tokens=1024, stream=False)
    assert params_low["reasoning_effort"] == "low"
    assert params_low["max_tokens"] == 1024

    p_o3 = ProviderFactory.create_provider("openai", "test-key", None, "o3", reasoning_effort="low")
    params_o3 = p_o3._completion_params([Message(role="user", content="hi")], tools=None, temperature=0.1, max_tokens=1024, stream=False)
    assert params_o3["reasoning_effort"] == "low"
    assert params_o3["max_completion_tokens"] == 1024
    assert "max_tokens" not in params_o3 and "temperature" not in params_o3

    p_gpt4o = ProviderFactory.create_provider("openai", "test-key", None, "gpt-4o", reasoning_effort="low")
    params_gpt4o = p_gpt4o._completion_params([Message(role="user", content="hi")], tools=None, temperature=0.1, max_tokens=1024, stream=False)
    assert "reasoning_effort" not in params_gpt4o


def test_openai_request_reasoning_effort_overrides_provider_default():
    provider = OpenAICompatProvider.__new__(OpenAICompatProvider)
    provider.model = "o3-mini"
    provider.reasoning_effort = "low"
    provider.api_base = "https://api.openai.com/v1"

    params = provider._completion_params(
        [Message(role="user", content="hi")],
        tools=None,
        temperature=0.1,
        max_tokens=128,
        stream=False,
        reasoning_effort=" high ",
    )

    assert params["reasoning_effort"] == "high"
    assert provider.reasoning_effort == "low"


def test_anthropic_reasoning_effort_selects_adaptive_effort():
    from manyselves.runtime.providers.anthropic_provider import AnthropicProvider

    provider = AnthropicProvider.__new__(AnthropicProvider)
    provider.model = "claude-haiku-5-5"

    params = provider._generation_parameters(0.1, None, reasoning_effort=" high ")

    assert params == {
        "thinking": {"type": "adaptive"},
        "output_config": {"effort": "high"},
    }
