"""Generic typed-result submission tool for one Agent task.

The tool validates the submission against the task's output contract.  A valid
submission is persisted and announced as the task's typed terminal.  An invalid
one is reported as a recovery event and answered with correction feedback in
the same conversation; a repeated defect or an exhausted budget ends the task
with a persisted failure instead of guessing content.

A correction need only carry what was wrong: it is merged into the rejected
submission (``merge_correction``), unless it is itself a whole submission
that meets the contract, which then stands on its own, so a field the first
submission put in the wrong place cannot come back.  A list sent as JSON text
that does not read is kept up to where it breaks; the model is told where and
why, which items were received and which were not, and the task is not
accepted until every item begun in that text has been received.

An Agent that produces several contracts gets the generic form instead: the
tool declares only "an object", the same for every task, and the task message
carries the task's own schema.  The tool list of a conversation then stays the
same from task to task, so the provider's prompt cache keeps hitting, while the
model still fills one flat object exactly as that schema says.  The result is
validated against the task's contract on receipt, as in the plain form.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Collection
from typing import Any

from manyselves.interfaces.types import AgentResultMessage
from manyselves.kernel.contracts import ContractAdapter, ContractValidationError
from manyselves.kernel.contracts.decoding import (
    UnreadText,
    _follow,
    read_json_text,
    unread_json_text,
)
from manyselves.kernel.recovery import RecoveryActionKind

from ..agent_results import FileAgentResultStore
from .registry import Tool

RecoveryCallback = Callable[[str, dict[str, Any]], Awaitable[Any]]


#: The generic form's arguments: one object, whatever the task's contract.
GENERIC_SCHEMA: dict[str, Any] = {"type": "object", "additionalProperties": True}


class SubmitResultTool(Tool):
    name = "submit_result"
    side_effect = "terminal"
    parallel_safe = False
    max_validation_failures = 8

    def __init__(
        self,
        *,
        sender: str,
        workflow_id: str,
        run_id: str,
        task_id: str,
        task_attempt_id: str,
        session_id: str,
        conversation_id: str,
        agent_id: str,
        input_value: Any,
        output_contract_id: str,
        output_contract: ContractAdapter,
        store: FileAgentResultStore,
        bus: Any,
        recovery_callback: RecoveryCallback | None = None,
        generic: bool = False,
        store_task_id: str | None = None,
        reads: Callable[[], dict[str, Any]] | None = None,
    ) -> None:
        self.sender = sender
        self.workflow_id = workflow_id
        self.run_id = run_id
        self.task_id = task_id
        self.task_attempt_id = task_attempt_id
        self.session_id = session_id
        self.conversation_id = conversation_id
        self.agent_id = agent_id
        self.input_value = input_value
        self.output_contract_id = output_contract_id
        self.output_contract = output_contract
        self.store = store
        self.bus = bus
        self.recovery_callback = recovery_callback
        self.store_task_id = store_task_id or task_id
        self.generic = generic
        # What the call read besides its input, saved with an accepted result.
        self.reads = reads
        if output_contract.json_schema().get("type") != "object":
            raise ValueError(
                f"submit_result requires an object output contract: {output_contract_id}"
            )
        if generic:
            self.input_schema = dict(GENERIC_SCHEMA)
            self.description = (
                "提交当前任务的最终结构化结果。参数直接按任务消息里 output_schema "
                "给出的 schema 填写，不要包一层，也不要传 JSON 字符串。"
            )
        else:
            self.input_schema = output_contract.json_schema()
            self.description = (
                f"提交本任务的最终结构化结果（{output_contract_id}）。"
                "参数直接按 schema 填写，不要包一层 payload，也不要传 JSON 字符串。"
            )
        self._failures = 0
        self._seen_errors: dict[str, int] = {}
        # The last rejected submission: a correction need only carry what was
        # wrong, and is merged into it before validation.
        self._rejected: dict[str, Any] | None = None
        # Fields this task sent as JSON text that were read back as lists or objects.
        self._read_from_text: list[str] = []
        # By list field: the ids of the items begun in text that did not read,
        # each to be received before the result is accepted.
        self._owed: dict[str, list[str]] = {}
        # The accepted submission, when it was merged from several calls: the
        # conversation keeps it in place of the last call's own arguments.
        self.merged_submission: dict[str, Any] | None = None

    async def __call__(self, **submission: Any) -> dict[str, Any]:
        schema = self.output_contract.json_schema()
        # A list or object sent as its JSON text is read back before a
        # correction is merged, so a corrected item still replaces only the
        # item with its id, and the rejected submission is kept as lists.
        candidate, read = read_json_text(dict(submission), schema)
        if read:
            self._read_from_text.extend(f for f in read if f not in self._read_from_text)

        # Safe normalization: single-key wrapper unwrap, then extra-key stripping.
        unwrapped_wrapper: str | None = None
        ignored_extra_fields: list[str] = []
        props = schema.get("properties") or {}
        if isinstance(candidate, dict) and len(candidate) == 1:
            (wrapper_key, inner), = candidate.items()
            if (
                wrapper_key not in props
                and isinstance(inner, dict)
                and any(k in props for k in inner)
            ):
                candidate = dict(inner)
                unwrapped_wrapper = wrapper_key
                # Re-read JSON text on the unwrapped content.
                candidate, read2 = read_json_text(candidate, schema)
                if read2:
                    self._read_from_text.extend(f for f in read2 if f not in self._read_from_text)
        candidate, ignored_extra_fields = _strip_extra_keys(candidate, schema, schema)

        # Text that does not read: the items before the break are kept, and
        # every item begun in it is owed until it is received.
        unread = unread_json_text(candidate, schema)
        for field, text in unread.items():
            if text.items is not None:
                candidate[field] = list(text.items)
                owed = self._owed.setdefault(field, [])
                owed.extend(i for i in [*text.kept_ids, *(text.rest_ids or [])] if i not in owed)
        merged = self._rejected is not None and not self._stands_alone(candidate, schema)
        if merged:
            candidate = merge_correction(
                self._rejected, candidate, schema=schema, keep=tuple(self._owed)
            )
            candidate, extra_after_merge = _strip_extra_keys(candidate, schema, schema)
            ignored_extra_fields.extend(f for f in extra_after_merge if f not in ignored_extra_fields)
        problems = [_unread_line(field, text) for field, text in unread.items()]
        problems += _owed_lines(self._owed, candidate, unread)
        try:
            result = self.output_contract.validate(candidate)
        except ContractValidationError as exc:
            rest = _without_fields(str(exc), unread)
            if rest:
                problems.append(rest)
        if problems:
            self._rejected = candidate
            return await self._correction("\n".join(problems))
        self.merged_submission = dict(candidate) if merged else None
        if hasattr(result, "model_dump"):
            result = result.model_dump(mode="json")
        result_ref = self.store.save(
            conversation_id=self.conversation_id,
            task_id=self.store_task_id,
            agent_id=self.agent_id,
            input_value=self.input_value,
            status="completed",
            result=result,
            reads=self.reads() if self.reads is not None else None,
        )
        await self._publish(result_ref, "completed", "")
        accepted: dict[str, Any] = {"status": "ok", "accepted": True, "result_path": result_ref}
        if self._read_from_text:
            # Kept in the conversation record, so a run shows where it relied on this.
            accepted["read_from_json_text"] = list(self._read_from_text)
        if unwrapped_wrapper:
            accepted["unwrapped_wrapper"] = unwrapped_wrapper
        if ignored_extra_fields:
            accepted["ignored_extra_fields"] = ignored_extra_fields
        return accepted

    def _stands_alone(self, candidate: dict[str, Any], schema: dict[str, Any]) -> bool:
        """Whether a correction is a whole submission that meets the contract by itself.

        It is whole when it leaves out none of the declared fields the
        rejected submission filled, and has no fewer items in a list of items
        with ids, and no fewer keys in a map, than the rejected submission.
        A list kept from text that did not read is whole only with every item
        kept from it again: the model was told those need not be resent.
        """

        rejected = self._rejected or {}
        declared = schema.get("properties")
        if not isinstance(declared, dict):
            return False
        for field, before in rejected.items():
            if field not in declared or before in (None, "", [], {}):
                continue
            if field not in candidate:
                return False
            after = candidate[field]
            if _keyed(before) and not isinstance(after, list):
                return False
            if _keyed(before) and (
                len(after) < len(before)
                or field in self._owed
                and not {item["id"] for item in before}
                <= {item.get("id") for item in after if isinstance(item, dict)}
            ):
                return False
            if isinstance(before, dict) and isinstance(after, dict) and len(after) < len(before):
                return False
        try:
            self.output_contract.validate(candidate)
        except ContractValidationError:
            return False
        return True

    async def _correction(self, error: str) -> dict[str, Any]:
        self._failures += 1
        repeated = self._seen_errors.get(error, 0) + 1
        self._seen_errors[error] = repeated
        decision = None
        if self.recovery_callback is not None:
            decision = await self.recovery_callback(
                "invalid_structured_output",
                {"task_id": self.task_id, "error": error},
            )
        declared_action = getattr(decision, "action", None)
        stop = (
            repeated >= 2
            or self._failures >= self.max_validation_failures
            or declared_action in {RecoveryActionKind.STOP, RecoveryActionKind.FAIL}
        )
        if not stop:
            feedback: dict[str, Any] = {
                "status": "correction_required",
                "accepted": False,
                "error": error,
                "output_contract": self.output_contract_id,
                "remaining_attempts": self.max_validation_failures - self._failures,
                "instruction": (
                    "结果不符合 output contract。只按 error 修正，再调用一次 submit_result，"
                    "只交出错的部分：列表里出错的条目（带原来的 id，整条重写），"
                    "或对象里出错的那个键；其余已交的内容程序会保留并合并。"
                    "不要整份重交，也不要重复同一个被拒的提交。"
                ),
            }
            prompt = getattr(decision, "prompt", None)
            if prompt:
                feedback["instruction"] = prompt
            return feedback
        if repeated >= 2:
            cause = "the same validation error was repeated"
        elif self._failures >= self.max_validation_failures:
            cause = "the correction budget was exhausted"
        else:
            cause = "the recovery policy stopped correction"
        reason = f"structured submission failed: {cause}; error={error}"
        result_ref = self.store.save(
            conversation_id=self.conversation_id,
            task_id=self.store_task_id,
            agent_id=self.agent_id,
            input_value=self.input_value,
            status="failed",
            reason=reason,
        )
        await self._publish(result_ref, "failed", reason)
        return {
            "status": "failed",
            "accepted": False,
            "error": reason,
            "result_path": result_ref,
            "instruction": "不要再提交；本任务已按失败结束。",
        }

    async def _publish(self, result_ref: str, status: str, content: str) -> None:
        await self.bus.publish(
            AgentResultMessage(
                workflow_id=self.workflow_id,
                task_id=self.task_id,
                run_id=self.run_id,
                sender=self.sender,
                recipient="workflow",
                artifact_refs=[result_ref],
                result_path=result_ref,
                status=status,
                content=content,
                task_attempt_id=self.task_attempt_id,
                session_id=self.session_id,
            )
        )


__all__ = ["GENERIC_SCHEMA", "SubmitResultTool"]


def _unread_line(field: str, text: UnreadText) -> str:
    """What the model is told about one field whose JSON text did not read."""

    if text.cut:
        head = f"{field}：这段 JSON 文字（{text.length} 字）到结尾还没有收口，多半是输出被截断了。"
    else:
        head = (
            f"{field}：这段 JSON 文字（{text.length} 字）在第 {text.at} 字处读不下去："
            f"{text.reason}。断点前后：{text.around}\n"
        )
    if text.items is None:
        return head + f"请把 {field} 整个重新交一次，直接写成对象，不要写成字符串。"
    kept = text.kept_ids
    if kept:
        got = f"程序已收下前 {len(text.items)} 条（{kept[0]} 至 {kept[-1]}），这些不用重交。"
    elif text.items:
        got = f"程序已收下前 {len(text.items)} 条，这些不用重交。"
    else:
        got = "程序一条也没有收到。"
    if text.rest_ids and text.cut:
        rest = (
            f"{text.rest_ids[0]} 只写了开头，它和它后面你要写的全部条目都没有收到"
            f"（已读到的编号：{'、'.join(text.rest_ids)}）。请从 {text.rest_ids[0]} 起接着补交到最后一条"
        )
    elif text.rest_ids:
        rest = (
            f"从 {text.rest_ids[0]} 起的 {len(text.rest_ids)} 条没有收到："
            f"{'、'.join(text.rest_ids)}。请把这些条目补交"
        )
    elif text.rest_ids is not None and kept:
        rest = f"断点之后没有读到完整的条目编号。请补交 {kept[-1]} 之后的全部条目（{kept[-1]} 若已是最后一条，就把它再交一次）"
    else:
        rest = f"请从第 {len(text.items) + 1} 条起把其余条目全部补交"
    return f"{head}{got}{rest}，{field} 直接写成数组，不要写成字符串。"


def _without_fields(error: str, unread: dict[str, UnreadText]) -> str:
    """The contract's report without the lines on fields already described as unread."""

    if not unread:
        return error
    head, _, body = error.partition("\n")
    if not head.endswith("处不符合："):
        return error
    kept = [
        line for line in body.splitlines()
        if not any(line.startswith(f) and line[len(f):len(f) + 1] in (":", "[", ".", "（") for f in unread)
    ]
    return f"{len(kept)} 处不符合：\n" + "\n".join(kept) if kept else ""


