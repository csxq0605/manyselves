import asyncio

from manyselves.runtime.runtime_errors import classify_runtime_error


class HttpFailureError(RuntimeError):
    def __init__(self, status_code: int, message: str):
        super().__init__(message)
        self.status_code = status_code


def test_rate_limit_is_retryable_but_authentication_is_not():
    rate_limit = classify_runtime_error(HttpFailureError(429, "request limit"), retry_number=1)
    auth = classify_runtime_error(HttpFailureError(401, "bad key"), retry_number=1)

    assert rate_limit.category == "rate_limit"
    assert rate_limit.retryable is True
    assert rate_limit.delay_seconds > 0
    assert auth.category == "authentication"
    assert auth.retryable is False


def test_timeout_connection_server_and_validation_are_classified_conservatively():
    assert classify_runtime_error(asyncio.TimeoutError()).category == "timeout"
    assert classify_runtime_error(ConnectionError("connection reset")).category == "connection"
    assert classify_runtime_error(HttpFailureError(503, "down")).category == "server"

    validation = classify_runtime_error(ValueError("bad evidence"))
    assert validation.category == "validation"
    assert validation.retryable is False


def test_unknown_error_is_visible_but_not_retried():
    policy = classify_runtime_error(RuntimeError("unexpected internal state"))

    assert policy.category == "unknown"
    assert policy.retryable is False


def test_conflict_requires_reconciliation_instead_of_automatic_retry():
    policy = classify_runtime_error(
        HttpFailureError(409, "request id already exists")
    )

    assert policy.category == "conflict"
    assert policy.retryable is False
    assert policy.delay_seconds == 0


def test_malformed_model_output_is_retried_but_plain_value_errors_are_not():
    from manyselves.runtime.runtime_errors import MalformedModelOutputError

    malformed = classify_runtime_error(MalformedModelOutputError("bad json", raw_output="{"))
    assert malformed.category == "malformed_output"
    assert malformed.retryable is True
    assert classify_runtime_error(ValueError("bad evidence")).retryable is False


class APIError(RuntimeError):
    """Shaped like the OpenAI SDK's error for an error event in an open stream."""

    def __init__(self, message: str, body: dict):
        super().__init__(message)
        self.body = body
        self.code = body.get("code")
        self.type = body.get("type")


def test_transient_failures_wait_longer_each_time_for_about_two_minutes():
    from manyselves.runtime.runtime_errors import TRANSIENT_RETRY_DELAYS

    for error in (ConnectionError("connection reset"), asyncio.TimeoutError(), HttpFailureError(502, "bad gateway")):
        policies = [classify_runtime_error(error, retry_number=n) for n in range(1, 6)]
        assert all(policy.retryable for policy in policies)
        assert {policy.max_retries for policy in policies} == {5}
        assert tuple(policy.delay_seconds for policy in policies) == TRANSIENT_RETRY_DELAYS
    assert 100 <= sum(TRANSIENT_RETRY_DELAYS) <= 130
    # A rate limit and a malformed reply keep their own, shorter bound.
    assert classify_runtime_error(HttpFailureError(429, "limit")).max_retries == 2


def test_error_event_inside_an_open_stream():
    broke_off = classify_runtime_error(APIError("only thinking", {"type": "upstream_empty_response", "code": 0}))
    assert broke_off.category == "stream_interrupted"
    assert broke_off.retryable is True
    assert broke_off.max_retries == 5

    server = classify_runtime_error(APIError("upstream down", {"type": "server_error", "code": 502}))
    assert server.category == "server"
    assert server.retryable is True

    limited = classify_runtime_error(APIError("quota", {"type": "quota_exhausted", "code": "429"}))
    assert limited.category == "rate_limit"

    rejected = classify_runtime_error(APIError("content rejected", {"type": "content_policy_rejected", "code": 400}))
    assert rejected.retryable is False

    bad_request = classify_runtime_error(APIError("bad", {"type": "invalid_request_error", "code": None}))
    assert bad_request.retryable is False

    # Any other error stays unknown and is not retried.
    assert classify_runtime_error(RuntimeError("unexpected")).retryable is False
