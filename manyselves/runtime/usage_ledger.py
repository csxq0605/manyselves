from __future__ import annotations

import json
import threading
from datetime import datetime
from enum import StrEnum
from pathlib import Path
from typing import Any

from .file_lock import lock_file, unlock_file


class RoundReason(StrEnum):
    direct_submit = "direct_submit"
    evidence_lookup = "evidence_lookup"
    long_output_continuation = "long_output_continuation"
    semantic_correction = "semantic_correction"
    provider_retry = "provider_retry"
    redundant_followup = "redundant_followup"
    tool_contract_error = "tool_contract_error"


_ROUND_REASON_VALUES = frozenset(r.value for r in RoundReason)
_ATTEMPT_KINDS = frozenset({"provider_request", "pre_send_rebuild", "pre_send_block"})
_PRE_SEND_KINDS = frozenset({"pre_send_rebuild", "pre_send_block"})
_CHAR_FIELDS = ("new_chars", "repeated_chars", "repeated_stable_chars", "repeated_dynamic_chars", "duplicate_tool_result_chars", "duplicate_completed_result_chars", "duplicate_evidence_chars")
_TOKEN_FIELDS = frozenset({"input_tokens", "cached_input_tokens", "cache_write_input_tokens", "uncached_input_tokens", "output_tokens", "total_tokens"})

_CHAR_ALIASES = {
    "new_chars": ("new_context_chars",),
    "repeated_chars": ("repeated_context_chars",),
    "repeated_stable_chars": ("stable_chars", "stable_context_chars"),
    "repeated_dynamic_chars": ("dynamic_chars", "dynamic_context_chars"),
    "duplicate_tool_result_chars": ("duplicate_tool_chars", "duplicate_tool_call_chars"),
    "duplicate_completed_result_chars": ("duplicate_completed_chars",),
    "duplicate_evidence_chars": ("duplicate_evidence_context_chars",),
}

_NEW_SCHEMA_MARKERS = frozenset({
    "round_reason", "reason_source", "logical_round_id", "parent_provider_call_id",
    "attempt_kind", "provider_request_sent", "context_manifest_version",
    "new_chars", "repeated_chars", "repeated_stable_chars", "repeated_dynamic_chars",
    "duplicate_tool_result_chars", "duplicate_completed_result_chars", "duplicate_evidence_chars",
    "pre_send_guard_status", "rebuild_count",
    "stable_chars", "dynamic_chars", "duplicate_tool_chars", "duplicate_tool_call_chars", "duplicate_completed_chars",
})


def _int(row: dict[str, Any], key: str) -> int:
    try:
        return int(row.get(key, 0) or 0)
    except (TypeError, ValueError):
        return 0


def _nonneg(row: dict[str, Any], key: str) -> int:
    return max(0, _int(row, key))


def _as_bool(v: Any) -> bool:
    if isinstance(v, bool):
        return v
    if isinstance(v, (int, float)):
        return bool(v)
    if isinstance(v, str):
        n = v.strip().casefold()
        return n in {"1", "true", "yes", "on"}
    return bool(v)


def _str_val(v: Any) -> str:
    return str(getattr(v, "value", v))


def _uncached_tokens(row: dict[str, Any]) -> int:
    if "uncached_input_tokens" in row:
        return _nonneg(row, "uncached_input_tokens")
    return max(0, _int(row, "input_tokens") - _int(row, "cached_input_tokens") - _int(row, "cache_write_input_tokens"))


def _is_legacy(row: dict[str, Any]) -> bool:
    return not any(k in row for k in _NEW_SCHEMA_MARKERS)


def _sent(row: dict[str, Any]) -> bool:
    if "provider_request_sent" not in row:
        return True
    return _as_bool(row.get("provider_request_sent"))


def _field_value(row: dict[str, Any], field: str) -> int:
    if field == "uncached_input_tokens":
        return _uncached_tokens(row)
    if field in row:
        return _nonneg(row, field)
    return next((_nonneg(row, alias) for alias in _CHAR_ALIASES.get(field, ()) if alias in row), 0)