def _owed_lines(
    owed: dict[str, list[str]], candidate: dict[str, Any], unread: dict[str, UnreadText]
) -> list[str]:
    """The items begun in earlier unreadable text and still not received, by field."""

    lines: list[str] = []
    for field, ids in owed.items():
        if field in unread:
            continue  # this submission's own line already names what is missing
        value = candidate.get(field)
        have = {item["id"] for item in value if isinstance(item, dict) and isinstance(item.get("id"), str)} if isinstance(value, list) else set()
        missing = [i for i in ids if i not in have]
        if missing:
            lines.append(
                f"{field}：之前那段读不通的文字里开了头、程序还没收到的条目有 {len(missing)} 条："
                f"{'、'.join(missing)}。请补交这些条目，{field} 直接写成数组，不要写成字符串；已收下的不用重交。"
            )
    return lines


def _strip_extra_keys(
    value: Any, schema: dict[str, Any], root: dict[str, Any], path: str = ""
) -> tuple[Any, list[str]]:
    """Recursively strip extra keys from objects where additionalProperties: False and it is safe.

    Safe means ALL required keys are present AND at least one declared property
    is present, so we never mask a misspelled required field, and never accept
    {"foo": 1} as a valid empty object when every declared property is optional.
    Uses _follow to handle $ref, anyOf/oneOf (e.g. Pydantic Optional[SubModel]) and
    additionalProperties dict-value schemas.
    """
    stripped: list[str] = []
    if isinstance(value, dict):
        followed = _follow(schema, root, "object", 0)
        if followed is None:
            return value, stripped
        props = followed.get("properties") if isinstance(followed.get("properties"), dict) else {}
        additional = followed.get("additionalProperties")
        required = set(followed.get("required") or [])
        if additional is False and props:
            has_required = required <= set(value)
            has_declared = any(k in props for k in value)
            if has_required and has_declared:
                result: dict[str, Any] = {}
                for k, v in value.items():
                    if k in props:
                        sub_v, sub_stripped = _strip_extra_keys(v, props[k], root, f"{path}.{k}" if path else k)
                        result[k] = sub_v
                        stripped.extend(sub_stripped)
                    else:
                        stripped.append(f"{path}.{k}" if path else k)
                return result, stripped
        # Even without stripping at this level, recurse into declared properties and
        # additionalProperties dict-value schemas.
        if props:
            result = {}
            for k, v in value.items():
                if k in props:
                    sub_v, sub_stripped = _strip_extra_keys(v, props[k], root, f"{path}.{k}" if path else k)
                    result[k] = sub_v
                    stripped.extend(sub_stripped)
                elif isinstance(additional, dict):
                    sub_v, sub_stripped = _strip_extra_keys(v, additional, root, f"{path}.{k}" if path else k)
                    result[k] = sub_v
                    stripped.extend(sub_stripped)
                else:
                    result[k] = v
            return result, stripped
    elif isinstance(value, list):
        followed = _follow(schema, root, "array", 0)
        items_schema = followed.get("items") if isinstance(followed, dict) else None
        if isinstance(items_schema, dict):
            result_list: list[Any] = []
            for i, item in enumerate(value):
                sub_v, sub_stripped = _strip_extra_keys(item, items_schema, root, f"{path}[{i}]")
                result_list.append(sub_v)
                stripped.extend(sub_stripped)
            return result_list, stripped
    return value, stripped


