"""Agent Loop - core agent processing engine."""

from __future__ import annotations

import asyncio
import contextlib
import copy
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

if TYPE_CHECKING:
    from .manager import LoopManager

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
from ...interfaces.types import (
    ToolResult as ToolResultMsg,
)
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
from ..runtime_errors import (
    RuntimeErrorPolicy,
    classify_runtime_error,
    runtime_error_details,
)
from ..tools.manifest_tool import ManifestManager, ManifestTool
from ..tools.outcomes import (
    ToolOutcome,
    canonical_terminal_message,
    normalize_tool_outcome,
)
from ..tools.registry import ToolRegistry
from ..usage_ledger import UsageLedger
from .bus import MessageBus

# Character-class token heuristic.  A flat 0.3 tokens/char undercounted
# Chinese report prose, fact tables and evidence JSON by about 2x against
# MiMo-V2.5-Pro, Qwen3 and DeepSeek-V3 BPE vocabularies; see
# scripts/benchmarks/request_token_estimate.py.  These coefficients keep that
# content within about 10% and err high on ASCII schemas and code.  BPE
# merges a run of whitespace (indentation, blank lines) into about one token,
# so a run counts once instead of per character; per-character counting made
# indented JSON about 1.23x its real size.
_TOKENS_PER_NON_ASCII_CHAR = 0.72
_TOKENS_PER_ASCII_DIGIT = 1.0
_TOKENS_PER_ASCII_LETTER = 0.22
_TOKENS_PER_ASCII_OTHER = 0.5
_ASCII_DIGITS = b"0123456789"
_ASCII_LETTERS = b"ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz"
_TOKENS_PER_WHITESPACE_RUN = 1.0
_WHITESPACE_RUN = re.compile(r"[ \t\r\n]{2,}")
_SAFETY_BUFFER = 1024  # Per-request framing overhead not covered by estimates
_RESULT_PART_TOOLS = frozenset({"write_result_part", "write_result_parts"})
_RESULT_PART_COMPACTION_THRESHOLD = 256
_PERSISTED_RESULT_PART_MARKER = re.compile(
    r"^<persisted_result_part(?: [^>]*)?>$"
)

# A handoff summary is deliberately a normal model-facing message.  Older
# compaction used a first-message snippet plus regex-extracted ids and a
# ``checkpoint_ref``/``open_tool_result`` escape hatch.  That made compaction
# depend on incidental prose and encouraged the model to reopen old output.  A
# bounded structured handoff instead carries the durable decision state and
# the current task boundary.  Compaction rewrites the retained conversation:
# the summary replaces the evicted units there too, so the next request
# starts from the same prefix and the same units are not summarized twice.
_HANDOFF_SUMMARY_MARKER = "<context_handoff_summary>"
_HANDOFF_SUMMARY_END = "</context_handoff_summary>"

# Reaching a bounded tool slice is not a terminal Agent state. Workflow
# orchestration uses this signal to continue with the same durable identity.
AGENT_TURN_CONTINUATION_REQUIRED = "AGENT_TURN_CONTINUATION_REQUIRED"
AGENT_MAX_TOKENS_CONTINUATION_REQUIRED = (
    "AGENT_MAX_TOKENS_CONTINUATION_REQUIRED"
)
# Deterministic local outcome used when a typed Capability context cannot fit
# the Provider window even after a lossless rebase.  It is intentionally not a
# Provider error: no network request was sent and callers may persist a legal
# continuation/blocked state from the current typed capsule.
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
    """Detect repeated rounds that add no new observable tool result."""

    replan_after: int = 1
    _last_fingerprint: str | None = None
    _stagnant_rounds: int = 0

    def observe(self, results: list[str]) -> str | None:
        normalized = sorted(str(result).strip() for result in results if str(result).strip())
        fingerprint = hashlib.sha256(
            json.dumps(normalized, ensure_ascii=False).encode("utf-8")
        ).hexdigest()
        if fingerprint != self._last_fingerprint:
            self._last_fingerprint = fingerprint
            self._stagnant_rounds = 0
            return None
        self._stagnant_rounds += 1
        if self._stagnant_rounds >= self.replan_after:
            self._stagnant_rounds = 0
            return "replan"
        return None


def _remember_persisted_result_part_content(
    tool_call: LLMToolCall,
    contents: dict[str, str],
) -> None:
    """Keep exact persisted prose available for defensive history recovery."""

    if tool_call.name not in _RESULT_PART_TOOLS:
        return
    arguments = tool_call.arguments or {}
    if tool_call.name == "write_result_part":
        items = [arguments]
    else:
        items = arguments.get("parts", arguments.get("items", []))
    if not isinstance(items, list):
        return
    for item in items:
        if not isinstance(item, dict):
            continue
        content = item.get("content")
        if (
            not isinstance(content, str)
            or len(content) < _RESULT_PART_COMPACTION_THRESHOLD
        ):
            continue
        digest = hashlib.sha256(content.encode("utf-8")).hexdigest()
        contents[digest] = content


def _rehydrate_persisted_result_part_call(
    tool_call: LLMToolCall,
    contents: dict[str, str],
    workspace: Path | None = None,
    run_id: str | None = None,
    task_id: str | None = None,
) -> LLMToolCall:
    """Restore only an authentic historical marker before tool execution.

    Provider-visible schemas forbid sending these history-only placeholders.
    This recovery path exists solely as a defensive compatibility boundary:
    the exact digest and length must match cached prose or the marker's existing
    same-run, same-task draft. A fabricated, edited, cross-task, or missing-file
    marker remains unresolved for deterministic correction by AgentLoop.
    """

    def marker_field(marker: str, name: str) -> str | None:
        match = re.search(rf"(?:^| ){re.escape(name)}=([^ >]+)(?: |>)", marker)
        return match.group(1) if match is not None else None

    def load_marker_artifact(
        marker: str,
        *,
        expected_part_id: str | None = None,
    ) -> str | None:
        """Read only a same-workspace result-part draft named by its marker."""

        if workspace is None:
            return None
        artifact_ref = marker_field(marker, "artifact_ref")
        if not artifact_ref:
            return None
        relative = Path(artifact_ref)
        if relative.is_absolute():
            return None
        workspace_root = workspace.resolve()
        target = (workspace_root / relative).resolve()
        if not target.is_relative_to(workspace_root) or not target.is_file():
            return None
        target_relative = target.relative_to(workspace_root)
        parts = target_relative.parts
        if (
            len(parts) < 5
            or parts[:2] != ("Work", "runs")
            or "drafts" not in parts
            or target.suffix.casefold() != ".md"
        ):
            return None
        if run_id is not None and task_id is not None:
            expected_root = (
                workspace_root / "Work" / "runs" / run_id / "drafts" / task_id
            ).resolve()
            if not expected_root.is_relative_to(workspace_root):
                return None
            if not target.is_relative_to(expected_root):
                return None
        marker_part_id = marker_field(marker, "part_id")
        if (
            expected_part_id is not None
            and marker_part_id is not None
            and marker_part_id != expected_part_id
        ):
            return None
        part_id = expected_part_id or marker_part_id
        if part_id is not None and target.name != f"{part_id}.md":
            return None
        try:
            content = target.read_text(encoding="utf-8")
        except (OSError, UnicodeError):
            return None
        if "<persisted_result_part" in content.casefold():
            return None
        return content

    def remember(content: str) -> str:
        digest = hashlib.sha256(content.encode("utf-8")).hexdigest()
        contents[digest] = content
        return content

    def restore(value: Any) -> Any:
        if isinstance(value, list):
            return [restore(item) for item in value]
        if isinstance(value, dict):
            return {key: restore(item) for key, item in value.items()}
        if not isinstance(value, str):
            return value
        match = _PERSISTED_RESULT_PART_MARKER.fullmatch(value.strip())
        if match is None:
            return value
        digest = marker_field(value, "sha256")
        characters = marker_field(value, "characters")
        if (
            digest is None
            or re.fullmatch(r"[0-9a-f]{64}", digest) is None
            or characters is None
            or re.fullmatch(r"[1-9][0-9]*", characters) is None
        ):
            return value
        content = contents.get(digest)
        marker_part_id = marker_field(value, "part_id")
        if content is None:
            artifact_content = load_marker_artifact(
                value,
                expected_part_id=marker_part_id,
            )
            if (
                artifact_content is not None
                and len(artifact_content) == int(characters)
                and hashlib.sha256(artifact_content.encode("utf-8")).hexdigest()
                == digest
            ):
                content = remember(artifact_content)
        if content is None or len(content) != int(characters):
            return value
        if hashlib.sha256(content.encode("utf-8")).hexdigest() != digest:
            return value
        return content

    def restore_result_part(item: Any) -> Any:
        if not isinstance(item, dict):
            return restore(item)
        return {key: restore(value) for key, value in item.items()}

    arguments = dict(tool_call.arguments or {})
    if tool_call.name == "write_result_part":
        restored_arguments = restore_result_part(arguments)
    elif tool_call.name == "write_result_parts":
        argument_key = "parts" if isinstance(arguments.get("parts"), list) else "items"
        items = arguments.get(argument_key)
        restored_arguments = {key: restore(value) for key, value in arguments.items()}
        if isinstance(items, list):
            restored_arguments[argument_key] = [
                restore_result_part(item) for item in items
            ]
    else:
        restored_arguments = restore(arguments)
    return LLMToolCall(
        id=tool_call.id,
        name=tool_call.name,
        arguments=restored_arguments,
    )


def _unresolved_persisted_result_part_ids(tool_call: LLMToolCall) -> list[str]:
    """Return result-part ids whose content still contains an internal marker."""

    if tool_call.name not in _RESULT_PART_TOOLS:
        return []
    arguments = tool_call.arguments or {}
    if tool_call.name == "write_result_part":
        items = [arguments]
    else:
        items = arguments.get("parts", arguments.get("items", []))
    if not isinstance(items, list):
        return []
    affected: list[str] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        content = item.get("content")
        if (
            isinstance(content, str)
            and "<persisted_result_part" in content.casefold()
        ):
            part_id = str(item.get("part_id") or "").strip()
            affected.append(part_id or "<unknown>")
    return list(dict.fromkeys(affected))


def _redact_unresolved_persisted_result_part_call(
    tool_call: LLMToolCall,
) -> LLMToolCall:
    """Sanitize rejected marker text without creating a malformed history call."""

    rejected_content = (
        "[Rejected internal history marker. Regenerate complete reader-visible prose "
        "before retrying this part.]"
    )
    arguments = dict(tool_call.arguments or {})
    if tool_call.name == "write_result_part":
        content = arguments.get("content")
        if (
            isinstance(content, str)
            and "<persisted_result_part" in content.casefold()
        ):
            arguments["content"] = rejected_content
    elif tool_call.name == "write_result_parts":
        argument_key = "parts" if isinstance(arguments.get("parts"), list) else "items"
        items = arguments.get(argument_key)
        if isinstance(items, list):
            redacted_items = []
            for item in items:
                if not isinstance(item, dict):
                    redacted_items.append(item)
                    continue
                redacted = dict(item)
                content = redacted.get("content")
                if (
                    isinstance(content, str)
                    and "<persisted_result_part" in content.casefold()
                ):
                    redacted["content"] = rejected_content
                redacted_items.append(redacted)
            arguments[argument_key] = redacted_items
    return LLMToolCall(
        id=tool_call.id,
        name=tool_call.name,
        arguments=arguments,
    )


class _PersistedResultPartCorrection(RuntimeError):
    """A model copied an internal history placeholder instead of prose."""

    def __init__(self, tool_call: LLMToolCall, affected_part_ids: list[str]):
        self.tool_call = tool_call
        self.payload = {
            "status": "correction_required",
            "accepted": False,
            "problem": (
                "One or more result parts supplied an internal history placeholder "
                "instead of complete reader-visible prose."
            ),
            "affected_part_ids": affected_part_ids,
            "next_action": "list_result_parts_then_write_missing_or_rewrite_parts_once",
            "do_not_repeat_same_shape": True,
            "repair_instruction": (
                "Call list_result_parts once. Leave every ready part unchanged. "
                "For each missing or assigned rewrite part, call write_result_part "
                "with the complete intended reader-visible "
                "prose and evidence_ids. Never copy, construct, or submit an "
                "internal history placeholder or any digest from prior messages."
            ),
        }
        super().__init__(self.payload["problem"])


class _ToolInputCorrection(RuntimeError):
    """Return schema-oriented feedback without turning a repairable call into ERROR."""

    def __init__(
        self,
        tool_call: LLMToolCall,
        *,
        required_argument_names: list[str],
        missing_argument_names: list[str],
    ):
        self.tool_call = tool_call
        received_argument_names = sorted((tool_call.arguments or {}).keys())
        self.payload = {
            "status": "correction_required",
            "accepted": False,
            "tool_name": tool_call.name,
            "problem": (
                f"Tool input is incomplete: missing required arguments "
                f"{missing_argument_names}."
            ),
            "required_argument_names": required_argument_names,
            "missing_argument_names": missing_argument_names,
            "received_argument_names": received_argument_names,
            "next_action": f"call_{tool_call.name}_once_with_complete_arguments",
            "do_not_repeat_same_shape": True,
            "repair_instruction": (
                f"Call {tool_call.name} once with one native argument object containing "
                f"every required field: {required_argument_names}. Preserve already-valid "
                "values, fill only the missing fields, and do not retry the same incomplete "
                "argument shape. For durable report prose, call list_result_parts first and "
                "leave every ready part unchanged."
            ),
        }
        super().__init__(self.payload["problem"])


class _ProviderAttemptError(RuntimeError):
    """One provider attempt failed, optionally after visible output."""

    def __init__(self, original: BaseException, *, partial_output: bool):
        super().__init__(str(original))
        self.original = original
        self.partial_output = partial_output
        self.attempt_disposition = (
            ProviderRequestDisposition.ACCEPTED_OR_UNKNOWN
            if partial_output
            else provider_request_disposition(original)
        )


class _ProviderRequestError(RuntimeError):
    """A provider request cannot be retried again."""

    def __init__(
        self,
        original: BaseException,
        policy: RuntimeErrorPolicy,
        *,
        attempts: int,
        partial_output: bool,
        ambiguous: bool,
        attempt_disposition: ProviderRequestDisposition,
    ):
        self.original = original
        self.policy = policy
        self.attempts = attempts
        self.had_partial_output = partial_output
        self.ambiguous = ambiguous
        # Partial output is forensic telemetry only. Provider text has no
        # business effect until a typed result is validated and persisted, so
        # a failed attempt must not make the workflow run unrecoverable.
        self.partial_output = partial_output
        self.attempt_disposition = attempt_disposition.value
        retry_text = f"，已自动重试{attempts - 1}次仍失败" if attempts > 1 else ""
        partial_text = "；已丢弃未完成的流式响应" if partial_output else ""
        ambiguous_text = "；服务端接收状态未确认" if ambiguous and not partial_output else ""
        super().__init__(
            f"{policy.title}{retry_text}{partial_text}{ambiguous_text}：{original}"
        )


def _estimate_text_tokens(text: str) -> int:
    """Estimate BPE tokens for mixed Chinese/ASCII text by character class."""

    if not text:
        return 0
    ascii_bytes = text.encode("ascii", "ignore")
    non_ascii = len(text) - len(ascii_bytes)
    digits = len(ascii_bytes) - len(ascii_bytes.translate(None, _ASCII_DIGITS))
    letters = len(ascii_bytes) - len(ascii_bytes.translate(None, _ASCII_LETTERS))
    runs = _WHITESPACE_RUN.findall(text)
    other = len(ascii_bytes) - digits - letters - sum(len(run) for run in runs)
    return int(
        non_ascii * _TOKENS_PER_NON_ASCII_CHAR
        + digits * _TOKENS_PER_ASCII_DIGIT
        + letters * _TOKENS_PER_ASCII_LETTER
        + other * _TOKENS_PER_ASCII_OTHER
        + len(runs) * _TOKENS_PER_WHITESPACE_RUN
    )


# Conservative per-image budget estimate; providers bill images after resizing.
IMAGE_TOKEN_ESTIMATE = 1600


def _estimate_tokens(messages: list[LLMMessage]) -> int:
    """Estimated message tokens, plus per-message and per-call overhead."""
    total = 0
    for m in messages:
        total += 4  # Per-message overhead
        if m.content:
            total += _estimate_text_tokens(str(m.content))
        if getattr(m, "tool_calls", None):
            for tc in m.tool_calls:
                total += 20  # Tool call overhead
                if hasattr(tc, "arguments") and tc.arguments:
                    total += _estimate_text_tokens(str(tc.arguments))
        if getattr(m, "thinking", None) and m.thinking:
            total += _estimate_text_tokens(m.thinking)
        total += IMAGE_TOKEN_ESTIMATE * len(getattr(m, "images", ()) or ())
    return total


def _estimate_tool_definition_tokens(tool_definitions: Sequence[Mapping[str, Any]] | None) -> int:
    """Estimated tokens for the tool schemas sent beside the messages."""

    if not tool_definitions:
        return 0
    serialized = json.dumps(
        list(tool_definitions),
        ensure_ascii=False,
        sort_keys=True,
        default=str,
        separators=(",", ":"),
    )
    return _estimate_text_tokens(serialized) + 10 * len(tool_definitions)


def _sanitize_provider_visible_text(value: str) -> str:
    """Remove retired history tokens before any payload reaches a Provider.

    Old durable transcripts can legitimately contain the token. It remains in
    the retained history, but showing its spelling back to a model turns an
    internal storage protocol into an in-context example.
    """

    sanitized = re.sub(
        r"<persisted_result_part(?: [^>]*)?>",
        "[retired internal history token omitted]",
        value,
        flags=re.IGNORECASE,
    )
    return re.sub(
        r"persisted_result_part",
        "retired_internal_history_token",
        sanitized,
        flags=re.IGNORECASE,
    )


