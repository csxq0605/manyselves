"""Classify runtime failures for bounded, user-visible retry handling."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Any


@dataclass(frozen=True)
class RuntimeErrorPolicy:
    """How one runtime error should be presented and whether it may be retried."""

    category: str
    title: str
    retryable: bool
    delay_seconds: float
    max_retries: int = 2


# A dropped connection, a timeout, a 5xx or a stream that broke off midway is
# usually a passing outage of the network or of a gateway.  The waits grow so
# that the last retry goes out about two minutes after the first failure; two
# quick retries within seven seconds do not outlast a network blip.
TRANSIENT_RETRY_DELAYS = (2.0, 5.0, 15.0, 30.0, 60.0)

# Error types an OpenAI-compatible server names for a request that would fail
# the same way again.
_PERMANENT_ERROR_TYPES = frozenset(
    {"invalid_request_error", "authentication_error", "permission_error", "not_found_error"}
)


def _transient(category: str, title: str, retry_number: int) -> RuntimeErrorPolicy:
    delay = TRANSIENT_RETRY_DELAYS[min(retry_number, len(TRANSIENT_RETRY_DELAYS)) - 1]
    return RuntimeErrorPolicy(category, title, True, delay, len(TRANSIENT_RETRY_DELAYS))


class MalformedModelOutputError(RuntimeError):
    """The model's streamed output could not be parsed (for example tool
    arguments that are not valid JSON).

    The request itself was fine; a new sample usually is too, so this is
    retried a bounded number of times.  ``raw_output`` keeps what had been
    received, for diagnosis.  Content that parses but fails a contract is a
    different failure and is answered by the tool's own correction instead.
    """

    def __init__(self, message: str, *, raw_output: str = "") -> None:
        super().__init__(message)
        self.raw_output = raw_output


def _status_code(exc: BaseException) -> int | None:
    value = getattr(exc, "status_code", None)
    if isinstance(value, int):
        return value
    response = getattr(exc, "response", None)
    value = getattr(response, "status_code", None)
    if isinstance(value, int):
        return value
    # An error reported inside an open stream has no HTTP status of its own;
    # OpenAI-compatible servers put the status in the error object's code.
    value = getattr(exc, "code", None)
    if isinstance(value, str) and value.isdigit():
        value = int(value)
    if isinstance(value, int) and not isinstance(value, bool) and 400 <= value <= 599:
        return value
    return None


def _is_stream_error_event(exc: BaseException) -> bool:
    """The server sent an error event in a stream it had already opened.

    The OpenAI SDK raises its base ``APIError`` for that, carrying the error
    object as ``body`` and no HTTP status.  The reply broke off before it was
    complete; nothing in it has effect until a typed result is accepted, so a
    new request is safe unless the server names a request that cannot work.
    """
    if type(exc).__name__ != "APIError" or getattr(exc, "body", None) is None:
        return False
    return str(getattr(exc, "type", "") or "") not in _PERMANENT_ERROR_TYPES


def _response_headers(exc: BaseException) -> Any:
    response = getattr(exc, "response", None)
    return getattr(response, "headers", None)


def _retry_after_seconds(exc: BaseException) -> float | None:
    headers = _response_headers(exc)
    if headers is None:
        return None
    value = headers.get("retry-after") if hasattr(headers, "get") else None
    if value is None:
        return None
    try:
        seconds = float(value)
    except (TypeError, ValueError):
        try:
            target = parsedate_to_datetime(str(value))
            if target.tzinfo is None:
                target = target.replace(tzinfo=timezone.utc)
            seconds = (target - datetime.now(timezone.utc)).total_seconds()
        except (TypeError, ValueError, OverflowError):
            return None
    return max(0.0, min(seconds, 120.0))


def classify_runtime_error(exc: BaseException, retry_number: int = 1) -> RuntimeErrorPolicy:
    """Return a conservative retry policy for provider and runtime errors.

    ``retry_number`` is one-based and describes the retry that would happen
    next. Unknown, authentication, request, and validation failures are never
    retried automatically.
    """

    retry_number = max(1, retry_number)
    code = _status_code(exc)
    name = type(exc).__name__.casefold()
    message = str(exc).casefold()

    if isinstance(exc, asyncio.CancelledError):
        return RuntimeErrorPolicy("cancelled", "操作已中断", False, 0.0)

    if code == 429 or "rate limit" in message or "请求数限制" in message:
        retry_after = _retry_after_seconds(exc)
        delay = retry_after if retry_after is not None else (5.0 if retry_number == 1 else 15.0)
        return RuntimeErrorPolicy("rate_limit", "请求频率受限（429）", True, delay)

    if code in {408, 425} or isinstance(exc, (TimeoutError, asyncio.TimeoutError)) or "timeout" in name:
        return _transient("timeout", "请求超时", retry_number)

    if (
        "connection" in name
        or "connect" in message
        or "connection reset" in message
        or "network" in message
    ):
        return _transient("connection", "网络连接失败", retry_number)

    if code == 409:
        return RuntimeErrorPolicy(
            "conflict",
            "服务端状态冲突（409）",
            False,
            0.0,
        )

    if code is not None and 500 <= code <= 599:
        return _transient("server", f"服务端错误（{code}）", retry_number)

    if code in {401, 403} or "authentication" in name or "permission" in name:
        return RuntimeErrorPolicy("authentication", "API鉴权失败", False, 0.0)

    if code in {400, 404, 405, 413, 415, 422}:
        return RuntimeErrorPolicy("invalid_request", f"请求不可用（{code}）", False, 0.0)

    if isinstance(exc, MalformedModelOutputError):
        return RuntimeErrorPolicy(
            "malformed_output",
            "模型输出格式损坏",
            True,
            1.0 if retry_number == 1 else 3.0,
        )

    if isinstance(exc, (ValueError, TypeError)):
        return RuntimeErrorPolicy("validation", "数据或参数校验失败", False, 0.0)

    if code is None and _is_stream_error_event(exc):
        return _transient("stream_interrupted", "流式响应中途出错", retry_number)

    return RuntimeErrorPolicy("unknown", "运行时错误", False, 0.0)


def runtime_error_details(exc: BaseException) -> dict[str, Any]:
    """Structured details suitable for the GUI/backend Error message."""

    policy = classify_runtime_error(exc)
    return {
        "category": policy.category,
        "retryable": policy.retryable,
        "status_code": _status_code(exc),
    }