def _keyed(items: Any) -> bool:
    return isinstance(items, list) and bool(items) and all(
        isinstance(item, dict) and isinstance(item.get("id"), str) for item in items
    )


def merge_correction(
    rejected: dict[str, Any],
    correction: dict[str, Any],
    *,
    schema: dict[str, Any] | None = None,
    keep: Collection[str] = (),
) -> dict[str, Any]:
    """The rejected submission with a correction applied.

    A full resubmission (every required field, and no list of items shorter
    than before) stands on its own.  Otherwise a list of items with ids is
    merged by id (a corrected item replaces the one with its id, a new id is
    added in order), an object field is merged key by key, any other field is
    replaced, and fields the correction leaves out keep their submitted
    value.  A top-level field the schema does not allow is dropped, so a
    wrongly named field in the rejected submission cannot come back.  The
    items of a field in ``keep`` (kept from text that did not read) are
    merged by id even into a full resubmission.
    """

    schema = schema or {}
    required = set(schema.get("required") or [])
    shorter = any(
        _keyed(rejected.get(field)) and isinstance(value, list)
        and len(value) < len(rejected[field])
        for field, value in correction.items()
    )
    if required and required <= set(correction) and not shorter and not set(keep) & set(correction):
        return dict(correction)
    merged = dict(rejected)
    for field, value in correction.items():
        before = rejected.get(field)
        if _keyed(before) and _keyed(value):
            replaced = {item["id"]: item for item in value}
            items = [replaced.pop(item["id"], item) for item in before]
            merged[field] = items + list(replaced.values())
        elif isinstance(before, dict) and isinstance(value, dict):
            merged[field] = {**before, **value}
        else:
            merged[field] = value
    allowed = schema.get("properties")
    if allowed and schema.get("additionalProperties") is False:
        merged = {
            field: value for field, value in merged.items()
            if field in allowed or field in correction
        }
    return merged

