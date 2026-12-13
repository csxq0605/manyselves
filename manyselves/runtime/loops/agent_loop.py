from __future__ import annotations

import asyncio
import contextlib
import copy
import functools
import hashlib
import inspect
import json
import random
import re
import time
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any, AsyncIterator, Awaitable, Callable, Mapping, Sequence

from loguru import logger

from ...config.schema import AgentDefaults
from ...interfaces.types import (
    AgentId,
    AgentResponse,
    AgentStatus,
    AgentType,
    ApiDebugMessage,
    Error,
    Message,
    QueueUpdateMessage,
    ReportMessage,
    StatusChange,
    SystemNotice,
    TaskStatus,
    TaskUpdateMessage,
    ToolCallMessage,
    UserMessage,
    agent_is_working,
    normalize_agent_id,
)
from ...interfaces.types import ToolResult as ToolResultMsg
from ...utils.agent_labels import get_agent_badge
from ..artifacts.gateway import ArtifactGateway, ArtifactGrant
from ..prefix_lead import notify_first_response
from ..prompts import PromptLoader
from ..provider_agent_session import agent_session_handoff_path
from ..providers.base import (
    LLMProvider,
    LLMToolCall,
    ProviderRequestDisposition,
    image_inputs,
    provider_request_disposition,
)
from ..providers.base import Message as LLMMessage
from ..runtime_errors import RuntimeErrorPolicy, classify_runtime_error, runtime_error_details
from ..tools.manifest_tool import ManifestManager, ManifestTool
from ..tools.outcomes import ToolOutcome, canonical_terminal_message, normalize_tool_outcome
from ..tools.registry import ToolRegistry
from ..usage_ledger import UsageLedger
from .bus import MessageBus

if TYPE_CHECKING:
    from .manager import LoopManager


@functools.lru_cache(maxsize=128)
def _accepts_kwarg(fn: Any, name: str) -> bool:
    try:
        return name in inspect.signature(fn).parameters
    except (TypeError, ValueError):
        return False


def _compact_dumps(value: Any, *, sort_keys: bool = True) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=sort_keys, separators=(",", ":"), default=str)


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _safe_id_part(value: Any) -> str:
    return "".join(c if c.isalnum() or c in "-_." else "_" for c in str(value))


# Character-class token heuristic (calibrated against MiMo/Qwen3/DeepSeek BPE).
_TOKENS_PER_NON_ASCII_CHAR = 0.72
_TOKENS_PER_ASCII_DIGIT = 1.0
_TOKENS_PER_ASCII_LETTER = 0.22
_TOKENS_PER_ASCII_OTHER = 0.5
_ASCII_DIGITS = b"0123456789"
_ASCII_LETTERS = b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"
_TOKENS_PER_WHITESPACE_RUN = 1.0
_WHITESPACE_RUN = re.compile(r"[ \t\r\n]{2,}")
_SAFETY_BUFFER = 1024
IMAGE_TOKEN_ESTIMATE = 1600
_RESULT_PART_TOOLS = frozenset({"write_result_part", "write_result_parts"})
_RESULT_PART_COMPACTION_THRESHOLD = 256
_PERSISTED_RESULT_PART_MARKER = re.compile(r"^<persisted_result_part(?: [^>]*)?>$")
_HANDOFF_SUMMARY_MARKER = "<context_handoff_summary>"
_HANDOFF_SUMMARY_END = "</context_handoff_summary>"
_MUTABLE_STATE_PREFIXES = ("<current_task_state>", "<runtime_task_state>")
_MANDATORY_CONTEXT_MARKERS = ("<typed_task_state>", "<current_task_state>", "<runtime_task_state>", "<task_state_capsule>", "<bounded_context>", "<context_budget>")
_MAX_CACHE_BREAKPOINTS = 4
_REFERENCE_KEYS = frozenset({
    "ref", "refs", "reference", "references", "artifact_ref", "artifact_refs", "evidence_id", "evidence_ids",
    "evidence_ref", "evidence_refs", "result_ref", "full_result_ref", "readable_refs", "result_refs",
    "subject_ref", "input_ref", "input_refs", "prior_result_ref", "context_summary_ref", "context_summary_refs",
    "path", "paths",
})
_TOOL_STATE_KEYS = (
    "status", "accepted", "complete", "next_action", "part_id", "ready_part_ids", "missing_part_ids",
    "rewrite_part_ids", "result_path", "ref", "full_result_ref", "offset", "next_offset", "total",
    "total_matches", "returned", "has_more", "query_context",
)
_USAGE_CHAR_METRICS = (
    "new_chars", "repeated_chars", "repeated_stable_chars", "repeated_dynamic_chars",
    "duplicate_tool_result_chars", "duplicate_completed_result_chars", "duplicate_evidence_chars",
)
_REBASE_METRICS = ("new_chars", "repeated_chars", "stable_chars", "dynamic_chars", "repeated_stable_chars", "repeated_dynamic_chars", "duplicate_tool_result_chars", "duplicate_completed_result_chars", "duplicate_evidence_chars")
_DEFAULT_REMAINING_WORK = "Continue the active task from the latest retained protocol unit."

AGENT_TURN_CONTINUATION_REQUIRED = "AGENT_TURN_CONTINUATION_REQUIRED"
AGENT_MAX_TOKENS_CONTINUATION_REQUIRED = "AGENT_MAX_TOKENS_CONTINUATION_REQUIRED"
CONTEXT_BUDGET_EXHAUSTED = "context_budget_exhausted"


@dataclass
class _LoopLLMResponse:
    content: str
    tool_calls: list
    thinking: str | None = None
    usage: dict[str, int] | None = None
    stop_reason: str | None = None
    streamed: bool = False
    request_metrics: dict[str, Any] | None = None
    ttft_ms: int | None = None
    provider_active_ms: int | None = None


@dataclass
class _ProgressMonitor:
    replan_after: int = 1
    _last_fingerprint: str | None = None
    _stagnant_rounds: int = 0

    def observe(self, results: list[str]) -> str | None:
        normalized = sorted(str(r).strip() for r in results if str(r).strip())
        fingerprint = _sha256_text(json.dumps(normalized, ensure_ascii=False))
        if fingerprint != self._last_fingerprint:
            self._last_fingerprint, self._stagnant_rounds = fingerprint, 0
            return None
        self._stagnant_rounds += 1
        if self._stagnant_rounds >= self.replan_after:
            self._stagnant_rounds = 0
            return "replan"
        return None


def _result_part_items(tool_call: LLMToolCall) -> list[Any]:
    if tool_call.name not in _RESULT_PART_TOOLS:
        return []
    args = tool_call.arguments or {}
    items = [args] if tool_call.name == "write_result_part" else args.get("parts", args.get("items", []))
    return items if isinstance(items, list) else []


def _remember_persisted_result_part_content(tool_call: LLMToolCall, contents: dict[str, str]) -> None:
    for item in _result_part_items(tool_call):
        content = item.get("content") if isinstance(item, dict) else None
        if isinstance(content, str) and len(content) >= _RESULT_PART_COMPACTION_THRESHOLD:
            contents[_sha256_text(content)] = content


def _rehydrate_persisted_result_part_call(tool_call: LLMToolCall, contents: dict[str, str], workspace: Path | None = None, run_id: str | None = None, task_id: str | None = None) -> LLMToolCall:
    def marker_field(marker: str, name: str) -> str | None:
        match = re.search(rf"(?:^| ){re.escape(name)}=([^ >]+)(?: |>)", marker)
        return match.group(1) if match is not None else None

    def load_marker_artifact(marker: str, expected_part_id: str | None) -> str | None:
        artifact_ref = marker_field(marker, "artifact_ref") if workspace is not None else None
        if not artifact_ref or Path(artifact_ref).is_absolute():
            return None
        root = workspace.resolve()  # type: ignore[union-attr]
        target = (root / artifact_ref).resolve()
        if not target.is_relative_to(root) or not target.is_file():
            return None
        parts = target.relative_to(root).parts
        if len(parts) < 5 or parts[:2] != ("Work", "runs") or "drafts" not in parts or target.suffix.casefold() != ".md":
            return None
        if run_id is not None and task_id is not None:
            expected_root = (root / "Work" / "runs" / run_id / "drafts" / task_id).resolve()
            if not expected_root.is_relative_to(root) or not target.is_relative_to(expected_root):
                return None
        marker_part_id = marker_field(marker, "part_id")
        if expected_part_id is not None and marker_part_id is not None and marker_part_id != expected_part_id:
            return None
        part_id = expected_part_id or marker_part_id
        if part_id is not None and target.name != f"{part_id}.md":
            return None
        try:
            content = target.read_text(encoding="utf-8")
        except (OSError, UnicodeError):
            return None
        return None if "<persisted_result_part" in content.casefold() else content

    def restore(value: Any) -> Any:
        if isinstance(value, list):
            return [restore(item) for item in value]
        if isinstance(value, dict):
            return {k: restore(v) for k, v in value.items()}
        if not isinstance(value, str) or _PERSISTED_RESULT_PART_MARKER.fullmatch(value.strip()) is None:
            return value
        digest, characters = marker_field(value, "sha256"), marker_field(value, "characters")
        if not digest or not re.fullmatch(r"[0-9a-f]{64}", digest) or not characters or not re.fullmatch(r"[1-9][0-9]*", characters):
            return value
        expected_len = int(characters)
        content = contents.get(digest)
        if content is None:
            artifact = load_marker_artifact(value, marker_field(value, "part_id"))
            if artifact is not None and len(artifact) == expected_len and _sha256_text(artifact) == digest:
                contents[digest] = content = artifact
        if content is None or len(content) != expected_len or _sha256_text(content) != digest:
            return value
        return content

    return LLMToolCall(id=tool_call.id, name=tool_call.name, arguments=restore(dict(tool_call.arguments or {})))


def _unresolved_persisted_result_part_ids(tool_call: LLMToolCall) -> list[str]:
    affected = [
        str(item.get("part_id") or "").strip() or "<unknown>"
        for item in _result_part_items(tool_call)
        if isinstance(item, dict) and isinstance(item.get("content"), str) and "<persisted_result_part" in item["content"].casefold()
    ]
    return list(dict.fromkeys(affected))


def _redact_unresolved_persisted_result_part_call(tool_call: LLMToolCall) -> LLMToolCall:
    rejected = "[Rejected internal history marker. Regenerate complete reader-visible prose before retrying this part.]"

    def redact_dict(item: Any) -> Any:
        if not isinstance(item, dict):
            return item
        copy_item = dict(item)
        if isinstance(copy_item.get("content"), str) and "<persisted_result_part" in copy_item["content"].casefold():
            copy_item["content"] = rejected
        return copy_item

    args = dict(tool_call.arguments or {})
    if tool_call.name == "write_result_part":
        args = redact_dict(args)
    elif tool_call.name == "write_result_parts":
        key = "parts" if isinstance(args.get("parts"), list) else "items"
        if isinstance(args.get(key), list):
            args[key] = [redact_dict(item) for item in args[key]]
    return LLMToolCall(id=tool_call.id, name=tool_call.name, arguments=args)


class _PersistedResultPartCorrectionError(RuntimeError):
    def __init__(self, tool_call: LLMToolCall, affected_part_ids: list[str]):
        self.tool_call = tool_call
        self.payload = {
            "status": "correction_required", "accepted": False,
            "problem": "One or more result parts supplied an internal history placeholder instead of complete reader-visible prose.",
            "affected_part_ids": affected_part_ids,
            "next_action": "list_result_parts_then_write_missing_or_rewrite_parts_once",
            "do_not_repeat_same_shape": True,
            "repair_instruction": (
                "Call list_result_parts once. Leave every ready part unchanged. For each missing or assigned rewrite part, "
                "call write_result_part with the complete intended reader-visible prose and evidence_ids. Never copy, "
                "construct, or submit an internal history placeholder or any digest from prior messages."
            ),
        }
        super().__init__(self.payload["problem"])


class _ToolInputCorrectionError(RuntimeError):
    def __init__(self, tool_call: LLMToolCall, *, required_argument_names: list[str], missing_argument_names: list[str]):
        self.tool_call = tool_call
        self.payload = {
            "status": "correction_required", "accepted": False, "tool_name": tool_call.name,
            "problem": f"Tool input is incomplete: missing required arguments {missing_argument_names}.",
            "required_argument_names": required_argument_names, "missing_argument_names": missing_argument_names,
            "received_argument_names": sorted((tool_call.arguments or {}).keys()),
            "next_action": f"call_{tool_call.name}_once_with_complete_arguments", "do_not_repeat_same_shape": True,
            "repair_instruction": (
                f"Call {tool_call.name} once with one native argument object containing every required field: "
                f"{required_argument_names}. Preserve already-valid values, fill only the missing fields, and do not "
                "retry the same incomplete argument shape. For durable report prose, call list_result_parts first and "
                "leave every ready part unchanged."
            ),
        }
        super().__init__(self.payload["problem"])


class _ProviderAttemptError(RuntimeError):
    def __init__(self, original: BaseException, *, partial_output: bool):
        super().__init__(str(original))
        self.original, self.partial_output = original, partial_output
        self.attempt_disposition = ProviderRequestDisposition.ACCEPTED_OR_UNKNOWN if partial_output else provider_request_disposition(original)


class _ProviderRequestError(RuntimeError):
    def __init__(self, original: BaseException, policy: RuntimeErrorPolicy, *, attempts: int, partial_output: bool, ambiguous: bool, attempt_disposition: ProviderRequestDisposition):
        self.original, self.policy, self.attempts = original, policy, attempts
        self.had_partial_output = self.partial_output = partial_output
        self.ambiguous, self.attempt_disposition = ambiguous, attempt_disposition.value
        retry_text = f"，已自动重试{attempts - 1}次仍失败" if attempts > 1 else ""
        partial_text = "；已丢弃未完成的流式响应" if partial_output else ""
        ambiguous_text = "；服务端接收状态未确认" if ambiguous and not partial_output else ""
        super().__init__(f"{policy.title}{retry_text}{partial_text}{ambiguous_text}：{original}")


def _estimate_text_tokens(text: str) -> int:
    if not text:
        return 0
    ascii_bytes = text.encode("ascii", "ignore")
    non_ascii = len(text) - len(ascii_bytes)
    digits = len(ascii_bytes) - len(ascii_bytes.translate(None, _ASCII_DIGITS))
    letters = len(ascii_bytes) - len(ascii_bytes.translate(None, _ASCII_LETTERS))
    runs = _WHITESPACE_RUN.findall(text)
    other = len(ascii_bytes) - digits - letters - sum(len(run) for run in runs)
    return int(non_ascii * _TOKENS_PER_NON_ASCII_CHAR + digits * _TOKENS_PER_ASCII_DIGIT + letters * _TOKENS_PER_ASCII_LETTER + other * _TOKENS_PER_ASCII_OTHER + len(runs) * _TOKENS_PER_WHITESPACE_RUN)


