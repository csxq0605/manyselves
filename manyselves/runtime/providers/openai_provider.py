import asyncio
import contextlib
import inspect
import json
from typing import Any

import httpx
from loguru import logger
from openai import AsyncOpenAI

from .base import (
    CACHE_BOUNDARY_MARKER,
    LLMProvider,
    LLMResponse,
    LLMStreamChunk,
    LLMToolCall,
    Message,
    annotate_provider_request_failure,
    build_provider_request_metrics,
    image_base64,
    infer_provider_request_disposition,
    strip_cache_boundary,
)
from .defaults import DEFAULT_API_BASES

OPENAI_STREAM_IDLE_TIMEOUT_SECONDS = 300.0
OPENAI_CONNECT_TIMEOUT_SECONDS = 30.0
MIMO_TEXT_MODELS = frozenset({"mimo-v2.5", "mimo-v2.5-pro"})


def _value(source: Any, name: str, default: Any = None) -> Any:
    if isinstance(source, dict):
        return source.get(name, default)
    return getattr(source, name, default)


def _normalized_openai_usage(raw_usage: Any) -> dict[str, int] | None:
    if raw_usage is None:
        return None
    raw_input = _value(raw_usage, "prompt_tokens", _value(raw_usage, "input_tokens"))
    raw_output = _value(raw_usage, "completion_tokens", _value(raw_usage, "output_tokens"))
    if raw_input is None and raw_output is None:
        return None
    details = _value(raw_usage, "prompt_tokens_details", {}) or {}
    cached = int(_value(raw_usage, "cache_read_input_tokens", _value(raw_usage, "cached_input_tokens", _value(details, "cached_tokens", 0))) or 0)
    cache_write = int(_value(raw_usage, "cache_creation_input_tokens", _value(raw_usage, "cache_write_input_tokens", 0)) or 0)
    input_tokens = max(int(raw_input or 0), cached + cache_write)
    output_tokens = int(raw_output or 0)
    return {"input_tokens": input_tokens, "cached_input_tokens": cached, "cache_write_input_tokens": cache_write, "output_tokens": output_tokens, "total_tokens": input_tokens + output_tokens}


