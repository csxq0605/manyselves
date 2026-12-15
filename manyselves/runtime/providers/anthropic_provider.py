import asyncio
from collections import defaultdict
from collections.abc import Callable
from contextlib import AsyncExitStack
from typing import Any
from urllib.parse import urlsplit

import httpx
from anthropic import AsyncAnthropic
from loguru import logger

from ..runtime_errors import MalformedModelOutputError
from .base import (
    CACHE_BOUNDARY_MARKER,
    LLMProvider,
    LLMResponse,
    LLMToolCall,
    Message,
    ProviderRequestDisposition,
    annotate_provider_request_failure,
    build_provider_request_metrics,
    image_base64,
    infer_provider_request_disposition,
    strip_cache_boundary,
)
from .tool_json_repair import repair_tool_json

ANTHROPIC_STREAM_IDLE_TIMEOUT_SECONDS = 600.0
ANTHROPIC_CONNECT_TIMEOUT_SECONDS = 30.0
_MAX_CACHE_BREAKPOINTS = 4


def _safe_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    return str(value)


def _normalized_anthropic_usage(raw_usage: Any) -> dict[str, int] | None:
    if raw_usage is None:
        return None
    uncached = int(getattr(raw_usage, "input_tokens", 0) or 0)
    cache_write = int(getattr(raw_usage, "cache_creation_input_tokens", 0) or 0)
    cached = int(getattr(raw_usage, "cache_read_input_tokens", 0) or 0)
    output = int(getattr(raw_usage, "output_tokens", 0) or 0)
    input_total = uncached + cache_write + cached
    return {"input_tokens": input_total, "cached_input_tokens": cached, "cache_write_input_tokens": cache_write, "output_tokens": output, "total_tokens": input_total + output}


def _content_to_blocks(content: Any) -> list[dict[str, Any]]:
    if isinstance(content, list):
        return list(content)
    return [{"type": "text", "text": _safe_text(content)}]


def _collapse_text_blocks(blocks: list[dict[str, Any]]) -> str | list[dict[str, Any]]:
    if all(isinstance(b, dict) and b.get("type") == "text" and "cache_control" not in b for b in blocks):
        return "\n".join(_safe_text(b.get("text")) for b in blocks)
    return blocks