class UsageLedger:
    _locks: dict[Path, threading.Lock] = {}
    _locks_guard = threading.Lock()

    def __init__(self, workspace: Path, run_id: str):
        safe_run = "".join(c if c.isalnum() or c in "-_." else "_" for c in run_id)
        self.path = Path(workspace).resolve() / ".manyselves" / "usage" / f"{safe_run}.jsonl"

    @classmethod
    def _lock_for(cls, path: Path) -> threading.Lock:
        with cls._locks_guard:
            return cls._locks.setdefault(path, threading.Lock())

    @staticmethod
    def _norm_reason(v: Any) -> str | None:
        if v is None:
            return None
        n = _str_val(v).strip()
        if not n:
            return None
        if n not in _ROUND_REASON_VALUES:
            raise ValueError("round_reason must be one of " + ", ".join(sorted(_ROUND_REASON_VALUES)))
        return n

    @staticmethod
    def _norm_kind(v: Any) -> str:
        n = _str_val(v).strip()
        if n not in _ATTEMPT_KINDS:
            raise ValueError("attempt_kind must be one of " + ", ".join(sorted(_ATTEMPT_KINDS)))
        return n

    def record_attempt(self, **record: Any) -> dict[str, Any]:
        row = {"timestamp": datetime.now().astimezone().isoformat(), **record}

        if "reason" in row:
            alias_reason = row.pop("reason")
            if "round_reason" in row and row.get("round_reason") not in {None, alias_reason}:
                raise ValueError("reason and round_reason disagree")
            row.setdefault("round_reason", alias_reason)

        raw_kind = row.get("attempt_kind")
        attempt_kind = self._norm_kind(raw_kind) if raw_kind is not None else None

        if "provider_request_sent" not in row:
            disp = _str_val(row.get("attempt_disposition", "")).strip().casefold()
            provider_request_sent = not (disp == "not_sent" or attempt_kind in _PRE_SEND_KINDS)
            row["provider_request_sent"] = provider_request_sent
        else:
            provider_request_sent = _as_bool(row.get("provider_request_sent"))

        if attempt_kind is None:
            attempt_kind = "provider_request" if provider_request_sent else ("pre_send_rebuild" if _nonneg(row, "rebuild_count") > 0 else "pre_send_block")
        row["attempt_kind"] = attempt_kind

        round_reason = self._norm_reason(row.get("round_reason"))
        row["round_reason"] = round_reason

        if round_reason == RoundReason.provider_retry.value and _int(row, "attempt") < 2:
            raise ValueError("round_reason=provider_retry requires attempt >= 2")

        if row.get("reason_source") is None:
            row["reason_source"] = "explicit" if round_reason is not None else "unclassified"
        else:
            row["reason_source"] = _str_val(row["reason_source"])

        row.setdefault("logical_round_id", None)
        row.setdefault("parent_provider_call_id", None)
        row.setdefault("context_manifest_version", None)
        for field in _CHAR_FIELDS:
            if field not in row:
                row[field] = next((_nonneg(row, alias) for alias in _CHAR_ALIASES.get(field, ()) if alias in row), 0)
            else:
                row[field] = _nonneg(row, field)
        row.setdefault("pre_send_guard_status", None)
        row["rebuild_count"] = _nonneg(row, "rebuild_count")

        row.setdefault("uncached_input_tokens", _uncached_tokens(row))
        self.path.parent.mkdir(parents=True, exist_ok=True)
        line = json.dumps(row, ensure_ascii=False, default=str) + "\n"
        lock_path = self.path.with_suffix(self.path.suffix + ".lock")
        with self._lock_for(self.path):
            with lock_path.open("a+", encoding="utf-8") as process_lock:
                lock_file(process_lock)
                try:
                    with self.path.open("a", encoding="utf-8") as handle:
                        handle.write(line)
                        handle.flush()
                finally:
                    unlock_file(process_lock)
        return row

    def rows(self) -> list[dict[str, Any]]:
        if not self.path.exists():
            return []
        lock_path = self.path.with_suffix(self.path.suffix + ".lock")
        with self._lock_for(self.path):
            with lock_path.open("a+", encoding="utf-8") as process_lock:
                lock_file(process_lock, exclusive=False)
                try:
                    rows = []
                    for line in self.path.read_text(encoding="utf-8").splitlines():
                        if not line.strip():
                            continue
                        row = json.loads(line)
                        if not isinstance(row, dict):
                            raise ValueError("usage ledger rows must be JSON objects")
                        if _is_legacy(row):
                            row = {"reason_source": "legacy_unclassified", **row}
                        rows.append(row)
                    return rows
                finally:
                    unlock_file(process_lock)

    @staticmethod
    def _group_name(row: dict[str, Any], group_by: str) -> str:
        value = row.get(group_by)
        if group_by == "round_reason":
            if value is not None and str(value).strip():
                return _str_val(value)
            return "legacy_unclassified" if row.get("reason_source") == "legacy_unclassified" else "unclassified"
        if group_by == "attempt_kind" and (value is None or not str(value).strip()):
            return "legacy_unclassified" if row.get("reason_source") == "legacy_unclassified" else "unknown"
        return str(value or "unknown")

    def summarize(self, *, group_by: str = "stage") -> dict[str, Any]:
        if group_by not in {"stage", "task_id", "agent_id", "model", "phase", "round_reason", "attempt_kind"}:
            raise ValueError("group_by must be one of stage, task_id, agent_id, model, phase, round_reason, or attempt_kind")
        rows = self.rows()
        fields = ("input_tokens", "cached_input_tokens", "cache_write_input_tokens", "uncached_input_tokens", "output_tokens", "total_tokens", "request_chars", "message_chars", "tool_schema_chars", "duration_ms", "queue_wait_ms", "context_build_ms", "serialization_ms", "ttft_ms", "provider_active_ms", "tool_time_ms", "response_tool_call_count", *_CHAR_FIELDS)

        def empty_bucket():
            return {"provider_attempts": 0, "successful_attempts": 0, "failed_attempts": 0, "duplicate_request_attempts": 0, "repeated_request_chars": 0, "repeated_message_chars": 0, "repeated_tool_schema_chars": 0, **{f: 0 for f in fields}}

        totals = empty_bucket()
        groups = {}
        counts = {"request": {}, "message": {}, "tool": {}}
        repeated = {"request": 0, "message": 0, "tool": 0}

        for row in rows:
            group_name = self._group_name(row, group_by)
            bucket = groups.setdefault(group_name, empty_bucket())
            sent = _sent(row)

            for target in (totals, bucket):
                if sent:
                    target["provider_attempts"] += 1
                    if str(row.get("status") or "").casefold() == "success":
                        target["successful_attempts"] += 1
                    else:
                        target["failed_attempts"] += 1
                for field in fields:
                    if field in _TOKEN_FIELDS and not sent:
                        continue
                    target[field] += _field_value(row, field)

            if sent:
                for key_name, fp_name, char_field, rep_field in [
                    ("request", "request_fingerprint", ("message_chars", "tool_schema_chars"), "repeated_request_chars"),
                    ("message", "message_fingerprint", ("message_chars",), "repeated_message_chars"),
                    ("tool", "tool_schema_fingerprint", ("tool_schema_chars",), "repeated_tool_schema_chars"),
                ]:
                    fp = str(row.get(fp_name) or "")
                    if fp:
                        counts[key_name][fp] = counts[key_name].get(fp, 0) + 1
                        if counts[key_name][fp] > 1:
                            chars = sum(_int(row, f) for f in char_field)
                            chars = max(0, chars)
                            repeated[key_name] += chars
                            bucket[rep_field] += chars
                            if key_name == "request":
                                bucket["duplicate_request_attempts"] += 1

        totals.update({
            "duplicate_request_attempts": sum(max(0, c - 1) for c in counts["request"].values()),
            "repeated_request_chars": repeated["request"],
            "repeated_message_chars": repeated["message"],
            "repeated_tool_schema_chars": repeated["tool"],
            "pricing_status": "unconfigured",
            "pricing_table_version": None,
            "pricing_currency": None,
            "estimated_cost": None,
        })
        return {"group_by": group_by, "totals": totals, "groups": dict(sorted(groups.items()))}