class OpenAICompatProvider(LLMProvider):
    reasoning_effort: str | None = None

    def __init__(self, api_key: str, api_base: str | None = None, model: str = "gpt-4o", provider_type: str = "openai", extra_headers: dict[str, str] | None = None, reasoning_effort: str | None = None):
        super().__init__(api_key, api_base, model)
        self.provider_type = provider_type
        self.reasoning_effort = reasoning_effort.strip() if isinstance(reasoning_effort, str) and reasoning_effort.strip() else None
        if api_base is None:
            api_base = DEFAULT_API_BASES.get(provider_type)
        self.client = AsyncOpenAI(
            api_key=api_key,
            base_url=api_base,
            default_headers=extra_headers,
            max_retries=0,
            timeout=httpx.Timeout(connect=OPENAI_CONNECT_TIMEOUT_SECONDS, read=OPENAI_STREAM_IDLE_TIMEOUT_SECONDS, write=OPENAI_STREAM_IDLE_TIMEOUT_SECONDS, pool=OPENAI_STREAM_IDLE_TIMEOUT_SECONDS),
        )

    def _get_model_name(self) -> str:
        return str(getattr(self, "model", None) or "").strip().casefold().rsplit("/", 1)[-1]

    @property
    def _is_mimo_text_model(self) -> bool:
        return self._get_model_name() in MIMO_TEXT_MODELS

    @property
    def _is_openai_reasoning_model(self) -> bool:
        return self._get_model_name().startswith(("o1", "o3", "o4", "gpt-5"))

    @property
    def _uses_custom_gateway(self) -> bool:
        base = str(getattr(self, "api_base", None) or "").strip().casefold()
        return bool(base and "api.openai.com" not in base)

    @property
    def replays_thinking(self) -> bool:
        return bool(self._is_mimo_text_model)

    def _get_reasoning_effort(self, reasoning_effort: str | None = None) -> str | None:
        effort = reasoning_effort.strip() if isinstance(reasoning_effort, str) and reasoning_effort.strip() else self.reasoning_effort
        return effort if effort else None

    def _completion_params(self, messages: list[Message], *, tools: list[dict] | None, temperature: float, max_tokens: int, stream: bool, response_format: dict[str, str] | None = None, reasoning_effort: str | None = None) -> dict[str, Any]:
        params: dict[str, Any] = {"model": self.model, "messages": self._convert_messages(messages)}
        if self._is_mimo_text_model:
            params["max_completion_tokens"] = max_tokens
            params["extra_body"] = {"thinking": {"type": "enabled"}}
        elif self._is_openai_reasoning_model:
            params["max_completion_tokens"] = max_tokens
            effort = self._get_reasoning_effort(reasoning_effort)
            if effort:
                params["reasoning_effort"] = effort
        else:
            params["temperature"] = temperature
            params["max_tokens"] = max_tokens
            effort = self._get_reasoning_effort(reasoning_effort)
            if effort and self._uses_custom_gateway:
                params["reasoning_effort"] = effort
        if stream:
            params["stream"] = True
            params["stream_options"] = {"include_usage": True}
        if tools:
            params["tools"] = [{"type": "function", "function": {"name": t["name"], "description": t["description"], "parameters": t["input_schema"]}} for t in tools]
            params["tool_choice"] = "auto"
        if response_format is not None:
            params["response_format"] = response_format
        return params

    def _convert_messages(self, messages: list[Message]) -> list[dict]:
        openai_messages: list[dict] = []
        for msg in messages:
            if msg.role == "assistant" and msg.tool_calls:
                tool_calls_api = [{"id": tc.id, "type": "function", "function": {"name": tc.name, "arguments": json.dumps(tc.arguments, ensure_ascii=False)}} for tc in msg.tool_calls]
                assistant_message = {"role": "assistant", "content": msg.content or None, "tool_calls": tool_calls_api}
                if self._is_mimo_text_model and msg.thinking:
                    assistant_message["reasoning_content"] = msg.thinking
                openai_messages.append(assistant_message)
                continue
            if msg.is_tool_result:
                parent_assistant = None
                for m in reversed(openai_messages):
                    if m.get("role") == "assistant" and "tool_calls" in m:
                        parent_assistant = m
                        break
                if parent_assistant is None:
                    logger.warning("Dropping orphan tool result (tool_call_id=%s): no preceding assistant message with tool_calls. This usually means the conversation was trimmed at a tool-call boundary.", msg.tool_call_id)
                    continue
                matching = any(tc["id"] == msg.tool_call_id for tc in parent_assistant.get("tool_calls", []))
                if not matching:
                    logger.warning("Dropping orphan tool result (tool_call_id=%s): does not match any tool_call_id in the preceding assistant message.  Likely trimmed.", msg.tool_call_id)
                    continue
                openai_messages.append({"role": "tool", "tool_call_id": msg.tool_call_id, "content": msg.content})
                continue
            if msg.role == "user" and not msg.images and msg.content and CACHE_BOUNDARY_MARKER in msg.content:
                for chunk in msg.content.split(CACHE_BOUNDARY_MARKER):
                    if chunk.strip():
                        openai_messages.append({"role": "user", "content": chunk})
                continue
            regular_message = {"role": msg.role, "content": msg.content}
            if msg.images and msg.role == "user":
                regular_message["content"] = [
                    *({"type": "image_url", "image_url": {"url": f"data:{image.media_type};base64,{image_base64(image)}"}} for image in msg.images),
                    {"type": "text", "text": strip_cache_boundary(msg.content) if msg.content else ""},
                ]
            if self._is_mimo_text_model and msg.role == "assistant" and msg.thinking:
                regular_message["reasoning_content"] = msg.thinking
            openai_messages.append(regular_message)
        return openai_messages

    async def _handle_api_error(self, exc: Exception, stream_opened: bool = False) -> None:
        if isinstance(exc, asyncio.CancelledError):
            raise
        logger.error("%s api error: %s", self.provider_type, exc)
        failure = annotate_provider_request_failure(exc, infer_provider_request_disposition(exc, stream_opened=stream_opened))
        raise failure from exc if failure is not exc else exc

    async def chat(self, messages: list[Message], tools: list[dict] | None = None, temperature: float = 0.1, max_tokens: int = 8192, reasoning_enabled: bool | None = None, reasoning_effort: str | None = None) -> LLMResponse:
        params = self._completion_params(messages, tools=tools, temperature=temperature, max_tokens=max_tokens, stream=False, reasoning_effort=reasoning_effort)
        request_metrics = build_provider_request_metrics(params, representation="openai_chat_completions_payload_v1")
        logger.debug("Sending {} request: model={}, messages={}", self.provider_type, self.model, len(messages))
        try:
            response = await self.client.chat.completions.create(**params)
        except Exception as exc:
            await self._handle_api_error(exc)
        message = response.choices[0].message
        content = message.content
        tool_calls = [LLMToolCall(id=call.id, name=call.function.name, arguments=self._parse_arguments(call.function.arguments)) for call in (message.tool_calls or [])]
        logger.debug(
            "{} response: content_length={}, tool_calls={}, prompt_tokens={}, completion_tokens={}",
            self.provider_type,
            len(content) if content else 0,
            len(tool_calls),
            response.usage.prompt_tokens if response.usage else 0,
            response.usage.completion_tokens if response.usage else 0,
        )
        return LLMResponse(
            content=content,
            tool_calls=tool_calls,
            usage=_normalized_openai_usage(response.usage),
            thinking=_value(message, "reasoning_content"),
            stop_reason=getattr(response.choices[0], "finish_reason", None),
            request_metrics=request_metrics,
        )

    async def chat_structured(self, messages: list[Message], *, temperature: float = 0.1, max_tokens: int = 8192) -> LLMResponse:
        params = self._completion_params(messages, tools=None, temperature=temperature, max_tokens=max_tokens, stream=False, response_format={"type": "json_object"})
        request_metrics = build_provider_request_metrics(params, representation="openai_chat_completions_json_object_payload_v1")
        try:
            response = await self.client.chat.completions.create(**params)
        except Exception as exc:
            await self._handle_api_error(exc)
        message = response.choices[0].message
        content = message.content or ""
        try:
            parsed = json.loads(content)
        except json.JSONDecodeError as error:
            raise ValueError("provider structured output is not valid JSON") from error
        if not isinstance(parsed, dict):
            raise ValueError("provider structured output must be a JSON object")
        return LLMResponse(content=content, usage=_normalized_openai_usage(response.usage), thinking=_value(message, "reasoning_content"), stop_reason=getattr(response.choices[0], "finish_reason", None), request_metrics=request_metrics)

    async def chat_stream(self, messages: list[Message], tools: list[dict] | None = None, temperature: float = 0.1, max_tokens: int = 8192, stream_idle_timeout_seconds: float | None = None, reasoning_enabled: bool | None = None, reasoning_effort: str | None = None):
        from .stream_guards import StreamRepetitionGuard, resolve_stream_timeouts
        params = self._completion_params(messages, tools=tools, temperature=temperature, max_tokens=max_tokens, stream=True, reasoning_effort=reasoning_effort)
        request_metrics = build_provider_request_metrics(params, representation="openai_chat_completions_stream_payload_v1")
        first_timeout, inter_timeout = resolve_stream_timeouts(stream_idle_timeout_seconds, reasoning_effort=self._get_reasoning_effort(reasoning_effort), reasoning_enabled=reasoning_enabled)
        logger.debug("Sending {} streaming request: model={}, messages={}, first_timeout={}s, inter_timeout={}s", self.provider_type, self.model, len(messages), first_timeout, inter_timeout)
        accumulated_tool_calls: dict[int, dict[str, Any]] = {}
        final_tool_calls: list[LLMToolCall] | None = None
        final_usage: dict[str, int] | None = None
        stop_reason: str | None = None
        stream_opened = False
        response = None
        content_guard = StreamRepetitionGuard()
        thinking_guard = StreamRepetitionGuard()
        args_guards: dict[int, StreamRepetitionGuard] = {}
        cur_timeout = first_timeout
        try:
            response = await asyncio.wait_for(self.client.chat.completions.create(**params), timeout=first_timeout)
            stream_opened = True
            stream = response.__aiter__()
            while True:
                try:
                    chunk = await asyncio.wait_for(stream.__anext__(), timeout=cur_timeout)
                except StopAsyncIteration:
                    break
                except TimeoutError as exc:
                    logger.warning("{} stream produced no application chunk for >{}s", self.provider_type, cur_timeout)
                    raise TimeoutError(f"provider stream idle timeout: no application chunk for {cur_timeout:g}s") from exc
                cur_timeout = inter_timeout
                chunk_usage = _normalized_openai_usage(getattr(chunk, "usage", None))
                if chunk_usage is not None:
                    final_usage = chunk_usage
                delta = chunk.choices[0].delta if chunk.choices else None
                if delta and delta.content:
                    content_guard.feed(delta.content)
                    yield LLMStreamChunk(delta=delta.content)
                reasoning_content = _value(delta, "reasoning_content") if delta else None
                if reasoning_content:
                    thinking_guard.feed(str(reasoning_content))
                    yield LLMStreamChunk(thinking=str(reasoning_content))
                if delta and delta.tool_calls:
                    for tc_delta in delta.tool_calls:
                        idx = tc_delta.index
                        if idx not in accumulated_tool_calls:
                            accumulated_tool_calls[idx] = {"id": "", "name": "", "args_buffer": ""}
                            args_guards[idx] = StreamRepetitionGuard()
                        entry = accumulated_tool_calls[idx]
                        if tc_delta.id:
                            _id = tc_delta.id
                            if not entry["id"]:
                                entry["id"] = _id
                            elif _id != entry["id"] and _id.startswith(entry["id"]):
                                entry["id"] = _id
                            elif not entry["id"].startswith(_id) and _id not in (entry["id"], ""):
                                entry["id"] += _id
                        if tc_delta.function:
                            if tc_delta.function.name:
                                _name = tc_delta.function.name
                                if not entry["name"]:
                                    entry["name"] = _name
                                elif _name != entry["name"] and _name.startswith(entry["name"]):
                                    entry["name"] = _name
                                elif not entry["name"].startswith(_name) and _name not in (entry["name"], ""):
                                    entry["name"] += _name
                            if tc_delta.function.arguments:
                                entry["args_buffer"] += tc_delta.function.arguments
                                args_guards[idx].feed(tc_delta.function.arguments)
                if chunk.choices and chunk.choices[0].finish_reason is not None:
                    stop_reason = chunk.choices[0].finish_reason
                    if accumulated_tool_calls:
                        final_tool_calls = []
                        for idx in sorted(accumulated_tool_calls.keys()):
                            entry = accumulated_tool_calls[idx]
                            if entry["id"]:
                                args = {}
                                if entry["args_buffer"]:
                                    try:
                                        args = json.loads(entry["args_buffer"])
                                    except json.JSONDecodeError:
                                        logger.warning("Failed to parse streamed tool args: {}", entry["args_buffer"][:200])
                                final_tool_calls.append(LLMToolCall(id=entry["id"], name=entry["name"], arguments=args))
            yield LLMStreamChunk(delta=None, done=True, tool_calls=final_tool_calls, usage=final_usage, stop_reason=stop_reason, request_metrics=request_metrics)
        except Exception as exc:
            await self._handle_api_error(exc, stream_opened=stream_opened)
        finally:
            if response is not None:
                with contextlib.suppress(Exception):
                    close = getattr(response, "aclose", None) or getattr(response, "close", None)
                    if close is not None:
                        result = close()
                        if inspect.isawaitable(result):
                            await result

    def _parse_arguments(self, arguments: str) -> dict:
        try:
            result = json.loads(arguments)
            if isinstance(result, dict):
                return result
            logger.warning("Tool arguments parsed to non-dict type {}: {}", type(result).__name__, arguments)
            return {}
        except json.JSONDecodeError:
            logger.warning("Failed to parse tool arguments: {}", arguments)
            return {}
