"""Stream-level safety guards for LLM provider streams."""
from __future__ import annotations

from manyselves.runtime.runtime_errors import MalformedModelOutputError


class StreamRepetitionGuard:
    """Check every possible end of a loop, retaining only one detection window."""

    _MIN_PERIOD = 20
    _MAX_PERIOD = 400
    _MIN_REPS = 8
    _IDENTICAL_RUN = 400
    _WINDOW = _MAX_PERIOD * _MIN_REPS

    def __init__(self) -> None:
        self._buf = ""
        self._run = 0

    def feed(self, chunk: str) -> None:
        if not chunk:
            return
        buf = self._buf + chunk
        for end in range(len(self._buf) + 1, len(buf) + 1):
            self._run = self._run + 1 if end > 1 and buf[end - 1] == buf[end - 2] else 1
            if self._run >= self._IDENTICAL_RUN:
                raise MalformedModelOutputError(
                    f"provider stream aborted: degenerate repetition detected ({self._run} identical chars)",
                    raw_output=buf[end - self._run:end],
                )

            longest = min(self._MAX_PERIOD, end // self._MIN_REPS)
            if longest < self._MIN_PERIOD or self._run >= longest:
                continue
            # An earlier copy must end with the same 20 characters. Search
            # only possible offsets, including overlapping seed matches.
            start = end - self._MIN_PERIOD
            seed = buf[start:end]
            left = start - longest
            pos = buf.rfind(seed, left, start)
            while pos >= 0:
                period = start - pos
                unit = buf[end - period:end]
                first = end - period * self._MIN_REPS
                if buf[first:end] == unit * self._MIN_REPS:
                    # Do not manufacture a longer period by grouping short
                    # motifs. Single characters have their own threshold.
                    if (unit + unit).find(unit, 1) >= self._MIN_PERIOD:
                        raise MalformedModelOutputError(
                            f"provider stream aborted: degenerate repetition detected (period={period}, reps={self._MIN_REPS})",
                            raw_output=buf[first:end],
                        )
                pos = buf.rfind(seed, left, pos + self._MIN_PERIOD - 1)
        self._buf = buf[-self._WINDOW:]


def resolve_stream_timeouts(
    explicit_timeout: float | None,
    *,
    reasoning_effort: str | None,
    reasoning_enabled: bool | None,
) -> tuple[float, float]:
    """Return (first_chunk_timeout, inter_chunk_timeout) in seconds.

    If *explicit_timeout* is provided it is used unchanged (100% backward
    compatible for callers that already pass a concrete value).  Otherwise
    the timeouts are tuned to the reasoning mode:

    * ``reasoning_effort="none"`` or ``reasoning_enabled=False``:
      fast recovery – 60 s / 45 s (non-thinking turns shouldn't need long TTFT).
    * thinking enabled or unspecified: generous – 180 s / 90 s.
    """
    if explicit_timeout is not None:
        return (explicit_timeout, explicit_timeout)
    if reasoning_effort == "none" or reasoning_enabled is False:
        return (60.0, 45.0)
    return (180.0, 90.0)
