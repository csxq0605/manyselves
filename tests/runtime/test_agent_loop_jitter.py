"""Unit tests for _jittered_retry_delay in agent_loop."""

from manyselves.runtime.loops.agent_loop import _jittered_retry_delay


def test_jittered_retry_delay_zero_or_negative_returns_zero() -> None:
    assert _jittered_retry_delay(0.0) == 0.0
    assert _jittered_retry_delay(-5.0) == 0.0


def test_jittered_retry_delay_is_non_negative_and_bounded() -> None:
    for base in (2.0, 5.0, 15.0, 30.0, 60.0):
        for _ in range(50):
            result = _jittered_retry_delay(base)
            assert base <= result <= base + min(base * 0.25, 2.0)