def _estimate_tokens(messages: list[LLMMessage], *, include_thinking: bool = False) -> int:
    total = 0
    for m in messages:
        total += 4 + (_estimate_text_tokens(str(m.content)) if m.content else 0) + IMAGE_TOKEN_ESTIMATE * len(getattr(m, "images", ()) or ())
        for tc in getattr(m, "tool_calls", None) or ():
            total += 20 + (_estimate_text_tokens(str(tc.arguments)) if getattr(tc, "arguments", None) else 0)
        if include_thinking and getattr(m, "thinking", None):
            total += _estimate_text_tokens(m.thinking)
    return total


def _estimate_tool_definition_tokens(tool_definitions: Sequence[Mapping[str, Any]] | None) -> int:
    if not tool_definitions:
        return 0
    return _estimate_text_tokens(_compact_dumps(list(tool_definitions))) + 10 * len(tool_definitions)


def _sanitize_provider_visible_text(value: str) -> str:
    sanitized = re.sub(r"<persisted_result_part(?: [^>]*)?>", "[retired internal history token omitted]", value, flags=re.IGNORECASE)
    return re.sub(r"persisted_result_part", "retired_internal_history_token", sanitized, flags=re.IGNORECASE)


def _sanitize_provider_visible_value(value: Any) -> Any:
    if isinstance(value, str):
        return _sanitize_provider_visible_text(value)
    if isinstance(value, dict):
        return {_sanitize_provider_visible_text(str(k)): _sanitize_provider_visible_value(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_sanitize_provider_visible_value(v) for v in value]
    if isinstance(value, tuple):
        return tuple(_sanitize_provider_visible_value(v) for v in value)
    return value


def _tool_correction_payload(message: LLMMessage) -> dict[str, Any] | None:
    if not message.is_tool_result or not message.content:
        return None
    payload = _json_object(message.content)
    if not isinstance(payload, dict):
        return None
    status = str(payload.get("status") or "").strip().casefold()
    if status not in {"correction_required", "failed"} or payload.get("accepted") is not False:
        return None
    if status == "failed" and not isinstance(payload.get("validation_errors"), list):
        return None
    return payload


def _provider_working_messages(messages: list[LLMMessage]) -> list[LLMMessage]:
    working: list[LLMMessage] = []
    index = 0
    while index < len(messages):
        message = messages[index]
        if message.role != "assistant" or not message.tool_calls:
            working.append(message)
            index += 1
            continue
        result_index = index + 1
        while result_index < len(messages) and messages[result_index].is_tool_result:
            result_index += 1
        tool_results = messages[index + 1 : result_index]
        results_by_id = {r.tool_call_id: r for r in tool_results if r.tool_call_id is not None}
        rejected = {c.id: corr for c in message.tool_calls if (r := results_by_id.get(c.id)) is not None and (corr := _tool_correction_payload(r)) is not None}
        if not rejected:
            working.append(message)
            working.extend(tool_results)
            index = result_index
            continue
        retained_calls = [c for c in message.tool_calls if c.id not in rejected]
        if message.content or retained_calls:
            working.append(LLMMessage(role="assistant", content=message.content, tool_calls=retained_calls or None, thinking=message.thinking, cache_control=message.cache_control))
        working.extend(r for r in tool_results if r.tool_call_id not in rejected)
        later_boundary = any(m.role == "user" and ("<task_context>" in str(m.content or "") or "<task_boundary>" in str(m.content or "")) for m in messages[result_index:])
        for call in message.tool_calls:
            if call.id not in rejected:
                continue
            if str(rejected[call.id].get("status") or "").casefold() == "failed" or later_boundary:
                correction_text = (
                    "This earlier rejected call and its invalid arguments were removed from Provider working history. "
                    "Keep any useful analysis, but rebuild the tool arguments only from the current task schema and "
                    "current valid example. Do not copy the earlier argument shape or its stale correction example."
                )
            else:
                correction_text = f"The rejected tool call was removed from working history so its invalid arguments are not an example to copy. Rebuild the call from the current tool schema and apply this feedback:\n{results_by_id[call.id].content}"
            working.append(LLMMessage(role="user", content=f'<tool_input_correction tool_name="{call.name}">\n{correction_text}\n</tool_input_correction>'))
        index = result_index
    return working


def _sanitize_provider_messages(messages: list[LLMMessage]) -> list[LLMMessage]:
    return [
        replace(
            m,
            content=_sanitize_provider_visible_text(m.content or ""),
            tool_calls=[LLMToolCall(id=_sanitize_provider_visible_text(c.id), name=_sanitize_provider_visible_text(c.name), arguments=_sanitize_provider_visible_value(c.arguments)) for c in m.tool_calls] if m.tool_calls is not None else None,
            tool_call_id=_sanitize_provider_visible_text(m.tool_call_id) if m.tool_call_id is not None else None,
            thinking=_sanitize_provider_visible_text(m.thinking) if m.thinking is not None else None,
        )
        for m in messages
    ]


def _estimate_response_tokens(response: Any) -> int:
    content = str(getattr(response, "content", "") or "")
    thinking = str(getattr(response, "thinking", "") or "")
    tool_calls = [{"id": getattr(c, "id", None), "name": getattr(c, "name", None), "arguments": getattr(c, "arguments", None)} for c in (getattr(response, "tool_calls", None) or ())]
    return _estimate_text_tokens(content + thinking + (_compact_dumps(tool_calls) if tool_calls else ""))


@dataclass(frozen=True)
class _TypedContextTrimResult:
    messages: list[LLMMessage]
    exhausted: bool = False
    reason: str | None = None


def _with_rolling_cache_breakpoint(messages: list[LLMMessage]) -> list[LLMMessage]:
    index = len(messages) - 1
    while index > 0 and str(messages[index].content or "").startswith(_MUTABLE_STATE_PREFIXES):
        index -= 1
    if index <= 0 or messages[index].cache_control or sum(1 for m in messages if m.cache_control) >= _MAX_CACHE_BREAKPOINTS:
        return messages
    marked = list(messages)
    marked[index] = replace(messages[index], cache_control=True)
    return marked


def _select_recent_units(units: list[list[LLMMessage]], selected: set[int], used: int, budget: int, *, include_thinking: bool) -> list[LLMMessage]:
    for index in reversed(range(len(units))):
        if index in selected:
            continue
        unit_tokens = _estimate_tokens(units[index], include_thinking=include_thinking)
        if used + unit_tokens <= budget:
            selected.add(index)
            used += unit_tokens
    return [item for index, unit in enumerate(units) if index in selected for item in unit]


def _trim_typed_context_to_budget(messages: list[LLMMessage], *, context_window: int = 128000, max_output: int = 4096, tool_tokens: int = 0, include_thinking: bool = False) -> _TypedContextTrimResult:
    if not messages:
        return _TypedContextTrimResult(messages=[])
    budget = max(0, int(context_window) - int(max_output) - int(tool_tokens) - _SAFETY_BUFFER)
    if _estimate_tokens(messages, include_thinking=include_thinking) <= budget:
        return _TypedContextTrimResult(messages=messages)
    system, rest = messages[0], messages[1:]
    units = _atomic_history_units(rest)
    if not units:
        exhausted = _estimate_tokens([system], include_thinking=include_thinking) > budget
        return _TypedContextTrimResult(messages=[system], exhausted=exhausted, reason=CONTEXT_BUDGET_EXHAUSTED if exhausted else None)
    mandatory_indices: set[int] = {len(units) - 1}
    for index, unit in enumerate(units):
        if any(any(marker in str(getattr(m, "content", "") or "") for marker in _MANDATORY_CONTEXT_MARKERS) or (m is rest[-1] and m.role == "user" and not m.is_tool_result) for m in unit):
            mandatory_indices.add(index)
    for index in reversed(range(len(units))):
        if not all(str(m.content or "").startswith(_MUTABLE_STATE_PREFIXES) for m in units[index]):
            mandatory_indices.add(index)
            break
    mandatory = [system, *(item for index in sorted(mandatory_indices) for item in units[index])]
    mandatory_tokens = _estimate_tokens(mandatory, include_thinking=include_thinking)
    if mandatory_tokens > budget:
        return _TypedContextTrimResult(messages=mandatory, exhausted=True, reason=CONTEXT_BUDGET_EXHAUSTED)
    selected = _select_recent_units(units, set(mandatory_indices), mandatory_tokens, budget, include_thinking=include_thinking)
    return _TypedContextTrimResult(messages=[system, *selected])


def _compact_messages_for_working_memory(
    messages: list[LLMMessage], *, target_tokens: int = 36000, task_context: Mapping[str, Any] | None = None, handoff_payload: Mapping[str, Any] | None = None, include_thinking: bool = False
) -> list[LLMMessage]:
    if not messages or (handoff_payload is None and _estimate_tokens(messages, include_thinking=include_thinking) <= target_tokens):
        return messages
    system_msg = messages[0]
    history = [m for m in messages[1:] if not _is_handoff_summary(m)]
    summary_payload = dict(handoff_payload) if handoff_payload is not None else _build_handoff_summary(messages[1:], task_context=task_context)
    handoff = LLMMessage(role="user", content=_render_handoff_summary(summary_payload))
    recent_budget = max(0, int(target_tokens) - _estimate_tokens([system_msg, handoff], include_thinking=include_thinking))
    units = _atomic_history_units(history)
    selected: set[int] = set()
    kept_tokens = 0
    if units:
        selected.add(len(units) - 1)
        kept_tokens = _estimate_tokens(units[-1], include_thinking=include_thinking)
    latest_user = next((i for i in reversed(range(len(units))) if any(m.role == "user" and not m.is_tool_result for m in units[i])), None)
    if latest_user is not None and latest_user not in selected:
        user_tokens = _estimate_tokens(units[latest_user], include_thinking=include_thinking)
        if kept_tokens + user_tokens <= recent_budget:
            selected.add(latest_user)
            kept_tokens += user_tokens
    kept = _select_recent_units(units, selected, kept_tokens, recent_budget, include_thinking=include_thinking)
    result = [system_msg, handoff, *kept]
    logger.info("Working memory compacted: {} -> {} messages; handoff_sequence={}", len(messages), len(result), summary_payload.get("sequence", 1))
    return result


def _is_handoff_summary(message: LLMMessage) -> bool:
    return _HANDOFF_SUMMARY_MARKER in str(message.content or "")


def _atomic_history_units(history: list[LLMMessage]) -> list[list[LLMMessage]]:
    units: list[list[LLMMessage]] = []
    index = 0
    while index < len(history):
        message = history[index]
        calls = list(getattr(message, "tool_calls", None) or ())
        if message.role != "assistant" or not calls:
            if message.role != "tool" and not getattr(message, "is_tool_result", False):
                units.append([message])
            index += 1
            continue
        call_ids = [str(getattr(c, "id", "") or "") for c in calls]
        expected_ids = set(call_ids)
        calls_valid = all(call_ids) and len(expected_ids) == len(calls)
        unit, seen_ids, scan = [message], set(), index + 1
        while scan < len(history):
            candidate = history[scan]
            if not (candidate.role == "tool" or getattr(candidate, "is_tool_result", False)):
                break
            result_id = str(getattr(candidate, "tool_call_id", "") or "")
            if not result_id or result_id not in expected_ids or result_id in seen_ids:
                break
            unit.append(candidate)
            seen_ids.add(result_id)
            scan += 1
        if calls_valid and expected_ids.issubset(seen_ids):
            units.append(unit)
        index = scan
    return units


def _json_object(content: Any) -> Mapping[str, Any] | None:
    try:
        payload = json.loads(str(content or ""))
    except (TypeError, ValueError, json.JSONDecodeError):
        return None
    return payload if isinstance(payload, Mapping) else None


def _bounded_text(value: Any, *, limit: int = 1200) -> str:
    text = " ".join(str(value or "").split())
    if len(text) <= limit:
        return text
    head = max(1, limit // 2)
    tail = max(1, limit - head - 32)
    return f"{text[:head]} … {text[-tail:]}"


def _structured_reference_values(value: Any, *, parent_key: str = "") -> list[str]:
    values: list[str] = []
    if isinstance(value, Mapping):
        for raw_key, child in value.items():
            child_key = str(raw_key)
            if child_key.casefold() in _REFERENCE_KEYS:
                values.extend(_flatten_reference_values(child))
            elif isinstance(child, (Mapping, list, tuple)):
                values.extend(_structured_reference_values(child, parent_key=child_key))
    elif isinstance(value, (list, tuple)):
        is_ref_key = str(parent_key or "").casefold() in _REFERENCE_KEYS
        for child in value:
            values.extend(_flatten_reference_values(child) if is_ref_key else _structured_reference_values(child))
    return values


def _flatten_reference_values(value: Any) -> list[str]:
    if isinstance(value, str):
        return [value] if value.strip() else []
    if isinstance(value, (list, tuple)):
        return [item for child in value for item in _flatten_reference_values(child)]
    return []


def _build_handoff_summary(history: Sequence[LLMMessage], *, task_context: Mapping[str, Any] | None = None) -> dict[str, Any]:
    progress: list[str] = []
    decisions: list[str] = []
    constraints: list[str] = []
    remaining: list[str] = []
    references: list[str] = []
    tool_state: list[dict[str, Any]] = []
    active_task: dict[str, Any] = {}

    def append_unique(target: list[str], value: Any, *, limit: int | None = 12) -> None:
        rendered = _bounded_text(value)
        if rendered and rendered not in target:
            target.append(rendered)
            if limit is not None:
                del target[:-limit]

    current_task_id = str((task_context or {}).get("task_id") or "")
    for message in history:
        content = str(message.content or "")
        if content.startswith(_HANDOFF_SUMMARY_MARKER) and content.endswith(_HANDOFF_SUMMARY_END):
            previous = _json_object(content[len(_HANDOFF_SUMMARY_MARKER) : -len(_HANDOFF_SUMMARY_END)])
            if previous is None:
                continue
            prev_task = previous.get("active_task")
            prev_task_id = str(prev_task.get("task_id") or "") if isinstance(prev_task, Mapping) else ""
            other_task = bool(current_task_id and prev_task_id and prev_task_id != current_task_id)
            for key, target in (("progress", progress), ("decisions", decisions), ("constraints", constraints), ("remaining_work", remaining)):
                if key == "constraints" and other_task:
                    continue
                for item in previous.get(key) or ():
                    append_unique(target, item, limit=None if key == "constraints" else 12)
            references.extend(_flatten_reference_values(previous.get("critical_refs")))
            tool_state.extend(dict(item) for item in previous.get("tool_state", ()) if isinstance(item, Mapping))
            if isinstance(prev_task, Mapping):
                active_task = dict(prev_task)
            continue
        if message.role == "user" and not message.is_tool_result:
            if (structured := _json_object(content)) is not None:
                references.extend(_structured_reference_values(structured))
            stripped = content.lstrip()
            if stripped.startswith(("<task_context", "<task_boundary")):
                for field in ("task_id", "revision", "objective"):
                    open_tag, close_tag = f"<{field}>", f"</{field}>"
                    if open_tag in content and close_tag in content:
                        active_task[field] = _bounded_text(content.split(open_tag, 1)[1].split(close_tag, 1)[0], limit=400)
                for marker in ("<constraint>", "<allowed_output>", "<next_action>"):
                    if marker in content:
                        append_unique(constraints if marker == "<constraint>" else remaining, content.split(marker, 1)[1].split(marker.replace("<", "</", 1), 1)[0])
                append_unique(progress, active_task.get("objective") or content, limit=8)
            elif stripped.startswith(("<semantic_turn", "<submission_correction", "<same_identity_continuation")):
                append_unique(remaining, content, limit=8)
            else:
                append_unique(progress, content, limit=8)
        elif message.role == "assistant" and content and not message.tool_calls:
            append_unique(progress, content, limit=12)
        for call in message.tool_calls or ():
            references.extend(_structured_reference_values(dict(getattr(call, "arguments", {}) or {})))
            tool_state.append({"tool": str(getattr(call, "name", "") or ""), "status": "requested"})
        if message.is_tool_result or message.role == "tool":
            payload = _json_object(message.content)
            if payload is not None:
                references.extend(_structured_reference_values(payload))
                state = {k: payload[k] for k in _TOOL_STATE_KEYS if k in payload}
                if state:
                    state["tool_call_id"] = str(message.tool_call_id or "")
                    tool_state.append(state)
                    status = payload.get("status")
                    if status in {"failed", "blocked", "correction_required"}:
                        append_unique(remaining, payload.get("next_action") or status)
                    elif payload.get("accepted") is True or status in {"completed", "ok"}:
                        append_unique(decisions, payload.get("next_action") or status)
            else:
                append_unique(progress, message.content, limit=8)

    if task_context:
        active_task = {k: task_context[k] for k in ("task_id", "run_id", "revision", "objective", "input_contract", "output_contract", "input_refs", "readable_refs") if k in task_context}
        declared = list(dict.fromkeys(v for v in (_bounded_text(item) for item in task_context.get("constraints") or ()) if v))
        constraints = [item for item in constraints if item not in declared][-12:] + declared
        task_refs = _structured_reference_values(active_task)
        references = [item for item in references if item not in task_refs] + task_refs
    references = list(dict.fromkeys(item for item in references if item))[-64:]
    return {
        "version": 1, "active_task": active_task, "progress": progress[-12:], "decisions": decisions[-12:],
        "constraints": constraints if task_context else constraints[-12:],
        "remaining_work": remaining[-12:] or [_DEFAULT_REMAINING_WORK],
        "critical_refs": references, "tool_state": tool_state[-24:], "sequence": 1,
    }


def _render_handoff_summary(payload: Mapping[str, Any]) -> str:
    normalized = {**payload, "sequence": int(payload.get("sequence", 1) or 1)}
    return f"{_HANDOFF_SUMMARY_MARKER}\n{_compact_dumps(normalized)}\n{_HANDOFF_SUMMARY_END}"


def _tool_required_args(tool_registry: ToolRegistry, tool_name: str, tool: Any | None = None) -> list[str]:
    for definition in tool_registry.get_definitions():
        if definition.get("name") == tool_name:
            return [str(name) for name in (definition.get("input_schema") or {}).get("required") or ()]
    if tool is not None:
        try:
            return [name for name, p in inspect.signature(tool).parameters.items() if name != "self" and p.kind not in (inspect.Parameter.VAR_POSITIONAL, inspect.Parameter.VAR_KEYWORD) and p.default is inspect.Parameter.empty]
        except (TypeError, ValueError):
            return []
    return []


def _jittered_retry_delay(delay: float) -> float:
    return 0.0 if delay <= 0 else delay + random.uniform(0.0, min(delay * 0.25, 2.0))


def _serialize_messages_for_payload(messages: Sequence[LLMMessage], *, include_images: bool = True) -> list[dict[str, Any]]:
    rows = []
    for m in messages:
        row: dict[str, Any] = {
            "role": str(getattr(m, "role", "") or ""),
            "content": str(getattr(m, "content", "") or ""),
            "tool_call_id": getattr(m, "tool_call_id", None),
            "is_tool_result": bool(getattr(m, "is_tool_result", False)),
            "tool_calls": [{"id": str(getattr(c, "id", "") or ""), "name": str(getattr(c, "name", "") or ""), "arguments": dict(getattr(c, "arguments", {}) or {}) if not include_images else getattr(c, "arguments", None)} for c in (getattr(m, "tool_calls", None) or ())],
        }
        if include_images:
            row["images"] = [image.to_json() for image in getattr(m, "images", ())]
        rows.append(row)
    return rows


class AgentLoop:
    _REPORT_GUARD_MAX_RETRIES = 2

    def __init__(
        self,
        agent_type: AgentId | AgentType,
        workspace: Path,
        tools: ToolRegistry,
        bus: MessageBus,
        config: AgentDefaults,
        llm_provider: LLMProvider,
        reasoning_effort: str | None = None,
        prompt_loader: PromptLoader | None = None,
        loop_manager: LoopManager | None = None,
        manifest_manager: ManifestManager | None = None,
        task_board=None,
        system_prompt: str | None = None,
        usage_run_id: str | None = None,
        usage_task_id: str | None = None,
        artifact_gateway: ArtifactGateway | None = None,
        before_provider_attempt: Callable[[], Awaitable[None]] | None = None,
        provider_admission: Any | None = None,
        provider_admission_controller: Any | None = None,
        provider_admission_provider: str | None = None,
        provider_admission_model: str | None = None,
        provider_admission_identity_key: str | None = None,
        provider_attempt_observer: Callable[[list[LLMMessage], list[dict] | None, str, int], Awaitable[None]] | None = None,
        provider_attempt_record_observer: Callable[[dict[str, Any]], Awaitable[None]] | None = None,
        provider_recovery_decider: Callable[[dict[str, Any]], Awaitable[Any] | Any] | None = None,
        context_rebuilder: Any | None = None,
    ):
        self.agent_id = self.agent_type = normalize_agent_id(agent_type)
        self.workspace = Path(workspace).resolve()
        self.tools, self.bus, self.config, self.llm_provider = tools, bus, config, llm_provider
        self._reasoning_effort = reasoning_effort.strip() if isinstance(reasoning_effort, str) and reasoning_effort.strip() else None
        self._loop_manager, self._manifest_manager, self._task_board = loop_manager, manifest_manager, task_board
        self._prompt_loader, self._system_prompt_override = prompt_loader or PromptLoader(), system_prompt
        self._cached_system_prompt: str | None = None
        self._cached_system_prompt_signature: tuple[Any, ...] | None = None

        self._status = AgentStatus.IDLE
        self._turn_complete_event = asyncio.Event()
        self._turn_complete_event.set()
        self._running = False
        self._processing_task: asyncio.Task | None = None
        self._active_tool_task: asyncio.Task | None = None
        self._message_queue: asyncio.Queue[UserMessage] = asyncio.Queue()
        self._current_message: UserMessage | None = None
        self._turn_reported = False
        self._report_retries = self._main_block_retries = 0
        self._conversation_history: list[LLMMessage] = []
        self._active_task_identity: dict[str, Any] | None = None
        self._task_boundaries: list[dict[str, Any]] = []
        self._handoff_summary: dict[str, Any] | None = None
        self.persist_handoff_summary = True
        self._compaction_sequence = 0
        self.on_evicted: Callable[[list[LLMMessage]], None] | None = None
        self._turn_floor: int | None = None
        self._persisted_result_part_contents: dict[str, str] = {}
        self._current_session_id: str | None = None
        self._manifest_dirty = False
        self._cancel_event = asyncio.Event()
        self._consecutive_errors = 0
        self._progress_monitor = _ProgressMonitor()
        self.usage_run_id, self.usage_task_id = usage_run_id, usage_task_id
        self.usage_context_manifest_ref: str | None = None
        self.usage_provider_call_id: str | None = None
        self.before_provider_attempt = before_provider_attempt
        self.provider_admission = provider_admission or provider_admission_controller
        self.provider_admission_provider = provider_admission_provider
        self.provider_admission_model = provider_admission_model
        self.provider_admission_identity_key = provider_admission_identity_key
        self.provider_attempt_observer = provider_attempt_observer
        self.provider_attempt_record_observer = provider_attempt_record_observer
        self.provider_recovery_decider = provider_recovery_decider
        self.context_rebuilder = context_rebuilder
        self._usage_totals = {"input_tokens": 0, "output_tokens": 0}
        self._last_usage_record: dict[str, Any] | None = None
        self._usage_queue_wait_ms = self._usage_context_build_ms = self._usage_tool_time_ms = 0
        self._terminal_outcome: ToolOutcome | None = None
        self._terminal_tool_name: str | None = None
        self._buffered_main_response = ""
        self.artifact_gateway = artifact_gateway or ArtifactGateway(self.workspace, ArtifactGrant("main", "main", str(self.agent_type), "main"))
        self._debug_mode = False
        self._bus_callback = self._handle_user_message
        self._task_batch: list[str] = []
        self._task_batch_timer: asyncio.TimerHandle | None = None

        self.bus.subscribe(UserMessage, self._bus_callback)
        self.bus.subscribe(TaskUpdateMessage, self._handle_task_update)
        self.bus.subscribe(ReportMessage, self._handle_report_message)
        if self.agent_id != "main" and self._manifest_manager is not None:
            self.tools.register(ManifestTool(self._manifest_manager, self._get_agent_type_str()))

    def _require_idle(self, action: str) -> None:
        if agent_is_working(self._status):
            raise RuntimeError(f"cannot {action} while the Agent is active")

    @property
    def _tool_result_role(self) -> str:
        return "user" if self.llm_provider.__class__.__name__ == "AnthropicProvider" else "tool"

    async def _publish_response(self, content: str, message_id: str | None, *, streaming: bool = False, thinking: str | None = None, internal: bool = False) -> None:
        kwargs: dict[str, Any] = {"agent_type": self.agent_type, "content": content, "message_id": message_id, "streaming": streaming, **self._active_workflow_correlation()}
        if thinking is not None:
            kwargs["thinking"] = thinking
        if internal:
            kwargs["internal"] = True
        await self.bus.publish(AgentResponse(**kwargs))

    async def _publish_notice(self, content: str, *, kind: str | None = None, agent_type: Any = None) -> None:
        kwargs: dict[str, Any] = {"agent_type": self.agent_type if agent_type is None else agent_type, "content": content}
        if kind is not None:
            kwargs["kind"] = kind
        await self.bus.publish(SystemNotice(**kwargs))

    def _cancel_active_tool(self) -> None:
        if self._active_tool_task is not None and not self._active_tool_task.done():
            self._active_tool_task.cancel()

    async def _finish_turn(self) -> None:
        await self._flush_manifest_if_needed()
        await self._set_status(AgentStatus.IDLE)

    @property
    def status(self) -> AgentStatus:
        return self._status

    def begin_typed_task(self, context: Mapping[str, Any]) -> bool:
        self._require_idle("change task context")
        normalized = {str(k): v for k, v in dict(context or {}).items() if v is not None}
        if not str(normalized.get("task_id") or ""):
            raise ValueError("typed task context requires task_id")
        previous = self._active_task_identity
        if previous is not None and previous == normalized:
            return False
        self._active_task_identity = normalized
        self._task_boundaries.append({"previous": dict(previous) if previous is not None else None, "current": dict(normalized), "sequence": len(self._task_boundaries) + 1})
        self._persisted_result_part_contents = {}
        return previous is None

    @property
    def active_task_identity(self) -> dict[str, Any] | None:
        return dict(self._active_task_identity) if self._active_task_identity else None

    @property
    def task_boundaries(self) -> list[dict[str, Any]]:
        return [dict(item) for item in self._task_boundaries]

    @property
    def handoff_summary(self) -> dict[str, Any] | None:
        return dict(self._handoff_summary) if self._handoff_summary else None

    def durable_handoff_summary(self) -> dict[str, Any]:
        latest = _build_handoff_summary(self._conversation_history, task_context=self.active_task_identity)
        previous = self.handoff_summary or {}
        summary = dict(latest)

        def merged(key: str, *, limit: int | None) -> list[Any]:
            out, seen = [], set()
            for item in (*(previous.get(key) or ()), *(latest.get(key) or ())):
                marker = json.dumps(item, sort_keys=True, default=str)
                if marker not in seen:
                    seen.add(marker)
                    out.append(item)
            return out[-limit:] if limit is not None else out

        model_handoff = previous.get("source") == "model"
        for key in ("progress", "decisions", "constraints"):
            summary[key] = merged(key, limit=None if model_handoff else 12)
        if model_handoff:
            summary["source"], summary["remaining_work"] = "model", merged("remaining_work", limit=None)
        summary["critical_refs"] = merged("critical_refs", limit=64)
        summary["tool_state"] = merged("tool_state", limit=24)
        if not latest.get("active_task") and previous.get("active_task"):
            summary["active_task"] = dict(previous["active_task"])
        if latest.get("remaining_work") == [_DEFAULT_REMAINING_WORK] and previous.get("remaining_work"):
            summary["remaining_work"] = list(previous["remaining_work"])
        summary["sequence"] = max(int(previous.get("sequence", 0) or 0), self._compaction_sequence, int(latest.get("sequence", 0) or 0))
        return summary

    def conversation_messages(self) -> list[LLMMessage]:
        return list(self._conversation_history)

    def begin_turn(self) -> None:
        self._require_idle("begin a turn")
        self._turn_floor = sum(1 for m in self._conversation_history if not _is_handoff_summary(m))

    def turn_start_index(self) -> int | None:
        if self._turn_floor is None:
            return None
        earlier = 0
        for index, message in enumerate(self._conversation_history):
            if _is_handoff_summary(message):
                continue
            if earlier == self._turn_floor:
                return index
            earlier += 1
        return len(self._conversation_history)

    def replace_conversation(self, messages: Sequence[LLMMessage]) -> None:
        self._require_idle("replace conversation")
        self._conversation_history = list(messages)
        self._turn_floor = None
        if not any(_is_handoff_summary(m) for m in self._conversation_history):
            self._handoff_summary = None

    def restore_conversation(self, messages: Sequence[Mapping[str, Any] | LLMMessage], *, task_boundaries: Sequence[Mapping[str, Any]] = (), handoff_summary: Mapping[str, Any] | None = None) -> None:
        self._require_idle("restore conversation")
        restored: list[LLMMessage] = []
        for value in messages:
            if isinstance(value, LLMMessage):
                restored.append(value)
            elif isinstance(value, Mapping):
                calls = [LLMToolCall(id=str(c.get("id") or ""), name=str(c.get("name") or ""), arguments=dict(c.get("arguments") or {})) for c in (value.get("tool_calls") or ()) if isinstance(c, Mapping)]
                restored.append(LLMMessage(
                    role=str(value.get("role") or "user"), content=str(value.get("content") or ""), tool_calls=calls or None,
                    tool_call_id=str(value["tool_call_id"]) if value.get("tool_call_id") is not None else None,
                    is_tool_result=bool(value.get("is_tool_result", False)),
                    thinking=str(value["thinking"]) if value.get("thinking") is not None else None,
                    cache_control=bool(value.get("cache_control", False)), images=image_inputs(value.get("images")),
                ))
        self._conversation_history, self._turn_floor = restored, None
        self._task_boundaries = [dict(item) for item in task_boundaries if isinstance(item, Mapping)]
        if self._task_boundaries:
            current = self._task_boundaries[-1].get("current")
            self._active_task_identity = dict(current) if isinstance(current, Mapping) else None
        self._handoff_summary = dict(handoff_summary) if isinstance(handoff_summary, Mapping) else None
        self._compaction_sequence = int(self._handoff_summary.get("sequence", 0) if self._handoff_summary else 0)

    def export_conversation_state(self) -> dict[str, Any]:
        return {
            "messages": list(self._conversation_history), "task_boundaries": self.task_boundaries,
            "active_task_identity": self.active_task_identity, "handoff_summary": self.handoff_summary,
            "compaction_sequence": self._compaction_sequence, "session_id": self._current_session_id,
        }

    def adopt_conversation_state(self, state: Mapping[str, Any]) -> None:
        self.restore_conversation(list(state.get("messages") or ()), task_boundaries=list(state.get("task_boundaries") or ()), handoff_summary=state.get("handoff_summary"))
        if isinstance(identity := state.get("active_task_identity"), Mapping):
            self._active_task_identity = dict(identity)
        self._compaction_sequence = max(self._compaction_sequence, int(state.get("compaction_sequence") or 0))
        self._current_session_id = str(state["session_id"]) if state.get("session_id") else None

    def set_context_rebuilder(self, rebuilder: Any | None) -> None:
        self.context_rebuilder = rebuilder

    async def _mark_provider_context_delivered(self, messages: Sequence[LLMMessage], response: Any | None = None) -> None:
        marker = getattr(self.context_rebuilder, "mark_provider_context_delivered", None)
        if marker is None:
            return
        result = marker(messages, response=response) if _accepts_kwarg(marker, "response") else marker(messages)
        if inspect.isawaitable(result):
            await result

    async def wait_until_turn_complete(self) -> None:
        await self._turn_complete_event.wait()

    async def start(self) -> None:
        if self._running:
            return
        self._running = True
        logger.info("Starting agent loop for {}", self.agent_type)
        await self._publish_queue_update()
        self._processing_task = asyncio.create_task(self._process_loop())

    async def stop(self) -> None:
        if not self._running:
            return
        self._running = False
        self._cancel_active_tool()
        self.bus.unsubscribe(UserMessage, self._bus_callback)
        self.bus.unsubscribe(TaskUpdateMessage, self._handle_task_update)
        self.bus.unsubscribe(ReportMessage, self._handle_report_message)
        if self._processing_task is not None:
            self._processing_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._processing_task
            self._processing_task = None
        if self.persist_handoff_summary and self._conversation_history:
            self._persist_handoff_summary(self.durable_handoff_summary())
        logger.info("Stopping agent loop for {}", self.agent_type)

    def cancel_current(self) -> None:
        self._cancel_event.set()
        self._cancel_active_tool()
        logger.info("Cancel requested for agent {}", self.agent_type)

    async def _process_loop(self) -> None:
        while self._running:
            try:
                try:
                    message = await asyncio.wait_for(self._message_queue.get(), timeout=1.0)
                except asyncio.TimeoutError:
                    continue
                self._current_message = message
                await self._publish_queue_update()
                await self._process_message(message)
            except Exception as e:
                logger.error("Error in agent loop for {}: {}", self.agent_type, str(e))
                await self.bus.publish(Error(source=str(self.agent_type), message=str(e), **self._active_workflow_correlation()))

    async def _handle_user_message(self, message: Message) -> None:
        if not isinstance(message, UserMessage) or message.agent_type != self.agent_type:
            return
        if self._debug_mode and message.source == "main_agent":
            logger.debug("Debug mode: ignoring main-agent message for {}: {}", self.agent_type, message.content[:80])
            return
        await self._message_queue.put(message)
        await self._publish_queue_update()

    async def _handle_task_update(self, message: Message) -> None:
        if not isinstance(message, TaskUpdateMessage):
            return
        src_val, tgt_val = normalize_agent_id(message.source_agent), normalize_agent_id(message.target_agent)
        if self.agent_id not in (src_val, tgt_val):
            return
        if src_val == tgt_val:
            logger.debug("Local task update kept out of {} LLM queue: {}", self.agent_type, message.task_id)
        else:
            logger.debug("Task update kept out of {} LLM queue: {} ({} -> {}, {})", self.agent_type, message.task_id, src_val, tgt_val, message.action)

    async def _handle_report_message(self, message: Message) -> None:
        if not isinstance(message, ReportMessage):
            return
        report_agent = normalize_agent_id(message.agent_type)
        if self.agent_id == "main" and self._task_board is not None:
            task = (
                self._task_board.get_task(message.task_id, target_agent=report_agent, source_agent="main", active_only=False, session_id=self._current_session_id)
                or self._task_board.get_task(message.task_id, target_agent=report_agent, source_agent="main", active_only=False)
            )
            if task is not None and not bool(getattr(task, "blocking", True)):
                await self._message_queue.put(UserMessage(content=str(message.content or ""), summary=str(message.summary or ""), agent_type="main", source=report_agent))
                await self._publish_queue_update()
        if message.agent_type == self.agent_type:
            self._turn_reported = True
            logger.debug("{} turn reported (task={}, type={})", self.agent_type, message.task_id, message.report_type)

    async def _run_guard_round(self, message: UserMessage, reminder: str) -> None:
        self._conversation_history.append(LLMMessage(role="user", content=reminder))
        try:
            messages = await self._build_messages()
            if self.context_rebuilder is None:
                messages = await self._compact_and_retain(messages)
            response = await self._chat_with_retries(messages, self.tools.get_definitions() or None, getattr(message, "message_id", None), phase="guard", stream_idle_timeout_seconds=getattr(self._current_message, "provider_stream_idle_timeout_seconds", None))
        except Exception as e:
            logger.error("Guard re-prompt failed for {}: {}", self.agent_type, e)
            return
        if getattr(response, "tool_calls", None):
            await self._handle_tool_calls(_LoopLLMResponse(content=response.content or "", tool_calls=response.tool_calls, thinking=getattr(response, "thinking", None)), getattr(message, "message_id", None))
        elif response.content:
            self._buffered_main_response = response.content
            self._conversation_history.append(LLMMessage(role="assistant", content=response.content))

    def _agent_todolist(self) -> list[Any]:
        if self._task_board is None:
            return []
        return self._task_board.get_todolist(self.agent_type, session_id=self._current_session_id) or self._task_board.get_todolist(self.agent_type)

    async def _enforce_report_guard(self, message: UserMessage) -> bool:
        if self.agent_id == "main" or getattr(message, "source", None) != "main_agent" or not self._has_active_main_dispatched_task(message) or self._turn_reported:
            return False
        reminder = "本轮需要调用 Respond 向 Main 回复。请调用 respond(task_id, type, summary, content)：summary 是必须填写的简短结果摘要，type='reply' 表示完成，'missing_data'/'quality' 表示卡住。"
        while not self._turn_reported:
            self._report_retries += 1
            if self._report_retries > self._REPORT_GUARD_MAX_RETRIES:
                await self._mark_active_task_blocked()
                await self._set_status(AgentStatus.IDLE)
                self._report_retries = 0
                return True
            await self._publish_notice("本轮需要调用 Respond 向 Main 回复")
            await self._run_guard_round(message, reminder)
        await self._finish_turn()
        return True

    def _has_active_main_dispatched_task(self, message: UserMessage) -> bool:
        if self._task_board is None:
            return True
        if task_id := self._task_id_from_message(message):
            return (
                self._task_board.get_task(task_id, target_agent=self.agent_type, source_agent="main", active_only=True, session_id=self._current_session_id) is not None
                or self._task_board.get_task(task_id, target_agent=self.agent_type, source_agent="main", active_only=True) is not None
            )
        return any(t.source_agent == "main" and t.status in (TaskStatus.PENDING, TaskStatus.IN_PROGRESS) for t in self._agent_todolist())

    @staticmethod
    def _task_id_from_message(message: UserMessage) -> str | None:
        message_id = str(getattr(message, "message_id", "") or "").strip()
        return (message_id.split(":", 1)[1].strip() or None) if message_id.startswith("blocking:") else None

    async def _mark_active_task_blocked(self) -> None:
        task = next((t for t in self._agent_todolist() if t.source_agent == "main"), None)
        if task is None or self._task_board is None:
            return
        try:
            self._task_board.block_task(task.task_id, target_agent=self.agent_type, session_id=task.session_id)
        except ValueError:
            return
        await self._publish_notice(f"多次未调用 Respond，任务 {task.task_id} 已标记为 blocked，交回 Main 处理。")

    async def _enforce_main_blocked_guard(self, message: UserMessage) -> bool:
        if self.agent_id != "main" or self._task_board is None:
            return False
        reminder = "还有被阻塞的委派任务未处理。请根据真实任务状态向用户说明阻塞原因，或使用当前工具完成必要的协调。"
        while blocked := self._task_board.get_blocked_waitlist("main", session_id=self._current_session_id):
            self._main_block_retries += 1
            names = ", ".join(f"{t.target_agent}:{t.brief}" for t in blocked)
            if self._main_block_retries > self._REPORT_GUARD_MAX_RETRIES:
                await self._publish_notice(f"Main 多次未解决被阻塞任务，暂停以便用户介入：{names}", agent_type="main")
                self._main_block_retries = 0
                return False
            await self._publish_notice(f"Main 还有被阻塞的任务：{names}，请先解决 ({self._main_block_retries}/{self._REPORT_GUARD_MAX_RETRIES})。", agent_type="main")
            await self._run_guard_round(message, reminder)
        self._main_block_retries = 0
        return False

    def _queue_message_summary(self, message: UserMessage) -> str:
        summary = str(getattr(message, "summary", "") or "").strip()
        content = str(message.content or "").strip()
        text = summary or (content.splitlines()[0].strip() if content else "")
        src = message.source
        if src == "main_agent":
            return f"From Main: {text}" if text else "From Main"
        if not summary and src == "system":
            return text or "System update"
        if src and src != "user":
            sender = get_agent_badge(src)
            return f"From {sender}: {text}" if text else f"From {sender}"
        return text or "Queued message"

    def _llm_content_for_user_message(self, message: UserMessage) -> str:
        content, summary = str(message.content or "").strip(), str(getattr(message, "summary", "") or "").strip()
        if message.source == "main_agent" and summary:
            return f"[Task Summary]\n{summary}\n\n[Task Detail]\n{content}" if content else f"[Task Summary]\n{summary}"
        return content

    async def _publish_queue_update(self) -> None:
        summaries = [self._queue_message_summary(msg) for msg in list(self._message_queue._queue) if str(getattr(msg, "source", "user") or "user") == "user"]
        await self.bus.publish(QueueUpdateMessage(agent_type=self.agent_type, queued_messages=summaries))

    def _active_workflow_correlation(self) -> dict[str, str]:
        if self._current_message is None:
            return {}
        return {k: str(getattr(self._current_message, k, "") or "") for k in ("workflow_id", "run_id", "task_id", "task_attempt_id", "session_id")}

    async def _run_timed_chat(
        self, messages: list[LLMMessage], tool_definitions: list[dict] | None, message_id: str | None, *, phase: str, stream_idle_timeout_seconds: float | None, report_cancelled: bool = False
    ) -> _LoopLLMResponse:
        start_time = time.time()
        last_error: str | None = None
        try:
            return await self._chat_with_retries(messages, tool_definitions, message_id, phase=phase, stream_idle_timeout_seconds=stream_idle_timeout_seconds)
        except Exception as exc:
            last_error = str(exc)
            raise
        finally:
            usage = self._last_usage_record or {"input_tokens": 0, "output_tokens": 0}
            status = "cancelled" if report_cancelled and self._cancel_event.is_set() else ("success" if last_error is None else "error")
            await self.bus.publish(ApiDebugMessage(agent_type=self.agent_type, model=self.llm_provider.model or "unknown", tokens_in=usage["input_tokens"], tokens_out=usage["output_tokens"], duration_ms=int((time.time() - start_time) * 1000), status=status, error=last_error))

    async def _process_message(self, message: UserMessage) -> None:
        self._current_message = message
        now = datetime.now(tz=message.timestamp.tzinfo)
        self._usage_queue_wait_ms = max(0, int((now - message.timestamp).total_seconds() * 1000))
        self._usage_context_build_ms = self._usage_tool_time_ms = 0
        await self._set_status(AgentStatus.THINKING)

        self._turn_reported, self._terminal_outcome, self._terminal_tool_name, self._buffered_main_response = False, None, None, ""
        self._report_retries = self._main_block_retries = 0
        self._progress_monitor = _ProgressMonitor()
        self._cancel_event.clear()

        if self._loop_manager is not None:
            try:
                source = getattr(message, "source", "user")
                agent_str = self._get_agent_type_str()
                history_dicts = [m.model_dump() if hasattr(m, "model_dump") else {"role": m.role, "content": m.content} for m in self._conversation_history]
                cp_id = await self._loop_manager.create_checkpoint(agent_type=agent_str, description=f"pre:{source}", source="pre_message", conversation_history=history_dicts, message_id=message.message_id)
                logger.debug("{} checkpoint created: {}", agent_str, cp_id)
            except Exception as e:
                logger.warning("Failed to create checkpoint for {}: {}", self.agent_type, e)

        try:
            content = self._llm_content_for_user_message(message)
            if self._debug_mode:
                content = "[调试模式] 此 Agent 处于独立调试模式，不与其他 Agent 通信。\n你可以直接测试此 Agent 的工具和输出。\n\n" + content
            self._conversation_history.append(LLMMessage(role="user", content=content, images=image_inputs(getattr(message, "images", ()))))

            context_started = time.perf_counter()
            messages = await self._build_messages()
            if self.context_rebuilder is None:
                messages = await self._compact_and_retain(messages)
            tool_definitions = self.tools.get_definitions()
            self._usage_context_build_ms = int((time.perf_counter() - context_started) * 1000)

            stream_committed = False
            response = await self._run_timed_chat(messages, tool_definitions or None, message.message_id, phase="initial", stream_idle_timeout_seconds=message.provider_stream_idle_timeout_seconds, report_cancelled=True)
            accumulated_content = self._buffered_main_response = response.content
            accumulated_tool_calls, accumulated_thinking = response.tool_calls, response.thinking
            if accumulated_content and not accumulated_tool_calls and response.stop_reason not in {"max_tokens", "length", CONTEXT_BUDGET_EXHAUSTED}:
                self._conversation_history.append(LLMMessage(role="assistant", content=accumulated_content))
                stream_committed = True

            if self._cancel_event.is_set():
                if not stream_committed:
                    partial = (accumulated_content or "").rstrip()
                    self._conversation_history.append(LLMMessage(role="assistant", content=f"{partial}\n\n[Interrupted by user]" if partial else "[Interrupted by user — response stopped before any output.]"))
                await self._publish_notice("Interrupted", kind="interrupt")
                await self._set_status(AgentStatus.IDLE)
                return

            if response.stop_reason in {"max_tokens", "length"} and str(getattr(message, "source", "") or "") == "workflow" and not accumulated_tool_calls and not self._turn_reported:
                partial = (accumulated_content or "").rstrip()
                marker = "[Provider output reached the per-request max_tokens limit before a typed tool submission. The task is not complete.]"
                self._conversation_history.append(LLMMessage(role="assistant", content=f"{partial}\n\n{marker}" if partial else marker))
                await self._publish_response(AGENT_MAX_TOKENS_CONTINUATION_REQUIRED, message.message_id, internal=True)
                await self._finish_turn()
                return

            if accumulated_tool_calls:
                await self._handle_tool_calls(_LoopLLMResponse(content=accumulated_content, tool_calls=accumulated_tool_calls, thinking=accumulated_thinking), message.message_id)
                if self._cancel_event.is_set():
                    return

            if self._terminal_outcome is not None:
                await self._finish_turn()
                return

            await self._publish_response("" if accumulated_tool_calls else accumulated_content, message.message_id)
            await self._flush_manifest_if_needed()
            if await self._enforce_report_guard(message) or await self._enforce_main_blocked_guard(message):
                return
            await self._set_status(AgentStatus.IDLE)
        except Exception as e:
            logger.error("Error processing message in {}: {}", self.agent_type, str(e))
            self._consecutive_errors += 1
            if isinstance(e, _ProviderRequestError):
                display_error, details = str(e), runtime_error_details(e.original)
                details.update({"attempts": e.attempts, "automatic_retries": max(0, e.attempts - 1), "partial_output": e.partial_output, "ambiguous": e.ambiguous, "attempt_disposition": e.attempt_disposition})
            else:
                display_error, details = f"{classify_runtime_error(e).title}：{e}", runtime_error_details(e)
            if self._consecutive_errors >= 3:
                logger.warning("{}: 3 consecutive errors — skipping current message", self.agent_type)
            await self._flush_manifest_if_needed()
            await self._set_status(AgentStatus.ERROR)
            await self.bus.publish(Error(source=str(self.agent_type), message=display_error, details=details, **self._active_workflow_correlation()))
        else:
            self._consecutive_errors = 0

    async def _flush_manifest_if_needed(self) -> None:
        if self.agent_id == "main" or self._manifest_manager is None or not self._manifest_dirty:
            self._manifest_dirty = False
            return
        self._manifest_dirty = False
        try:
            manifest = await self._manifest_manager.load(self._get_agent_type_str())
            undescribed = [f for f in manifest.get("files", []) if not f.get("description", "").strip()]
            notes = manifest.get("notes", "")
            if undescribed or not notes.strip():
                hint = "\n\n[Manifest 收尾提示]\n本轮的创建/修改/删除文件已自动更新到你的 manifest。"
                if undescribed:
                    hint += "以下文件尚无描述，请在方便时通过 manifest 工具补全：\n" + "\n".join(f"  - {f['path']}" for f in undescribed)
                hint += "\n自由文本区（notes）当前为空，请在方便时补充文件之间的关系、依赖或协作说明。" if not notes.strip() else "\n自由文本区（notes）可能需要补充。请查看并根据需要更新。"
                self._conversation_history.append(LLMMessage(role="user", content=hint))
        except Exception as e:
            logger.warning("Failed to flush manifest for {}: {}", self.agent_type, e)

    async def _acquire_provider_request_lease(self, messages: list[LLMMessage], tool_definitions: list[dict] | None = None) -> Any | None:
        if self.provider_admission is None:
            return None
        provider = self.provider_admission_provider or getattr(self.llm_provider, "provider_type", self.llm_provider.__class__.__name__)
        model = self.provider_admission_model or getattr(self.llm_provider, "model", None)
        task_id = str(self.usage_task_id or getattr(self._current_message, "task_id", "") or "")
        estimated = self._estimate_message_tokens(messages) + _estimate_tool_definition_tokens(tool_definitions) + max(0, int(getattr(self.config, "max_tokens", 0) or 0))
        return await self.provider_admission.acquire(provider, model, estimated_tokens=estimated, task_id=task_id or None, identity_key=self.provider_admission_identity_key)

    def _provider_call_kwargs(self, fn: Any, reasoning_enabled: bool | None, reasoning_effort: str | None, **extra: Any) -> dict[str, Any]:
        kwargs = {k: v for k, v in extra.items() if v is not None}
        if reasoning_enabled is not None:
            kwargs["reasoning_enabled"] = reasoning_enabled
        effort = reasoning_effort if reasoning_effort is not None else self._reasoning_effort
        if effort is not None and reasoning_enabled is not False and _accepts_kwarg(fn, "reasoning_effort"):
            kwargs["reasoning_effort"] = effort
        return kwargs

    @contextlib.asynccontextmanager
    async def _provider_lease(self, messages: list[LLMMessage], tool_definitions: list[dict] | None) -> AsyncIterator[Any]:
        lease = await self._acquire_provider_request_lease(messages, tool_definitions)
        released = False
        try:
            yield lease
        except BaseException as exc:
            if lease is not None:
                released = True
                await lease.release(error=exc)
            raise
        finally:
            if lease is not None and not released:
                await lease.release()

    async def _admitted_chat_stream(self, messages: list[LLMMessage], tool_definitions: list[dict] | None, stream_idle_timeout_seconds: float | None, reasoning_enabled: bool | None = None, reasoning_effort: str | None = None):
        async with self._provider_lease(messages, tool_definitions):
            kwargs = self._provider_call_kwargs(self.llm_provider.chat_stream, reasoning_enabled, reasoning_effort, stream_idle_timeout_seconds=stream_idle_timeout_seconds)
            stream = self.llm_provider.chat_stream(messages=messages, tools=tool_definitions or None, temperature=self.config.temperature, max_tokens=self._output_limit_for_request(), **kwargs)
            if not hasattr(stream, "__aiter__"):
                await stream
                raise NotImplementedError
            async for chunk in stream:
                yield chunk

    async def _admitted_chat(self, messages: list[LLMMessage], tool_definitions: list[dict] | None, reasoning_enabled: bool | None = None, reasoning_effort: str | None = None) -> Any:
        lease = await self._acquire_provider_request_lease(messages, tool_definitions)
        try:
            kwargs = self._provider_call_kwargs(self.llm_provider.chat, reasoning_enabled, reasoning_effort)
            request = asyncio.ensure_future(self.llm_provider.chat(messages=messages, tools=tool_definitions, temperature=self.config.temperature, max_tokens=self._output_limit_for_request(), **kwargs))
            cancel_wait = asyncio.ensure_future(self._cancel_event.wait())
            try:
                await asyncio.wait({request, cancel_wait}, return_when=asyncio.FIRST_COMPLETED)
            finally:
                cancel_wait.cancel()
                if not request.done():
                    request.cancel()
                    with contextlib.suppress(BaseException):
                        await request
            if request.cancelled():
                if lease is not None:
                    await lease.release(error=asyncio.CancelledError())
                    lease = None
                return None
            return request.result()
        except BaseException as exc:
            if lease is not None:
                await lease.release(error=exc)
                lease = None
            raise
        finally:
            if lease is not None:
                await lease.release()

    async def _chat_followup(self, messages: list[LLMMessage], tool_definitions: list[dict] | None, user_message_id: str | None, stream_idle_timeout_seconds: float | None = None, reasoning_enabled: bool | None = None, reasoning_effort: str | None = None) -> _LoopLLMResponse:
        accumulated_content, accumulated_tool_calls, accumulated_thinking = "", [], ""
        final_usage = final_request_metrics = stop_reason = ttft_ms = None
        provider_started = time.perf_counter()
        reasoning_kwargs = {k: v for k, v in (("reasoning_enabled", reasoning_enabled), ("reasoning_effort", reasoning_effort)) if v is not None}
        try:
            try:
                stream = self._until_cancelled(self._admitted_chat_stream(messages, tool_definitions, stream_idle_timeout_seconds, **reasoning_kwargs))
                async for chunk in stream:
                    if ttft_ms is None and (chunk.delta or chunk.tool_calls or chunk.thinking or chunk.done):
                        ttft_ms = int((time.perf_counter() - provider_started) * 1000)
                        notify_first_response()
                    if chunk.delta:
                        accumulated_content += chunk.delta
                        await self._publish_response(chunk.delta, user_message_id, streaming=True)
                    if chunk.tool_calls:
                        accumulated_tool_calls = chunk.tool_calls
                    if chunk.thinking:
                        if chunk.done:
                            if not accumulated_thinking or chunk.thinking.startswith(accumulated_thinking):
                                accumulated_thinking = chunk.thinking
                            elif not accumulated_thinking.endswith(chunk.thinking):
                                accumulated_thinking += chunk.thinking
                        else:
                            accumulated_thinking += chunk.thinking
                            await self._publish_response("", user_message_id, streaming=True, thinking=chunk.thinking)
                    final_usage = chunk.usage or final_usage
                    final_request_metrics = chunk.request_metrics or final_request_metrics
                    stop_reason = chunk.stop_reason or stop_reason
                    if chunk.done or self._cancel_event.is_set():
                        break
                await stream.aclose()
                return _LoopLLMResponse(
                    content=accumulated_content, tool_calls=accumulated_tool_calls, thinking=accumulated_thinking or None,
                    usage=final_usage, stop_reason=stop_reason, streamed=True, request_metrics=final_request_metrics,
                    ttft_ms=ttft_ms, provider_active_ms=int((time.perf_counter() - provider_started) * 1000),
                )
            except NotImplementedError:
                response = await self._admitted_chat(messages, tool_definitions, **reasoning_kwargs)
                elapsed_ms = int((time.perf_counter() - provider_started) * 1000)
                if response is None:
                    return _LoopLLMResponse(content="", tool_calls=[], streamed=False, provider_active_ms=elapsed_ms)
                notify_first_response()
                return _LoopLLMResponse(
                    content=response.content or "", tool_calls=response.tool_calls, thinking=getattr(response, "thinking", None),
                    usage=getattr(response, "usage", None), stop_reason=getattr(response, "stop_reason", None), streamed=False,
                    request_metrics=getattr(response, "request_metrics", None), ttft_ms=elapsed_ms, provider_active_ms=elapsed_ms,
                )
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            raise _ProviderAttemptError(exc, partial_output=bool(accumulated_content or accumulated_tool_calls or accumulated_thinking)) from exc

    async def _until_cancelled(self, stream: Any) -> AsyncIterator[Any]:
        iterator = stream.__aiter__()
        cancel_wait = asyncio.ensure_future(self._cancel_event.wait())
        next_chunk: asyncio.Future[Any] | None = None
        try:
            while True:
                next_chunk = asyncio.ensure_future(iterator.__anext__())
                await asyncio.wait({next_chunk, cancel_wait}, return_when=asyncio.FIRST_COMPLETED)
                if not next_chunk.done():
                    return
                try:
                    chunk = next_chunk.result()
                except StopAsyncIteration:
                    return
                next_chunk = None
                yield chunk
        finally:
            cancel_wait.cancel()
            if next_chunk is not None and not next_chunk.done():
                next_chunk.cancel()
                with contextlib.suppress(BaseException):
                    await next_chunk
            if (aclose := getattr(iterator, "aclose", None)) is not None:
                with contextlib.suppress(Exception):
                    await aclose()

    async def _wait_before_retry(self, delay_seconds: float) -> bool:
        if delay_seconds <= 0:
            return self._cancel_event.is_set()
        try:
            await asyncio.wait_for(self._cancel_event.wait(), timeout=_jittered_retry_delay(delay_seconds))
            return True
        except TimeoutError:
            return False

    @staticmethod
    def _round_reason_for_phase(phase: str, attempt: int = 1) -> str:
        if int(attempt or 1) > 1:
            return "provider_retry"
        folded = str(phase or "initial").casefold()
        if folded == "tool_followup" or "evidence" in folded:
            return "evidence_lookup"
        if folded.startswith("guard"):
            return "tool_contract_error"
        if "continuation" in folded:
            return "long_output_continuation"
        if "correction" in folded or "revision" in folded:
            return "semantic_correction"
        return "direct_submit"

    def _context_window_for_request(self) -> int:
        from manyselves.runtime.context_budget import provider_context_window
        return provider_context_window(self.config, self.llm_provider)

    def _output_limit_for_request(self) -> int:
        from manyselves.runtime.context_budget import request_output_limit
        return request_output_limit(self.config, self.llm_provider)

    def _working_memory_limit(self) -> int:
        from manyselves.runtime.context_budget import working_memory_limit
        return working_memory_limit(self.config, self.llm_provider)

    def _apply_rebased_usage_metadata(self, rebased: Any) -> None:
        manifest = getattr(rebased, "manifest", None)
        metrics = manifest.metrics if isinstance(getattr(manifest, "metrics", None), dict) else {}
        for name in _REBASE_METRICS:
            setattr(self, f"usage_{name}", int(metrics.get(name, 0) or 0))
        if manifest is None:
            return
        version = getattr(manifest, "context_manifest_version", None)
        if version is None:
            version = getattr(manifest, "schema_version", None)
        if version is not None:
            self.usage_context_manifest_version = int(version)
        for attr, names in (("usage_context_manifest_ref", ("manifest_ref", "context_manifest_ref")), ("usage_provider_call_ref", ("provider_call_ref",)), ("usage_provider_call_hash", ("provider_call_hash",))):
            if value := next((getattr(manifest, n, None) for n in names if getattr(manifest, n, None)), None):
                setattr(self, attr, str(value))

    def _record_context_budget_exhaustion(self, *, reason: str, rebuild_count: int, phase: str, messages: Sequence[LLMMessage], tool_definitions: Sequence[dict[str, Any]] | None) -> dict[str, Any]:
        round_reason = self._round_reason_for_phase(phase)
        self.usage_provider_request_sent, self.usage_attempt_kind, self.usage_round_reason = False, "pre_send_block", round_reason
        self.usage_pre_send_guard_status, self.usage_rebuild_count = reason, max(0, int(rebuild_count or 0))
        run_id = str(self.usage_run_id or self.agent_type)
        return UsageLedger(self.workspace, run_id).record_attempt(
            run_id=run_id, task_id=str(self.usage_task_id or "") or None, agent_id=str(self.agent_type),
            stage=str(getattr(self, "usage_stage", "") or phase), phase=phase, status="blocked", error=reason,
            attempt=0, retry=False, attempt_disposition="not_sent", retry_decision="pre_send_block",
            provider_request_sent=False, attempt_kind="pre_send_block", round_reason=round_reason,
            reason_source="context_budget", logical_round_id=getattr(self, "usage_logical_round_id", None),
            parent_provider_call_id=getattr(self, "usage_parent_provider_call_id", None),
            context_manifest_ref=None, provider_call_ref=None, provider_call_hash=None,
            context_manifest_version=getattr(self, "usage_context_manifest_version", None),
            pre_send_guard_status=reason, rebuild_count=self.usage_rebuild_count, message_count=len(messages),
            message_chars=sum(len(str(getattr(m, "content", "") or "")) for m in messages),
            tool_schema_chars=len(json.dumps(tool_definitions or (), ensure_ascii=False, default=str)),
            input_tokens=0, output_tokens=0, total_tokens=0, **{k: 0 for k in _USAGE_CHAR_METRICS},
        )

    async def _chat_with_retries(
        self, messages: list[LLMMessage], tool_definitions: list[dict] | None, user_message_id: str | None, *, phase: str = "provider", stream_idle_timeout_seconds: float | None = None, reasoning_enabled: bool | None = None, reasoning_effort: str | None = None
    ) -> _LoopLLMResponse:
        rebuild_count = 0
        if self.context_rebuilder is not None and phase != "context_compaction":
            from .context_rebase import invoke_rebuilder
            rebased = await invoke_rebuilder(self.context_rebuilder, messages, tool_definitions, loop=self, phase=phase, user_message_id=user_message_id)
            messages = rebased.messages
            if rebased.tool_definitions is not None:
                tool_definitions = rebased.tool_definitions
            rebuild_count = 1
            self._apply_rebased_usage_metadata(rebased)
        if phase != "context_compaction":
            messages = self._with_live_task_state(messages)
        if self.context_rebuilder is not None and phase != "context_compaction":
            trim = _trim_typed_context_to_budget(list(messages), context_window=self._context_window_for_request(), max_output=self._output_limit_for_request(), tool_tokens=_estimate_tool_definition_tokens(tool_definitions), include_thinking=bool(getattr(self.llm_provider, "replays_thinking", False)))
            messages = trim.messages
            if trim.exhausted:
                self._record_context_budget_exhaustion(reason=trim.reason or CONTEXT_BUDGET_EXHAUSTED, rebuild_count=rebuild_count, phase=phase, messages=messages, tool_definitions=tool_definitions)
                return _LoopLLMResponse(content=CONTEXT_BUDGET_EXHAUSTED, tool_calls=[], stop_reason=CONTEXT_BUDGET_EXHAUSTED)

        provider_messages = _provider_working_messages(messages)
        if phase != "context_compaction":
            provider_messages = _with_rolling_cache_breakpoint(provider_messages)
        provider_messages = _sanitize_provider_messages(provider_messages)
        provider_tools = _sanitize_provider_visible_value(tool_definitions)
        reasoning_kwargs = {k: v for k, v in (("reasoning_enabled", reasoning_enabled), ("reasoning_effort", reasoning_effort)) if v is not None}
        attempts = 0
        while True:
            attempts += 1
            self.usage_provider_request_sent, self.usage_attempt_kind = True, "provider_request"
            self.usage_round_reason, self.usage_pre_send_guard_status = self._round_reason_for_phase(phase, attempts), None
            self.usage_rebuild_count = rebuild_count if attempts == 1 else 0
            attempt_started = time.monotonic()
            if self.before_provider_attempt is not None:
                await self.before_provider_attempt()
            if self.provider_attempt_observer is not None:
                await self.provider_attempt_observer(provider_messages, provider_tools, phase, attempts)
            try:
                response = await self._chat_followup(provider_messages, provider_tools, user_message_id, stream_idle_timeout_seconds, **reasoning_kwargs)
                await self._mark_provider_context_delivered(provider_messages, response)
                self._last_usage_record = self._record_token_usage(provider_messages, response, phase=phase, status="success", error=None, attempt=attempts, attempt_disposition="completed", retry_decision="completed", tool_definitions=provider_tools, duration_ms=int((time.monotonic() - attempt_started) * 1000))
                await self._notify_provider_attempt_record(self._last_usage_record)
                return response
            except _ProviderAttemptError as failure:
                policy = classify_runtime_error(failure.original, retry_number=attempts)
                disp = failure.attempt_disposition
                ambiguous = failure.partial_output or disp == ProviderRequestDisposition.ACCEPTED_OR_UNKNOWN
                within_boundary = attempts <= policy.max_retries
                can_retry = policy.retryable and within_boundary and not self._cancel_event.is_set()
                retry_decision = "automatic_retry" if can_retry else "stop_non_retryable" if not policy.retryable else "stop_retry_limit" if not within_boundary else "stop_cancelled" if self._cancel_event.is_set() else "stop_not_proven_safe"
                recovery_action = await self._decide_provider_recovery({"phase": phase, "attempt": attempts, "error": str(failure.original), "error_class": type(failure.original).__name__, "attempt_disposition": disp.value, "retryable": policy.retryable, "can_retry": can_retry, "retry_decision": retry_decision, "partial_output": failure.partial_output, "ambiguous": ambiguous})
                if can_retry and recovery_action in {"stop", "fail"}:
                    can_retry, retry_decision = False, f"recovery_{recovery_action}"
                self._last_usage_record = self._record_token_usage(
                    provider_messages, _LoopLLMResponse(content="", tool_calls=[]), phase=phase, status="error", error=str(failure.original),
                    attempt=attempts, retry=can_retry, attempt_disposition=disp.value, retry_decision=retry_decision,
                    error_class=type(failure.original).__name__, tool_definitions=provider_tools,
                    duration_ms=int((time.monotonic() - attempt_started) * 1000), raw_output=getattr(failure.original, "raw_output", None),
                )
                await self._notify_provider_attempt_record(self._last_usage_record)
                if not can_retry:
                    raise _ProviderRequestError(failure.original, policy, attempts=attempts, partial_output=failure.partial_output, ambiguous=ambiguous, attempt_disposition=disp) from failure.original
                visible_agent = "main" if "--session-" in str(self.agent_type) else self.agent_type
                await self._publish_notice(f"{policy.title}：{failure.original}\n将在 {policy.delay_seconds:g} 秒后自动重试（{attempts}/{policy.max_retries}）。", agent_type=visible_agent)
                if await self._wait_before_retry(policy.delay_seconds):
                    return _LoopLLMResponse(content="", tool_calls=[])

    async def _decide_provider_recovery(self, detail: dict[str, Any]) -> str | None:
        if self.provider_recovery_decider is None:
            return None
        action = self.provider_recovery_decider(dict(detail))
        if inspect.isawaitable(action):
            action = await action
        if action is None:
            return None
        normalized = str(getattr(action, "value", action)).strip().lower()
        if normalized not in {"continue", "stop", "fail"}:
            raise ValueError("provider_recovery_decider must return continue, stop, fail, or None")
        return normalized

    async def _notify_provider_attempt_record(self, record: dict[str, Any]) -> None:
        if self.provider_attempt_record_observer is None:
            return
        try:
            await self.provider_attempt_record_observer(record)
        except Exception as exc:
            logger.warning("Provider attempt telemetry finalizer failed for {}: {}", self.agent_type, exc)

    async def _run_pure_batch(self, calls: list[LLMToolCall], batch_limit: int) -> dict[int, Any]:
        if len(calls) < 2 or len(calls) > batch_limit:
            return {}
        for call in calls:
            tool = self.tools.get(call.name)
            required = _tool_required_args(self.tools, call.name, tool)
            if tool is None or tool.side_effect != "pure_read" or not tool.parallel_safe or any(n not in call.arguments or call.arguments.get(n) is None for n in required):
                return {}
        started = time.perf_counter()

        async def run_one(call: LLMToolCall) -> Any:
            tool = self.tools.get(call.name)
            if tool is None:
                raise ValueError(f"Tool not found: {call.name}")
            return await tool(**dict(call.arguments or {}))

        batch_task = asyncio.gather(*(run_one(c) for c in calls), return_exceptions=True)
        self._active_tool_task = batch_task
        try:
            return dict(enumerate(await batch_task))
        finally:
            self._usage_tool_time_ms += int((time.perf_counter() - started) * 1000)
            if self._active_tool_task is batch_task:
                self._active_tool_task = None

    def _append_skipped_tool_results(self, messages: list[LLMMessage], calls: Sequence[LLMToolCall], reason: str) -> None:
        role = self._tool_result_role
        messages.extend(LLMMessage(role=role, content=reason, tool_call_id=c.id, is_tool_result=True) for c in calls)

    async def _execute_tool_call(self, tool_call: LLMToolCall, tool_index: int, assistant_msg: LLMMessage, parallel_results: dict[int, Any], response: Any) -> str:
        historical_ids = _unresolved_persisted_result_part_ids(tool_call)
        exec_call = _rehydrate_persisted_result_part_call(tool_call, self._persisted_result_part_contents, self.workspace, str(self.usage_run_id) if self.usage_run_id else None, str(self.usage_task_id) if self.usage_task_id else None)
        unresolved_ids = _unresolved_persisted_result_part_ids(exec_call)
        resolved_marker = bool(historical_ids) and not unresolved_ids
        visible_call = _redact_unresolved_persisted_result_part_call(tool_call) if historical_ids else tool_call
        if assistant_msg.tool_calls:
            assistant_msg.tool_calls[tool_index] = visible_call
        await self.bus.publish(ToolCallMessage(agent_type=self.agent_type, tool_name=tool_call.name, arguments=visible_call.arguments, tool_call_id=tool_call.id))

        try:
            if unresolved_ids:
                raise _PersistedResultPartCorrectionError(exec_call, unresolved_ids)
            tool = self.tools.get(exec_call.name)
            if tool is None:
                raise ValueError(f"Tool not found: {exec_call.name}")
            required_args = _tool_required_args(self.tools, exec_call.name, tool)
            submit_owns = exec_call.name == "submit_result"
            if not exec_call.arguments and required_args:
                output_tokens = (getattr(response, "usage", None) or {}).get("output_tokens", 0)
                if output_tokens >= 8192:
                    raise ValueError(f"Tool call to '{tool_call.name}' has no arguments — the response was truncated at {output_tokens} output tokens. Your output is too long. Break the file into smaller parts and write them one at a time using apply_patch, or use a shorter response. Required arguments: {', '.join(required_args)}.")
                if not submit_owns:
                    raise _ToolInputCorrectionError(exec_call, required_argument_names=required_args, missing_argument_names=required_args)
            if not submit_owns and (missing := [n for n in required_args if n not in exec_call.arguments or exec_call.arguments.get(n) is None]):
                raise _ToolInputCorrectionError(exec_call, required_argument_names=required_args, missing_argument_names=missing)

            if resolved_marker:
                result: Any = {
                    "status": "already_ready", "accepted": True, "persisted": True,
                    "ready_part_ids": historical_ids, "do_not_rewrite_part_ids": historical_ids,
                    "next_action": "list_result_parts_then_submit",
                    "instruction": "The referenced same-run parts are already persisted. Do not execute the historical write again. List current parts once, write only missing or explicitly authorized rewrite ids, then submit the typed result.",
                }
            elif tool_index in parallel_results:
                result = parallel_results[tool_index]
                if isinstance(result, BaseException):
                    raise result
            else:
                started = time.perf_counter()
                tool_task = asyncio.create_task(tool(**exec_call.arguments))
                self._active_tool_task = tool_task
                try:
                    result = await tool_task
                finally:
                    self._usage_tool_time_ms += int((time.perf_counter() - started) * 1000)
                    if self._active_tool_task is tool_task:
                        self._active_tool_task = None

            if tool_call.name == "apply_patch" and isinstance(result, dict) and str(result.get("error") or "").strip():
                raise RuntimeError(str(result.get("error") or "").strip())
            if tool_call.name in ("apply_patch", "delete_file"):
                self._manifest_dirty = True
            if tool_call.name == "respond" and isinstance(result, dict) and result.get("status") == "ok":
                self._turn_reported = True

            outcome = normalize_tool_outcome(result, tool_call.name)
            if outcome.status == "ok" and assistant_msg.tool_calls:
                if not resolved_marker and isinstance(result, dict) and result.get("persisted") is True:
                    _remember_persisted_result_part_content(exec_call, self._persisted_result_part_contents)
                assistant_msg.tool_calls[tool_index] = visible_call if resolved_marker else exec_call
            await self.bus.publish(ToolResultMsg(agent_type=self.agent_type, tool_name=tool_call.name, result=result, error=outcome.error if outcome.status in {"failed", "blocked"} else None, tool_call_id=tool_call.id))
            if outcome.terminal:
                self._terminal_outcome, self._terminal_tool_name = outcome, tool_call.name
            return self._format_tool_result(result, tool_name=tool_call.name, tool_call_id=tool_call.id)
        except (_PersistedResultPartCorrectionError, _ToolInputCorrectionError) as correction:
            if isinstance(correction, _PersistedResultPartCorrectionError):
                if assistant_msg.tool_calls:
                    assistant_msg.tool_calls[tool_index] = _redact_unresolved_persisted_result_part_call(correction.tool_call)
                logger.info("Result-part history placeholder rejected for {} on agent {}; requested provider correction for parts={}", tool_call.name, self.agent_type, correction.payload["affected_part_ids"])
            else:
                logger.info("Incomplete tool input rejected for {} on agent {}; missing={}", tool_call.name, self.agent_type, correction.payload["missing_argument_names"])
            await self.bus.publish(ToolResultMsg(agent_type=self.agent_type, tool_name=tool_call.name, result=correction.payload, error=None))
            return self._format_tool_result(correction.payload, tool_name=tool_call.name, tool_call_id=tool_call.id)
        except asyncio.CancelledError:
            if not self._cancel_event.is_set():
                raise
            logger.info("Tool execution cancelled for {} on agent {}", tool_call.name, self.agent_type)
            error_msg = f"Interrupted while executing {tool_call.name}"
            await self.bus.publish(ToolResultMsg(agent_type=self.agent_type, tool_name=tool_call.name, result=None, error=error_msg, tool_call_id=tool_call.id))
            return error_msg
        except Exception as e:
            logger.error("Tool execution error for {}: {} | args={}", tool_call.name, str(e), tool_call.arguments)
            error_msg = _sanitize_provider_visible_text(f"Error executing {tool_call.name}: {str(e)}")
            await self.bus.publish(ToolResultMsg(agent_type=self.agent_type, tool_name=tool_call.name, result=None, error=error_msg, tool_call_id=tool_call.id))
            return error_msg

    async def _handle_tool_calls(self, response, user_message_id: str | None) -> None:
        max_iterations = self.config.max_tool_iterations
        iteration = 0
        current_messages = await self._build_messages()

        while response.tool_calls and iteration < max_iterations:
            iteration += 1
            round_results: list[str] = []
            logger.debug("Tool iteration {} for agent: {}, tool_calls: {}", iteration, self.agent_type, len(response.tool_calls))
            assistant_msg = LLMMessage(role="assistant", content=response.content or "", tool_calls=[LLMToolCall(id=c.id, name=c.name, arguments=dict(c.arguments or {})) for c in response.tool_calls], thinking=response.thinking)
            current_messages.append(assistant_msg)

            batch_limit = self.config.max_tool_calls_per_round
            parallel_results = await self._run_pure_batch(list(response.tool_calls), batch_limit)
            for tool_index, tool_call in enumerate(response.tool_calls):
                overflow_tool = self.tools.get(tool_call.name)
                if tool_index >= batch_limit and (overflow_tool is None or overflow_tool.side_effect not in {"pure_read", "terminal"}):
                    result_str = f"Tool call skipped: this round exceeded the maximum batch of {batch_limit} and this tool is not read-only. Use the results already returned, then request this call again in the next round."
                    await self.bus.publish(ToolResultMsg(agent_type=self.agent_type, tool_name=tool_call.name, result=None, error=result_str, tool_call_id=tool_call.id))
                else:
                    await self._set_status(AgentStatus.RUNNING_TOOL)
                    result_str = await self._execute_tool_call(tool_call, tool_index, assistant_msg, parallel_results, response)
                current_messages.append(LLMMessage(role=self._tool_result_role, content=result_str, tool_call_id=tool_call.id, is_tool_result=True))
                round_results.append(result_str)

                if self._terminal_outcome is not None:
                    self._append_skipped_tool_results(current_messages, response.tool_calls[tool_index + 1 :], "Tool call skipped: a terminal result already ended this turn.")
                    self._conversation_history = [m for m in current_messages if m.role != "system"]
                    await self._publish_response(canonical_terminal_message(self._terminal_outcome), user_message_id)
                    return
                if self._cancel_event.is_set():
                    logger.info("Tool loop cancelled for agent {} after {}", self.agent_type, tool_call.name)
                    self._append_skipped_tool_results(current_messages, response.tool_calls[tool_index + 1 :], "Tool call not run: the turn was interrupted.")
                    self._conversation_history = [m for m in current_messages if m.role != "system"]
                    await self._publish_notice("Interrupted", kind="interrupt")
                    await self._set_status(AgentStatus.IDLE)
                    return
                if self._turn_reported:
                    self._conversation_history = [m for m in current_messages if m.role != "system"]
                    return

            if self._progress_monitor.observe(round_results) == "replan":
                current_messages.append(LLMMessage(role="user", content="<progress_check>连续多轮工具结果没有新增证据、产物或状态变化。不要重复相同调用；请基于现有结果提交、明确报告阻塞，或选择不同的最小必要动作。此提示不代表任务已完成。</progress_check>"))
                await self._publish_notice("检测到重复工具结果，已要求 Agent 重新规划下一步。")

            await self._set_status(AgentStatus.THINKING)
            if self.context_rebuilder is None:
                current_messages = await self._compact_history(current_messages)
            response = await self._run_timed_chat(current_messages, self.tools.get_definitions(), user_message_id, phase="tool_followup", stream_idle_timeout_seconds=getattr(self._current_message, "provider_stream_idle_timeout_seconds", None))
            if getattr(response, "thinking", None) and not getattr(response, "streamed", False):
                await self._publish_response("", user_message_id, streaming=True, thinking=response.thinking)
            if self._cancel_event.is_set():
                self._conversation_history = [m for m in current_messages if m.role != "system"]
                await self._publish_notice("Interrupted", kind="interrupt")
                await self._set_status(AgentStatus.IDLE)
                return

        if iteration >= max_iterations and bool(response.tool_calls) and not self._turn_reported:
            await self._publish_response(AGENT_TURN_CONTINUATION_REQUIRED, user_message_id, internal=True)
        elif response.content and not self._turn_reported:
            self._buffered_main_response = response.content
            current_messages.append(LLMMessage(role="assistant", content=response.content))
            await self._publish_response(response.content, user_message_id)
        self._conversation_history = [m for m in current_messages if m.role != "system"]
        if iteration >= max_iterations:
            logger.warning("Max tool iterations reached for agent: {}", self.agent_type)

    async def _compact_and_retain(self, messages: list[LLMMessage]) -> list[LLMMessage]:
        compacted = await self._compact_history(messages)
        if compacted is not messages:
            self._conversation_history = [m for m in compacted if m.role != "system"]
        return compacted

    async def _compact_history(self, messages: list[LLMMessage]) -> list[LLMMessage]:
        compacted = await self._compact_working_memory_async(messages)
        if compacted is not messages and self._turn_floor is not None:
            retained = {id(m) for m in compacted}
            earlier = [m for m in messages[1:] if not _is_handoff_summary(m)][: self._turn_floor]
            self._turn_floor = sum(1 for m in earlier if id(m) in retained)
        return compacted

    def _estimate_message_tokens(self, messages: list[LLMMessage]) -> int:
        return _estimate_tokens(messages, include_thinking=bool(getattr(self.llm_provider, "replays_thinking", False)))

    def _commit_handoff_payload(self, payload: dict[str, Any]) -> LLMMessage:
        self._compaction_sequence += 1
        payload["sequence"] = self._compaction_sequence
        self._handoff_summary = payload
        self._persist_handoff_summary(payload)
        return LLMMessage(role="user", content=_render_handoff_summary(payload))

    def _compact_working_memory(self, messages: list[LLMMessage]) -> list[LLMMessage]:
        if not messages or self._estimate_message_tokens(messages) <= self._working_memory_limit():
            return messages
        compacted = _compact_messages_for_working_memory(messages, target_tokens=int(self._working_memory_limit() * self.config.working_memory_compaction_target_ratio), task_context=self.active_task_identity, include_thinking=bool(getattr(self.llm_provider, "replays_thinking", False)))
        if compacted is messages:
            return messages
        if (summary_msg := next((m for m in compacted if _is_handoff_summary(m)), None)) is not None:
            try:
                payload = json.loads(str(summary_msg.content).split("\n", 1)[1].rsplit("\n", 1)[0])
            except (IndexError, TypeError, ValueError, json.JSONDecodeError):
                payload = _build_handoff_summary(messages[1:], task_context=self.active_task_identity)
            compacted[compacted.index(summary_msg)] = self._commit_handoff_payload(payload)
        logger.info("Working memory compacted for {}: {} -> {} messages; handoff_sequence={}", self.agent_type, len(messages), len(compacted), self._compaction_sequence)
        return compacted

    async def _request_model_handoff_summary(self, messages: Sequence[LLMMessage]) -> dict[str, Any] | None:
        summary_messages = [
            LLMMessage(
                role="system",
                content=(
                    "You are the context-compaction handoff writer. Return one JSON object with exactly these top-level keys: "
                    "progress, decisions, constraints, remaining_work, critical_refs. Each value is a short array of strings. "
                    "Summarize only facts present in the transcript. Preserve exact refs from structured tool arguments/results; "
                    "never invent ids or claim a tool was run when it was not. State the active task and unfinished tool protocol "
                    "in remaining_work. Update previous handoff summaries with the newly evicted history. Retain unresolved "
                    "exceptions and uncertainties; do not turn missing evidence into a confirmed finding. The recent working "
                    "exchanges remain available separately."
                ),
            ),
            LLMMessage(role="user", content=f"<active_task>\n{_compact_dumps(self.active_task_identity or {})}\n</active_task>\n<compaction_transcript>\n{_compact_dumps(_serialize_messages_for_payload(messages, include_images=False))}\n</compaction_transcript>"),
        ]
        if self._estimate_message_tokens(summary_messages) > self._context_window_for_request() - self._output_limit_for_request() - _SAFETY_BUFFER:
            logger.warning("Complete handoff input exceeds context for {}; preserving history", self.agent_type)
            return None
        orig_provider, orig_model = self.llm_provider, self.provider_admission_model
        had_resolved, orig_resolved = hasattr(self, "usage_resolved_model"), getattr(self, "usage_resolved_model", None)
        if summary_model := self.config.context_compaction_model:
            self.llm_provider = copy.copy(orig_provider)
            self.llm_provider.model = self.provider_admission_model = self.usage_resolved_model = summary_model
        try:
            response = await self._chat_with_retries(summary_messages, None, f"compaction-{self._compaction_sequence + 1}", phase="context_compaction", stream_idle_timeout_seconds=None, reasoning_enabled=False)
        except Exception as exc:
            logger.warning("Model handoff summary failed for {}: {}", self.agent_type, exc)
            return None
        finally:
            self.llm_provider, self.provider_admission_model = orig_provider, orig_model
            if had_resolved:
                self.usage_resolved_model = orig_resolved
            elif hasattr(self, "usage_resolved_model"):
                del self.usage_resolved_model
        if getattr(response, "stop_reason", None) in {"max_tokens", "refusal", "model_context_window_exceeded"}:
            return None
        content = str(getattr(response, "content", "") or "").strip()
        if not content:
            return None
        parsed = _json_object(content)
        if parsed is None and content.startswith("```") and content.endswith("```"):
            body = content.split("\n", 1)[1] if "\n" in content else ""
            parsed = _json_object(body.rsplit("\n", 1)[0] if "\n" in body else body)
        required = ("progress", "decisions", "constraints", "remaining_work", "critical_refs")
        if parsed is None or any(k not in parsed for k in required):
            return None
        normalized: dict[str, Any] = {k: [str(x) for x in (parsed.get(k) or ()) if str(x).strip()] if isinstance(parsed.get(k), (list, tuple)) else ([str(parsed[k])] if parsed.get(k) else []) for k in required}
        return {**normalized, "version": 1, "source": "model", "sequence": self._compaction_sequence + 1}

    async def _compact_working_memory_async(self, messages: list[LLMMessage]) -> list[LLMMessage]:
        if not messages or self._estimate_message_tokens(messages) <= self._working_memory_limit():
            return messages
        target_tokens = int(self._working_memory_limit() * self.config.working_memory_compaction_target_ratio)
        payload = _build_handoff_summary(messages[1:], task_context=self.active_task_identity)
        baseline = _compact_messages_for_working_memory(messages, target_tokens=target_tokens, task_context=self.active_task_identity, handoff_payload=payload, include_thinking=bool(getattr(self.llm_provider, "replays_thinking", False)))
        retained_ids = {id(m) for m in baseline[2:]}
        evicted = [m for m in messages[1:] if id(m) not in retained_ids and not _is_handoff_summary(m)]
        if not evicted:
            return messages
        if not any(_is_handoff_summary(m) for m in baseline):
            self._report_evicted(evicted)
            return baseline
        if self.config.context_compaction_strategy == "structured_handoff":
            payload["source"] = "structured_handoff"
        else:
            model_summary = await self._request_model_handoff_summary([m for m in messages[1:] if id(m) not in retained_ids])
            if model_summary is None:
                logger.warning("Handoff unavailable for {}; leaving working history unchanged", self.agent_type)
                return messages
            for key in ("progress", "decisions", "constraints", "remaining_work"):
                payload[key] = list(model_summary.get(key) or ())
            payload["source"] = "model"
        declared = [v for v in (str(c).strip() if payload["source"] == "model" else _bounded_text(c) for c in (self.active_task_identity or {}).get("constraints") or ()) if v]
        if payload["source"] != "model":
            payload["constraints"] = [item for item in payload["constraints"] if item not in declared][-12:]
        payload["constraints"].extend(v for v in declared if v not in payload["constraints"])
        baseline = [messages[0], self._commit_handoff_payload(payload), *baseline[2:]]
        logger.info("Context compaction for {}: estimated_tokens={} -> {}; trigger={}; target={}; source={}", self.agent_type, self._estimate_message_tokens(messages), self._estimate_message_tokens(baseline), self._working_memory_limit(), target_tokens, payload["source"])
        self._report_evicted(evicted)
        return baseline

    def _report_evicted(self, evicted: list[LLMMessage]) -> None:
        if self.on_evicted is not None and evicted:
            self.on_evicted(list(evicted))

    def _persist_handoff_summary(self, payload: Mapping[str, Any]) -> None:
        run_id = str(self.usage_run_id or "").strip() if self.persist_handoff_summary else ""
        if not run_id:
            return
        path = agent_session_handoff_path(self.workspace, run_id, str(self.agent_type))
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix(path.suffix + ".tmp")
        temporary.write_text(_compact_dumps({"version": 1, "run_id": run_id, "agent_type": str(self.agent_type), "summary": dict(payload)}) + "\n", encoding="utf-8")
        temporary.replace(path)

    def _record_token_usage(
        self, messages: list[LLMMessage], response: Any, *, phase: str, status: str, error: str | None, attempt: int = 1, retry: bool = False,
        attempt_disposition: str | None = None, retry_decision: str | None = None, guard: bool = False, error_class: str | None = None,
        tool_definitions: list[dict] | None = None, duration_ms: int | None = None, raw_output: str | None = None,
    ) -> dict[str, Any]:
        raw_usage = getattr(response, "usage", None)
        usage = raw_usage if isinstance(raw_usage, dict) else {}
        p_in, p_out = usage.get("input_tokens", usage.get("prompt_tokens")), usage.get("output_tokens", usage.get("completion_tokens"))
        if p_in is not None and p_out is not None:
            input_tokens, output_tokens, usage_source = int(p_in), int(p_out), "provider"
        else:
            input_tokens, output_tokens, usage_source = self._estimate_message_tokens(messages), _estimate_response_tokens(response), "estimated"
        self._usage_totals["input_tokens"] += input_tokens
        self._usage_totals["output_tokens"] += output_tokens

        thinking_text = str(getattr(response, "thinking", "") or "")
        run_id = str(self.usage_run_id or self.agent_type)
        ser_started = time.perf_counter()
        ser_msgs = _compact_dumps(_serialize_messages_for_payload(messages, include_images=True))
        ser_tools = _compact_dumps(tool_definitions or [])
        ser_ms = int((time.perf_counter() - ser_started) * 1000)
        pre_req, pre_msg, pre_tool = _sha256_text(f"{ser_msgs}\n{ser_tools}"), _sha256_text(ser_msgs), _sha256_text(ser_tools)
        rm = response.request_metrics if isinstance(getattr(response, "request_metrics", None), dict) else {}
        observed = bool(rm.get("request_fingerprint") and rm.get("message_fingerprint") and rm.get("tool_schema_fingerprint"))
        prompt_details = usage["prompt_tokens_details"] if isinstance(usage.get("prompt_tokens_details"), dict) else {}
        cached_in = int(usage.get("cache_read_input_tokens", usage.get("cached_input_tokens", prompt_details.get("cached_tokens", 0))) or 0)
        cache_write_in = int(usage.get("cache_creation_input_tokens", usage.get("cache_write_input_tokens", 0)) or 0)
        manifest_ref = getattr(self, "usage_context_manifest_ref", None)
        call_id = getattr(self, "usage_provider_call_id", None) or (Path(str(manifest_ref)).stem if manifest_ref else None)
        queue_wait_ms, ctx_build_ms, tool_time_ms = self._usage_queue_wait_ms, self._usage_context_build_ms, self._usage_tool_time_ms
        self._usage_queue_wait_ms = self._usage_context_build_ms = self._usage_tool_time_ms = 0
        provider_active_ms = getattr(response, "provider_active_ms", None)
        record: dict[str, Any] = {
            "timestamp": datetime.now().astimezone().isoformat(), "run_id": run_id, "task_id": str(self.usage_task_id or "") or None,
            "agent_id": str(self.agent_type), "stage": str(getattr(self, "usage_stage", "") or phase), "phase": phase,
            "turn_kind": "guard" if guard or phase.startswith("guard") else "tool_followup" if phase == "tool_followup" else str(getattr(self._current_message, "turn_kind", "task_initial")),
            "provider": self.llm_provider.__class__.__name__, "model": self.llm_provider.model or "unknown",
            "status": status, "error": error, "error_class": error_class, "attempt": attempt, "retry": retry,
            "attempt_disposition": attempt_disposition, "retry_decision": retry_decision, "guard": guard or phase.startswith("guard"),
            "message_count": len(messages), "message_chars": int(rm.get("message_chars", len(ser_msgs)) or 0),
            "tool_schema_chars": int(rm.get("tool_schema_chars", len(ser_tools)) or 0),
            "request_chars": int(rm.get("request_chars", len(ser_msgs) + len(ser_tools)) or 0),
            "request_fingerprint": str(rm.get("request_fingerprint") or pre_req),
            "message_fingerprint": str(rm.get("message_fingerprint") or pre_msg),
            "tool_schema_fingerprint": str(rm.get("tool_schema_fingerprint") or pre_tool),
            "request_metric_source": "provider_adapter_payload" if observed else "agent_pre_adapter",
            "provider_request_representation": rm.get("representation"),
            "pre_adapter_request_fingerprint": pre_req, "pre_adapter_message_fingerprint": pre_msg,
            "pre_adapter_tool_schema_fingerprint": pre_tool, "pre_adapter_message_chars": len(ser_msgs), "pre_adapter_tool_schema_chars": len(ser_tools),
            "provider_call_id": call_id, "context_manifest_ref": manifest_ref,
            "provider_call_ref": getattr(self, "usage_provider_call_ref", None) or manifest_ref,
            "provider_call_hash": getattr(self, "usage_provider_call_hash", None),
            "provider_request_sent": bool(getattr(self, "usage_provider_request_sent", True)),
            "attempt_kind": str(getattr(self, "usage_attempt_kind", None) or "provider_request"),
            "round_reason": getattr(self, "usage_round_reason", None) or self._round_reason_for_phase(phase, attempt),
            "reason_source": getattr(self, "usage_reason_source", None) or "agent_loop",
            "rebuild_count": int(getattr(self, "usage_rebuild_count", 0) or 0),
            **{k: getattr(self, f"usage_{k}", None) for k in ("logical_round_id", "parent_provider_call_id", "context_manifest_version", "pre_send_guard_status", "execution_profile_id", "execution_profile_version", "execution_profile_sha256", "task_priority", "expected_duration_ms")},
            **{k: int(getattr(self, f"usage_{k}", 0) or 0) for k in _USAGE_CHAR_METRICS},
            "response_tool_call_count": len(getattr(response, "tool_calls", None) or ()),
            "stop_reason": getattr(response, "stop_reason", None), "output_limit": self._output_limit_for_request(),
            "response_text_chars": len(str(getattr(response, "content", "") or "")),
            "response_thinking_chars": len(thinking_text), "response_thinking_tokens_estimate": _estimate_text_tokens(thinking_text),
            "duration_ms": duration_ms, "queue_wait_ms": queue_wait_ms, "context_build_ms": ctx_build_ms, "serialization_ms": ser_ms,
            "ttft_ms": getattr(response, "ttft_ms", None),
            "provider_active_ms": provider_active_ms if provider_active_ms is not None else duration_ms, "tool_time_ms": tool_time_ms,
            "resolved_provider_route": getattr(self, "usage_resolved_provider_route", "inherit"),
            "resolved_model": getattr(self, "usage_resolved_model", self.llm_provider.model or "unknown"),
            "input_tokens": input_tokens, "cached_input_tokens": cached_in, "cache_write_input_tokens": cache_write_in,
            "uncached_input_tokens": max(0, input_tokens - cached_in - cache_write_in), "output_tokens": output_tokens,
            "total_tokens": input_tokens + output_tokens, "usage_source": usage_source,
            "agent_cumulative_input_tokens": self._usage_totals["input_tokens"], "agent_cumulative_output_tokens": self._usage_totals["output_tokens"],
        }
        if raw_output is not None:
            record["raw_output"] = raw_output
        return UsageLedger(self.workspace, run_id).record_attempt(**record)

    def _format_tool_result(self, result: Any, *, tool_name: str = "tool", tool_call_id: str = "result") -> str:
        filtered: dict[str, Any] | None = None
        if isinstance(result, dict):
            filtered = {k: v for k, v in result.items() if not str(k).startswith("_ui_") and str(k) != "completion_summary"}
            rendered = json.dumps(filtered, ensure_ascii=False, default=str)
        else:
            rendered = result if isinstance(result, str) else json.dumps(result, ensure_ascii=False, default=str)
        rendered = _sanitize_provider_visible_text(rendered)
        max_chars = self.config.max_tool_result_chars
        if len(rendered) <= max_chars:
            return rendered

        if tool_name in {"open_artifact", "open_tool_result"} and filtered is not None and isinstance(result.get("ref"), str) and isinstance(result.get("content"), str) and all(isinstance(result.get(k), int) for k in ("offset", "total", "returned")):
            page, content, low, high, fitted = dict(filtered), result["content"], 0, len(result["content"]), None
            while low <= high:
                size = (low + high) // 2
                end = result["offset"] + size
                page.update(content=content[:size], returned=size, truncated=end < result["total"], next_offset=end if end < result["total"] else None)
                encoded = _sanitize_provider_visible_text(json.dumps(page, ensure_ascii=False, default=str))
                if len(encoded) <= max_chars:
                    if size > 0:
                        fitted = encoded
                    low = size + 1
                else:
                    high = size - 1
            if fitted is not None:
                return fitted

        readable = self.tools.get("open_tool_result") is not None
        if not readable and isinstance(result, dict) and result.get("status") == "correction_required":
            return rendered
        opaque_ref = self.artifact_gateway.short_handle(self.artifact_gateway.persist_internal("tool-result", f"{_safe_id_part(self.agent_type)}:{_safe_id_part(tool_call_id)}", rendered)) if readable else None
        preview_chars = max(0, max_chars - 1024)
        while True:
            preview = rendered[:preview_chars]
            envelope: dict[str, Any] = {"truncated": True, "tool": tool_name, "original_chars": len(rendered), "preview_chars": len(preview), "preview": preview}
            if readable:
                envelope.update(
                    full_result_ref=opaque_ref, preview_offset=0, preview_end_offset=len(preview), next_offset=len(preview), recommended_limit=8000,
                    instruction="如需剩余内容，调用 open_tool_result，ref 使用 full_result_ref，offset 使用 next_offset，省略 limit 即按 8000 字符读取；已有内容仍在上下文时无需重读；压缩后遗失内容时可重读原引用。",
                )
            else:
                envelope["instruction"] = "结果过长，只显示开头部分，其余内容本回合读不到；需要时换用更具体的参数重新调用该工具。"
            encoded = json.dumps(envelope, ensure_ascii=False)
            if len(encoded) <= max_chars or preview_chars == 0:
                return encoded
            preview_chars = max(0, preview_chars - (len(encoded) - max_chars))

    async def _set_status(self, status: AgentStatus) -> None:
        self._status = status
        if agent_is_working(status):
            self._turn_complete_event.clear()
        else:
            self._turn_complete_event.set()
        await self.bus.publish(StatusChange(agent_type=self.agent_type, status=AgentStatus.DEBUG_MODE if self._debug_mode else status))

    def set_debug_mode(self, enabled: bool) -> None:
        self._debug_mode = enabled
        (self.bus.unsubscribe if enabled else self.bus.subscribe)(UserMessage, self._bus_callback)
        logger.info("Debug mode {} for agent: {} ({})", "enabled" if enabled else "disabled", self.agent_type, "unsubscribed from bus" if enabled else "re-subscribed to bus")

    @property
    def debug_mode(self) -> bool:
        return self._debug_mode

    async def _get_cached_system_prompt(self) -> str:
        if self._system_prompt_override is not None:
            return self._system_prompt_override
        agent_str = self._get_agent_type_str()
        logger.debug("Loading system prompt for agent: {}", self.agent_type)
        sig = (agent_str, self._prompt_loader.get_signature(agent_str), bool(self._manifest_manager and self.agent_id != "main"))
        if self._cached_system_prompt is not None and self._cached_system_prompt_signature == sig:
            return self._cached_system_prompt
        parts = [self._prompt_loader.load_prompt(agent_str)]
        if shared := self._prompt_loader.load_shared_context():
            parts.append(shared)
        if self._manifest_manager and self.agent_id != "main":
            parts.append("\n\n[Manifest]\n你可以在需要时使用 manifest 了解当前本地提供了哪些文件。文件描述应简短，更复杂的关系、依赖、协作说明写在自由文本区。只有在本轮结束前，才重点补充 manifest 的自由文本区。")
        self._cached_system_prompt, self._cached_system_prompt_signature = "\n\n".join(parts), sig
        return self._cached_system_prompt

    async def _get_system_prompt(self) -> str:
        prompt = await self._get_cached_system_prompt()
        if self.tools is None or not self.tools.get_all():
            return prompt
        return f"{prompt}\n\n[工具调用]\n每轮最多发起 {self.config.max_tool_calls_per_round} 个工具调用。超出部分里只读的调用会依次执行；会改动内容的调用会被跳过，需要在下一轮重新发起。提交最终结果不受这个批次上限限制，但仍要通过结果校验。"

    def _with_live_task_state(self, messages: list[LLMMessage]) -> list[LLMMessage]:
        state = self._build_task_state_section()
        return [*messages, LLMMessage(role="user", content=f"<runtime_task_state>\n{state}\n</runtime_task_state>")] if state and messages else messages

    async def _build_messages(self) -> list[LLMMessage]:
        sanitized = [replace(m, content=m.content or "") for m in self._conversation_history]
        if self._handoff_summary and not any(_is_handoff_summary(m) for m in sanitized):
            sanitized.insert(0, LLMMessage(role="user", content=_render_handoff_summary(self._handoff_summary)))
        return [LLMMessage(role="system", content=await self._get_system_prompt(), cache_control=True), *sanitized]

    def _build_task_state_section(self) -> str:
        task_board = self._task_board or getattr(self._loop_manager, "_task_board", None)
        if task_board is None:
            return ""

        def merge(primary, fallback):
            seen, out = set(), []
            for t in (*primary, *fallback):
                key = (t.task_id, t.source_agent, t.target_agent)
                if key not in seen:
                    seen.add(key)
                    out.append(t)
            return out

        todolist = merge(task_board.get_todolist(self.agent_type, session_id=self._current_session_id), task_board.get_todolist(self.agent_type))
        waitlist = merge(task_board.get_waitlist(self.agent_type, session_id=self._current_session_id), task_board.get_waitlist(self.agent_type))
        if not todolist and not waitlist:
            return ""
        status_map = {TaskStatus.PENDING: "待处理", TaskStatus.IN_PROGRESS: "进行中", TaskStatus.FAILED: "失败", TaskStatus.CANCELLED: "已取消"}

        def fmt(tasks, is_waitlist: bool) -> list[str]:
            inc = [t for t in tasks if t.status != TaskStatus.COMPLETED]
            done = sorted((t for t in tasks if t.status == TaskStatus.COMPLETED), key=lambda t: t.completed_at or datetime.min, reverse=True)[:10]
            rows = [f"  - task_id={t.task_id} 等待{t.target_agent} {t.brief}" if is_waitlist else f"  - task_id={t.task_id} {status_map.get(t.status, t.status.value)} {t.brief}" for t in inc]
            rows.extend(f"  - task_id={t.task_id} 等待{t.target_agent} {t.brief} (已完成)" if is_waitlist else f"  - task_id={t.task_id} 已完成 {t.brief}" for t in done)
            return rows

        lines = ["\n[当前任务]"]
        if todolist:
            lines.extend(["待办:", *fmt(todolist, False)])
        if waitlist:
            lines.extend(["等待:", *fmt(waitlist, True)])
        return "\n".join(lines)

    def _get_agent_type_str(self) -> str:
        return self.agent_id
