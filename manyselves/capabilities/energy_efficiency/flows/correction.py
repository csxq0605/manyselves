"""One correction round, as the YAML wrote it in every drafter's and analyst's flow (migration phase M).

When the program's check of an answer fails, the problems go back once in
the conversation that answered, as an item of its own (a map of one,
keyed ``correction``), so that a failed correction keeps the first answer;
when the check passes nothing is asked.
"""

from __future__ import annotations

from typing import Any

from manyselves.packkit import Keyed, each, value, when


def correct_once(check: Any, request: dict[str, Any], correct: Any, *, request_type: Any, attempt_type: Any,
                 **inputs: Any) -> tuple[Any, Any]:
    """``(corrected, correction_errors)``: empty when ``check.ok``, else one round of ``correct`` on ``request``."""

    def once() -> tuple[Any, Any]:
        fixed = each(value({"correction": request}, type=Keyed[request_type]), correct, **inputs)
        return fixed.results, fixed.errors

    return when(
        check.ok == True,  # noqa: E712 - the kernel's condition, not Python's truth
        then=lambda: (value({}, type=Keyed[attempt_type]), value({}, type=Keyed[str])),
        otherwise=once,
    )