def _sanitize_provider_visible_value(value: Any) -> Any:
    if isinstance(value, str):
        return _sanitize_provider_visible_text(value)
    if isinstance(value, dict):
        return {
            _sanitize_provider_visible_text(str(key)): _sanitize_provider_visible_value(item)
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [_sanitize_provider_visible_value(item) for item in value]
    if isinstance(value, tuple):
        return tuple(_sanitize_provider_visible_value(item) for item in value)
    return value


def _tool_correction_payload(message: LLMMessage) -> dict[str, Any] | None:
    """Return one rejected structured tool result carried by a tool response."""

    if not message.is_tool_result or not message.content:
        return None
    try:
        payload = json.loads(message.content)
    except (TypeError, ValueError):
        return None
    if not isinstance(payload, dict):
        return None
    status = str(payload.get("status") or "").strip().casefold()
    if (
        status not in {"correction_required", "failed"}
        or payload.get("accepted") is not False
    ):
        return None
    if status == "failed" and not isinstance(payload.get("validation_errors"), list):
        return None
    return payload


def _provider_working_messages(
    messages: list[LLMMessage],
) -> list[LLMMessage]:
    """Remove rejected tool calls from the Provider-visible repair history.

    The retained history keeps the original tool call and paired correction
    result (until compaction evicts them).  Replaying that rejected call to the model,
    however, turns its invalid arguments into an in-context example and makes a
    repair turn likely to copy the same shape.  Provider working history therefore
    keeps successful tool protocol pairs but converts rejected pairs into ordinary
    user repair instructions with no malformed call arguments attached.
    """

    working: list[LLMMessage] = []
    index = 0
    while index < len(messages):
        message = messages[index]
        if message.role != "assistant" or not message.tool_calls:
            working.append(message)
            index += 1
            continue

        result_index = index + 1
        tool_results: list[LLMMessage] = []
        while result_index < len(messages) and messages[result_index].is_tool_result:
            tool_results.append(messages[result_index])
            result_index += 1
        results_by_id = {
            result.tool_call_id: result
            for result in tool_results
            if result.tool_call_id is not None
        }
        rejected: dict[str, dict[str, Any]] = {}
        for call in message.tool_calls:
            result = results_by_id.get(call.id)
            correction = (
                _tool_correction_payload(result) if result is not None else None
            )
            if correction is not None:
                rejected[call.id] = correction
        if not rejected:
            working.append(message)
            working.extend(tool_results)
            index = result_index
            continue

        retained_calls = [
            call for call in message.tool_calls if call.id not in rejected
        ]
        if message.content or retained_calls:
            working.append(
                LLMMessage(
                    role="assistant",
                    content=message.content,
                    tool_calls=retained_calls or None,
                    thinking=message.thinking,
                    cache_control=message.cache_control,
                )
            )
        working.extend(
            result
            for result in tool_results
            if result.tool_call_id not in rejected
        )
        later_task_boundary = any(
            later.role == "user"
            and (
                "<task_context>" in str(later.content or "")
                or "<task_boundary>" in str(later.content or "")
            )
            for later in messages[result_index:]
        )
        for call in message.tool_calls:
            if call.id not in rejected:
                continue
            correction_result = results_by_id[call.id]
            rejected_payload = rejected[call.id]
            terminal_or_historical = (
                str(rejected_payload.get("status") or "").casefold() == "failed"
                or later_task_boundary
            )
            if terminal_or_historical:
                correction_text = (
                    "This earlier rejected call and its invalid arguments were removed "
                    "from Provider working history. Keep any useful analysis, but rebuild "
                    "the tool arguments only from the current task schema and current "
                    "valid example. Do not copy the earlier argument shape or its stale "
                    "correction example."
                )
            else:
                correction_text = (
                    "The rejected tool call was removed from working history so "
                    "its invalid arguments are not an example to copy. Rebuild the "
                    "call from the current tool schema and apply this feedback:\n"
                    f"{correction_result.content}"
                )
            working.append(
                LLMMessage(
                    role="user",
                    content=(
                        f'<tool_input_correction tool_name="{call.name}">\n'
                        f"{correction_text}\n"
                        "</tool_input_correction>"
                    ),
                )
            )
        index = result_index

    return working


def _sanitize_provider_messages(
    messages: list[LLMMessage],
) -> list[LLMMessage]:
    """Return a protocol-equivalent Provider view with legacy tokens redacted."""

    return [
        LLMMessage(
            role=message.role,
            content=_sanitize_provider_visible_text(message.content or ""),
            tool_calls=(
                [
                    LLMToolCall(
                        id=_sanitize_provider_visible_text(call.id),
                        name=_sanitize_provider_visible_text(call.name),
                        arguments=_sanitize_provider_visible_value(call.arguments),
                    )
                    for call in message.tool_calls
                ]
                if message.tool_calls is not None
                else None
            ),
            tool_call_id=(
                _sanitize_provider_visible_text(message.tool_call_id)
                if message.tool_call_id is not None
                else None
            ),
            is_tool_result=message.is_tool_result,
            thinking=(
                _sanitize_provider_visible_text(message.thinking)
                if message.thinking is not None
                else None
            ),
            cache_control=message.cache_control,
            images=message.images,
        )
        for message in messages
    ]


def _estimate_response_tokens(response: Any) -> int:
    """Estimate all generated payload, including structured tool arguments."""

    content = str(getattr(response, "content", "") or "")
    thinking = str(getattr(response, "thinking", "") or "")
    tool_calls = [
        {
            "id": getattr(call, "id", None),
            "name": getattr(call, "name", None),
            "arguments": getattr(call, "arguments", None),
        }
        for call in (getattr(response, "tool_calls", None) or [])
    ]
    structured = (
        json.dumps(
            tool_calls,
            ensure_ascii=False,
            sort_keys=True,
            default=str,
            separators=(",", ":"),
        )
        if tool_calls
        else ""
    )
    return _estimate_text_tokens(content + thinking + structured)


def _trim_messages_to_budget(
    messages: list[LLMMessage],
    context_window: int = 128000,
    max_output: int = 4096,
) -> list[LLMMessage]:
    """Trim oldest messages to stay within context budget.

    Inspired by nanobot's SnipHistory: walk from the end, keep messages
    that fit within the budget, preserve user-turn boundaries.
    """
    budget = context_window - max_output - _SAFETY_BUFFER
    estimated = _estimate_tokens(messages)
    if estimated <= budget:
        return messages

    logger.info(
        "Context auto-compact: {} tokens exceed budget {} → trimming",
        estimated,
        budget,
    )

    # Always keep system message (index 0). Group the rest into protocol
    # atomic units so compaction never manufactures an orphan tool result or a
    # partial assistant tool-call example.
    system_msg = messages[0]
    rest = messages[1:]
    units = _atomic_history_units(rest)
    if not units:
        return [system_msg]

    # The latest complete unit is the active task boundary and must survive;
    # admit older complete units newest-first only when the whole unit fits.
    selected: list[list[LLMMessage]] = [units[-1]]
    kept_tokens = _estimate_tokens(units[-1])
    for unit in reversed(units[:-1]):
        unit_tokens = _estimate_tokens(unit)
        if kept_tokens + unit_tokens > budget:
            continue
        selected.insert(0, unit)
        kept_tokens += unit_tokens
    kept = [item for unit in selected for item in unit]

    # Always prepend system prompt
    result = [system_msg] + kept

    logger.info(
        "Context compacted: {} → {} messages ({} → ~{} tokens)",
        len(messages),
        len(result),
        estimated,
        _estimate_tokens(result),
    )
    return result


@dataclass(frozen=True)
class _TypedContextTrimResult:
    messages: list[LLMMessage]
    exhausted: bool = False
    reason: str | None = None


_MUTABLE_STATE_PREFIXES = ("<current_task_state>", "<runtime_task_state>")
_MAX_CACHE_BREAKPOINTS = 4  # Anthropic's per-request limit


def _with_rolling_cache_breakpoint(messages: list[LLMMessage]) -> list[LLMMessage]:
    """Mark the last history message before trailing mutable state as cacheable.

    The stable prefix already carries its own breakpoints; this one lets the
    next request reuse the append-only history too.  Providers without
    explicit cache control ignore the flag.
    """

    index = len(messages) - 1
    while index > 0 and str(messages[index].content or "").startswith(_MUTABLE_STATE_PREFIXES):
        index -= 1
    if index <= 0 or messages[index].cache_control:
        return messages
    if sum(1 for message in messages if message.cache_control) >= _MAX_CACHE_BREAKPOINTS:
        return messages
    marked = list(messages)
    marked[index] = replace(messages[index], cache_control=True)
    return marked


def _trim_typed_context_to_budget(
    messages: list[LLMMessage],
    *,
    context_window: int = 128000,
    max_output: int = 4096,
    tool_tokens: int = 0,
) -> _TypedContextTrimResult:
    """Trim a rebased typed context without splitting typed units.

    The stable system prefix, typed task-state/capsule messages, current user
    tail and latest complete tool unit are mandatory.  If those mandatory
    units alone exceed the Provider budget, return a deterministic exhausted
    result instead of dropping a capsule or truncating prose mid-unit.
    """

    if not messages:
        return _TypedContextTrimResult(messages=[])
    # Tool schemas travel in the same Provider request and consume the window.
    budget = max(
        0,
        int(context_window) - int(max_output) - int(tool_tokens) - _SAFETY_BUFFER,
    )
    if _estimate_tokens(messages) <= budget:
        return _TypedContextTrimResult(messages=messages)

    system = messages[0]
    rest = messages[1:]
    units = _atomic_history_units(rest)
    if not units:
        if _estimate_tokens([system]) > budget:
            return _TypedContextTrimResult(
                messages=[system], exhausted=True, reason=CONTEXT_BUDGET_EXHAUSTED
            )
        return _TypedContextTrimResult(messages=[system])

    mandatory_indices: set[int] = {len(units) - 1}
    for index, unit in enumerate(units):
        for message in unit:
            content = str(getattr(message, "content", "") or "")
            if any(
                marker in content
                for marker in (
                    "<typed_task_state>",
                    "<current_task_state>",
                    "<runtime_task_state>",
                    "<task_state_capsule>",
                    "<bounded_context>",
                    "<context_budget>",
                )
            ):
                mandatory_indices.add(index)
            if message is rest[-1] and message.role == "user" and not message.is_tool_result:
                mandatory_indices.add(index)
    # Mutable state now trails history; the latest exchange before it stays.
    for index in reversed(range(len(units))):
        if not all(
            str(message.content or "").startswith(_MUTABLE_STATE_PREFIXES)
            for message in units[index]
        ):
            mandatory_indices.add(index)
            break

    mandatory_units = [units[index] for index in sorted(mandatory_indices)]
    mandatory = [system] + [item for unit in mandatory_units for item in unit]
    mandatory_tokens = _estimate_tokens(mandatory)
    if mandatory_tokens > budget:
        return _TypedContextTrimResult(
            messages=mandatory,
            exhausted=True,
            reason=CONTEXT_BUDGET_EXHAUSTED,
        )

    selected_indices = set(mandatory_indices)
    used = mandatory_tokens
    for index in reversed(range(len(units))):
        if index in selected_indices:
            continue
        unit_tokens = _estimate_tokens(units[index])
        if used + unit_tokens > budget:
            continue
        selected_indices.add(index)
        used += unit_tokens

    selected = [item for index, unit in enumerate(units) if index in selected_indices for item in unit]
    result = [system] + selected
    return _TypedContextTrimResult(messages=result)


def _compact_messages_for_working_memory(
    messages: list[LLMMessage],
    *,
    target_tokens: int = 36000,
    task_context: Mapping[str, Any] | None = None,
    handoff_payload: Mapping[str, Any] | None = None,
) -> list[LLMMessage]:
    """Replace old working context with one structured model handoff.

    This helper returns a new list and does not touch its input; the Agent
    loop keeps the result as its retained conversation.  Compaction is
    atomic around assistant tool calls/results and always retains the newest
    task boundary and protocol unit.  The handoff contains explicit progress,
    decisions, constraints, remaining work, and critical references taken
    from structured state (tool arguments/results and the task identity
    registered with ``begin_typed_task``), rather than taking a first-message
    slice or scraping identifiers with regular expressions.
    """

    if not messages or (handoff_payload is None and _estimate_tokens(messages) <= target_tokens):
        return messages

    system_msg = messages[0]
    history = [
        message
        for message in messages[1:]
        if _HANDOFF_SUMMARY_MARKER not in str(message.content or "")
    ]
    summary_payload = (dict(handoff_payload) if handoff_payload is not None
                       else _build_handoff_summary(messages[1:], task_context=task_context))
    summary_content = _render_handoff_summary(summary_payload)
    handoff = LLMMessage(role="user", content=summary_content)

    fixed_tokens = _estimate_tokens([system_msg, handoff])
    recent_budget = max(0, int(target_tokens) - fixed_tokens)

    units = _atomic_history_units(history)
    selected_indices: set[int] = set()
    kept_tokens = 0
    # Keep the newest unit no matter how large it is.  This is the active task
    # boundary/tool exchange and is required to finish an unfinished protocol.
    if units:
        newest = units[-1]
        selected_indices.add(len(units) - 1)
        kept_tokens = _estimate_tokens(newest)

    # Reserve the latest task boundary before filling the remaining budget.
    # Appending it after filling the history used to exceed the target.
    latest_user_index = next((index for index in reversed(range(len(units)))
                              if any(m.role == "user" and not m.is_tool_result
                                     for m in units[index])), None)
    if latest_user_index is not None and latest_user_index not in selected_indices:
        user_tokens = _estimate_tokens(units[latest_user_index])
        if kept_tokens + user_tokens <= recent_budget:
            selected_indices.add(latest_user_index)
            kept_tokens += user_tokens
    for index in reversed(range(len(units))):
        if index in selected_indices:
            continue
        unit_tokens = _estimate_tokens(units[index])
        if kept_tokens + unit_tokens > recent_budget:
            continue
        selected_indices.add(index)
        kept_tokens += unit_tokens
    kept = [message for index, unit in enumerate(units)
            if index in selected_indices for message in unit]

    result = [system_msg, handoff, *kept]
    logger.info(
        "Working memory compacted: {} -> {} messages; handoff_sequence={}",
        len(messages),
        len(result),
        summary_payload.get("sequence", 1),
    )
    return result


def _is_handoff_summary(message: LLMMessage) -> bool:
    return _HANDOFF_SUMMARY_MARKER in str(message.content or "")


def _atomic_history_units(history: list[LLMMessage]) -> list[list[LLMMessage]]:
    """Group provider history without splitting a tool call from its results."""

    units: list[list[LLMMessage]] = []
    index = 0
    while index < len(history):
        message = history[index]
        calls = list(getattr(message, "tool_calls", None) or [])
        if message.role != "assistant" or not calls:
            # Never retain an orphan result: a Provider rejects a result
            # whose call is not in the request.
            if message.role == "tool" or getattr(message, "is_tool_result", False):
                index += 1
                continue
            units.append([message])
            index += 1
            continue

        call_ids = [str(getattr(call, "id", "") or "") for call in calls]
        expected_ids = set(call_ids)
        calls_are_valid = (
            all(call_ids)
            and len(call_ids) == len(calls)
            and len(expected_ids) == len(call_ids)
        )
        unit = [message]
        seen_ids: set[str] = set()
        scan = index + 1
        while scan < len(history):
            candidate = history[scan]
            if not (
                candidate.role == "tool"
                or getattr(candidate, "is_tool_result", False)
            ):
                break
            result_id = str(getattr(candidate, "tool_call_id", "") or "")
            # A result for another call, a missing id, or a duplicate result is
            # an orphan protocol object.  Stop the unit before it; the outer
            # loop will discard that result while preserving a preceding
            # complete exchange, if any.
            if (
                not result_id
                or result_id not in expected_ids
                or result_id in seen_ids
            ):
                break
            unit.append(candidate)
            seen_ids.add(result_id)
            scan += 1

        # An incomplete exchange is never shown back to a Provider as a valid
        # example.
        if calls_are_valid and expected_ids.issubset(seen_ids):
            units.append(unit)
        index = scan
    return units


def _json_object(content: Any) -> Mapping[str, Any] | None:
    """Decode one message as a JSON object without interpreting free prose."""

    try:
        payload = json.loads(str(content or ""))
    except (TypeError, ValueError, json.JSONDecodeError):
        return None
    return payload if isinstance(payload, Mapping) else None


def _bounded_text(value: Any, *, limit: int = 1200) -> str:
    """Normalize one summary field without selecting by a magic first slice."""

    text = " ".join(str(value or "").split())
    if len(text) <= limit:
        return text
    # Keep both ends: conclusions often land at the end while the beginning
    # names the decision or task.  This is a bounded presentation field, not a
    # source of truth.
    head = max(1, limit // 2)
    tail = max(1, limit - head - 32)
    return f"{text[:head]} … {text[-tail:]}"


def _structured_reference_values(value: Any, *, parent_key: str = "") -> list[str]:
    """Collect references from explicit structured fields only.

    This intentionally does not scan arbitrary prose for ``E-``/``Work/`` style
    ids.  References survive compaction when a tool/task payload identifies them
    under a ref/evidence/artifact/result field, avoiding regex-ID heuristics.
    """

    reference_keys = {
        "ref",
        "refs",
        "reference",
        "references",
        "artifact_ref",
        "artifact_refs",
        "evidence_id",
        "evidence_ids",
        "evidence_ref",
        "evidence_refs",
        "result_ref",
        "full_result_ref",
        "readable_refs",
        "result_refs",
        "subject_ref",
        "input_ref",
        "input_refs",
        "prior_result_ref",
        "context_summary_ref",
        "context_summary_refs",
        "path",
        "paths",
    }
    key = str(parent_key or "").casefold()
    values: list[str] = []
    if isinstance(value, Mapping):
        for raw_key, child in value.items():
            child_key = str(raw_key)
            if child_key.casefold() in reference_keys:
                values.extend(_flatten_reference_values(child))
            elif isinstance(child, (Mapping, list, tuple)):
                values.extend(
                    _structured_reference_values(child, parent_key=child_key)
                )
    elif isinstance(value, (list, tuple)):
        for child in value:
            if key in reference_keys:
                values.extend(_flatten_reference_values(child))
            else:
                values.extend(_structured_reference_values(child))
    return values


def _flatten_reference_values(value: Any) -> list[str]:
    if isinstance(value, str):
        return [value] if value.strip() else []
    if isinstance(value, (list, tuple)):
        output: list[str] = []
        for child in value:
            output.extend(_flatten_reference_values(child))
        return output
    return []


def _build_handoff_summary(
    history: Sequence[LLMMessage], *, task_context: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Build a deterministic Codex-style handoff payload from typed history."""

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
            previous = _json_object(content[len(_HANDOFF_SUMMARY_MARKER):-len(_HANDOFF_SUMMARY_END)])
            if previous is None:
                continue
            previous_task = previous.get("active_task")
            previous_task_id = str(
                (previous_task.get("task_id") if isinstance(previous_task, Mapping) else None) or ""
            )
            # A summary written while another task was active carries that
            # task's constraints; they do not bind the current task.
            other_task = bool(current_task_id and previous_task_id and previous_task_id != current_task_id)
            for key, target in (("progress", progress), ("decisions", decisions),
                                ("constraints", constraints), ("remaining_work", remaining)):
                if key == "constraints" and other_task:
                    continue
                for item in previous.get(key) or ():
                    # Constraints are capped once, after the task's own
                    # constraints are set apart below.
                    append_unique(target, item, limit=None if key == "constraints" else 12)
            references.extend(_flatten_reference_values(previous.get("critical_refs")))
            tool_state.extend(dict(item) for item in previous.get("tool_state", ()) if isinstance(item, Mapping))
            if isinstance(previous.get("active_task"), Mapping):
                active_task = dict(previous["active_task"])
            continue
        if message.role == "user" and not message.is_tool_result:
            structured = _json_object(content)
            if structured is not None:
                references.extend(_structured_reference_values(structured))
            # XML task boundaries are explicit structured state.  Keep the
            # current task identity/objective and constraints without copying
            # the entire contract into the handoff.  Workflow task messages
            # (``<task id=...>``/``<constraints>``) do not use this format;
            # their objective and constraints arrive as ``task_context``.
            if content.lstrip().startswith(("<task_context", "<task_boundary")):
                for field in ("task_id", "revision", "objective"):
                    open_tag = f"<{field}>"
                    close_tag = f"</{field}>"
                    if open_tag in content and close_tag in content:
                        value = content.split(open_tag, 1)[1].split(close_tag, 1)[0]
                        active_task[field] = _bounded_text(value, limit=400)
                for marker in ("<constraint>", "<allowed_output>", "<next_action>"):
                    if marker in content:
                        append_unique(
                            constraints if marker == "<constraint>" else remaining,
                            content.split(marker, 1)[1].split(marker.replace("<", "</", 1), 1)[0],
                        )
                append_unique(progress, active_task.get("objective") or content, limit=8)
            elif content.lstrip().startswith(("<semantic_turn", "<submission_correction", "<same_identity_continuation")):
                append_unique(remaining, content, limit=8)
            else:
                append_unique(progress, content, limit=8)
        elif message.role == "assistant" and content and not message.tool_calls:
            append_unique(progress, content, limit=12)
        if message.tool_calls:
            for call in message.tool_calls:
                arguments = dict(getattr(call, "arguments", {}) or {})
                references.extend(_structured_reference_values(arguments))
                tool_state.append(
                    {
                        "tool": str(getattr(call, "name", "") or ""),
                        "status": "requested",
                    }
                )
        if message.is_tool_result or message.role == "tool":
            payload = _json_object(message.content)
            if payload is not None:
                references.extend(_structured_reference_values(payload))
                state = {
                    key: payload[key]
                    for key in (
                        "status",
                        "accepted",
                        "complete",
                        "next_action",
                        "part_id",
                        "ready_part_ids",
                        "missing_part_ids",
                        "rewrite_part_ids",
                        "result_path",
                        "ref",
                        "full_result_ref",
                        "offset",
                        "next_offset",
                        "total",
                        "total_matches",
                        "returned",
                        "has_more",
                        "query_context",
                    )
                    if key in payload
                }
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
        active_task = {
            key: task_context[key]
            for key in ("task_id", "run_id", "revision", "objective", "input_contract",
                        "output_contract", "input_refs", "readable_refs")
            if key in task_context
        }
        # The task's own constraints are kept whole; only those carried over
        # from the history are capped.
        declared = list(dict.fromkeys(
            value
            for value in (_bounded_text(item) for item in task_context.get("constraints") or ())
            if value
        ))
        constraints = [item for item in constraints if item not in declared][-12:] + declared
        # Task refs have priority over older incidental tool refs in the bounded tail.
        task_refs = _structured_reference_values(active_task)
        references = [item for item in references if item not in task_refs] + task_refs
    references = list(dict.fromkeys(item for item in references if item))[-64:]
    # The active unit is the final source of truth for unfinished work.  Keep a
    # concise tail of structured tool state rather than arbitrary old output.
    tool_state = tool_state[-24:]
    if not remaining:
        remaining.append("Continue the active task from the latest retained protocol unit.")
    return {
        "version": 1,
        "active_task": active_task,
        "progress": progress[-12:],
        "decisions": decisions[-12:],
        "constraints": constraints if task_context else constraints[-12:],
        "remaining_work": remaining[-12:],
        "critical_refs": references,
        "tool_state": tool_state,
        "sequence": 1,
    }


def _render_handoff_summary(payload: Mapping[str, Any]) -> str:
    """Render a compact XML envelope whose body is machine-readable JSON."""

    normalized = dict(payload)
    normalized["sequence"] = int(normalized.get("sequence", 1) or 1)
    serialized = json.dumps(
        normalized,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    )
    return f"{_HANDOFF_SUMMARY_MARKER}\n{serialized}\n{_HANDOFF_SUMMARY_END}"


def _tool_required_args(tool_registry: ToolRegistry, tool_name: str, tool: Any | None = None) -> list[str]:
    """Return required argument names from the registered tool schema or signature."""
    for definition in tool_registry.get_definitions():
        if definition.get("name") == tool_name:
            schema = definition.get("input_schema") or {}
            required = schema.get("required") or []
            return [str(name) for name in required]
    if tool is not None:
        try:
            sig = inspect.signature(tool)
            return [
                name
                for name, param in sig.parameters.items()
                if (
                    name != "self"
                    and param.kind
                    not in (
                        inspect.Parameter.VAR_POSITIONAL,
                        inspect.Parameter.VAR_KEYWORD,
                    )
                    and param.default is inspect.Parameter.empty
                )
            ]
        except (TypeError, ValueError):
            return []
    return []


def _jittered_retry_delay(delay: float) -> float:
    """Add bounded non-negative jitter (+0..min(25%, 2.0s)) so concurrent retries
    spread out without ever firing earlier than a server-specified Retry-After."""
    if delay <= 0:
        return 0.0
    return delay + random.uniform(0.0, min(delay * 0.25, 2.0))


class AgentLoop:
    """Agent loop for processing user messages and generating responses.

    All GUI communication goes through the MessageBus as typed messages.
    The GUI subscribes to the bus and handles them.
    """

    def __init__(
        self,
        agent_type: AgentId | AgentType,
        workspace: Path,
        tools: ToolRegistry,
        bus: MessageBus,
        config: AgentDefaults,
        llm_provider: LLMProvider,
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
        provider_attempt_observer: (
            Callable[
                [list[LLMMessage], list[dict] | None, str, int],
                Awaitable[None],
            ]
            | None
        ) = None,
        provider_attempt_record_observer: (
            Callable[[dict[str, Any]], Awaitable[None]] | None
        ) = None,
        provider_recovery_decider: (
            Callable[[dict[str, Any]], Awaitable[Any] | Any] | None
        ) = None,
        context_rebuilder: Any | None = None,
    ):
        """Initialize agent loop.

        Args:
            agent_type: Type of this agent.
            workspace: Project workspace directory.
            tools: Tool registry for this agent.
            bus: Message bus for communication.
            config: Agent configuration.
            llm_provider: LLM provider for generating responses.
            prompt_loader: Optional custom PromptLoader instance.
            loop_manager: Optional LoopManager reference for coordination.
        """
        self.agent_id = normalize_agent_id(agent_type)
        # Backward-compatible attribute name; runtime identity is always a string.
        self.agent_type = self.agent_id
        self.workspace = Path(workspace).resolve()
        self.tools = tools
        self.bus = bus
        self.config = config
        self.llm_provider = llm_provider
        self._loop_manager = loop_manager
        self._manifest_manager = manifest_manager
        # Shared task board — used by the loop guards (must-report, main-blocked).
        self._task_board = task_board

        self._prompt_loader = prompt_loader or PromptLoader()
        self._system_prompt_override = system_prompt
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
        # Set True when this agent emits a ReportMessage during the current
        # turn. The turn-end guard checks it to enforce that a Main-dispatched
        # task ends with an explicit report.
        self._turn_reported: bool = False
        # Guard retry counters (reset each turn in _process_message).
        self._report_retries: int = 0
        self._main_block_retries: int = 0
        self._conversation_history: list[LLMMessage] = []
        # The durable professional identity owns one conversation.  Workflow
        # transitions update the active task metadata; they never clear it.
        # Compaction replaces evicted units with a handoff summary here.
        self._active_task_identity: dict[str, Any] | None = None
        self._task_boundaries: list[dict[str, Any]] = []
        self._handoff_summary: dict[str, Any] | None = None
        self.persist_handoff_summary = True
        self._compaction_sequence = 0
        # Called with the messages a compaction drops from the history, so an
        # observer of the conversation still sees events made and evicted
        # between two of its looks.
        self.on_evicted: Callable[[list[LLMMessage]], None] | None = None
        # How many retained messages (handoff summaries aside) came before
        # the turn marked by ``begin_turn``; compaction lowers it by those it
        # evicts.  ``None`` when no turn is marked.
        self._turn_floor: int | None = None
        self._persisted_result_part_contents: dict[str, str] = {}
        self._current_session_id: str | None = None
        self._manifest_dirty = False
        self._cancel_event = asyncio.Event()
        self._consecutive_errors = 0
        self._progress_monitor = _ProgressMonitor()
        self.usage_run_id = usage_run_id
        self.usage_task_id = usage_task_id
        self.usage_context_manifest_ref: str | None = None
        self.usage_provider_call_id: str | None = None
        self.before_provider_attempt = before_provider_attempt
        # Physical Provider admission is intentionally separate from typed
        # task/identity admission.  The lease acquired by the helpers below
        # wraps one actual request and is released before AgentLoop backoff.
        self.provider_admission = provider_admission or provider_admission_controller
        self.provider_admission_provider = provider_admission_provider
        self.provider_admission_model = provider_admission_model
        self.provider_admission_identity_key = provider_admission_identity_key
        self.provider_attempt_observer = provider_attempt_observer
        self.provider_attempt_record_observer = provider_attempt_record_observer
        # Optional domain-neutral failure policy.  It may preserve an already
        # legal retry with ``continue`` or narrow it with ``stop``/``fail``;
        # it can never turn a non-retryable Provider failure into a retry.
        self.provider_recovery_decider = provider_recovery_decider
        # Optional typed context hook.  ``None`` intentionally preserves the
        # historical conversation-building path byte-for-byte.
        self.context_rebuilder = context_rebuilder
        self._usage_totals = {"input_tokens": 0, "output_tokens": 0}
        self._last_usage_record: dict[str, Any] | None = None
        self._usage_queue_wait_ms = 0
        self._usage_context_build_ms = 0
        self._usage_tool_time_ms = 0
        self._terminal_outcome: ToolOutcome | None = None
        self._terminal_tool_name: str | None = None
        self._buffered_main_response: str = ""
        self.artifact_gateway = artifact_gateway or ArtifactGateway(
            self.workspace,
            ArtifactGrant("main", "main", str(self.agent_type), "main"),
        )

        # Debug mode
        self._debug_mode = False
        self._bus_callback = self._handle_user_message

        # Task update batching — coalesce rapid-fire notifications into one queue message
        self._task_batch: list[str] = []
        self._task_batch_timer: asyncio.TimerHandle | None = None

        # Subscribe to user messages for this agent type
        self.bus.subscribe(UserMessage, self._bus_callback)
        # Subscribe to task updates
        self.bus.subscribe(TaskUpdateMessage, self._handle_task_update)
        # All agents track their own report emissions (turn-reported flag).
        self.bus.subscribe(ReportMessage, self._handle_report_message)
        # Manifest tool is only for sub-agents
        if self.agent_id != "main" and self._manifest_manager is not None:
            self.tools.register(ManifestTool(self._manifest_manager, self._get_agent_type_str()))

    @property
    def status(self) -> AgentStatus:
        """Get current agent status."""
        return self._status

    def reset_working_memory_for_typed_task(self) -> None:
        """Backward-compatible no-op retained for older callers.

        An Agent identity is a continuous conversation.  Clearing history
        here used to make every typed task look like a brand-new Agent and is
        intentionally no longer supported.  Callers should use
        :meth:`begin_typed_task` to append a task boundary/delta.
        """

        if agent_is_working(self._status):
            raise RuntimeError("cannot change task context while the Agent is active")

    def begin_typed_task(self, context: Mapping[str, Any]) -> bool:
        """Record one task transition without resetting the identity transcript.

        ``context`` is persisted with the conversation trace and is used by
        the runner to decide whether the next prompt is a full task context or
        a delta.  The method returns ``True`` for the first task in a session.
        """

        if agent_is_working(self._status):
            raise RuntimeError("cannot change task context while the Agent is active")
        normalized = {
            str(key): value
            for key, value in dict(context or {}).items()
            if value is not None
        }
        task_id = str(normalized.get("task_id") or "")
        if not task_id:
            raise ValueError("typed task context requires task_id")
        first = self._active_task_identity is None
        previous = self._active_task_identity
        if previous is not None and previous == normalized:
            return False
        self._active_task_identity = normalized
        self._task_boundaries.append(
            {
                "previous": dict(previous) if previous is not None else None,
                "current": dict(normalized),
                "sequence": len(self._task_boundaries) + 1,
            }
        )
        # A new task may expose a different result-part namespace.  Keep the
        # conversation/tool protocol, but do not carry result-part write-cache
        # entries into the new task's local execution.
        self._persisted_result_part_contents = {}
        return first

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
        """Return bounded business state for restart persistence.

        Full report prose and tool payloads already live in typed result/evidence
        artifacts. Persisting them again as a conversation transcript grows
        restart context without adding business state.
        """

        latest = _build_handoff_summary(self._conversation_history, task_context=self.active_task_identity)
        previous = self.handoff_summary or {}
        summary = dict(latest)

        def merged_values(key: str, *, limit: int | None) -> list[Any]:
            merged: list[Any] = []
            seen: set[str] = set()
            for item in (
                *list(previous.get(key) or ()),
                *list(latest.get(key) or ()),
            ):
                marker = json.dumps(item, sort_keys=True, default=str)
                if marker in seen:
                    continue
                seen.add(marker)
                merged.append(item)
            return merged[-limit:] if limit is not None else merged

        model_handoff = previous.get("source") == "model"
        for key in ("progress", "decisions", "constraints"):
            summary[key] = merged_values(key, limit=None if model_handoff else 12)
        if model_handoff:
            # Restart must not undo the model summary's information preservation.
            # New deterministic observations remain bounded by their extractor;
            # the next semantic handoff, not tail slicing, rewrites older prose.
            summary["source"] = "model"
            summary["remaining_work"] = merged_values("remaining_work", limit=None)
        summary["critical_refs"] = merged_values("critical_refs", limit=64)
        summary["tool_state"] = merged_values("tool_state", limit=24)
        if not latest.get("active_task") and previous.get("active_task"):
            summary["active_task"] = dict(previous["active_task"])
        default_remaining = [
            "Continue the active task from the latest retained protocol unit."
        ]
        if (
            latest.get("remaining_work") == default_remaining
            and previous.get("remaining_work")
        ):
            summary["remaining_work"] = list(previous["remaining_work"])
        summary["sequence"] = max(
            int(previous.get("sequence", 0) or 0),
            self._compaction_sequence,
            int(latest.get("sequence", 0) or 0),
        )
        return summary

    def conversation_messages(self) -> list[LLMMessage]:
        """Return a copy of the retained conversation, without the system prompt."""

        return list(self._conversation_history)

    def begin_turn(self) -> None:
        """Mark that the next messages belong to a new turn.

        ``turn_start_index`` then finds where that turn starts, also after
        compaction rewrote the conversation during the turn.
        """

        if agent_is_working(self._status):
            raise RuntimeError("cannot begin a turn while the Agent is active")
        self._turn_floor = sum(
            1 for message in self._conversation_history if not _is_handoff_summary(message)
        )

    def turn_start_index(self) -> int | None:
        """Where the turn marked by ``begin_turn`` starts in ``conversation_messages()``.

        It starts after the messages that came before it and are still
        retained.  The turn's own request may have been evicted.  ``None``
        when no turn is marked.
        """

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
        """Replace the retained conversation between turns (task boundaries stay).

        The next request sees exactly ``messages``: a handoff summary that is
        not among them is dropped too, or ``_build_messages`` would put an
        earlier conversation's summary back in front of them.
        """

        if agent_is_working(self._status):
            raise RuntimeError("cannot replace conversation while the Agent is active")
        self._conversation_history = list(messages)
        self._turn_floor = None
        if not any(
            _HANDOFF_SUMMARY_MARKER in str(message.content or "")
            for message in self._conversation_history
        ):
            self._handoff_summary = None

    def restore_conversation(
        self,
        messages: Sequence[Mapping[str, Any] | LLMMessage],
        *,
        task_boundaries: Sequence[Mapping[str, Any]] = (),
        handoff_summary: Mapping[str, Any] | None = None,
    ) -> None:
        """Restore bounded restart state after a process restart."""

        if agent_is_working(self._status):
            raise RuntimeError("cannot restore conversation while the Agent is active")

        restored: list[LLMMessage] = []
        for value in messages:
            if isinstance(value, LLMMessage):
                restored.append(value)
                continue
            if not isinstance(value, Mapping):
                continue
            calls = [
                LLMToolCall(
                    id=str(item.get("id") or ""),
                    name=str(item.get("name") or ""),
                    arguments=dict(item.get("arguments") or {}),
                )
                for item in (value.get("tool_calls") or ())
                if isinstance(item, Mapping)
            ]
            restored.append(
                LLMMessage(
                    role=str(value.get("role") or "user"),
                    content=str(value.get("content") or ""),
                    tool_calls=calls or None,
                    tool_call_id=(
                        str(value.get("tool_call_id"))
                        if value.get("tool_call_id") is not None
                        else None
                    ),
                    is_tool_result=bool(value.get("is_tool_result", False)),
                    thinking=(
                        str(value.get("thinking"))
                        if value.get("thinking") is not None
                        else None
                    ),
                    cache_control=bool(value.get("cache_control", False)),
                    images=image_inputs(value.get("images")),
                )
            )
        self._conversation_history = restored
        self._turn_floor = None
        self._task_boundaries = [dict(item) for item in task_boundaries if isinstance(item, Mapping)]
        if self._task_boundaries:
            current = self._task_boundaries[-1].get("current")
            self._active_task_identity = dict(current) if isinstance(current, Mapping) else None
        self._handoff_summary = (
            dict(handoff_summary) if isinstance(handoff_summary, Mapping) else None
        )
        self._compaction_sequence = int(
            self._handoff_summary.get("sequence", 0)
            if self._handoff_summary
            else 0
        )

    def export_conversation_state(self) -> dict[str, Any]:
        """Snapshot everything the next model request needs to continue this identity.

        Used when the runtime replaces its loops (for example after a model or
        Provider change) so the replacement continues the same conversation.
        """

        return {
            "messages": list(self._conversation_history),
            "task_boundaries": [dict(item) for item in self._task_boundaries],
            "active_task_identity": self.active_task_identity,
            "handoff_summary": self.handoff_summary,
            "compaction_sequence": self._compaction_sequence,
            "session_id": self._current_session_id,
        }

    def adopt_conversation_state(self, state: Mapping[str, Any]) -> None:
        """Continue a conversation exported by :meth:`export_conversation_state`."""

        self.restore_conversation(
            list(state.get("messages") or ()),
            task_boundaries=list(state.get("task_boundaries") or ()),
            handoff_summary=state.get("handoff_summary"),
        )
        identity = state.get("active_task_identity")
        if isinstance(identity, Mapping):
            self._active_task_identity = dict(identity)
        self._compaction_sequence = max(
            self._compaction_sequence,
            int(state.get("compaction_sequence") or 0),
        )
        session_id = state.get("session_id")
        self._current_session_id = str(session_id) if session_id else None

    def set_context_rebuilder(self, rebuilder: Any | None) -> None:
        """Install or remove a typed Provider-context rebaser.

        The hook is deliberately opt-in so legacy AgentLoop users retain the
        existing conversation history semantics.  Rebuilders may be sync or
        async objects implementing ``rebuild`` (or a compatible callable).
        """

        self.context_rebuilder = rebuilder

    async def _mark_provider_context_delivered(
        self,
        messages: Sequence[LLMMessage],
        response: Any | None = None,
    ) -> None:
        """Commit a successful typed Provider payload as consumed context."""

        if self.context_rebuilder is None:
            return
        marker = getattr(
            self.context_rebuilder,
            "mark_provider_context_delivered",
            None,
        )
        if marker is None:
            return
        if "response" in inspect.signature(marker).parameters:
            result = marker(messages, response=response)
        else:
            # Compatibility with an earlier experimental hook that accepted
            # only the sent message list.
            result = marker(messages)
        if inspect.isawaitable(result):
            await result

    async def wait_until_turn_complete(self) -> None:
        """Wait until the current queued provider/tool turn has fully finalized."""

        await self._turn_complete_event.wait()

    async def start(self) -> None:
        """Start the agent loop."""
        if self._running:
            return

        self._running = True
        logger.info("Starting agent loop for {}", self.agent_type)
        await self._publish_queue_update()

        # Start processing task
        self._processing_task = asyncio.create_task(self._process_loop())

    async def stop(self) -> None:
        """Stop the agent loop."""
        if not self._running:
            return

        self._running = False
        active_tool = self._active_tool_task
        if active_tool is not None and not active_tool.done():
            active_tool.cancel()
        self.bus.unsubscribe(UserMessage, self._bus_callback)
        self.bus.unsubscribe(TaskUpdateMessage, self._handle_task_update)
        self.bus.unsubscribe(ReportMessage, self._handle_report_message)
        if self._processing_task is not None:
            self._processing_task.cancel()
            try:
                await self._processing_task
            except asyncio.CancelledError:
                pass
            self._processing_task = None
        if self.persist_handoff_summary and self._conversation_history:
            self._persist_handoff_summary(self.durable_handoff_summary())
        logger.info("Stopping agent loop for {}", self.agent_type)

    def cancel_current(self) -> None:
        """Cancel the currently processing message (if any)."""
        self._cancel_event.set()
        active_tool = self._active_tool_task
        if active_tool is not None and not active_tool.done():
            active_tool.cancel()
        logger.info("Cancel requested for agent {}", self.agent_type)

    async def _process_loop(self) -> None:
        """Main processing loop for messages."""
        while self._running:
            try:
                # Wait for next message with timeout so stop() can break out
                try:
                    message = await asyncio.wait_for(self._message_queue.get(), timeout=1.0)
                except asyncio.TimeoutError:
                    continue

                self._current_message = message
                await self._publish_queue_update()
                await self._process_message(message)

            except Exception as e:
                logger.error("Error in agent loop for {}: {}", self.agent_type, str(e))
                await self.bus.publish(
                    Error(
                        source=str(self.agent_type),
                        message=str(e),
                        **self._active_workflow_correlation(),
                    )
                )

    async def _handle_user_message(self, message: Message) -> None:
        """Handle user message from bus.

        In debug mode, only direct user input is accepted;
        main-agent coordination commands are silently dropped.

        Args:
            message: User message.
        """
        if not isinstance(message, UserMessage):
            return

        # Check if message is for this agent
        if message.agent_type != self.agent_type:
            return

        # Debug mode: ignore main-agent coordination
        if self._debug_mode and message.source == "main_agent":
            logger.debug(
                "Debug mode: ignoring main-agent message for {}: {}",
                self.agent_type,
                message.content[:80],
            )
            return

        await self._message_queue.put(message)
        await self._publish_queue_update()

    async def _handle_task_update(self, message: Message) -> None:
        """Handle TaskUpdateMessage from the message bus.

        Task notifications are always delivered, even in debug mode.
        They are wrapped into a UserMessage(source="system") for LLM processing.

        Notification text is perspective-aware:
        - Agent as source (waiting): "等待 <target>：<description>"
        - Agent as target (todo): "完成 <source> 的任务：<description>"
        - Main agent: "<source> 等待 <target> 的 <description>"
        """
        if not isinstance(message, TaskUpdateMessage):
            return

        src_val = normalize_agent_id(message.source_agent)
        tgt_val = normalize_agent_id(message.target_agent)

        # Only process if relevant to this agent
        if self.agent_id not in (src_val, tgt_val):
            return

        is_local = src_val == tgt_val

        if is_local:
            logger.debug(
                "Local task update kept out of {} LLM queue: {}",
                self.agent_type,
                message.task_id,
            )
            return

        logger.debug(
            "Task update kept out of {} LLM queue: {} ({} -> {}, {})",
            self.agent_type,
            message.task_id,
            src_val,
            tgt_val,
            message.action,
        )

    async def _handle_report_message(self, message: Message) -> None:
        """Mark this turn 'reported' when this agent emits a ReportMessage.

        The turn-end guard checks _turn_reported to enforce that a
        Main-dispatched task ends with an explicit report.
        """
        if not isinstance(message, ReportMessage):
            return
        report_agent = normalize_agent_id(message.agent_type)
        if self.agent_id == "main" and self._task_board is not None:
            task = self._task_board.get_task(
                message.task_id,
                target_agent=report_agent,
                source_agent="main",
                active_only=False,
                session_id=self._current_session_id,
            ) or self._task_board.get_task(
                message.task_id,
                target_agent=report_agent,
                source_agent="main",
                active_only=False,
            )
            if task is not None and not bool(getattr(task, "blocking", True)):
                await self._message_queue.put(
                    UserMessage(
                        content=str(message.content or ""),
                        summary=str(message.summary or ""),
                        agent_type="main",
                        source=report_agent,
                    )
                )
                await self._publish_queue_update()
        if message.agent_type != self.agent_type:
            return
        self._turn_reported = True
        logger.debug(
            "{} turn reported (task={}, type={})",
            self.agent_type,
            message.task_id,
            message.report_type,
        )

    # ------------------------------------------------------------------ #
    #  Turn-end guards (report protocol)
    # ------------------------------------------------------------------ #

    _REPORT_GUARD_MAX_RETRIES = 2

    async def _run_guard_round(self, message: UserMessage, reminder: str) -> None:
        """Run one more LLM round after injecting a guard reminder.

        Reuses _build_messages + llm_provider.chat + _handle_tool_calls so the
        agent gets a real chance to call `report` (or resolve blocked tasks).
        """
        self._conversation_history.append(LLMMessage(role="user", content=reminder))
        try:
            messages = await self._build_messages()
            if self.context_rebuilder is None:
                messages = await self._compact_and_retain(messages)
            tool_defs = self.tools.get_definitions()
            response = await self._chat_with_retries(
                messages,
                tool_defs or None,
                getattr(message, "message_id", None),
                phase="guard",
                stream_idle_timeout_seconds=getattr(
                    self._current_message,
                    "provider_stream_idle_timeout_seconds",
                    None,
                ),
            )
        except Exception as e:
            logger.error("Guard re-prompt failed for {}: {}", self.agent_type, e)
            return

        if getattr(response, "tool_calls", None):

            @dataclass
            class _GuardResponse:
                content: str
                tool_calls: list
                thinking: str | None = None

            await self._handle_tool_calls(
                _GuardResponse(
                    content=response.content or "",
                    tool_calls=response.tool_calls,
                    thinking=getattr(response, "thinking", None),
                ),
                getattr(message, "message_id", None),
            )
        elif response.content:
            self._buffered_main_response = response.content
            self._conversation_history.append(
                LLMMessage(role="assistant", content=response.content)
            )

    async def _enforce_report_guard(self, message: UserMessage) -> bool:
        """Sub-agents must call `respond` before ending a Main-dispatched turn.

        Returns True if the guard took over (caller must NOT finalize IDLE).
        Re-prompts up to _REPORT_GUARD_MAX_RETRIES times; if the agent still
        has not reported, marks the task BLOCKED so Main learns it needs action.
        """
        if self.agent_id == "main":
            return False
        if getattr(message, "source", None) != "main_agent":
            return False
        if not self._has_active_main_dispatched_task(message):
            return False
        if self._turn_reported:
            return False

        reminder = (
            "本轮需要调用 Respond 向 Main 回复。请调用 "
            "respond(task_id, type, summary, content)：summary 是必须填写的简短结果摘要，"
            "type='reply' 表示完成，"
            "'missing_data'/'quality' 表示卡住。"
        )
        while not self._turn_reported:
            self._report_retries += 1
            if self._report_retries > self._REPORT_GUARD_MAX_RETRIES:
                # Exhausted — mark the active Main-dispatched task BLOCKED.
                await self._mark_active_task_blocked()
                await self._set_status(AgentStatus.IDLE)
                self._report_retries = 0
                return True
            await self.bus.publish(
                SystemNotice(
                    agent_type=self.agent_type,
                    content="本轮需要调用 Respond 向 Main 回复",
                )
            )
            await self._run_guard_round(message, reminder)

        # The agent reported during a re-prompt round — finalize normally.
        await self._flush_manifest_if_needed()
        await self._set_status(AgentStatus.IDLE)
        return True

    def _has_active_main_dispatched_task(self, message: UserMessage) -> bool:
        """Return whether this Main-origin turn still has an active task to report."""
        if self._task_board is None:
            return True

        task_id = self._task_id_from_message(message)
        session_id = self._current_session_id
        if task_id:
            scoped = self._task_board.get_task(
                task_id,
                target_agent=self.agent_type,
                source_agent="main",
                active_only=True,
                session_id=session_id,
            )
            if scoped is not None:
                return True
            unscoped = self._task_board.get_task(
                task_id,
                target_agent=self.agent_type,
                source_agent="main",
                active_only=True,
            )
            return unscoped is not None

        todos = self._task_board.get_todolist(self.agent_type, session_id=session_id)
        if not todos:
            todos = self._task_board.get_todolist(self.agent_type)
        return any(
            t.source_agent == "main"
            and t.status in (TaskStatus.PENDING, TaskStatus.IN_PROGRESS)
            for t in todos
        )

    @staticmethod
    def _task_id_from_message(message: UserMessage) -> str | None:
        message_id = str(getattr(message, "message_id", "") or "").strip()
        if message_id.startswith("blocking:"):
            task_id = message_id.split(":", 1)[1].strip()
            return task_id or None
        return None

    async def _mark_active_task_blocked(self) -> None:
        """Mark the active Main->self task BLOCKED (auto-block fallback)."""
        if self._task_board is None:
            return
        todos = self._task_board.get_todolist(self.agent_type, session_id=self._current_session_id)
        if not todos:
            todos = self._task_board.get_todolist(self.agent_type)
        task = next((t for t in todos if t.source_agent == "main"), None)
        if task is None:
            return
        try:
            self._task_board.block_task(
                task.task_id, target_agent=self.agent_type, session_id=task.session_id
            )
        except ValueError:
            return
        await self.bus.publish(
            SystemNotice(
                agent_type=self.agent_type,
                content=f"多次未调用 Respond，任务 {task.task_id} 已标记为 blocked，交回 Main 处理。",
            )
        )

    async def _enforce_main_blocked_guard(self, message: UserMessage) -> bool:
        """Main may not go IDLE while it has BLOCKED tasks.

        Returns True if the guard took over. Re-prompts up to
        _REPORT_GUARD_MAX_RETRIES times; after that, allows IDLE and surfaces
        the unresolved blocks to the user via a SystemNotice.
        """
        if self.agent_id != "main" or self._task_board is None:
            return False

        reminder = (
            "还有被阻塞的委派任务未处理。请根据真实任务状态向用户说明阻塞原因，"
            "或使用当前工具完成必要的协调。"
        )
        while True:
            blocked = self._task_board.get_blocked_waitlist(
                "main", session_id=self._current_session_id
            )
            if not blocked:
                self._main_block_retries = 0
                return False
            self._main_block_retries += 1
            names = ", ".join(f"{t.target_agent}:{t.brief}" for t in blocked)
            if self._main_block_retries > self._REPORT_GUARD_MAX_RETRIES:
                await self.bus.publish(
                    SystemNotice(
                        agent_type="main",
                        content=f"Main 多次未解决被阻塞任务，暂停以便用户介入：{names}",
                    )
                )
                self._main_block_retries = 0
                return False  # allow IDLE so the user can act
            await self.bus.publish(
                SystemNotice(
                    agent_type="main",
                    content=f"Main 还有被阻塞的任务：{names}，"
                    f"请先解决 ({self._main_block_retries}/{self._REPORT_GUARD_MAX_RETRIES})。",
                )
            )
            await self._run_guard_round(message, reminder)

    def _queue_message_summary(self, message: UserMessage) -> str:
        summary = str(getattr(message, "summary", "") or "").strip()
        if summary:
            if message.source == "main_agent":
                return f"From Main: {summary}"
            if message.source and message.source != "user":
                sender = get_agent_badge(message.source)
                return f"From {sender}: {summary}"
            return summary
        content = str(message.content or "").strip()
        first_line = content.splitlines()[0].strip() if content else ""
        if message.source == "main_agent":
            return f"From Main: {first_line}" if first_line else "From Main"
        if message.source == "system":
            return first_line or "System update"
        if message.source and message.source != "user":
            sender = get_agent_badge(message.source)
            return f"From {sender}: {first_line}" if first_line else f"From {sender}"
        return first_line or "Queued message"

    def _llm_content_for_user_message(self, message: UserMessage) -> str:
        content = str(message.content or "").strip()
        summary = str(getattr(message, "summary", "") or "").strip()
        if message.source == "main_agent" and summary:
            if content:
                return f"[Task Summary]\n{summary}\n\n[Task Detail]\n{content}"
            return f"[Task Summary]\n{summary}"
        return content

    async def _publish_queue_update(self) -> None:
        queued = list(self._message_queue._queue)
        summaries = [
            self._queue_message_summary(msg)
            for msg in queued
            if str(getattr(msg, "source", "user") or "user") == "user"
        ]
        await self.bus.publish(
            QueueUpdateMessage(
                agent_type=self.agent_type,
                queued_messages=summaries,
            )
        )

    def _active_workflow_correlation(self) -> dict[str, str]:
        """Copy the active typed-task identity onto every response/error event."""

        message = self._current_message
        if message is None:
            return {}
        return {
            "workflow_id": str(getattr(message, "workflow_id", "") or ""),
            "run_id": str(getattr(message, "run_id", "") or ""),
            "task_id": str(getattr(message, "task_id", "") or ""),
            "task_attempt_id": str(
                getattr(message, "task_attempt_id", "") or ""
            ),
            "session_id": str(getattr(message, "session_id", "") or ""),
        }

    async def _process_message(self, message: UserMessage) -> None:
        """Process a user message.

        Creates a per-agent checkpoint before processing so the agent can
        roll back to the pre-message file state.

        Args:
            message: User message to process.
        """
        # Keep direct test/debug invocations under the same routing policy as
        # messages dequeued by _process_loop.
        self._current_message = message
        now = datetime.now(tz=message.timestamp.tzinfo)
        self._usage_queue_wait_ms = max(
            0,
            int((now - message.timestamp).total_seconds() * 1000),
        )
        self._usage_context_build_ms = 0
        self._usage_tool_time_ms = 0
        await self._set_status(AgentStatus.THINKING)

        # Reset per-turn state: this message's turn has not yet been reported.
        self._turn_reported = False
        self._terminal_outcome = None
        self._terminal_tool_name = None
        self._buffered_main_response = ""
        self._report_retries = 0
        self._main_block_retries = 0
        self._progress_monitor = _ProgressMonitor()
        # Reset cancel event for this message
        self._cancel_event.clear()

        # Create a pre-message checkpoint for this agent
        cp_id = None
        if self._loop_manager is not None:
            try:
                source = message.source if hasattr(message, "source") else "user"
                agent_str = self._get_agent_type_str()
                # Save conversation history to checkpoint
                history_dicts = [
                    msg.model_dump()
                    if hasattr(msg, "model_dump")
                    else {"role": msg.role, "content": msg.content}
                    for msg in self._conversation_history
                ]
                cp_id = await self._loop_manager.create_checkpoint(
                    agent_type=agent_str,
                    description=f"pre:{source}",
                    source="pre_message",
                    conversation_history=history_dicts,
                    message_id=message.message_id,
                )
                logger.debug("{} checkpoint created: {}", agent_str, cp_id)
            except Exception as e:
                logger.warning("Failed to create checkpoint for {}: {}", self.agent_type, e)

        try:
            # In debug mode, wrap message with context
            content = self._llm_content_for_user_message(message)
            if self._debug_mode:
                content = (
                    "[调试模式] 此 Agent 处于独立调试模式，不与其他 Agent 通信。\n"
                    "你可以直接测试此 Agent 的工具和输出。\n\n" + content
                )

            # Add user message to conversation history
            self._conversation_history.append(LLMMessage(
                role="user", content=content,
                images=image_inputs(getattr(message, "images", ())),
            ))

            # Build messages — system prompt always first, conversation history follows
            context_started = time.perf_counter()
            messages = await self._build_messages()

            # Untyped loops compact their history here. Typed loops
            # defer trimming until after the typed rebase in
            # ``_chat_with_retries`` so the current capsule/latest tool unit
            # cannot be dropped before the typed rebase evaluates them.
            if self.context_rebuilder is None:
                messages = await self._compact_and_retain(messages)

            # Get tool definitions
            tool_definitions = self.tools.get_definitions()
            self._usage_context_build_ms = int(
                (time.perf_counter() - context_started) * 1000
            )

            # Call LLM with streaming (default)
            start_time = time.time()

            accumulated_content = ""
            accumulated_tool_calls = []
            accumulated_thinking = None
            last_error = None
            # Whether the assistant turn has already been appended to history
            # (set when the stream completes normally). Guards against a
            # double-append if a cancel arrives in the same instant as `done`.
            stream_committed = False
            response = _LoopLLMResponse(content="", tool_calls=[])

            try:
                response = await self._chat_with_retries(
                    messages,
                    tool_definitions if tool_definitions else None,
                    message.message_id,
                    phase="initial",
                    stream_idle_timeout_seconds=(
                        message.provider_stream_idle_timeout_seconds
                    ),
                )
                accumulated_content = response.content
                self._buffered_main_response = accumulated_content
                accumulated_tool_calls = response.tool_calls
                accumulated_thinking = response.thinking
                if (
                    accumulated_content
                    and not accumulated_tool_calls
                    and response.stop_reason
                    not in {"max_tokens", "length", CONTEXT_BUDGET_EXHAUSTED}
                ):
                    self._conversation_history.append(
                        LLMMessage(role="assistant", content=accumulated_content)
                    )
                    stream_committed = True
            except Exception as e:
                last_error = str(e)
                raise

            finally:
                # Calculate duration and publish debug info
                duration_ms = int((time.time() - start_time) * 1000)

                usage_record = self._last_usage_record or {
                    "input_tokens": 0,
                    "output_tokens": 0,
                }

                await self.bus.publish(
                    ApiDebugMessage(
                        agent_type=self.agent_type,
                        model=self.llm_provider.model or "unknown",
                        tokens_in=usage_record["input_tokens"],
                        tokens_out=usage_record["output_tokens"],
                        duration_ms=duration_ms,
                        status="cancelled"
                        if self._cancel_event.is_set()
                        else ("success" if last_error is None else "error"),
                        error=last_error,
                    )
                )

            # Handle cancellation — assemble the interrupt event into context,
            # then emit a UI notice. Skip tool calls.
            if self._cancel_event.is_set():
                # If the stream already completed normally (done fired) a cancel
                # that arrived in the same instant must not be treated as an
                # interrupt — the turn already finished.
                if not stream_committed:
                    # Assemble the interrupt event into the conversation so the
                    # NEXT turn can see that this response was cut off. Always
                    # append an assistant turn to preserve user/assistant
                    # alternation — even when no tokens were produced (otherwise
                    # the queued user message would follow the previous user
                    # message and break alternating-role APIs like Anthropic).
                    partial = (accumulated_content or "").rstrip()
                    if partial:
                        interrupt_content = f"{partial}\n\n[Interrupted by user]"
                    else:
                        interrupt_content = (
                            "[Interrupted by user — response stopped before any output.]"
                        )
                    self._conversation_history.append(
                        LLMMessage(role="assistant", content=interrupt_content)
                    )
                # UI: render a muted italic "Interrupted" notice instead of a
                # fake "[已取消]" assistant bubble.
                await self.bus.publish(
                    SystemNotice(
                        agent_type=self.agent_type,
                        content="Interrupted",
                        kind="interrupt",
                    )
                )
                await self._set_status(AgentStatus.IDLE)
                return

            max_tokens_continuation_required = (
                response.stop_reason in {"max_tokens", "length"}
                and str(getattr(message, "source", "") or "") == "workflow"
                and not accumulated_tool_calls
                and not self._turn_reported
            )
            if max_tokens_continuation_required:
                partial = (accumulated_content or "").rstrip()
                continuation_marker = (
                    "[Provider output reached the per-request max_tokens limit "
                    "before a typed tool submission. The task is not complete.]"
                )
                self._conversation_history.append(
                    LLMMessage(
                        role="assistant",
                        content=(
                            f"{partial}\n\n{continuation_marker}"
                            if partial
                            else continuation_marker
                        ),
                    )
                )
                await self.bus.publish(
                    AgentResponse(
                        agent_type=self.agent_type,
                        content=AGENT_MAX_TOKENS_CONTINUATION_REQUIRED,
                        message_id=message.message_id,
                        streaming=False,
                        internal=True,
                        **self._active_workflow_correlation(),
                    )
                )
                await self._flush_manifest_if_needed()
                await self._set_status(AgentStatus.IDLE)
                return

            # Handle tool calls if present
            if accumulated_tool_calls:

                @dataclass
                class StreamResponse:
                    content: str
                    tool_calls: list
                    thinking: str | None = None

                response = StreamResponse(
                    content=accumulated_content,
                    tool_calls=accumulated_tool_calls,
                    thinking=accumulated_thinking,
                )
                await self._handle_tool_calls(response, message.message_id)
                if self._cancel_event.is_set():
                    return

            if self._terminal_outcome is not None:
                await self._flush_manifest_if_needed()
                await self._set_status(AgentStatus.IDLE)
                return

            # Send final completion signal.
            # For tool-call paths, _handle_tool_calls already published the
            # final content — this is just a completion marker.
            # For no-tool paths, include the accumulated content so that
            # SendToAgentTool (and any other bus listener) receives the
            # full response text on the non-streaming message.
            final_content = "" if accumulated_tool_calls else accumulated_content
            await self.bus.publish(
                AgentResponse(
                    agent_type=self.agent_type,
                    content=final_content,
                    message_id=message.message_id,
                    streaming=False,
                    **self._active_workflow_correlation(),
                )
            )

            await self._flush_manifest_if_needed()

            # Turn-end guards (report protocol). Each guard may re-prompt the
            # agent instead of going IDLE; if a guard takes over, it owns the
            # final status transition and we return without double-finalizing.
            if await self._enforce_report_guard(message):
                return
            if await self._enforce_main_blocked_guard(message):
                return

            await self._set_status(AgentStatus.IDLE)

        except Exception as e:
            logger.error("Error processing message in {}: {}", self.agent_type, str(e))
            self._consecutive_errors += 1

            if isinstance(e, _ProviderRequestError):
                display_error = str(e)
                details = runtime_error_details(e.original)
                details.update(
                    {
                        "attempts": e.attempts,
                        "automatic_retries": max(0, e.attempts - 1),
                        "partial_output": e.partial_output,
                        "ambiguous": e.ambiguous,
                        "attempt_disposition": e.attempt_disposition,
                    }
                )
            else:
                policy = classify_runtime_error(e)
                display_error = f"{policy.title}：{e}"
                details = runtime_error_details(e)

            if self._consecutive_errors >= 3:
                logger.warning(
                    "{}: 3 consecutive errors — skipping current message", self.agent_type
                )

            await self._flush_manifest_if_needed()
            await self._set_status(AgentStatus.ERROR)
            await self.bus.publish(
                Error(
                    source=str(self.agent_type),
                    message=display_error,
                    details=details,
                    **self._active_workflow_correlation(),
                )
            )

        else:
            self._consecutive_errors = 0

    async def _flush_manifest_if_needed(self) -> None:
        """Wrap up manifest at end of loop: prompt agent to update free-text notes.

        Only fires when file tools were used during this turn.  Injects a
        lightweight system instruction so the agent can decide whether the
        notes section needs updating — no extra LLM round required; the
        hint is prepended to the next turn's system prompt.
        """
        if self.agent_id == "main" or self._manifest_manager is None:
            self._manifest_dirty = False
            return

        if not self._manifest_dirty:
            return

        self._manifest_dirty = False

        # Inject a brief wrap-up prompt so the agent reviews the manifest
        # notes *at the start of the next turn*.  That avoids an extra LLM
        # call while still giving the agent a chance to update the free-text
        # section when it next processes a message.
        try:
            manifest = await self._manifest_manager.load(self._get_agent_type_str())
            files = manifest.get("files", [])
            notes = manifest.get("notes", "")
            # Only poke the agent when there are un-described files or the
            # notes area is empty after file changes.
            undescribed = [f for f in files if not f.get("description", "").strip()]
            if undescribed or not notes.strip():
                hint = (
                    "\n\n[Manifest 收尾提示]\n本轮的创建/修改/删除文件已自动更新到你的 manifest。"
                )
                if undescribed:
                    hint += "以下文件尚无描述，请在方便时通过 manifest 工具补全：\n" + "\n".join(
                        f"  - {f['path']}" for f in undescribed
                    )
                if not notes.strip():
                    hint += (
                        "\n自由文本区（notes）当前为空，请在方便时补充文件之间的关系、"
                        "依赖或协作说明。"
                    )
                else:
                    hint += "\n自由文本区（notes）可能需要补充。请查看并根据需要更新。"
                self._conversation_history.append(LLMMessage(role="user", content=hint))
        except Exception as e:
            logger.warning("Failed to flush manifest for {}: {}", self.agent_type, e)

    async def _acquire_provider_request_lease(
        self,
        messages: list[LLMMessage],
        tool_definitions: list[dict] | None = None,
    ) -> Any | None:
        """Reserve one physical request, if the runner installed admission.

        The reservation is deliberately made after the pre-send context policy
        and immediately before invoking the adapter.  It therefore does not
        turn typed-task scheduling into a Provider cap and does not remain held
        while retry backoff sleeps.
        """

        controller = self.provider_admission
        if controller is None:
            return None
        provider = self.provider_admission_provider or getattr(
            self.llm_provider, "provider_type", self.llm_provider.__class__.__name__
        )
        model = self.provider_admission_model or getattr(
            self.llm_provider, "model", None
        )
        task_id = str(self.usage_task_id or getattr(self._current_message, "task_id", "") or "")
        identity_key = self.provider_admission_identity_key
        estimated_tokens = (
            _estimate_tokens(messages)
            + _estimate_tool_definition_tokens(tool_definitions)
            + max(0, int(getattr(self.config, "max_tokens", 0) or 0))
        )
        return await controller.acquire(
            provider,
            model,
            estimated_tokens=estimated_tokens,
            task_id=task_id or None,
            identity_key=identity_key,
        )

    async def _admitted_chat_stream(
        self,
        messages: list[LLMMessage],
        tool_definitions: list[dict] | None,
        stream_idle_timeout_seconds: float | None,
        reasoning_enabled: bool | None = None,
    ):
        """Yield one adapter stream while holding exactly one request lease."""

        lease = await self._acquire_provider_request_lease(messages, tool_definitions)
        try:
            stream_kwargs: dict[str, Any] = {}
            if stream_idle_timeout_seconds is not None:
                stream_kwargs["stream_idle_timeout_seconds"] = stream_idle_timeout_seconds
            if reasoning_enabled is not None:
                stream_kwargs["reasoning_enabled"] = reasoning_enabled
            stream = self.llm_provider.chat_stream(
                messages=messages,
                tools=tool_definitions if tool_definitions else None,
                temperature=self.config.temperature,
                max_tokens=self._output_limit_for_request(),
                **stream_kwargs,
            )
            if not hasattr(stream, "__aiter__"):
                await stream
                raise NotImplementedError
            async for chunk in stream:
                yield chunk
        except BaseException as exc:
            if lease is not None:
                await lease.release(error=exc)
                lease = None
            raise
        finally:
            if lease is not None:
                await lease.release()

    async def _admitted_chat(
        self,
        messages: list[LLMMessage],
        tool_definitions: list[dict] | None,
        reasoning_enabled: bool | None = None,
    ) -> Any:
        """Fallback non-streaming adapter call with its own request lease.

        Returns ``None`` when the user interrupts before the reply arrives; the
        request itself is cancelled so it stops instead of running to the end.
        """

        lease = await self._acquire_provider_request_lease(messages, tool_definitions)
        try:
            chat_kwargs: dict[str, Any] = {}
            if reasoning_enabled is not None:
                chat_kwargs["reasoning_enabled"] = reasoning_enabled
            request = asyncio.ensure_future(
                self.llm_provider.chat(
                    messages=messages,
                    tools=tool_definitions,
                    temperature=self.config.temperature,
                    max_tokens=self._output_limit_for_request(),
                    **chat_kwargs,
                )
            )
            cancel_wait = asyncio.ensure_future(self._cancel_event.wait())
            try:
                await asyncio.wait(
                    {request, cancel_wait}, return_when=asyncio.FIRST_COMPLETED
                )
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

    async def _chat_followup(
        self,
        messages: list[LLMMessage],
        tool_definitions: list[dict] | None,
        user_message_id: str | None,
        stream_idle_timeout_seconds: float | None = None,
        reasoning_enabled: bool | None = None,
    ) -> _LoopLLMResponse:
        """Run a post-tool LLM round, streaming UI deltas when supported."""
        accumulated_content = ""
        accumulated_tool_calls = []
        accumulated_thinking = ""
        final_usage = None
        final_request_metrics = None
        stop_reason = None
        provider_started = time.perf_counter()
        ttft_ms: int | None = None
        try:
            try:
                reasoning_kwargs: dict[str, Any] = {}
                if reasoning_enabled is not None:
                    reasoning_kwargs["reasoning_enabled"] = reasoning_enabled
                stream = self._until_cancelled(
                    self._admitted_chat_stream(
                        messages,
                        tool_definitions,
                        stream_idle_timeout_seconds,
                        **reasoning_kwargs,
                    )
                )
                async for chunk in stream:
                    if ttft_ms is None and (
                        chunk.delta
                        or chunk.tool_calls
                        or chunk.thinking
                        or chunk.done
                    ):
                        ttft_ms = int(
                            (time.perf_counter() - provider_started) * 1000
                        )
                        notify_first_response()
                    if chunk.delta:
                        accumulated_content += chunk.delta
                        await self.bus.publish(
                            AgentResponse(
                                agent_type=self.agent_type,
                                content=chunk.delta,
                                message_id=user_message_id,
                                streaming=True,
                                **self._active_workflow_correlation(),
                            )
                        )

                    if chunk.tool_calls:
                        accumulated_tool_calls = chunk.tool_calls

                    if chunk.thinking:
                        if chunk.done:
                            # Some streaming providers repeat the complete thinking
                            # snapshot in the terminal chunk after already emitting
                            # every thinking delta.  Treat it as a snapshot, not a
                            # second delta, while still accepting providers that only
                            # expose thinking at completion.
                            if not accumulated_thinking:
                                accumulated_thinking = chunk.thinking
                            elif chunk.thinking.startswith(accumulated_thinking):
                                accumulated_thinking = chunk.thinking
                            elif not accumulated_thinking.endswith(chunk.thinking):
                                accumulated_thinking += chunk.thinking
                        else:
                            accumulated_thinking += chunk.thinking
                            await self.bus.publish(
                                AgentResponse(
                                    agent_type=self.agent_type,
                                    content="",
                                    message_id=user_message_id,
                                    streaming=True,
                                    thinking=chunk.thinking,
                                    **self._active_workflow_correlation(),
                                )
                            )

                    if chunk.usage:
                        final_usage = chunk.usage
                    if chunk.request_metrics:
                        final_request_metrics = chunk.request_metrics
                    if chunk.stop_reason:
                        stop_reason = chunk.stop_reason

                    if chunk.done or self._cancel_event.is_set():
                        break

                # Release the request now, not when the generator is collected.
                await stream.aclose()
                return _LoopLLMResponse(
                    content=accumulated_content,
                    tool_calls=accumulated_tool_calls,
                    thinking=accumulated_thinking or None,
                    usage=final_usage,
                    stop_reason=stop_reason,
                    streamed=True,
                    request_metrics=final_request_metrics,
                    ttft_ms=ttft_ms,
                    provider_active_ms=int(
                        (time.perf_counter() - provider_started) * 1000
                    ),
                )
            except NotImplementedError:
                response = await self._admitted_chat(
                    messages,
                    tool_definitions,
                    **reasoning_kwargs,
                )
                if response is None:
                    # Interrupted: same shape as a stream stopped before output.
                    return _LoopLLMResponse(
                        content="",
                        tool_calls=[],
                        streamed=False,
                        provider_active_ms=int(
                            (time.perf_counter() - provider_started) * 1000
                        ),
                    )
                notify_first_response()
                return _LoopLLMResponse(
                    content=response.content or "",
                    tool_calls=response.tool_calls,
                    thinking=getattr(response, "thinking", None),
                    usage=getattr(response, "usage", None),
                    stop_reason=getattr(response, "stop_reason", None),
                    streamed=False,
                    request_metrics=getattr(response, "request_metrics", None),
                    ttft_ms=int(
                        (time.perf_counter() - provider_started) * 1000
                    ),
                    provider_active_ms=int(
                        (time.perf_counter() - provider_started) * 1000
                    ),
                )
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            partial_output = bool(
                accumulated_content or accumulated_tool_calls or accumulated_thinking
            )
            raise _ProviderAttemptError(exc, partial_output=partial_output) from exc

    async def _until_cancelled(self, stream: Any) -> AsyncIterator[Any]:
        """Yield a stream's chunks until it ends or the user interrupts.

        The cancel flag is otherwise only seen when the next chunk arrives; a
        silent request would keep running until its idle timeout.
        """

        iterator = stream.__aiter__()
        cancel_wait = asyncio.ensure_future(self._cancel_event.wait())
        next_chunk: asyncio.Future[Any] | None = None
        try:
            while True:
                next_chunk = asyncio.ensure_future(iterator.__anext__())
                await asyncio.wait(
                    {next_chunk, cancel_wait}, return_when=asyncio.FIRST_COMPLETED
                )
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
            aclose = getattr(iterator, "aclose", None)
            if aclose is not None:
                with contextlib.suppress(Exception):
                    await aclose()

    async def _wait_before_retry(self, delay_seconds: float) -> bool:
        """Wait for a retry delay; return True when the user interrupts it."""

        if delay_seconds <= 0:
            return self._cancel_event.is_set()
        try:
            await asyncio.wait_for(self._cancel_event.wait(), timeout=_jittered_retry_delay(delay_seconds))
            return True
        except TimeoutError:
            return False

    @staticmethod
    def _round_reason_for_phase(phase: str, attempt: int = 1) -> str:
        """Map an explicit loop phase to H1's canonical reason enum."""

        phase_text = str(phase or "initial")
        if int(attempt or 1) > 1:
            return "provider_retry"
        folded = phase_text.casefold()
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
        """The model's declared context window (config first, then Provider)."""

        from manyselves.runtime.context_budget import provider_context_window

        return provider_context_window(self.config, self.llm_provider)

    def _output_limit_for_request(self) -> int:
        """Max output of one request: explicit setting, else the model's own."""

        from manyselves.runtime.context_budget import request_output_limit

        return request_output_limit(self.config, self.llm_provider)

    def _working_memory_limit(self) -> int:
        """History size that triggers compaction (explicit, else window room)."""

        from manyselves.runtime.context_budget import working_memory_limit

        return working_memory_limit(self.config, self.llm_provider)

    def _apply_rebased_usage_metadata(self, rebased: Any) -> None:
        """Copy hash-only rebase metrics into the next ledger row."""

        manifest = getattr(rebased, "manifest", None)
        metrics = getattr(manifest, "metrics", None)
        if not isinstance(metrics, dict):
            metrics = {}
        for metric_name in (
            "new_chars",
            "repeated_chars",
            "stable_chars",
            "dynamic_chars",
            "repeated_stable_chars",
            "repeated_dynamic_chars",
            "duplicate_tool_result_chars",
            "duplicate_completed_result_chars",
            "duplicate_evidence_chars",
        ):
            setattr(self, f"usage_{metric_name}", int(metrics.get(metric_name, 0) or 0))
        if manifest is not None:
            version = getattr(manifest, "context_manifest_version", None)
            if version is None:
                version = getattr(manifest, "schema_version", None)
            if version is not None:
                self.usage_context_manifest_version = int(version)
            for attr, names in {
                "usage_context_manifest_ref": ("manifest_ref", "context_manifest_ref"),
                "usage_provider_call_ref": ("provider_call_ref", "provider_call_ref"),
                "usage_provider_call_hash": ("provider_call_hash", "provider_call_hash"),
            }.items():
                for name in names:
                    value = getattr(manifest, name, None)
                    if value:
                        setattr(self, attr, str(value))
                        break

    def _record_context_budget_exhaustion(
        self,
        *,
        reason: str,
        rebuild_count: int,
        phase: str,
        messages: Sequence[LLMMessage],
        tool_definitions: Sequence[dict[str, Any]] | None,
    ) -> dict[str, Any]:
        """Persist a zero-cost context-budget event without calling Provider."""

        attempt_kind = "pre_send_block"
        round_reason = self._round_reason_for_phase(phase)
        self.usage_provider_request_sent = False
        self.usage_attempt_kind = attempt_kind
        self.usage_round_reason = round_reason
        self.usage_pre_send_guard_status = reason
        self.usage_rebuild_count = max(0, int(rebuild_count or 0))
        run_id = str(self.usage_run_id or self.agent_type)
        record = {
            "run_id": run_id,
            "task_id": str(self.usage_task_id or "") or None,
            "agent_id": str(self.agent_type),
            "stage": str(getattr(self, "usage_stage", "") or phase),
            "phase": phase,
            "status": "blocked",
            "error": reason,
            "attempt": 0,
            "retry": False,
            "attempt_disposition": "not_sent",
            "retry_decision": "pre_send_block",
            "provider_request_sent": False,
            "attempt_kind": attempt_kind,
            "round_reason": round_reason,
            "reason_source": "context_budget",
            "logical_round_id": getattr(self, "usage_logical_round_id", None),
            "parent_provider_call_id": getattr(self, "usage_parent_provider_call_id", None),
            # A pre-send event has no Provider payload manifest.  Do not point
            # it at the previous physical call's ref/hash.
            "context_manifest_ref": None,
            "provider_call_ref": None,
            "provider_call_hash": None,
            "context_manifest_version": getattr(self, "usage_context_manifest_version", None),
            "pre_send_guard_status": reason,
            "rebuild_count": max(0, int(rebuild_count or 0)),
            "message_count": len(messages),
            "message_chars": sum(len(str(getattr(item, "content", "") or "")) for item in messages),
            "tool_schema_chars": len(json.dumps(tool_definitions or (), ensure_ascii=False, default=str)),
            "input_tokens": 0,
            "output_tokens": 0,
            "total_tokens": 0,
            "new_chars": 0,
            "repeated_chars": 0,
            "repeated_stable_chars": 0,
            "repeated_dynamic_chars": 0,
            "duplicate_tool_result_chars": 0,
            "duplicate_completed_result_chars": 0,
            "duplicate_evidence_chars": 0,
        }
        return UsageLedger(self.workspace, run_id).record_attempt(**record)

    async def _chat_with_retries(
        self,
        messages: list[LLMMessage],
        tool_definitions: list[dict] | None,
        user_message_id: str | None,
        *,
        phase: str = "provider",
        stream_idle_timeout_seconds: float | None = None,
        reasoning_enabled: bool | None = None,
    ) -> _LoopLLMResponse:
        """Run one provider round with bounded, cancel-aware automatic retries."""
        rebuild_count = 0
        if self.context_rebuilder is not None and phase != "context_compaction":
            # Rebase only the Provider-facing copy; ``_conversation_history``
            # is never used as a fallback source by the rebaser.
            from .context_rebase import invoke_rebuilder

            rebased = await invoke_rebuilder(
                self.context_rebuilder,
                messages,
                tool_definitions,
                loop=self,
                phase=phase,
                user_message_id=user_message_id,
            )
            messages = rebased.messages
            if rebased.tool_definitions is not None:
                tool_definitions = rebased.tool_definitions
            rebuild_count = 1
            self._apply_rebased_usage_metadata(rebased)

        if phase != "context_compaction":
            messages = self._with_live_task_state(messages)

        if self.context_rebuilder is not None and phase != "context_compaction":
            # Typed contexts are rebase-first.  Only after the typed view
            # exists may we remove older complete units; max_tokens and
            # max_tool_iterations remain untouched.
            trim = _trim_typed_context_to_budget(
                list(messages),
                context_window=self._context_window_for_request(),
                max_output=self._output_limit_for_request(),
                tool_tokens=_estimate_tool_definition_tokens(tool_definitions),
            )
            messages = trim.messages
            if trim.exhausted:
                self._record_context_budget_exhaustion(
                    reason=trim.reason or CONTEXT_BUDGET_EXHAUSTED,
                    rebuild_count=rebuild_count,
                    phase=phase,
                    messages=messages,
                    tool_definitions=tool_definitions,
                )
                return _LoopLLMResponse(
                    content=CONTEXT_BUDGET_EXHAUSTED,
                    tool_calls=[],
                    stop_reason=CONTEXT_BUDGET_EXHAUSTED,
                )
        provider_messages = _provider_working_messages(messages)
        if phase != "context_compaction":
            provider_messages = _with_rolling_cache_breakpoint(provider_messages)
        provider_messages = _sanitize_provider_messages(provider_messages)
        provider_tool_definitions = _sanitize_provider_visible_value(
            tool_definitions
        )
        attempts = 0
        while True:
            attempts += 1
            # The next physical attempt must retain the exact typed payload;
            # only a proven no-output rejection may repeat it.
            self.usage_provider_request_sent = True
            self.usage_attempt_kind = "provider_request"
            self.usage_round_reason = self._round_reason_for_phase(phase, attempts)
            self.usage_pre_send_guard_status = None
            self.usage_rebuild_count = rebuild_count if attempts == 1 else 0
            attempt_started = time.monotonic()
            if self.before_provider_attempt is not None:
                await self.before_provider_attempt()
            if self.provider_attempt_observer is not None:
                await self.provider_attempt_observer(
                    provider_messages,
                    provider_tool_definitions,
                    phase,
                    attempts,
                )
            try:
                reasoning_kwargs: dict[str, Any] = {}
                if reasoning_enabled is not None:
                    reasoning_kwargs["reasoning_enabled"] = reasoning_enabled
                response = await self._chat_followup(
                    provider_messages,
                    provider_tool_definitions,
                    user_message_id,
                    stream_idle_timeout_seconds,
                    **reasoning_kwargs,
                )
                # Only a successful physical request advances the typed context
                # delivery state.  Definite rejects keep the full payload for a
                # legal retry. Accepted-or-unknown remains forensic telemetry;
                # it does not create a run-level recovery lock.
                await self._mark_provider_context_delivered(
                    provider_messages,
                    response,
                )
                self._last_usage_record = self._record_token_usage(
                    provider_messages,
                    response,
                    phase=phase,
                    status="success",
                    error=None,
                    attempt=attempts,
                    attempt_disposition="completed",
                    retry_decision="completed",
                    tool_definitions=provider_tool_definitions,
                    duration_ms=int((time.monotonic() - attempt_started) * 1000),
                )
                await self._notify_provider_attempt_record(self._last_usage_record)
                return response
            except _ProviderAttemptError as failure:
                retry_number = attempts
                policy = classify_runtime_error(failure.original, retry_number=retry_number)
                attempt_disposition = failure.attempt_disposition
                ambiguous = (
                    failure.partial_output
                    or attempt_disposition
                    == ProviderRequestDisposition.ACCEPTED_OR_UNKNOWN
                )
                within_retry_boundary = attempts <= policy.max_retries
                can_retry = (
                    policy.retryable
                    and within_retry_boundary
                    and not self._cancel_event.is_set()
                )
                if can_retry:
                    retry_decision = "automatic_retry"
                elif not policy.retryable:
                    retry_decision = "stop_non_retryable"
                elif not within_retry_boundary:
                    retry_decision = "stop_retry_limit"
                elif self._cancel_event.is_set():
                    retry_decision = "stop_cancelled"
                else:
                    retry_decision = "stop_not_proven_safe"
                recovery_detail = {
                    "phase": phase,
                    "attempt": attempts,
                    "error": str(failure.original),
                    "error_class": type(failure.original).__name__,
                    "attempt_disposition": attempt_disposition.value,
                    "retryable": policy.retryable,
                    "can_retry": can_retry,
                    "retry_decision": retry_decision,
                    "partial_output": failure.partial_output,
                    "ambiguous": ambiguous,
                }
                recovery_action = await self._decide_provider_recovery(
                    recovery_detail
                )
                if can_retry and recovery_action in {"stop", "fail"}:
                    can_retry = False
                    retry_decision = f"recovery_{recovery_action}"
                self._last_usage_record = self._record_token_usage(
                    provider_messages,
                    _LoopLLMResponse(content="", tool_calls=[]),
                    phase=phase,
                    status="error",
                    error=str(failure.original),
                    attempt=attempts,
                    retry=can_retry,
                    attempt_disposition=attempt_disposition.value,
                    retry_decision=retry_decision,
                    error_class=type(failure.original).__name__,
                    tool_definitions=provider_tool_definitions,
                    duration_ms=int((time.monotonic() - attempt_started) * 1000),
                    raw_output=getattr(failure.original, "raw_output", None),
                )
                await self._notify_provider_attempt_record(self._last_usage_record)
                if not can_retry:
                    raise _ProviderRequestError(
                        failure.original,
                        policy,
                        attempts=attempts,
                        partial_output=failure.partial_output,
                        ambiguous=ambiguous,
                        attempt_disposition=attempt_disposition,
                    ) from failure.original

                visible_agent = (
                    "main" if "--session-" in str(self.agent_type) else self.agent_type
                )
                await self.bus.publish(
                    SystemNotice(
                        agent_type=visible_agent,
                        content=(
                            f"{policy.title}：{failure.original}\n"
                            f"将在 {policy.delay_seconds:g} 秒后自动重试"
                            f"（{attempts}/{policy.max_retries}）。"
                        ),
                    )
                )
                if await self._wait_before_retry(policy.delay_seconds):
                    return _LoopLLMResponse(content="", tool_calls=[])

    async def _decide_provider_recovery(
        self,
        detail: dict[str, Any],
    ) -> str | None:
        """Apply an optional retry-narrowing policy to one Provider failure."""

        if self.provider_recovery_decider is None:
            return None
        action = self.provider_recovery_decider(dict(detail))
        if inspect.isawaitable(action):
            action = await action
        if action is None:
            return None
        normalized = str(getattr(action, "value", action)).strip().lower()
        if normalized not in {"continue", "stop", "fail"}:
            raise ValueError(
                "provider_recovery_decider must return continue, stop, fail, or None"
            )
        return normalized

    async def _notify_provider_attempt_record(
        self,
        record: dict[str, Any],
    ) -> None:
        """Backfill optional runtime telemetry without failing paid work."""

        if self.provider_attempt_record_observer is None:
            return
        try:
            await self.provider_attempt_record_observer(record)
        except Exception as exc:
            logger.warning(
                "Provider attempt telemetry finalizer failed for {}: {}",
                self.agent_type,
                exc,
            )

    async def _handle_tool_calls(
        self,
        response,
        user_message_id: str | None,
    ) -> None:
        """Handle tool calls from LLM response.

        Stores structured messages (not formatted text) so each provider
        can convert them to the correct API format.
        """
        max_iterations = self.config.max_tool_iterations
        iteration = 0

        current_messages = await self._build_messages()

        while response.tool_calls and iteration < max_iterations:
            iteration += 1
            round_results: list[str] = []
            logger.debug(
                "Tool iteration {} for agent: {}, tool_calls: {}",
                iteration,
                self.agent_type,
                len(response.tool_calls),
            )

            # Add assistant message with tool calls as structured data
            assistant_tool_message = LLMMessage(
                role="assistant",
                content=response.content or "",
                tool_calls=[
                    LLMToolCall(
                        id=call.id,
                        name=call.name,
                        arguments=dict(call.arguments or {}),
                    )
                    for call in response.tool_calls
                ],
                thinking=response.thinking,
            )
            current_messages.append(assistant_tool_message)

            # Execute a bounded batch. Every skipped call still gets a compact
            # protocol-valid tool result so providers do not see orphan calls.
            batch_limit = self.config.max_tool_calls_per_round
            parallel_results: dict[int, Any] = {}
            bounded_calls = list(response.tool_calls[:batch_limit])
            pure_batch = len(bounded_calls) >= 2 and len(response.tool_calls) <= batch_limit
            if pure_batch:
                for candidate in bounded_calls:
                    candidate_tool = self.tools.get(candidate.name)
                    required = _tool_required_args(
                        self.tools,
                        candidate.name,
                        candidate_tool,
                    )
                    if (
                        candidate_tool is None
                        or candidate_tool.side_effect != "pure_read"
                        or not candidate_tool.parallel_safe
                        or any(
                            name not in candidate.arguments
                            or candidate.arguments.get(name) is None
                            for name in required
                        )
                    ):
                        pure_batch = False
                        break
            if pure_batch:
                batch_started = time.perf_counter()

                async def run_pure_call(call: LLMToolCall) -> Any:
                    tool = self.tools.get(call.name)
                    if tool is None:
                        raise ValueError(f"Tool not found: {call.name}")
                    return await tool(**dict(call.arguments or {}))

                batch_task = asyncio.gather(
                    *(run_pure_call(call) for call in bounded_calls),
                    return_exceptions=True,
                )
                self._active_tool_task = batch_task
                try:
                    batch_values = await batch_task
                finally:
                    self._usage_tool_time_ms += int(
                        (time.perf_counter() - batch_started) * 1000
                    )
                    if self._active_tool_task is batch_task:
                        self._active_tool_task = None
                parallel_results = dict(enumerate(batch_values))
            for tool_index, tool_call in enumerate(response.tool_calls):
                overflow_tool = self.tools.get(tool_call.name)
                if tool_index >= batch_limit and (
                    overflow_tool is None
                    or overflow_tool.side_effect not in {"pure_read", "terminal"}
                ):
                    # Read-only calls past the batch run one by one below, and
                    # so does the result submission, which is checked as
                    # always; only calls that change something wait for a new
                    # round.
                    result_str = (
                        "Tool call skipped: this round exceeded the maximum batch of "
                        f"{batch_limit} and this tool is not read-only. Use the results "
                        "already returned, then request this call again in the next round."
                    )
                    await self.bus.publish(
                        ToolResultMsg(
                            agent_type=self.agent_type,
                            tool_name=tool_call.name,
                            result=None,
                            error=result_str,
                            tool_call_id=tool_call.id,
                        )
                    )
                    provider_class_name = self.llm_provider.__class__.__name__
                    tool_result_role = (
                        "user" if provider_class_name == "AnthropicProvider" else "tool"
                    )
                    current_messages.append(
                        LLMMessage(
                            role=tool_result_role,
                            content=result_str,
                            tool_call_id=tool_call.id,
                            is_tool_result=True,
                        )
                    )
                    round_results.append(result_str)
                    continue
                await self._set_status(AgentStatus.RUNNING_TOOL)

                historical_marker_part_ids = _unresolved_persisted_result_part_ids(
                    tool_call
                )
                execution_tool_call = _rehydrate_persisted_result_part_call(
                    tool_call,
                    self._persisted_result_part_contents,
                    self.workspace,
                    str(self.usage_run_id) if self.usage_run_id else None,
                    str(self.usage_task_id) if self.usage_task_id else None,
                )
                unresolved_part_ids = _unresolved_persisted_result_part_ids(
                    execution_tool_call
                )
                resolved_historical_marker = bool(historical_marker_part_ids) and not (
                    unresolved_part_ids
                )
                visible_tool_call = (
                    _redact_unresolved_persisted_result_part_call(
                        tool_call
                    )
                    if historical_marker_part_ids
                    else tool_call
                )
                # A retired marker is never a Provider-visible success example,
                # even when its same-run digest can be verified from disk.
                assistant_tool_message.tool_calls[tool_index] = visible_tool_call
                await self.bus.publish(
                    ToolCallMessage(
                        agent_type=self.agent_type,
                        tool_name=tool_call.name,
                        arguments=visible_tool_call.arguments,
                        tool_call_id=tool_call.id,
                    )
                )

                try:
                    if unresolved_part_ids:
                        raise _PersistedResultPartCorrection(
                            execution_tool_call,
                            unresolved_part_ids,
                        )
                    tool = self.tools.get(execution_tool_call.name)
                    if tool is None:
                        raise ValueError(f"Tool not found: {execution_tool_call.name}")

                    if resolved_historical_marker:
                        # Legacy checkpoints described an already-persisted part
                        # by marker.  Replaying the historical write can overwrite
                        # good prose and creates another paid correction loop.  A
                        # verified marker therefore closes as an idempotent read of
                        # durable state; the current schema/list tool determines the
                        # next action.
                        result = {
                            "status": "already_ready",
                            "accepted": True,
                            "persisted": True,
                            "ready_part_ids": historical_marker_part_ids,
                            "do_not_rewrite_part_ids": historical_marker_part_ids,
                            "next_action": "list_result_parts_then_submit",
                            "instruction": (
                                "The referenced same-run parts are already persisted. "
                                "Do not execute the historical write again. List current "
                                "parts once, write only missing or explicitly authorized "
                                "rewrite ids, then submit the typed result."
                            ),
                        }

                    required_args = _tool_required_args(
                        self.tools, execution_tool_call.name, tool
                    )
                    # submit_result exposes its complete business contract at the
                    # tool-argument root. Its validator owns partial-input feedback.
                    submit_result_owns_input_validation = (
                        execution_tool_call.name == "submit_result"
                    )

                    # Detect truncated tool calls: output hit max_tokens before arguments were complete
                    if not execution_tool_call.arguments and required_args:
                        usage = getattr(response, "usage", None) or {}
                        output_tokens = usage.get("output_tokens", 0)
                        required_hint = (
                            f" Required arguments: {', '.join(required_args)}."
                            if required_args
                            else ""
                        )
                        if output_tokens >= 8192:
                            raise ValueError(
                                f"Tool call to '{tool_call.name}' has no arguments — "
                                f"the response was truncated at {output_tokens} output tokens. "
                                f"Your output is too long. Break the file into smaller parts "
                                f"and write them one at a time using apply_patch, or use a shorter response."
                                f"{required_hint}"
                            )
                        elif not submit_result_owns_input_validation:
                            raise _ToolInputCorrection(
                                execution_tool_call,
                                required_argument_names=required_args,
                                missing_argument_names=required_args,
                            )

                    missing_required = [
                        name for name in required_args
                        if (
                            name not in execution_tool_call.arguments
                            or execution_tool_call.arguments.get(name) is None
                        )
                    ]
                    if missing_required and not submit_result_owns_input_validation:
                        raise _ToolInputCorrection(
                            execution_tool_call,
                            required_argument_names=required_args,
                            missing_argument_names=missing_required,
                        )

                    if resolved_historical_marker:
                        pass
                    elif tool_index in parallel_results:
                        result = parallel_results[tool_index]
                        if isinstance(result, BaseException):
                            raise result
                    else:
                        tool_started = time.perf_counter()
                        tool_task = asyncio.create_task(
                            tool(**execution_tool_call.arguments)
                        )
                        self._active_tool_task = tool_task
                        try:
                            result = await tool_task
                        finally:
                            self._usage_tool_time_ms += int(
                                (time.perf_counter() - tool_started) * 1000
                            )
                            if self._active_tool_task is tool_task:
                                self._active_tool_task = None

                    if (
                        tool_call.name == "apply_patch"
                        and isinstance(result, dict)
                        and str(result.get("error") or "").strip()
                    ):
                        raise RuntimeError(str(result.get("error") or "").strip())

                    if tool_call.name in ("apply_patch", "delete_file"):
                        self._manifest_dirty = True
                    if (
                        tool_call.name == "respond"
                        and isinstance(result, dict)
                        and result.get("status") == "ok"
                    ):
                        self._turn_reported = True

                    outcome = normalize_tool_outcome(result, tool_call.name)
                    if outcome.status == "ok" and assistant_tool_message.tool_calls:
                        if (
                            not resolved_historical_marker
                            and isinstance(result, dict)
                            and result.get("persisted") is True
                        ):
                            _remember_persisted_result_part_content(
                                execution_tool_call,
                                self._persisted_result_part_contents,
                            )
                        # Keep successful tool history protocol-valid. In particular,
                        # never delete required ``content`` arguments from a prior
                        # result-part write call: providers treat the transcript as
                        # an in-context example and can otherwise imitate the malformed
                        # call even when its paired tool result says it succeeded.
                        # The general working-memory compactor bounds cost by evicting
                        # complete older messages into its handoff summary.
                        assistant_tool_message.tool_calls[tool_index] = (
                            visible_tool_call
                            if resolved_historical_marker
                            else execution_tool_call
                        )
                    await self.bus.publish(
                        ToolResultMsg(
                            agent_type=self.agent_type,
                            tool_name=tool_call.name,
                            result=result,
                            error=(
                                outcome.error
                                if outcome.status in {"failed", "blocked"}
                                else None
                            ),
                            tool_call_id=tool_call.id,
                        )
                    )

                    result_str = self._format_tool_result(
                        result,
                        tool_name=tool_call.name,
                        tool_call_id=tool_call.id,
                    )

                    if outcome.terminal:
                        self._terminal_outcome = outcome
                        self._terminal_tool_name = tool_call.name

                except _PersistedResultPartCorrection as correction:
                    assistant_tool_message.tool_calls[tool_index] = (
                        _redact_unresolved_persisted_result_part_call(
                            correction.tool_call
                        )
                    )
                    logger.info(
                        "Result-part history placeholder rejected for {} on agent {}; "
                        "requested provider correction for parts={}",
                        tool_call.name,
                        self.agent_type,
                        correction.payload["affected_part_ids"],
                    )
                    await self.bus.publish(
                        ToolResultMsg(
                            agent_type=self.agent_type,
                            tool_name=tool_call.name,
                            result=correction.payload,
                            error=None,
                        )
                    )
                    result_str = self._format_tool_result(
                        correction.payload,
                        tool_name=tool_call.name,
                        tool_call_id=tool_call.id,
                    )
                except _ToolInputCorrection as correction:
                    logger.info(
                        "Incomplete tool input rejected for {} on agent {}; missing={}",
                        tool_call.name,
                        self.agent_type,
                        correction.payload["missing_argument_names"],
                    )
                    await self.bus.publish(
                        ToolResultMsg(
                            agent_type=self.agent_type,
                            tool_name=tool_call.name,
                            result=correction.payload,
                            error=None,
                        )
                    )
                    result_str = self._format_tool_result(
                        correction.payload,
                        tool_name=tool_call.name,
                        tool_call_id=tool_call.id,
                    )
                except asyncio.CancelledError:
                    if not self._cancel_event.is_set():
                        raise
                    logger.info(
                        "Tool execution cancelled for {} on agent {}",
                        tool_call.name,
                        self.agent_type,
                    )
                    error_msg = f"Interrupted while executing {tool_call.name}"
                    await self.bus.publish(
                        ToolResultMsg(
                            agent_type=self.agent_type,
                            tool_name=tool_call.name,
                            result=None,
                            error=error_msg,
                            tool_call_id=tool_call.id,
                        )
                    )
                    result_str = error_msg
                except Exception as e:
                    logger.error(
                        "Tool execution error for {}: {} | args={}",
                        tool_call.name,
                        str(e),
                        tool_call.arguments,
                    )
                    error_msg = _sanitize_provider_visible_text(
                        f"Error executing {tool_call.name}: {str(e)}"
                    )

                    await self.bus.publish(
                        ToolResultMsg(
                            agent_type=self.agent_type,
                            tool_name=tool_call.name,
                            result=None,
                            error=error_msg,
                            tool_call_id=tool_call.id,
                        )
                    )
                    result_str = error_msg

                # Add tool result as structured message
                # Anthropic API doesn't support 'tool' role, use 'user' instead
                provider_class_name = self.llm_provider.__class__.__name__
                tool_result_role = "user" if provider_class_name == "AnthropicProvider" else "tool"

                current_messages.append(
                    LLMMessage(
                        role=tool_result_role,
                        content=result_str,
                        tool_call_id=tool_call.id,
                        is_tool_result=True,
                    )
                )
                round_results.append(result_str)

                if self._terminal_outcome is not None:
                    for skipped_call in response.tool_calls[tool_index + 1 :]:
                        skipped = "Tool call skipped: a terminal result already ended this turn."
                        current_messages.append(
                            LLMMessage(
                                role=("user" if self.llm_provider.__class__.__name__ == "AnthropicProvider" else "tool"),
                                content=skipped,
                                tool_call_id=skipped_call.id,
                                is_tool_result=True,
                            )
                        )
                    self._conversation_history = [m for m in current_messages if m.role != "system"]
                    await self.bus.publish(
                        AgentResponse(
                            agent_type=self.agent_type,
                            content=canonical_terminal_message(self._terminal_outcome),
                            message_id=user_message_id,
                            streaming=False,
                            **self._active_workflow_correlation(),
                        )
                    )
                    return

                if self._cancel_event.is_set():
                    logger.info(
                        "Tool loop cancelled for agent {} after {}",
                        self.agent_type,
                        tool_call.name,
                    )
                    # Every call of the round needs a result, or the next
                    # request in this conversation is rejected by the provider.
                    for skipped_call in response.tool_calls[tool_index + 1 :]:
                        current_messages.append(
                            LLMMessage(
                                role=tool_result_role,
                                content="Tool call not run: the turn was interrupted.",
                                tool_call_id=skipped_call.id,
                                is_tool_result=True,
                            )
                        )
                    self._conversation_history = [
                        m for m in current_messages if m.role != "system"
                    ]
                    await self.bus.publish(
                        SystemNotice(
                            agent_type=self.agent_type,
                            content="Interrupted",
                            kind="interrupt",
                        )
                    )
                    await self._set_status(AgentStatus.IDLE)
                    return

                if self._turn_reported:
                    self._conversation_history = [
                        m for m in current_messages if m.role != "system"
                    ]
                    return

            if self._progress_monitor.observe(round_results) == "replan":
                reminder = (
                    "<progress_check>连续多轮工具结果没有新增证据、产物或状态变化。"
                    "不要重复相同调用；请基于现有结果提交、明确报告阻塞，或选择不同的"
                    "最小必要动作。此提示不代表任务已完成。</progress_check>"
                )
                current_messages.append(LLMMessage(role="user", content=reminder))
                await self.bus.publish(
                    SystemNotice(
                        agent_type=self.agent_type,
                        content="检测到重复工具结果，已要求 Agent 重新规划下一步。",
                    )
                )

            # Call LLM again with updated conversation
            await self._set_status(AgentStatus.THINKING)

            tool_definitions = self.tools.get_definitions()

            # Time the API call
            start_time = time.time()
            last_error = None
            response = _LoopLLMResponse(content="", tool_calls=[])

            try:
                if self.context_rebuilder is None:
                    current_messages = await self._compact_history(current_messages)
                response = await self._chat_with_retries(
                    current_messages,
                    tool_definitions,
                    user_message_id,
                    phase="tool_followup",
                    stream_idle_timeout_seconds=getattr(
                        self._current_message,
                        "provider_stream_idle_timeout_seconds",
                        None,
                    ),
                )
            except Exception as e:
                last_error = str(e)
                raise
            finally:
                # Calculate duration and publish debug info
                duration_ms = int((time.time() - start_time) * 1000)

                usage_record = self._last_usage_record or {
                    "input_tokens": 0,
                    "output_tokens": 0,
                }

                await self.bus.publish(
                    ApiDebugMessage(
                        agent_type=self.agent_type,
                        model=self.llm_provider.model or "unknown",
                        tokens_in=usage_record["input_tokens"],
                        tokens_out=usage_record["output_tokens"],
                        duration_ms=duration_ms,
                        status="success" if last_error is None else "error",
                        error=last_error,
                    )
                )

            # This round is non-streaming, so thinking arrives as one block.
            # Publish it so the thinking indicator fills between tool calls —
            # without this the dots row is empty and gets removed on finish.
            if getattr(response, "thinking", None):
                # Streaming providers have already published the thinking
                # deltas. The fallback chat() path still needs one UI update.
                if not getattr(response, "streamed", False):
                    await self.bus.publish(
                        AgentResponse(
                            agent_type=self.agent_type,
                            content="",
                            message_id=user_message_id,
                            streaming=True,
                            thinking=response.thinking,
                            **self._active_workflow_correlation(),
                        )
                    )

            if self._cancel_event.is_set():
                self._conversation_history = [
                    m for m in current_messages if m.role != "system"
                ]
                await self.bus.publish(
                    SystemNotice(
                        agent_type=self.agent_type,
                        content="Interrupted",
                        kind="interrupt",
                    )
                )
                await self._set_status(AgentStatus.IDLE)
                return

        continuation_required = (
            iteration >= max_iterations
            and bool(response.tool_calls)
            and not self._turn_reported
        )

        # Update conversation history with final response
        if continuation_required:
            await self.bus.publish(
                AgentResponse(
                    agent_type=self.agent_type,
                    content=AGENT_TURN_CONTINUATION_REQUIRED,
                    message_id=user_message_id,
                    streaming=False,
                    internal=True,
                    **self._active_workflow_correlation(),
                )
            )
        elif response.content and not self._turn_reported:
            self._buffered_main_response = response.content
            current_messages.append(LLMMessage(role="assistant", content=response.content))
            # Publish final content to GUI (it was generated inside the tool loop)
            await self.bus.publish(
                AgentResponse(
                    agent_type=self.agent_type,
                    content=response.content,
                    message_id=user_message_id,
                    streaming=False,
                    **self._active_workflow_correlation(),
                )
            )

        # Save conversation history — strip the system prompt (index 0)
        self._conversation_history = [m for m in current_messages if m.role != "system"]

        if iteration >= max_iterations:
            logger.warning("Max tool iterations reached for agent: {}", self.agent_type)

    async def _compact_and_retain(
        self, messages: list[LLMMessage]
    ) -> list[LLMMessage]:
        """Compact the request built from the history and keep the result.

        A compacted request becomes the retained conversation at once, as the
        tool loop does with every later request of the turn.  Otherwise the
        tool loop would rebuild the uncompacted history and summarize the same
        units again, and so would every later turn.
        """

        compacted = await self._compact_history(messages)
        if compacted is not messages:
            self._conversation_history = [
                message for message in compacted if message.role != "system"
            ]
        return compacted

    async def _compact_history(self, messages: list[LLMMessage]) -> list[LLMMessage]:
        """Compact a request built from the retained conversation.

        A marked turn keeps its start: of the messages before it, only those
        compaction retains still come before it.
        """

        compacted = await self._compact_working_memory_async(messages)
        if compacted is not messages and self._turn_floor is not None:
            retained = {id(message) for message in compacted}
            earlier = [
                message for message in messages[1:] if not _is_handoff_summary(message)
            ][: self._turn_floor]
            self._turn_floor = sum(1 for message in earlier if id(message) in retained)
        return compacted

    def _compact_working_memory(
        self, messages: list[LLMMessage]
    ) -> list[LLMMessage]:
        """Compact a Provider working set and persist the handoff summary.

        Callers keep the compacted list as the retained conversation; the
        evicted units then survive only in the summary.  Only the structured
        summary is persisted here; no checkpoint reference or
        ``open_tool_result`` recovery token is ever placed in model-visible
        context.
        """

        if not messages or _estimate_tokens(messages) <= self._working_memory_limit():
            return messages
        compacted = _compact_messages_for_working_memory(
            messages,
            target_tokens=int(self._working_memory_limit() * self.config.working_memory_compaction_target_ratio),
            task_context=self.active_task_identity,
        )
        if compacted is messages:
            return messages
        summary_message = next(
            (
                item
                for item in compacted
                if _HANDOFF_SUMMARY_MARKER in str(item.content or "")
            ),
            None,
        )
        if summary_message is not None:
            try:
                raw = str(summary_message.content).split("\n", 1)[1]
                raw = raw.rsplit("\n", 1)[0]
                payload = json.loads(raw)
            except (IndexError, TypeError, ValueError, json.JSONDecodeError):
                payload = _build_handoff_summary(messages[1:], task_context=self.active_task_identity)
            self._compaction_sequence += 1
            payload["sequence"] = self._compaction_sequence
            self._handoff_summary = payload
            # Keep the message's sequence in sync with the persisted payload.
            compacted[compacted.index(summary_message)] = LLMMessage(
                role="user",
                content=_render_handoff_summary(payload),
            )
            self._persist_handoff_summary(payload)
        logger.info(
            "Working memory compacted for {}: {} -> {} messages; handoff_sequence={}",
            self.agent_type,
            len(messages),
            len(compacted),
            self._compaction_sequence,
        )
        return compacted

    async def _request_model_handoff_summary(
        self,
        messages: Sequence[LLMMessage],
    ) -> dict[str, Any] | None:
        """Ask the configured Provider for a handoff summary at compaction.

        This is a normal Provider round (and therefore uses the same admission,
        retry, and usage ledger hooks as task work). A failed/ambiguous summary
        is never treated as a successful compaction; the caller keeps history.
        """

        # The caller supplies only previous handoffs and whole evicted units.
        # Do not select a recent subset here: omitted old units would otherwise
        # disappear without ever being seen by the summarizer.
        summary_system = LLMMessage(
            role="system",
            content=(
                "You are the context-compaction handoff writer. Return one JSON object "
                "with exactly these top-level keys: progress, decisions, constraints, "
                "remaining_work, critical_refs. Each value is a short array of strings. "
                "Summarize only facts present in the transcript. Preserve exact refs "
                "from structured tool arguments/results; never invent ids or claim a "
                "tool was run when it was not. State the active task and unfinished "
                "tool protocol in remaining_work. Update previous handoff summaries "
                "with the newly evicted history. Retain unresolved exceptions and "
                "uncertainties; do not turn missing evidence into a confirmed finding. "
                "The recent working exchanges remain available separately."
            ),
        )
        transcript = []
        for message in messages:
            calls = [
                {
                    "id": str(getattr(call, "id", "") or ""),
                    "name": str(getattr(call, "name", "") or ""),
                    "arguments": dict(getattr(call, "arguments", {}) or {}),
                }
                for call in (getattr(message, "tool_calls", None) or ())
            ]
            transcript.append(
                {
                    "role": str(getattr(message, "role", "") or ""),
                    "content": str(getattr(message, "content", "") or ""),
                    "tool_call_id": getattr(message, "tool_call_id", None),
                    "is_tool_result": bool(getattr(message, "is_tool_result", False)),
                    "tool_calls": calls,
                }
            )
        serialized = json.dumps(
            transcript,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
            default=str,
        )
        summary_user = LLMMessage(
            role="user",
            content=(
                "<active_task>\n"
                f"{json.dumps(self.active_task_identity or {}, ensure_ascii=False, sort_keys=True, separators=(',', ':'))}\n"
                "</active_task>\n"
                "<compaction_transcript>\n"
                f"{serialized}\n"
                "</compaction_transcript>"
            ),
        )
        summary_messages = [summary_system, summary_user]
        input_limit = self._context_window_for_request() - self._output_limit_for_request() - _SAFETY_BUFFER
        # Count the serialized arguments and wrapper too. An oversized source
        # is left intact by the caller instead of silently dropping a subset.
        if _estimate_tokens(summary_messages) > input_limit:
            logger.warning("Complete handoff input exceeds context for {}; preserving history", self.agent_type)
            return None
        original_provider = self.llm_provider
        original_admission_model = self.provider_admission_model
        had_resolved_model = hasattr(self, "usage_resolved_model")
        original_resolved_model = getattr(self, "usage_resolved_model", None)
        summary_model = self.config.context_compaction_model
        if summary_model:
            # Each loop owns this temporary reference. Sharing the immutable
            # credentials/SDK client avoids mutating another agent's model.
            self.llm_provider = copy.copy(original_provider)
            self.llm_provider.model = summary_model
            self.provider_admission_model = summary_model
            self.usage_resolved_model = summary_model
        try:
            response = await self._chat_with_retries(
                summary_messages,
                None,
                f"compaction-{self._compaction_sequence + 1}",
                phase="context_compaction",
                stream_idle_timeout_seconds=None,
                reasoning_enabled=False,
            )
        except Exception as exc:
            logger.warning("Model handoff summary failed for {}: {}", self.agent_type, exc)
            return None
        finally:
            self.llm_provider = original_provider
            self.provider_admission_model = original_admission_model
            if had_resolved_model:
                self.usage_resolved_model = original_resolved_model
            elif hasattr(self, "usage_resolved_model"):
                del self.usage_resolved_model
        if getattr(response, "stop_reason", None) in {"max_tokens", "refusal", "model_context_window_exceeded"}:
            return None
        content = str(getattr(response, "content", "") or "").strip()
        if not content:
            return None
        try:
            parsed = json.loads(content)
        except (TypeError, ValueError, json.JSONDecodeError):
            # Providers occasionally wrap JSON in a short code fence.  Remove
            # only that syntactic wrapper; do not regex-scan or infer fields.
            if content.startswith("```") and content.endswith("```"):
                body = content.split("\n", 1)[1] if "\n" in content else ""
                body = body.rsplit("\n", 1)[0] if "\n" in body else body
                try:
                    parsed = json.loads(body)
                except (TypeError, ValueError, json.JSONDecodeError):
                    return None
            else:
                return None
        if not isinstance(parsed, Mapping):
            return None
        required = (
            "progress",
            "decisions",
            "constraints",
            "remaining_work",
            "critical_refs",
        )
        if any(key not in parsed for key in required):
            return None
        normalized: dict[str, Any] = {
            key: [str(item) for item in (parsed.get(key) or ()) if str(item).strip()]
            if isinstance(parsed.get(key), (list, tuple))
            else [str(parsed.get(key))] if parsed.get(key) else []
            for key in required
        }
        normalized["version"] = 1
        normalized["source"] = "model"
        normalized["sequence"] = self._compaction_sequence + 1
        return normalized

    async def _compact_working_memory_async(
        self,
        messages: list[LLMMessage],
    ) -> list[LLMMessage]:
        """Compact evicted units; failed model summaries leave history intact."""

        if not messages or _estimate_tokens(messages) <= self._working_memory_limit():
            return messages
        target_tokens = int(self._working_memory_limit() * self.config.working_memory_compaction_target_ratio)
        baseline = _compact_messages_for_working_memory(
            messages,
            target_tokens=target_tokens,
            task_context=self.active_task_identity,
        )
        retained_ids = {id(message) for message in baseline[2:]}
        evicted = [message for message in messages[1:]
                   if id(message) not in retained_ids
                   and _HANDOFF_SUMMARY_MARKER not in str(message.content or "")]
        if not evicted:
            # A summary cannot shrink the mandatory current input. Do not pay
            # for a model summary that leaves every original message in place.
            return messages
        summary_message = next(
            (
                item
                for item in baseline
                if _HANDOFF_SUMMARY_MARKER in str(item.content or "")
            ),
            None,
        )
        if summary_message is None:
            self._report_evicted(evicted)
            return baseline
        payload = _build_handoff_summary(messages[1:], task_context=self.active_task_identity)
        if self.config.context_compaction_strategy == "structured_handoff":
            payload["source"] = "structured_handoff"
        else:
            summary_source = [message for message in messages[1:]
                              if id(message) not in retained_ids]
            model_summary = await self._request_model_handoff_summary(summary_source)
            if model_summary is None:
                logger.warning("Handoff unavailable for {}; leaving working history unchanged", self.agent_type)
                return messages
            else:
                # Generated prose cannot replace exact task identity, refs or cursors.
                for key in ("progress", "decisions", "constraints", "remaining_work"):
                    # The completed model output already has a request token bound.
                    # Cutting strings/items here can remove a negation, correction
                    # or source locator after the raw history has been evicted.
                    # An empty array is also meaningful: do not resurrect stale
                    # decisions from the deterministic extraction in that case.
                    payload[key] = list(model_summary.get(key) or ())
                payload["source"] = "model"
        # Explicit task constraints remain authoritative even when prose is
        # summarized, and are kept whole: only constraints carried over from
        # the history are capped.
        declared = [
            value
            for value in (
                str(constraint).strip() if payload["source"] == "model" else _bounded_text(constraint)
                for constraint in (self.active_task_identity or {}).get("constraints") or ()
            )
            if value
        ]
        if payload["source"] != "model":
            payload["constraints"] = [
                item for item in payload["constraints"] if item not in declared
            ][-12:]
        for value in declared:
            if value not in payload["constraints"]:
                payload["constraints"].append(value)
        self._compaction_sequence += 1
        payload["sequence"] = self._compaction_sequence
        self._handoff_summary = payload
        # Freeze the partition used to prepare the summary. Reselecting after
        # a larger model summary could evict additional, unsummarized content.
        retained = baseline[2:]
        baseline = [messages[0], LLMMessage(role="user", content=_render_handoff_summary(payload)), *retained]
        logger.info(
            "Context compaction for {}: estimated_tokens={} -> {}; trigger={}; target={}; source={}",
            self.agent_type, _estimate_tokens(messages), _estimate_tokens(baseline),
            self._working_memory_limit(), target_tokens, payload["source"],
        )
        self._persist_handoff_summary(payload)
        self._report_evicted(evicted)
        return baseline

    def _report_evicted(self, evicted: list[LLMMessage]) -> None:
        if self.on_evicted is not None and evicted:
            self.on_evicted(list(evicted))

    def _persist_handoff_summary(self, payload: Mapping[str, Any]) -> None:
        """Persist one summary for crash/restart restoration when run-scoped."""

        if not self.persist_handoff_summary:
            return
        run_id = str(self.usage_run_id or "").strip()
        if not run_id:
            return
        path = agent_session_handoff_path(self.workspace, run_id, str(self.agent_type))
        path.parent.mkdir(parents=True, exist_ok=True)
        serialized = json.dumps(
            {
                "version": 1,
                "run_id": run_id,
                "agent_type": str(self.agent_type),
                "summary": dict(payload),
            },
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        )
        temporary = path.with_suffix(path.suffix + ".tmp")
        temporary.write_text(serialized + "\n", encoding="utf-8")
        temporary.replace(path)

    def _record_token_usage(
        self,
        messages: list[LLMMessage],
        response: Any,
        *,
        phase: str,
        status: str,
        error: str | None,
        attempt: int = 1,
        retry: bool = False,
        attempt_disposition: str | None = None,
        retry_decision: str | None = None,
        guard: bool = False,
        error_class: str | None = None,
        tool_definitions: list[dict] | None = None,
        duration_ms: int | None = None,
        raw_output: str | None = None,
    ) -> dict[str, Any]:
        """Append one provider-round usage record, marking estimates explicitly.

        ``raw_output`` is what a failed attempt had received when its output
        could not be parsed; it is kept only on that attempt's record.
        """

        raw_usage = getattr(response, "usage", None)
        usage = raw_usage if isinstance(raw_usage, dict) else {}
        provider_input = usage.get("input_tokens", usage.get("prompt_tokens"))
        provider_output = usage.get("output_tokens", usage.get("completion_tokens"))
        if provider_input is not None and provider_output is not None:
            input_tokens = int(provider_input)
            output_tokens = int(provider_output)
            usage_source = "provider"
        else:
            input_tokens = _estimate_tokens(messages)
            output_tokens = _estimate_response_tokens(response)
            usage_source = "estimated"

        self._usage_totals["input_tokens"] += input_tokens
        self._usage_totals["output_tokens"] += output_tokens
        thinking_text = str(getattr(response, "thinking", "") or "")
        run_id = str(self.usage_run_id or self.agent_type)
        task_id = str(self.usage_task_id or "") or None
        serialization_started = time.perf_counter()
        message_payload = [
            {
                "role": message.role,
                "content": message.content or "",
                "images": [image.to_json() for image in getattr(message, "images", ())],
                "tool_call_id": message.tool_call_id,
                "is_tool_result": bool(message.is_tool_result),
                "tool_calls": [
                    {
                        "id": call.id,
                        "name": call.name,
                        "arguments": call.arguments,
                    }
                    for call in (message.tool_calls or [])
                ],
            }
            for message in messages
        ]
        serialized_messages = json.dumps(
            message_payload,
            ensure_ascii=False,
            sort_keys=True,
            default=str,
            separators=(",", ":"),
        )
        serialized_tools = json.dumps(
            tool_definitions or [],
            ensure_ascii=False,
            sort_keys=True,
            default=str,
            separators=(",", ":"),
        )
        serialization_ms = int(
            (time.perf_counter() - serialization_started) * 1000
        )
        pre_adapter_request_fingerprint = hashlib.sha256(
            f"{serialized_messages}\n{serialized_tools}".encode("utf-8")
        ).hexdigest()
        pre_adapter_message_fingerprint = hashlib.sha256(
            serialized_messages.encode("utf-8")
        ).hexdigest()
        pre_adapter_tool_schema_fingerprint = hashlib.sha256(
            serialized_tools.encode("utf-8")
        ).hexdigest()
        request_metrics = getattr(response, "request_metrics", None)
        if not isinstance(request_metrics, dict):
            request_metrics = {}
        provider_request_observed = bool(
            request_metrics.get("request_fingerprint")
            and request_metrics.get("message_fingerprint")
            and request_metrics.get("tool_schema_fingerprint")
        )
        request_fingerprint = str(
            request_metrics.get("request_fingerprint")
            or pre_adapter_request_fingerprint
        )
        message_fingerprint = str(
            request_metrics.get("message_fingerprint")
            or pre_adapter_message_fingerprint
        )
        tool_schema_fingerprint = str(
            request_metrics.get("tool_schema_fingerprint")
            or pre_adapter_tool_schema_fingerprint
        )
        message_chars = int(
            request_metrics.get("message_chars", len(serialized_messages))
            or 0
        )
        tool_schema_chars = int(
            request_metrics.get("tool_schema_chars", len(serialized_tools))
            or 0
        )
        prompt_details = usage.get("prompt_tokens_details")
        if not isinstance(prompt_details, dict):
            prompt_details = {}
        cached_input_tokens = int(
            usage.get(
                "cache_read_input_tokens",
                usage.get("cached_input_tokens", prompt_details.get("cached_tokens", 0)),
            )
            or 0
        )
        cache_write_input_tokens = int(
            usage.get(
                "cache_creation_input_tokens",
                usage.get("cache_write_input_tokens", 0),
            )
            or 0
        )
        uncached_input_tokens = max(
            0,
            input_tokens - cached_input_tokens - cache_write_input_tokens,
        )
        context_manifest_ref = getattr(
            self,
            "usage_context_manifest_ref",
            None,
        )
        provider_call_id = getattr(
            self,
            "usage_provider_call_id",
            None,
        )
        if not provider_call_id and context_manifest_ref:
            provider_call_id = Path(str(context_manifest_ref)).stem
        phase_turn_kind = (
            "guard"
            if guard or phase.startswith("guard")
            else "tool_followup"
            if phase == "tool_followup"
            else str(
                getattr(
                    self._current_message,
                    "turn_kind",
                    "task_initial",
                )
            )
        )
        queue_wait_ms = self._usage_queue_wait_ms
        context_build_ms = self._usage_context_build_ms
        tool_time_ms = self._usage_tool_time_ms
        self._usage_queue_wait_ms = 0
        self._usage_context_build_ms = 0
        self._usage_tool_time_ms = 0
        round_reason = getattr(self, "usage_round_reason", None)
        if not round_reason:
            round_reason = self._round_reason_for_phase(phase, attempt)
        attempt_kind = str(
            getattr(self, "usage_attempt_kind", None) or "provider_request"
        )
        provider_request_sent = bool(
            getattr(self, "usage_provider_request_sent", True)
        )
        record = {
            "timestamp": datetime.now().astimezone().isoformat(),
            "run_id": run_id,
            "task_id": task_id,
            "agent_id": str(self.agent_type),
            "stage": str(getattr(self, "usage_stage", "") or phase),
            "phase": phase,
            "turn_kind": phase_turn_kind,
            "provider": self.llm_provider.__class__.__name__,
            "model": self.llm_provider.model or "unknown",
            "status": status,
            "error": error,
            "error_class": error_class,
            "attempt": attempt,
            "retry": retry,
            "attempt_disposition": attempt_disposition,
            "retry_decision": retry_decision,
            "guard": guard or phase.startswith("guard"),
            "message_count": len(messages),
            "message_chars": message_chars,
            "tool_schema_chars": tool_schema_chars,
            "request_chars": int(
                request_metrics.get(
                    "request_chars",
                    len(serialized_messages) + len(serialized_tools),
                )
                or 0
            ),
            "request_fingerprint": request_fingerprint,
            "message_fingerprint": message_fingerprint,
            "tool_schema_fingerprint": tool_schema_fingerprint,
            "request_metric_source": (
                "provider_adapter_payload"
                if provider_request_observed
                else "agent_pre_adapter"
            ),
            "provider_request_representation": request_metrics.get(
                "representation"
            ),
            "pre_adapter_request_fingerprint": pre_adapter_request_fingerprint,
            "pre_adapter_message_fingerprint": pre_adapter_message_fingerprint,
            "pre_adapter_tool_schema_fingerprint": (
                pre_adapter_tool_schema_fingerprint
            ),
            "pre_adapter_message_chars": len(serialized_messages),
            "pre_adapter_tool_schema_chars": len(serialized_tools),
            "provider_call_id": provider_call_id,
            "context_manifest_ref": context_manifest_ref,
            "provider_call_ref": getattr(self, "usage_provider_call_ref", None)
            or context_manifest_ref,
            "provider_call_hash": getattr(self, "usage_provider_call_hash", None),
            "provider_request_sent": provider_request_sent,
            "attempt_kind": attempt_kind,
            "round_reason": round_reason,
            "reason_source": getattr(self, "usage_reason_source", None)
            or "agent_loop",
            "logical_round_id": getattr(self, "usage_logical_round_id", None),
            "parent_provider_call_id": getattr(
                self, "usage_parent_provider_call_id", None
            ),
            "context_manifest_version": getattr(
                self, "usage_context_manifest_version", None
            ),
            "pre_send_guard_status": getattr(
                self, "usage_pre_send_guard_status", None
            ),
            "rebuild_count": int(
                getattr(self, "usage_rebuild_count", 0) or 0
            ),
            "new_chars": int(getattr(self, "usage_new_chars", 0) or 0),
            "repeated_chars": int(
                getattr(self, "usage_repeated_chars", 0) or 0
            ),
            "repeated_stable_chars": int(
                getattr(self, "usage_repeated_stable_chars", 0) or 0
            ),
            "repeated_dynamic_chars": int(
                getattr(self, "usage_repeated_dynamic_chars", 0) or 0
            ),
            "duplicate_tool_result_chars": int(
                getattr(self, "usage_duplicate_tool_result_chars", 0) or 0
            ),
            "duplicate_completed_result_chars": int(
                getattr(self, "usage_duplicate_completed_result_chars", 0) or 0
            ),
            "duplicate_evidence_chars": int(
                getattr(self, "usage_duplicate_evidence_chars", 0) or 0
            ),
            "response_tool_call_count": len(
                getattr(response, "tool_calls", None) or []
            ),
            # Thinking and text share one output limit; recording both shows
            # whether a reply that hit the limit spent it on thinking.
            "stop_reason": getattr(response, "stop_reason", None),
            "output_limit": self._output_limit_for_request(),
            "response_text_chars": len(str(getattr(response, "content", "") or "")),
            "response_thinking_chars": len(thinking_text),
            "response_thinking_tokens_estimate": _estimate_text_tokens(thinking_text),
            "duration_ms": duration_ms,
            "queue_wait_ms": queue_wait_ms,
            "context_build_ms": context_build_ms,
            "serialization_ms": serialization_ms,
            "ttft_ms": getattr(response, "ttft_ms", None),
            "provider_active_ms": (
                getattr(response, "provider_active_ms", None)
                if getattr(response, "provider_active_ms", None) is not None
                else duration_ms
            ),
            "tool_time_ms": tool_time_ms,
            "execution_profile_id": getattr(
                self, "usage_execution_profile_id", None
            ),
            "execution_profile_version": getattr(
                self, "usage_execution_profile_version", None
            ),
            "execution_profile_sha256": getattr(
                self, "usage_execution_profile_sha256", None
            ),
            "resolved_provider_route": getattr(
                self, "usage_resolved_provider_route", "inherit"
            ),
            "resolved_model": getattr(
                self,
                "usage_resolved_model",
                self.llm_provider.model or "unknown",
            ),
            "task_priority": getattr(self, "usage_task_priority", None),
            "expected_duration_ms": getattr(
                self, "usage_expected_duration_ms", None
            ),
            "input_tokens": input_tokens,
            "cached_input_tokens": cached_input_tokens,
            "cache_write_input_tokens": cache_write_input_tokens,
            "uncached_input_tokens": uncached_input_tokens,
            "output_tokens": output_tokens,
            "total_tokens": input_tokens + output_tokens,
            "usage_source": usage_source,
            "agent_cumulative_input_tokens": self._usage_totals["input_tokens"],
            "agent_cumulative_output_tokens": self._usage_totals["output_tokens"],
        }
        if raw_output is not None:
            record["raw_output"] = raw_output
        return UsageLedger(self.workspace, run_id).record_attempt(**record)

    def _format_tool_result(
        self,
        result: Any,
        *,
        tool_name: str = "tool",
        tool_call_id: str = "result",
    ) -> str:
        """Format tool result for LLM.

        Args:
            result: Tool result.

        Returns:
            Formatted result string.
        """
        if isinstance(result, dict):
            filtered = {
                key: value
                for key, value in result.items()
                if not str(key).startswith("_ui_") and str(key) != "completion_summary"
            }
            rendered = json.dumps(filtered, ensure_ascii=False, default=str)
        elif isinstance(result, str):
            rendered = result
        else:
            rendered = json.dumps(result, ensure_ascii=False, default=str)

        rendered = _sanitize_provider_visible_text(rendered)

        max_chars = self.config.max_tool_result_chars
        if len(rendered) <= max_chars:
            return rendered

        # A page already has a stable source and cursor. Fit its content to
        # the wire budget (including JSON escaping) instead of persisting a
        # second truncation envelope around it. The next read stays on the
        # original artifact and advances by the characters actually shown.
        if (
            tool_name in {"open_artifact", "open_tool_result"}
            and isinstance(result, dict)
            and isinstance(result.get("ref"), str)
            and isinstance(result.get("content"), str)
            and isinstance(result.get("offset"), int)
            and isinstance(result.get("total"), int)
            and isinstance(result.get("returned"), int)
        ):
            page = dict(filtered)
            content = result["content"]
            low, high = 0, len(content)
            fitted = None
            while low <= high:
                size = (low + high) // 2
                end = result["offset"] + size
                page.update(
                    content=content[:size], returned=size,
                    truncated=end < result["total"],
                    next_offset=end if end < result["total"] else None,
                )
                encoded = _sanitize_provider_visible_text(
                    json.dumps(page, ensure_ascii=False, default=str)
                )
                if len(encoded) <= max_chars:
                    if size > 0:
                        fitted = encoded
                    low = size + 1
                else:
                    high = size - 1
            if fitted is not None:
                return fitted

        # A workflow turn has only its task's tools, so it cannot read back a
        # stored copy.  A correction is about as long as the rejected call and
        # ends with what to do next, so such a turn gets it whole; any other
        # long result is cut to a preview that says the rest is out of reach.
        readable = self.tools.get("open_tool_result") is not None
        if (
            not readable
            and isinstance(result, dict)
            and result.get("status") == "correction_required"
        ):
            return rendered
        preview_chars = max(0, max_chars - 1024)
        if not readable:
            while True:
                preview = rendered[:preview_chars]
                encoded = json.dumps(
                    {
                        "truncated": True,
                        "tool": tool_name,
                        "original_chars": len(rendered),
                        "preview_chars": len(preview),
                        "instruction": (
                            "结果过长，只显示开头部分，其余内容本回合读不到；"
                            "需要时换用更具体的参数重新调用该工具。"
                        ),
                        "preview": preview,
                    },
                    ensure_ascii=False,
                )
                if len(encoded) <= max_chars or preview_chars == 0:
                    return encoded
                preview_chars = max(0, preview_chars - (len(encoded) - max_chars))

        safe_agent = "".join(
            char if char.isalnum() or char in "-_." else "_"
            for char in str(self.agent_type)
        )
        safe_call = "".join(
            char if char.isalnum() or char in "-_." else "_"
            for char in str(tool_call_id)
        )
        opaque_ref = self.artifact_gateway.short_handle(
            self.artifact_gateway.persist_internal(
                "tool-result", f"{safe_agent}:{safe_call}", rendered
            )
        )
        while True:
            preview = rendered[:preview_chars]
            compact = {
                "truncated": True,
                "tool": tool_name,
                "full_result_ref": opaque_ref,
                "original_chars": len(rendered),
                "preview_offset": 0,
                "preview_chars": len(preview),
                "preview_end_offset": len(preview),
                "next_offset": len(preview),
                "recommended_limit": 8000,
                "instruction": (
                    "如需剩余内容，调用 open_tool_result，ref 使用 full_result_ref，"
                    "offset 使用 next_offset，省略 limit 即按 8000 字符读取；"
                    "已有内容仍在上下文时无需重读；压缩后遗失内容时可重读原引用。"
                ),
                "preview": preview,
            }
            encoded = json.dumps(compact, ensure_ascii=False)
            if len(encoded) <= max_chars or preview_chars == 0:
                return encoded
            preview_chars = max(0, preview_chars - (len(encoded) - max_chars))

    async def _set_status(self, status: AgentStatus) -> None:
        """Set agent status and notify GUI via bus.

        Args:
            status: New agent status.
        """
        self._status = status
        if not agent_is_working(status):
            self._turn_complete_event.set()
        else:
            self._turn_complete_event.clear()

        # In debug mode, use DEBUG_MODE status
        display_status = AgentStatus.DEBUG_MODE if self._debug_mode else status

        await self.bus.publish(
            StatusChange(
                agent_type=self.agent_type,
                status=display_status,
            )
        )

    def set_debug_mode(self, enabled: bool) -> None:
        """Enable or disable debug mode.

        When enabled, unsubscribes from the MessageBus entirely so the
        agent only processes direct user input (no Main Agent coordination).
        When disabled, re-subscribes to the bus.

        Args:
            enabled: Whether debug mode is enabled.
        """
        self._debug_mode = enabled

        if enabled:
            self.bus.unsubscribe(UserMessage, self._bus_callback)
            logger.info("Debug mode enabled for agent: {} (unsubscribed from bus)", self.agent_type)
        else:
            self.bus.subscribe(UserMessage, self._bus_callback)
            logger.info("Debug mode disabled for agent: {} (re-subscribed to bus)", self.agent_type)

    @property
    def debug_mode(self) -> bool:
        """Check if debug mode is enabled.

        Returns:
            True if debug mode is enabled.
        """
        return self._debug_mode

    async def _get_cached_system_prompt(self) -> str:
        """Return the cached system prompt, rebuilding it when sources change.

        The prompt is assembled from the runtime prompt and shared context.
        The assembled text is cached, but the cache is invalidated
        automatically when the underlying prompt files change.
        """
        if self._system_prompt_override is not None:
            return self._system_prompt_override

        agent_type_str = self._get_agent_type_str()
        logger.debug("Loading system prompt for agent: {}", self.agent_type)
        prompt_signature = self._prompt_loader.get_signature(agent_type_str)
        current_signature = (
            agent_type_str,
            prompt_signature,
            bool(self._manifest_manager and self.agent_id != "main"),
        )

        if (
            self._cached_system_prompt is not None
            and self._cached_system_prompt_signature == current_signature
        ):
            return self._cached_system_prompt

        parts: list[str] = [self._prompt_loader.load_prompt(agent_type_str)]

        shared = self._prompt_loader.load_shared_context()
        if shared:
            parts.append(shared)

        # Manifest hint — sub-agents only
        if self._manifest_manager and self.agent_id != "main":
            parts.append(
                "\n\n[Manifest]\n"
                "你可以在需要时使用 manifest 了解当前本地提供了哪些文件。"
                "文件描述应简短，更复杂的关系、依赖、协作说明写在自由文本区。"
                "只有在本轮结束前，才重点补充 manifest 的自由文本区。"
            )

        self._cached_system_prompt = "\n\n".join(parts)
        self._cached_system_prompt_signature = current_signature
        return self._cached_system_prompt

    async def _get_system_prompt(self) -> str:
        """Return stable instructions; live board data is inserted at dispatch."""
        prompt = await self._get_cached_system_prompt()
        if self.tools is None or not self.tools.get_all():
            return prompt
        limit = self.config.max_tool_calls_per_round
        return (
            f"{prompt}\n\n[工具调用]\n每轮最多发起 {limit} 个工具调用。超出部分里只读的调用"
            "会依次执行；会改动内容的调用会被跳过，需要在下一轮重新发起。"
            "提交最终结果不受这个批次上限限制，但仍要通过结果校验。"
        )

    def _with_live_task_state(self, messages: list[LLMMessage]) -> list[LLMMessage]:
        """Append current board state after history, outside the persisted log.

        Called once per logical request after context rebuilding and before
        budget accounting. Retries reuse the same payload; the next request
        reads fresh state. Keeping mutable state last leaves the stable prefix
        and append-only history reusable by Provider prefix caches.
        """
        state = self._build_task_state_section()
        if not state or not messages:
            return messages
        return [
            *messages,
            LLMMessage(role="user", content="<runtime_task_state>\n" + state + "\n</runtime_task_state>"),
        ]

    async def _build_messages(self) -> list[LLMMessage]:
        """Build the message list for any LLM request.

        System prompt is always first (with cache_control for Anthropic caching),
        followed by the recorded conversation history.  This single entry-point
        is used by both the initial streaming call *and* tool-call iterations, so
        the system prompt is never accidentally dropped.
        """
        sanitized_history = [
            LLMMessage(
                role=msg.role,
                content=msg.content or "",
                tool_calls=msg.tool_calls,
                tool_call_id=msg.tool_call_id,
                is_tool_result=msg.is_tool_result,
                thinking=msg.thinking,
                cache_control=msg.cache_control,
                images=msg.images,
            )
            for msg in self._conversation_history
        ]
        if self._handoff_summary and not any(
            _HANDOFF_SUMMARY_MARKER in str(message.content or "")
            for message in sanitized_history
        ):
            sanitized_history.insert(
                0,
                LLMMessage(
                    role="user",
                    content=_render_handoff_summary(self._handoff_summary),
                ),
            )
        # This method only assembles the retained conversation.  The typed
        # Provider rebaser is invoked exactly once by ``_chat_with_retries``
        # for each logical round, after tool schemas are available and before
        # any budget trim or network admission.
        return [
            LLMMessage(role="system", content=await self._get_system_prompt(), cache_control=True),
            *sanitized_history,
        ]

    def _build_task_state_section(self) -> str:
        """Build current task-board data for the dynamic dispatch block.

        Rules:
        - Incomplete tasks: show all
        - Completed tasks: show only 10 most recently completed (by completed_at)
        """
        task_board = self._task_board
        if task_board is None and self._loop_manager is not None:
            task_board = getattr(self._loop_manager, "_task_board", None)
        if task_board is None:
            return ""

        def _merge_by_identity(primary, fallback):
            seen = set()
            merged = []
            for task in [*primary, *fallback]:
                key = (task.task_id, task.source_agent, task.target_agent)
                if key in seen:
                    continue
                seen.add(key)
                merged.append(task)
            return merged

        todolist = _merge_by_identity(
            task_board.get_todolist(self.agent_type, session_id=self._current_session_id),
            task_board.get_todolist(self.agent_type),
        )
        waitlist = _merge_by_identity(
            task_board.get_waitlist(self.agent_type, session_id=self._current_session_id),
            task_board.get_waitlist(self.agent_type),
        )

        if not todolist and not waitlist:
            return ""

        lines = ["\n[当前任务]"]

        # Helper to format task list
        def format_task_list(tasks, is_waitlist: bool = False) -> list[str]:
            if not tasks:
                return []

            # Separate incomplete and completed
            incomplete = [t for t in tasks if t.status != TaskStatus.COMPLETED]
            completed = [t for t in tasks if t.status == TaskStatus.COMPLETED]

            result = []

            # Show all incomplete tasks first
            for t in incomplete:
                if is_waitlist:
                    tgt = t.target_agent
                    result.append(f"  - task_id={t.task_id} 等待{tgt} {t.brief}")
                else:
                    status_map = {
                        TaskStatus.PENDING: "待处理",
                        TaskStatus.IN_PROGRESS: "进行中",
                        TaskStatus.FAILED: "失败",
                        TaskStatus.CANCELLED: "已取消",
                    }
                    s = status_map.get(t.status, t.status.value)
                    result.append(f"  - task_id={t.task_id} {s} {t.brief}")

            # Show 10 most recently completed tasks
            if completed:
                # Sort by completed_at descending (most recent first)
                completed_sorted = sorted(
                    completed, key=lambda t: t.completed_at or datetime.min, reverse=True
                )[:10]

                for t in completed_sorted:
                    if is_waitlist:
                        tgt = t.target_agent
                        result.append(f"  - task_id={t.task_id} 等待{tgt} {t.brief} (已完成)")
                    else:
                        result.append(f"  - task_id={t.task_id} 已完成 {t.brief}")

            return result

        if todolist:
            lines.append("待办:")
            lines.extend(format_task_list(todolist, is_waitlist=False))

        if waitlist:
            lines.append("等待:")
            lines.extend(format_task_list(waitlist, is_waitlist=True))

        return "\n".join(lines)

    def _get_agent_type_str(self) -> str:
        """Return this loop's registry identifier for prompt loading.

        Returns:
            Agent type string identifier.
        """
        return self.agent_id
