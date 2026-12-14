"""Pure-async review/revision helpers for capability pack workflows."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import Any


async def revise_rounds(
    ctx: Any,
    *,
    max_rounds: int,
    key_prefix: str,
    initial_payload: Any,
    ask_fn: Callable[..., Any],
    recheck_fn: Callable[..., Any],
) -> list[Any]:
    """Drive up to *max_rounds* LLM revision passes, collecting each result.

    Parameters
    ----------
    ctx:
        A ``RunContext`` (or any object accepted by *ask_fn* / *recheck_fn*).
    max_rounds:
        Hard ceiling on revision iterations (including the first attempt).
    key_prefix:
        Prefix used to build durable-async checkpoint keys, e.g. ``"revise_summary"``.
    initial_payload:
        The artefact to revise (passed to *ask_fn* on round 0).
    ask_fn:
        ``async (ctx, key, payload) -> result`` — calls the LLM for one round.
    recheck_fn:
        ``async (ctx, key, result) -> (ok: bool, next_payload)`` — decides
        whether the result is acceptable.  If ``ok`` is ``True`` the loop
        stops early.  ``next_payload`` is passed as *payload* to the next
        ``ask_fn`` call when ``ok`` is ``False``.

    Returns
    -------
    list[Any]
        All results collected across rounds (length 1 … *max_rounds*).
    """
    results: list[Any] = []
    payload = initial_payload
    for round_index in range(max_rounds):
        key = f"{key_prefix}.r{round_index}"
        result = await ask_fn(ctx, key, payload)
        results.append(result)
        ok, next_payload = await recheck_fn(ctx, f"{key}.check", result)
        if ok:
            break
        payload = next_payload
    return results


def pack_batches(
    items: Sequence[Any],
    *,
    max_units: int,
    weight_fn: Callable[[Any], int] = lambda _: 1,
    max_items: int | None = None,
) -> list[list[Any]]:
    """Partition *items* into batches where each batch's total weight ≤ *max_units*.

    Items heavier than *max_units* are placed in their own single-item batch.
    If *max_items* is set, each batch is also limited to that many items.
    """
    batches: list[list[Any]] = []
    current: list[Any] = []
    current_weight = 0
    for item in items:
        w = weight_fn(item)
        if current and (current_weight + w > max_units or (max_items is not None and len(current) >= max_items)):
            batches.append(current)
            current = []
            current_weight = 0
        current.append(item)
        current_weight += w
    if current:
        batches.append(current)
    return batches


__all__ = ["pack_batches", "revise_rounds"]
