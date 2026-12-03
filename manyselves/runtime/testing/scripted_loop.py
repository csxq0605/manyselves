"""A scripted stand-in for a Provider-backed AgentLoop.

Each user turn is answered by the next step of ``script`` (a list, or a
callable receiving the UserMessage):

- ``("submit", [args, ...])`` calls ``submit_result`` until one is accepted
  (the arguments are the result object itself);
- ``("tool_then_submit", tool_args, submit_args)`` calls ``lookup`` first;
- ``("tools_then_submit", [(name, args), ...], submissions)`` calls the named
  tools in order, then submits like ``"submit"``; ``submissions`` may be a
  callable receiving the tools' results;
- ``("say", text)``, ``("max_tokens", text)``, ``("tool_slice", text)`` end the
  turn with that response; a non-empty text is added to the history;
- ``("error", text, details)`` ends the turn the way the Agent loop reports a
  failed request: an Error message with the runtime's verdict in ``details``
  (for example ``{"category": "rate_limit", "retryable": True}``).
"""

from __future__ import annotations

from typing import Any

from manyselves.interfaces.types import AgentResponse, Error, UserMessage
from manyselves.runtime.loops.agent_loop import (
    AGENT_MAX_TOKENS_CONTINUATION_REQUIRED,
    AGENT_TURN_CONTINUATION_REQUIRED,
)
from manyselves.runtime.loops.bus import MessageBus
from manyselves.runtime.providers.base import LLMToolCall
from manyselves.runtime.providers.base import Message as LLMMessage


class ScriptedLoop:
    """Answer each user turn with the next scripted step."""

    def __init__(self, bus: MessageBus, script: Any, kwargs: dict[str, Any]) -> None:
        self.bus = bus
        self.script = script
        self.kwargs = kwargs
        self.tools = kwargs["tools"]
        # Like AgentLoop: the Provider and settings this session answers with.
        self.llm_provider = kwargs.get("llm_provider")
        self.config = kwargs.get("config")
        self.history: list[LLMMessage] = []
        self.restored: list[list[Any]] = []
        self.received: list[UserMessage] = []
        self.task_contexts: list[dict[str, Any]] = []
        self.feedback: list[Any] = []
        self._callback = None
        self.initial_session_restore = None
        self.persist_handoff_summary = False
        self._turn_start: int | None = None

    def restore_conversation(self, messages, *, task_boundaries=(), handoff_summary=None):
        del task_boundaries, handoff_summary
        restored = [
            message
            if isinstance(message, LLMMessage)
            else LLMMessage(
                role=message["role"],
                content=message["content"],
                tool_calls=[
                    LLMToolCall(call["id"], call["name"], call["arguments"])
                    for call in message.get("tool_calls") or ()
                ]
                or None,
                tool_call_id=message.get("tool_call_id"),
                is_tool_result=bool(message.get("is_tool_result", False)),
            )
            for message in messages
        ]
        self.restored.append(restored)
        self.history = list(restored)

    def replace_conversation(self, messages) -> None:
        self.history = list(messages)

    def conversation_messages(self) -> list[LLMMessage]:
        return list(self.history)

    def begin_turn(self) -> None:
        # Nothing is compacted here, so a turn starts where the history ended.
        self._turn_start = len(self.history)

    def turn_start_index(self) -> int | None:
        return self._turn_start

    def begin_typed_task(self, context: dict[str, Any]) -> bool:
        self.task_contexts.append(dict(context))
        return True

    async def start(self) -> None:
        async def respond(message: UserMessage) -> None:
            if message.agent_type != self.kwargs["agent_type"]:
                return
            try:
                await answer(message)
            except Exception as exc:  # noqa: BLE001 - a script that raised ends its turn, not the test
                # Left alone the turn would never end and the test would hang;
                # a program failure ends the Run, and the script may say what raised.
                await self.bus.publish(
                    Error(
                        source=self.kwargs["agent_type"],
                        message=f"scripted turn raised {type(exc).__name__}: {exc}",
                        details={"category": "program", "retryable": False},
                        workflow_id=message.workflow_id,
                        run_id=message.run_id,
                        task_id=message.task_id,
                        task_attempt_id=message.task_attempt_id,
                        session_id=message.session_id,
                    )
                )

        async def answer(message: UserMessage) -> None:
            self.received.append(message)
            self.history.append(LLMMessage(role="user", content=message.content))
            step = (
                self.script(message) if callable(self.script) else self.script.pop(0)
            )
            kind = step[0]
            if kind == "submit":
                await self._submit(step[1])
                return
            if kind == "tools_then_submit":
                results = []
                for name, arguments in step[1]:
                    result = await self.tools.get(name)(**arguments)
                    self.feedback.append(result)
                    results.append(result)
                await self._submit(step[2](results) if callable(step[2]) else step[2])
                return
            if kind == "tool_then_submit":
                result = await self.tools.get("lookup")(**step[1])
                self.feedback.append(result)
                await self.tools.get("submit_result")(**step[2])
                return
            if kind == "error":
                await self.bus.publish(
                    Error(
                        source=self.kwargs["agent_type"],
                        message=step[1],
                        details=dict(step[2]),
                        workflow_id=message.workflow_id,
                        run_id=message.run_id,
                        task_id=message.task_id,
                        task_attempt_id=message.task_attempt_id,
                        session_id=message.session_id,
                    )
                )
                return
            if kind in {"say", "max_tokens", "tool_slice"}:
                if len(step) > 1 and step[1]:
                    self.history.append(LLMMessage(role="assistant", content=step[1]))
                content = {
                    "say": step[1] if len(step) > 1 else "",
                    "max_tokens": AGENT_MAX_TOKENS_CONTINUATION_REQUIRED,
                    "tool_slice": AGENT_TURN_CONTINUATION_REQUIRED,
                }[kind]
                await self.bus.publish(
                    AgentResponse(
                        agent_type=self.kwargs["agent_type"],
                        content=content,
                        message_id=message.message_id,
                        workflow_id=message.workflow_id,
                        run_id=message.run_id,
                        task_id=message.task_id,
                        task_attempt_id=message.task_attempt_id,
                        session_id=message.session_id,
                    )
                )
                return
            raise AssertionError(f"unknown step {kind}")

        self._callback = respond
        self.bus.subscribe(UserMessage, respond)

    async def _submit(self, submissions: list[dict[str, Any]]) -> None:
        for arguments in submissions:
            self.history.append(
                LLMMessage(
                    role="assistant",
                    content="",
                    tool_calls=[LLMToolCall("c", "submit_result", arguments)],
                )
            )
            feedback = await self.tools.get("submit_result")(**arguments)
            self.feedback.append(feedback)
            if feedback.get("status") != "correction_required":
                return

    async def stop(self) -> None:
        if self._callback is not None:
            self.bus.unsubscribe(UserMessage, self._callback)

    async def wait_until_turn_complete(self) -> None:
        return None