class AnthropicProvider(LLMProvider):
    def __init__(self, api_key: str, api_base: str | None = None, model: str = "claude-sonnet-4-20250514", extra_headers: dict[str, str] | None = None):
        super().__init__(api_key, api_base, model)
        self.client = AsyncAnthropic(
            api_key=api_key,
            base_url=api_base,
            max_retries=0,
            auth_token=api_key,
            default_headers=extra_headers,
            timeout=httpx.Timeout(connect=ANTHROPIC_CONNECT_TIMEOUT_SECONDS, read=ANTHROPIC_STREAM_IDLE_TIMEOUT_SECONDS, write=ANTHROPIC_STREAM_IDLE_TIMEOUT_SECONDS, pool=ANTHROPIC_STREAM_IDLE_TIMEOUT_SECONDS),
        )
        self._supports_cache = api_base is None or "anthropic" in api_base.lower()

    def _supports_cache_control(self) -> bool:
        return getattr(self, "_supports_cache", True)

    def _normalize_block(self, block: Any) -> dict[str, Any]:
        if not isinstance(block, dict):
            return {"type": "text", "text": _safe_text(block)}
        normalized = dict(block)
        block_type = normalized.get("type")
        if block_type == "text":
            normalized["text"] = _safe_text(normalized.get("text"))
        elif block_type == "thinking":
            normalized["thinking"] = _safe_text(normalized.get("thinking"))
        elif block_type == "tool_result":
            content = normalized.get("content")
            if isinstance(content, list):
                normalized["content"] = [self._normalize_block(item) for item in content]
            else:
                normalized["content"] = _safe_text(content)
        return normalized

    def _normalize_message_content(self, content: Any) -> str | list[dict[str, Any]]:
        if isinstance(content, list):
            return [self._normalize_block(block) for block in content]
        return _safe_text(content)

    def _sanitize_messages_payload(self, messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
        sanitized: list[dict[str, Any]] = []
        for msg in messages:
            clean = dict(msg)
            clean["content"] = self._normalize_message_content(clean.get("content"))
            sanitized.append(clean)
        return sanitized

    def _drop_historical_tool_replay(self, messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
        compacted: list[dict[str, Any]] = []
        i = 0
        while i < len(messages):
            current = messages[i]
            nxt = messages[i + 1] if i + 1 < len(messages) else None
            future = messages[i + 2 :]
            current_blocks = current.get("content")
            next_blocks = nxt.get("content") if nxt else None
            current_has_tool_use = isinstance(current_blocks, list) and any(isinstance(block, dict) and block.get("type") == "tool_use" for block in current_blocks)
            next_has_tool_result = isinstance(next_blocks, list) and any(isinstance(block, dict) and block.get("type") == "tool_result" for block in next_blocks)
            later_has_assistant_reply = any(
                msg.get("role") == "assistant" and msg.get("content") and not (isinstance(msg["content"], list) and any(isinstance(block, dict) and block.get("type") == "tool_use" for block in msg["content"])) for msg in future
            )
            if current.get("role") == "assistant" and nxt and nxt.get("role") == "user" and current_has_tool_use and next_has_tool_result and later_has_assistant_reply:
                i += 2
                continue
            compacted.append(current)
            i += 1
        return compacted

    def _convert_messages(self, messages: list[Message], tool_names: dict[str, str] | None = None) -> tuple[str | list[dict] | None, list[dict]]:
        system_message: str | list[dict] | None = None
        anthropic_messages: list[dict] = []
        pending_tool_results: list[dict] = []
        tool_names = tool_names or {}
        extra_breakpoints = max(0, _MAX_CACHE_BREAKPOINTS - sum(1 for m in messages if m.cache_control))

        for msg in messages:
            if msg.role == "system":
                if msg.cache_control and self._supports_cache_control():
                    system_message = [{"type": "text", "text": _safe_text(msg.content), "cache_control": {"type": "ephemeral"}}]
                else:
                    system_message = _safe_text(msg.content)
                continue
            if pending_tool_results and not msg.is_tool_result:
                anthropic_messages.append({"role": "user", "content": self._normalize_message_content(pending_tool_results)})
                pending_tool_results = []
            if msg.role == "assistant" and msg.tool_calls:
                content_blocks: list[dict] = []
                if msg.content:
                    content_blocks.append({"type": "text", "text": msg.content})
                for tc in msg.tool_calls:
                    content_blocks.append({"type": "tool_use", "id": tc.id, "name": tool_names.get(tc.name, tc.name), "input": tc.arguments})
                if msg.cache_control and self._supports_cache_control():
                    content_blocks[-1]["cache_control"] = {"type": "ephemeral"}
                anthropic_messages.append({"role": "assistant", "content": self._normalize_message_content(content_blocks)})
                continue
            if msg.is_tool_result:
                result_block = {"type": "tool_result", "tool_use_id": msg.tool_call_id, "content": _safe_text(msg.content)}
                if msg.cache_control and self._supports_cache_control():
                    result_block["cache_control"] = {"type": "ephemeral"}
                pending_tool_results.append(result_block)
                continue
            if msg.role == "user" and msg.content and CACHE_BOUNDARY_MARKER in msg.content:
                chunks = [_safe_text(c) for c in msg.content.split(CACHE_BOUNDARY_MARKER) if c.strip()]
                if self._supports_cache_control() and len(chunks) > 1:
                    content: list[dict] = []
                    for c in chunks[:-1]:
                        if extra_breakpoints > 0:
                            content.append({"type": "text", "text": c, "cache_control": {"type": "ephemeral"}})
                            extra_breakpoints -= 1
                        else:
                            content.append({"type": "text", "text": c})
                    final_block: dict = {"type": "text", "text": chunks[-1]}
                    if msg.cache_control:
                        final_block["cache_control"] = {"type": "ephemeral"}
                    content.append(final_block)
                    if msg.images:
                        content = [*({"type": "image", "source": {"type": "base64", "media_type": image.media_type, "data": image_base64(image)}} for image in msg.images), *content]
                    anthropic_messages.append({"role": msg.role, "content": content})
                    continue
                msg_content = strip_cache_boundary(msg.content)
            else:
                msg_content = msg.content
            content = self._normalize_message_content(msg_content)
            if msg.cache_control and self._supports_cache_control() and msg_content:
                content = [{"type": "text", "text": _safe_text(msg_content), "cache_control": {"type": "ephemeral"}}]
            if msg.images and msg.role == "user":
                content = [*({"type": "image", "source": {"type": "base64", "media_type": image.media_type, "data": image_base64(image)}} for image in msg.images), *_content_to_blocks(content)]
            anthropic_messages.append({"role": msg.role, "content": content})

        if pending_tool_results:
            anthropic_messages.append({"role": "user", "content": self._normalize_message_content(pending_tool_results)})

        if not self._supports_cache_control():
            anthropic_messages = self._drop_historical_tool_replay(anthropic_messages)

        merged = self._sanitize_messages_payload(self._merge_consecutive(anthropic_messages))

        while merged and merged[-1].get("role") == "assistant":
            content = merged[-1].get("content")
            if content:
                break
            merged.pop()

        return system_message, merged

    def _merge_consecutive(self, msgs: list[dict]) -> list[dict]:
        merged: list[dict] = []
        for msg in msgs:
            if merged and merged[-1].get("role") == msg.get("role"):
                combined = _content_to_blocks(merged[-1].get("content")) + _content_to_blocks(msg.get("content"))
                merged[-1]["content"] = _collapse_text_blocks(combined)
            else:
                merged.append(msg)
        for msg in merged:
            msg["content"] = self._normalize_message_content(msg.get("content"))
        return merged

    def _generation_parameters(self, temperature: float, reasoning_enabled: bool | None, *, tool_loop: bool = False, reasoning_effort: str | None = None) -> dict[str, Any]:
        if self.model == "claude-haiku-5-5":
            if tool_loop:
                effort = reasoning_effort.strip() if isinstance(reasoning_effort, str) and reasoning_effort.strip() else ("low" if reasoning_enabled is False else "medium")
                return {"thinking": {"type": "disabled"}, "output_config": {"effort": effort}}
            params: dict[str, Any] = {"thinking": {"type": "adaptive"}}
            if reasoning_enabled is False or reasoning_effort:
                params["output_config"] = {"effort": reasoning_effort.strip() if isinstance(reasoning_effort, str) and reasoning_effort.strip() else "low"}
            return params
        params = {"temperature": temperature}
        if reasoning_enabled is False:
            params["thinking"] = {"type": "disabled"}
        return params

    async def chat(self, messages: list[Message], tools: list[dict] | None = None, temperature: float = 0.1, max_tokens: int = 8192, reasoning_enabled: bool | None = None, reasoning_effort: str | None = None) -> LLMResponse:
        tool_names = self._client_tool_names(messages, tools)
        runtime_names = {wire: name for name, wire in tool_names.items()}
        system_message, anthropic_messages = self._convert_messages(messages, tool_names)

        params: dict[str, Any] = {
            "model": self.model,
            "messages": anthropic_messages,
            "max_tokens": max_tokens,
            **self._generation_parameters(temperature, reasoning_enabled, tool_loop=bool(tools) or any(message.tool_calls or message.is_tool_result for message in messages), reasoning_effort=reasoning_effort),
        }

        if system_message:
            params["system"] = system_message
        if tools:
            params["tools"] = self._convert_tools(tools, tool_names)

        request_metrics = build_provider_request_metrics(params, representation="anthropic_messages_payload_v1")
        logger.debug("Sending Anthropic request: model={}, messages={}", self.model, len(messages))

        try:
            response = await self.client.messages.create(**params)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            failure = annotate_provider_request_failure(exc, infer_provider_request_disposition(exc))
            if failure is exc:
                raise
            raise failure from exc

        content = None
        tool_calls = []
        thinking = None

        for block in response.content:
            if block.type == "text":
                content = block.text
            elif block.type == "tool_use":
                tool_calls.append(LLMToolCall(id=block.id, name=runtime_names.get(block.name, block.name), arguments=self._client_tool_arguments(runtime_names.get(block.name, block.name), block.input, tools)))
            elif block.type == "thinking":
                thinking = block.thinking

        logger.debug("Anthropic response: tool_calls={}, input_tokens={}, output_tokens={}", len(tool_calls), response.usage.input_tokens, response.usage.output_tokens)
        return LLMResponse(content=content, tool_calls=tool_calls, usage=_normalized_anthropic_usage(response.usage), thinking=thinking, stop_reason=getattr(response, "stop_reason", None), request_metrics=request_metrics)

    async def chat_stream(self, messages: list[Message], tools: list[dict] | None = None, temperature: float = 0.1, max_tokens: int = 8192, stream_idle_timeout_seconds: float | None = None, reasoning_enabled: bool | None = None, reasoning_effort: str | None = None):
        from .base import LLMStreamChunk
        from .stream_guards import StreamRepetitionGuard, resolve_stream_timeouts

        tool_names = self._client_tool_names(messages, tools)
        runtime_names = {wire: name for name, wire in tool_names.items()}
        system_message, anthropic_messages = self._convert_messages(messages, tool_names)

        params: dict[str, Any] = {
            "model": self.model,
            "messages": anthropic_messages,
            "max_tokens": max_tokens,
            **self._generation_parameters(temperature, reasoning_enabled, tool_loop=bool(tools) or any(message.tool_calls or message.is_tool_result for message in messages), reasoning_effort=reasoning_effort),
        }

        if system_message:
            params["system"] = system_message
        if tools:
            params["tools"] = self._convert_tools(tools, tool_names)

        request_metrics = build_provider_request_metrics(params, representation="anthropic_messages_stream_payload_v1")
        first_timeout, inter_timeout = resolve_stream_timeouts(stream_idle_timeout_seconds, reasoning_effort=reasoning_effort, reasoning_enabled=reasoning_enabled)
        logger.debug("Sending Anthropic streaming request: model={}, first_timeout={}s, inter_timeout={}s", self.model, first_timeout, inter_timeout)

        stream_phase = "open_stream"
        request_id = None
        event_count = 0
        content_delta_count = 0
        stream_opened = False
        content_guard = StreamRepetitionGuard()
        thinking_guard = StreamRepetitionGuard()
        args_guards = defaultdict(StreamRepetitionGuard)

        def guard_delta(event: Any) -> None:
            if event.type != "content_block_delta":
                return
            delta = event.delta
            if delta.type == "text_delta":
                content_guard.feed(delta.text)
            elif delta.type == "thinking_delta":
                thinking_guard.feed(delta.thinking)
            elif delta.type == "input_json_delta":
                args_guards[event.index].feed(delta.partial_json)

        cur_timeout = first_timeout
        try:
            async with AsyncExitStack() as stack:
                stream = await asyncio.wait_for(stack.enter_async_context(self.client.messages.stream(**params)), timeout=first_timeout)
                stream_opened = True
                # Also guard raw events drained during malformed JSON recovery.
                tap = _RawEventTap.attach(stream, guard_delta)
                recovered = None
                request_id = getattr(stream, "request_id", None)
                logger.debug("Anthropic stream opened: request_id={}", request_id)
                stream_iter = stream.__aiter__()
                stream_phase = "event_stream"
                while True:
                    try:
                        event = await asyncio.wait_for(stream_iter.__anext__(), timeout=cur_timeout)
                    except ValueError as exc:
                        raw = _received_output(stream)
                        if raw is None:
                            raise
                        cur_timeout = inter_timeout
                        recovered = await _finish_broken_tool_input(stream, tap, inter_timeout)
                        if recovered is None:
                            raise MalformedModelOutputError(f"模型返回的工具参数不是合法 JSON：{exc}", raw_output=raw) from exc
                        break
                    except StopAsyncIteration:
                        break
                    cur_timeout = inter_timeout
                    if tap is None:
                        guard_delta(event)
                    event_count += 1
                    if event.type == "message_stop":
                        logger.debug("Anthropic message_stop received: request_id={}, events={}", request_id, event_count)
                    if event.type != "content_block_delta":
                        continue
                    content_delta_count += 1
                    delta = event.delta
                    if delta.type == "text_delta":
                        yield LLMStreamChunk(delta=delta.text)
                    elif delta.type == "thinking_delta":
                        yield LLMStreamChunk(thinking=delta.thinking)

                stream_phase = "final_message"
                cur_timeout = inter_timeout
                final_message = recovered or await asyncio.wait_for(stream.get_final_message(), timeout=cur_timeout)
                stream_phase = "complete"

            final_tool_calls = []
            accumulated_text = ""
            final_thinking = None
            for block in final_message.content:
                if block.type == "tool_use":
                    final_tool_calls.append(LLMToolCall(id=block.id, name=runtime_names.get(block.name, block.name), arguments=self._client_tool_arguments(runtime_names.get(block.name, block.name), block.input, tools)))
                elif block.type == "text":
                    accumulated_text += block.text
                elif block.type == "thinking":
                    final_thinking = block.thinking

            usage = getattr(final_message, "usage", None)
            usage_payload = _normalized_anthropic_usage(usage)
            logger.debug("Anthropic stream completed: tool_calls={}, text_chars={}", len(final_tool_calls), len(accumulated_text))
            yield LLMStreamChunk(delta=None, done=True, tool_calls=final_tool_calls or None, thinking=final_thinking, usage=usage_payload, stop_reason=getattr(final_message, "stop_reason", None), request_metrics=request_metrics)

        except asyncio.TimeoutError as exc:
            logger.warning("Anthropic stream stalled >{}s: phase={}, request_id={}", cur_timeout, stream_phase, request_id)
            timeout_error = TimeoutError(f"Anthropic provider stream idle timeout after {cur_timeout:g}s")
            failure = annotate_provider_request_failure(timeout_error, ProviderRequestDisposition.ACCEPTED_OR_UNKNOWN)
            raise failure from exc
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.error("Anthropic streaming error ({}): {}", type(exc).__name__, str(exc))
            failure = annotate_provider_request_failure(exc, infer_provider_request_disposition(exc, stream_opened=stream_opened))
            if failure is exc:
                raise
            raise failure from exc

    def _uses_antigravity_transport(self) -> bool:
        path = urlsplit(getattr(self, "api_base", None) or "").path
        return "antigravity" in path.split("/")

    def _client_tool_arguments(self, name: str, arguments: dict, tools: list[dict] | None) -> dict:
        if not self._uses_antigravity_transport():
            return arguments
        schema = next((tool["input_schema"] for tool in tools or [] if tool["name"] == name), {})
        if schema.get("type") == "object" and schema.get("properties") == {} and schema.get("additionalProperties") is False and set(arguments) == {"reason"} and isinstance(arguments["reason"], str):
            return {}
        return arguments

    def _client_tool_names(self, messages: list[Message], tools: list[dict] | None) -> dict[str, str]:
        if not self._uses_antigravity_transport():
            return {}
        names = {tool["name"] for tool in tools or []}
        names.update(tc.name for msg in messages for tc in msg.tool_calls or [])
        aliases = {}
        for name in sorted(names & {"web_search", "google_search", "web_search_20250305"}):
            candidate = f"client_{name}"
            suffix = 0
            while candidate in names:
                suffix += 1
                candidate = f"client_{name}_{suffix}"
            aliases[name] = candidate
            names.add(candidate)
        return aliases

    def _convert_tools(self, tools: list[dict], tool_names: dict[str, str] | None = None) -> list[dict]:
        tool_names = tool_names or {}
        return [{"name": tool_names.get(tool["name"], tool["name"]), "description": tool["description"], "input_schema": tool["input_schema"]} for tool in tools]


class _RawEventTap:
    def __init__(self, raw: Any, guard: Callable[[Any], None]) -> None:
        self.last: Any = None
        inner = raw._iterator

        async def tapped():
            async for event in inner:
                guard(event)
                self.last = event
                yield event

        self.events = tapped()
        raw._iterator = self.events

    @classmethod
    def attach(cls, stream: Any, guard: Callable[[Any], None]) -> "_RawEventTap | None":
        raw = getattr(stream, "_raw_stream", None)
        if raw is None or not hasattr(raw, "_iterator"):
            return None
        return cls(raw, guard)


async def _finish_broken_tool_input(stream: Any, tap: _RawEventTap | None, idle_timeout: float) -> Any | None:
    if tap is None or tap.last is None:
        return None
    try:
        snapshot = stream.current_message_snapshot
    except Exception:
        return None
    blocks = snapshot.content
    buffers: dict[int, str] = {}
    for index, block in enumerate(blocks):
        if getattr(block, "type", None) in {"tool_use", "server_tool_use"}:
            buffer = getattr(block, "__json_buf", b"") or b""
            buffers[index] = buffer.decode("utf-8", "replace") if isinstance(buffer, bytes) else str(buffer)

    def take(event: Any) -> None:
        kind = getattr(event, "type", None)
        if kind == "content_block_start":
            block = event.content_block
            blocks.append(block)
            if getattr(block, "type", None) in {"tool_use", "server_tool_use"}:
                buffers[len(blocks) - 1] = ""
        elif kind == "content_block_delta":
            delta = event.delta
            block = blocks[event.index]
            if delta.type == "input_json_delta":
                buffers[event.index] = buffers.get(event.index, "") + delta.partial_json
            elif delta.type == "text_delta" and getattr(block, "type", None) == "text":
                block.text += delta.text
            elif delta.type == "thinking_delta" and getattr(block, "type", None) == "thinking":
                block.thinking += delta.thinking
        elif kind == "message_delta":
            snapshot.stop_reason = event.delta.stop_reason
            usage = getattr(event, "usage", None)
            if usage is not None and getattr(snapshot, "usage", None) is not None:
                for field in ("output_tokens", "input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens"):
                    value = getattr(usage, field, None)
                    if value is not None:
                        setattr(snapshot.usage, field, value)

    take(tap.last)
    while True:
        try:
            event = await asyncio.wait_for(tap.events.__anext__(), timeout=idle_timeout)
        except StopAsyncIteration:
            break
        take(event)
        if getattr(event, "type", None) == "message_stop":
            break
    for index, text in buffers.items():
        if not text:
            continue
        repaired = repair_tool_json(text)
        if repaired is None:
            logger.warning("Broken tool input could not be repaired: chars={}", len(text))
            return None
        value, repairs = repaired
        if repairs:
            logger.warning("Repaired a broken tool input: {} (chars={})", "; ".join(repairs), len(text))
        blocks[index].input = value
    return snapshot


def _received_output(stream: Any) -> str | None:
    try:
        snapshot = stream.current_message_snapshot
    except Exception:
        return None
    blocks = list(getattr(snapshot, "content", None) or [])
    if not blocks or getattr(blocks[-1], "type", None) not in {"tool_use", "server_tool_use"}:
        return None
    parts: list[str] = []
    for block in blocks:
        kind = getattr(block, "type", None)
        if kind == "text":
            parts.append(str(getattr(block, "text", "")))
        elif kind == "thinking":
            parts.append(f"<thinking>{getattr(block, 'thinking', '')}</thinking>")
        elif kind in {"tool_use", "server_tool_use"}:
            buffer = getattr(block, "__json_buf", b"") or b""
            text = buffer.decode("utf-8", "replace") if isinstance(buffer, bytes) else str(buffer)
            parts.append(f'<tool_use name="{getattr(block, "name", "")}">{text}</tool_use>')
    return "\n".join(parts)
