"""Generic Agent invoker driven only by file definitions.

One invoker serves every Agent of one Run.  It turns an ``invoke_agent``
action into one typed turn on a Provider-backed AgentLoop:

- the Agent definition supplies the system prompt; the Task supplies the
  objective, constraints, model-visible Tools and output contract;
- ``submit_result`` validates the result against the output contract and asks
  for a correction in the same conversation when it does not match;
- declared recovery covers natural language without a submission, max-token
  and tool-slice continuations, and no-progress stops;
- a completed result for the same conversation, task and input is reused in
  the same version while what the call read still holds (see ``_reads_hold``),
  and Capability Tool results are reused per their definition;
- with a Tool journal, every Tool call of a turn is recorded with a receipt
  (``tool_journal``), and a re-executed turn that called Tools is replayed
  when each call still gives the recorded answer;
- every result taken from a record instead of the model is written to the
  Run's event trace (see ``retrievals``);
- each conversation keeps one live session, its history (compacted, when the
  working memory overflowed) is saved after every invocation, and a forked
  conversation starts from its source's history.

Nothing here knows a Capability, a role, or a domain field.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any, Literal

from manyselves.kernel.contracts import ContractAdapter
from manyselves.kernel.conversations import ConversationRecord
from manyselves.kernel.definitions import (
    AgentDefinition,
    DefinitionKind,
    DefinitionRegistry,
    RecoveryPolicyDefinition,
    TaskDefinition,
    ToolDefinition,
)
from manyselves.kernel.ports import AgentInvocationOutcome
from manyselves.kernel.recovery import RecoveryEventKind

from .agent_execution import (
    AgentExecutionService,
    AgentSessionLoop,
    AgentSessionRestore,
    AgentTurnRequest,
)
from .agent_memo import FileAgentTurnMemo, file_digest, turn_key, turn_parts
from .agent_recovery import AgentRecoveryDriver
from .agent_results import FileAgentResultStore
from .context_budget import estimate_request_tokens, provider_context_window
from .conversation_history import (
    FileConversationHistoryStore,
    drop_rejected_attempts,
    serialize_message,
)
from .provider_agent_session import ProviderAgentSessionFactory
from .providers.base import CACHE_BOUNDARY_MARKER
from .request_limit import request_limit
from .retrievals import MODEL_CALL_REPLAY, SAME_VERSION_RESULT, RetrievalLog
from .tool_journal import (
    REPLAYABLE_SIDE_EFFECT,
    Budget,
    ToolJournal,
    TurnJournal,
    current_scope,
)
from .tools.definition_tool import DefinitionTool
from .tools.registry import ToolRegistry
from .tools.submit_result import SubmitResultTool
from .typed_agent_turn import TypedAgentTurn
from .typed_recovery import build_tool_recovery_callback, execute_typed_recovery

LoopBuilder = Callable[..., AgentSessionLoop]
ToolAdapterFactory = Callable[[ToolDefinition], Any]

_CORRECTION_TAG = "submission_correction"
_MAX_TOKENS_TAG = "max_tokens_continuation"
_TOOL_SLICE_TAG = "tool_slice_continuation"
_INTERNAL_TAGS = (_CORRECTION_TAG, _MAX_TOKENS_TAG, _TOOL_SLICE_TAG)
# The marker AgentLoop puts on the handoff summary that compaction writes.
_HANDOFF_SUMMARY_MARKER = "<context_handoff_summary>"


def _admission(defaults: Any) -> dict[str, Any]:
    """The process-wide cap on requests in flight, when the defaults set one (``max_concurrent_requests``)."""

    limit = request_limit(getattr(defaults, "max_concurrent_requests", None))
    return {"provider_admission": limit} if limit is not None else {}


def _default_loop_builder(**kwargs: Any) -> AgentSessionLoop:
    from .loops.agent_loop import AgentLoop

    return AgentLoop(**kwargs)


class DefinitionAgentInvoker:
    """Invoke any file-defined Agent task through one Provider-backed session."""

    def __init__(
        self,
        services: Any,
        *,
        workflow_id: str,
        run_id: str,
        definitions: DefinitionRegistry,
        contracts: Mapping[str, ContractAdapter],
        tool_factory: ToolAdapterFactory | None = None,
        execution: AgentExecutionService | None = None,
        loop_builder: LoopBuilder = _default_loop_builder,
        version: int | None = None,
        retrievals: RetrievalLog | None = None,
        read_basis: Callable[[], str] | None = None,
        journal: ToolJournal | None = None,
    ) -> None:
        if services.workspace is None:
            raise ValueError("the Agent invoker requires a workspace")
        self.services = services
        self.workspace = Path(services.workspace).resolve()
        self.workflow_id = workflow_id
        self.run_id = run_id
        self.definitions = definitions
        self.contracts = contracts
        self.tool_factory = tool_factory
        self.execution = execution or AgentExecutionService(services.bus)
        self.loop_builder = loop_builder
        # The version of the Run executing now.
        self.version = version
        self.retrievals = retrievals
        # What the files a call's Tools could read are now, as one digest
        # (``RunStepMemo.read_basis``).  Without it, a result whose call used
        # a Tool cannot be checked and is not taken again.
        self.read_basis = read_basis
        self.results = FileAgentResultStore(self.workspace, run_id, version=version)
        self.histories = FileConversationHistoryStore(self.workspace, run_id)
        self.memo = FileAgentTurnMemo(self.workspace, run_id)
        # The Run version's Tool journal.  Without one, Tool calls are not
        # recorded and a turn that may call Tools is never replayed.
        self.journal = journal

    def _note_budget(
        self,
        task: Any,
        conversation: ConversationRecord,
        action: str,
        estimate: int,
        sent: int,
    ) -> None:
        """Record a turn that went over its task's budget and what was done instead."""

        path = self.workspace / f"Work/runs/{self.run_id}/budget-notes.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps({
                "task_id": task.id,
                "conversation_id": conversation.conversation_id,
                "action": action,
                "budget": task.attention_budget_tokens,
                "estimate": estimate,
                "sent": sent,
            }, ensure_ascii=False) + "\n")

    async def close(self) -> None:
        await self.execution.close_workflow(self.workflow_id)

    async def invoke(
        self,
        agent: AgentDefinition,
        task: TaskDefinition,
        value: Any,
        conversation: ConversationRecord,
        *,
        task_id: str,
    ) -> AgentInvocationOutcome:
        return await self._invoke(
            agent, task, value, conversation, task_id=task_id, recovery_policy=None
        )

    async def invoke_with_recovery(
        self,
        agent: AgentDefinition,
        task: TaskDefinition,
        value: Any,
        conversation: ConversationRecord,
        *,
        task_id: str,
        recovery_policy: RecoveryPolicyDefinition,
    ) -> AgentInvocationOutcome:
        return await self._invoke(
            agent,
            task,
            value,
            conversation,
            task_id=task_id,
            recovery_policy=recovery_policy,
        )

    async def _invoke(
        self,
        agent: AgentDefinition,
        task: TaskDefinition,
        value: Any,
        conversation: ConversationRecord,
        *,
        task_id: str,
        recovery_policy: RecoveryPolicyDefinition | None,
    ) -> AgentInvocationOutcome:
        input_value = _json_value(value)
        output_contract = self.contracts[task.output_contract]
        recovery = (
            AgentRecoveryDriver(recovery_policy) if recovery_policy is not None else None
        )
        conversation_id = conversation.conversation_id
        store_key = _store_key(task_id, task)
        # The images the request carries are read now; their content is part
        # of what the call read.  A missing one fails the turn below.
        try:
            images = self._images(task, input_value)
            image_reads = self._image_reads(images)
            image_error = None
        except (OSError, ValueError) as exc:
            images, image_reads, image_error = (), [], str(exc)
        completed = self.results.completed_for(
            conversation_id=conversation_id,
            task_id=store_key,
            input_value=input_value,
        )
        if (
            completed is not None
            and image_error is None
            and self._reads_hold(completed.get("reads"), image_reads)
        ):
            reused = await self._reuse(
                completed, output_contract, task, recovery, conversation
            )
            if reused.status == "ok" and self.retrievals is not None:
                version = completed.get("version")
                self.retrievals.record(
                    step=task_id,
                    rule=SAME_VERSION_RESULT,
                    source_version=version if isinstance(version, int) else self.version,
                    detail={"conversation_id": conversation_id, "task_id": task.id},
                )
            return reused
        turn_reads = _TurnReads(image_reads, self.read_basis)
        turn_journal = (
            self.journal.begin_turn(
                conversation_id,
                forked_from=conversation.forked_from,
                scope=current_scope(),
                budget=turn_budget(task, input_value),
            )
            if self.journal is not None and task.tools
            else None
        )

        runtime_id = f"{self.workflow_id}:{agent.id}:{conversation_id}"
        session_id = self._session_id(conversation)
        attempt_id = f"{task_id}@{conversation_id}"
        tools = self._tools(
            agent=agent,
            task=task,
            task_id=task_id,
            attempt_id=attempt_id,
            runtime_id=runtime_id,
            session_id=session_id,
            conversation_id=conversation_id,
            input_value=input_value,
            output_contract=output_contract,
            recovery=recovery,
            reads=turn_reads,
            journal=turn_journal,
        )
        factory = ProviderAgentSessionFactory(
            loop_builder=self.loop_builder,
            loop_kwargs={
                "agent_type": runtime_id,
                "workspace": self.workspace,
                "tools": tools,
                "bus": self.services.bus,
                "config": self.services.agent_defaults,
                "llm_provider": self.services.active_provider,
                "system_prompt": agent.instructions,
                "usage_run_id": self.run_id,
                "usage_task_id": f"{task.id}:{conversation.key.value}",
                **_admission(self.services.agent_defaults),
            },
            persist_handoff_summary=False,
        )
        existing = self.execution.session(self.workflow_id, conversation_id)
        restore = None if existing is not None else self._restore(conversation)
        if image_error is not None:
            return AgentInvocationOutcome(
                status="failed", session_id=conversation.external_session_id, error=image_error
            )
        prompt = self._prompt(task, input_value, tools)
        before = _history_of(existing, restore)
        if task.attention_budget_tokens is not None:
            # The budget is where the work changes course, never where it
            # fails or is cut: over it, the turn starts afresh from its own
            # input (every task that continues a conversation carries what it
            # needs, or says it reads its history); still over, it is sent
            # whole with a note.  Only a request the model's window cannot
            # hold fails.
            def estimate_for(history: list[dict[str, Any]]) -> int:
                return estimate_request_tokens(
                    system_prompt=agent.instructions,
                    history=history,
                    prompt=prompt,
                    tool_schemas=tools.get_definitions(),
                    images=len(images),
                )

            estimate = estimate_for(before)
            if estimate > task.attention_budget_tokens and before and not task.needs_history:
                fresh = estimate_for([])
                if fresh < estimate:
                    self._note_budget(
                        task, conversation, "fresh_conversation", estimate, fresh
                    )
                    if existing is not None:
                        replace = getattr(existing.loop, "replace_conversation", None)
                        if callable(replace):
                            replace([])
                    restore = None
                    before = []
                    estimate = fresh
            if estimate > task.attention_budget_tokens:
                window = provider_context_window(
                    self.services.agent_defaults, self.services.active_provider
                )
                if estimate > window:
                    return AgentInvocationOutcome(
                        status="failed",
                        session_id=conversation.external_session_id,
                        error=(
                            f"{ATTENTION_BUDGET_EXCEEDED}: task {task.id} would send about "
                            f"{estimate} tokens, above the model's window of {window}"
                        ),
                    )
                self._note_budget(task, conversation, "sent_over_budget", estimate, estimate)
        turn_context = {
            "system_prompt": agent.instructions,
            "prompt": prompt,
            "tool_schemas": tools.get_definitions(),
            "output_schema": output_contract.json_schema(),
            "image_digests": [read["sha256"] for read in image_reads],
            "history": before,
        }
        memo_key = turn_key(**turn_context)
        replayed = await self._replay(
            memo_key,
            before=before,
            output_contract=output_contract,
            conversation=conversation,
            agent=agent,
            task=task,
            task_id=task_id,
            store_key=store_key,
            input_value=input_value,
            reads=turn_reads.record(),
            live=existing is not None,
        )
        if replayed is not None:
            return replayed
        if existing is not None:
            factory.reconfigure(existing.loop)
        turn = TypedAgentTurn(
            execution=self.execution,
            workflow_id=self.workflow_id,
            conversation_key=conversation_id,
            runtime_id=runtime_id,
            session_id=session_id,
            session_factory=factory,
        )
        try:
            session = await turn.start_or_restore(restore=restore)
        except Exception as exc:
            return AgentInvocationOutcome(
                status="failed",
                session_id=conversation.external_session_id,
                error=str(exc),
            )
        conversation.external_session_id = session.session_id
        begin_typed_task = getattr(session.loop, "begin_typed_task", None)
        if callable(begin_typed_task):
            begin_typed_task(
                {
                    "task_id": f"{task_id}:{task.id}",
                    "run_id": self.run_id,
                    # The loop carries the objective and constraints into
                    # every handoff summary, so they survive a compaction
                    # that evicts this turn's task message.
                    "objective": task.objective.strip(),
                    "constraints": list(task.constraints),
                    "input_contract": task.input_contract,
                    "output_contract": task.output_contract,
                }
            )
        # The model that answers this turn, fixed now: the session's own
        # Provider and settings, not whatever is configured when the reply
        # arrives (the model may be changed while the request is running).
        answering_model = self._model_identity(
            getattr(session.loop, "llm_provider", None),
            getattr(session.loop, "config", None),
        )
        request = AgentTurnRequest(
            content=prompt,
            images=images,
            message_id=f"{attempt_id}:initial",
            workflow_id=self.workflow_id,
            run_id=self.run_id,
            task_id=task_id,
            task_attempt_id=attempt_id,
            turn_kind="task_initial",
        )
        terminal = turn.result_terminal(
            run_id=self.run_id,
            task_id=task_id,
            task_attempt_id=attempt_id,
            session_id=session.session_id,
        )

        def decode(result_ref: str) -> Any:
            return self._decode(result_ref, output_contract)

        observer = _ProgressObserver(session.loop) if recovery_policy is not None else None
        begin_turn = getattr(session.loop, "begin_turn", None)
        if callable(begin_turn):
            begin_turn()
        try:
            if recovery_policy is None:
                outcome = await turn.dispatch(session, request, terminals=(terminal,))
                mapped = TypedAgentTurn.map_outcome(
                    outcome, session_id=session.session_id, decode_result=decode
                )
            else:
                recovered = await execute_typed_recovery(
                    self.execution,
                    session,
                    request,
                    recovery_policy=recovery_policy,
                    terminals=(terminal,),
                    prompt_builder=lambda event: self._recovery_prompt(
                        event, agent, task
                    ),
                    result_decoder=decode,
                    recovery=recovery,
                    progress_observer=observer,
                )
                mapped = (
                    recovered
                    if isinstance(recovered, AgentInvocationOutcome)
                    else AgentInvocationOutcome(
                        status="ok", result=recovered, session_id=session.session_id
                    )
                )
            if mapped.status == "ok":
                submit = tools.get("submit_result")
                self._settle(session.loop, prompt, getattr(submit, "merged_submission", None))
            else:
                self._unwind(session.loop)
        except BaseException:
            self._unwind(session.loop)
            raise
        finally:
            if observer is not None:
                observer.close()
            self._save_history(conversation_id, session.loop)
        if mapped.status == "ok" and (not task.tools or turn_journal is not None):
            self._remember(
                memo_key,
                result=mapped.result,
                before=before,
                loop=session.loop,
                detail={
                    "agent_id": agent.id,
                    "task_id": task.id,
                    "store_key": store_key,
                    "conversation_id": conversation_id,
                    "model": answering_model,
                    "version": self.version,
                    # Which part of the turn is which, to say later why a turn was asked again.
                    "parts": turn_parts(**turn_context),
                    **(
                        {"tool_calls": {"calls": turn_journal.entries}}
                        if turn_journal is not None
                        else {}
                    ),
                },
            )
        if mapped.status != "ok":
            reason = self._failure_reason(conversation_id, store_key)
            if reason:
                mapped = mapped.model_copy(update={"error": reason})
        return mapped

    def _model_identity(self, provider: Any = None, defaults: Any = None) -> str:
        """Which provider configuration and model answer (or answered) a turn.

        Without arguments it describes the current settings; with a session's
        Provider and defaults it describes the model that session used.

        Two answers count as the same model only when the Provider settings
        entry, service address, model and generation parameters all match.
        The readable part names the class and model; the hash covers the rest
        so the service address is not written into Run records in plain text.
        """

        if provider is None:
            provider = self.services.active_provider
        if defaults is None:
            defaults = self.services.agent_defaults
        model = getattr(provider, "model", "") or ""
        settings = {
            "config_id": getattr(provider, "config_id", None),
            "provider_type": getattr(provider, "provider_type", None),
            "api_base": getattr(provider, "api_base", None),
            "model": model,
            "temperature": getattr(defaults, "temperature", None),
            "max_tokens": getattr(defaults, "max_tokens", None),
            "max_output_tokens": getattr(provider, "max_output_tokens", None),
        }
        digest = hashlib.sha256(
            json.dumps(settings, sort_keys=True, default=str).encode("utf-8")
        ).hexdigest()[:16]
        return f"{type(provider).__name__}:{model}@{digest}"

    async def _replay(
        self,
        memo_key: str,
        *,
        before: list[dict[str, Any]],
        output_contract: ContractAdapter,
        conversation: ConversationRecord,
        agent: AgentDefinition,
        task: TaskDefinition,
        task_id: str,
        store_key: str,
        input_value: Any,
        reads: Mapping[str, Any],
        live: bool,
    ) -> AgentInvocationOutcome | None:
        """Replay a turn the model already completed for exactly this context."""

        if task.tools and self.journal is None:
            # Without a journal the turn's Tool calls were not recorded;
            # replaying the reply alone would skip them.
            return None
        record = self.memo.load(memo_key)
        if record is None:
            return None
        if self.memo.current_model_only() and record.get("model") != self._model_identity():
            return None
        try:
            result = _json_value(output_contract.validate(record.get("result")))
        except Exception:  # noqa: BLE001 - a stale record is simply not reused
            return None
        if task.tools:
            tool_calls = record.get("tool_calls")
            if not isinstance(tool_calls, Mapping):
                return None
            checked = await self._tools_still_answer(
                tool_calls.get("calls") or [],
                task=task,
                task_id=task_id,
                conversation=conversation,
                input_value=input_value,
            )
            if checked is None:
                return None
            # The calls are this version's too: what reads them later (a
            # step, a Tool's own count) finds them as the first time.
            checked.commit()
        conversation_id = conversation.conversation_id
        self.histories.save(conversation_id, self.memo.history_after(record, before))
        if live:
            # The next turn restores from the saved history, so the live
            # session must not keep the pre-replay conversation.
            await self.execution.close_session(self.workflow_id, conversation_id)
        self.results.save(
            conversation_id=conversation_id,
            task_id=store_key,
            agent_id=agent.id,
            input_value=input_value,
            status="completed",
            result=result,
            reads=reads,
        )
        recorded = record.get("version")
        source_version = recorded if isinstance(recorded, int) else None
        self.memo.log_hit(
            {
                "key": memo_key,
                "conversation_id": conversation_id,
                "task_id": task.id,
                "store_key": store_key,
                # The version replaying the record, and the one that made it.
                "version": self.version,
                "source_version": source_version,
            }
        )
        if self.retrievals is not None:
            self.retrievals.record(
                step=task_id,
                rule=MODEL_CALL_REPLAY,
                source_version=source_version,
                detail={"conversation_id": conversation_id, "task_id": task.id},
            )
        # The session a live turn would have opened: the conversation handle a
        # replayed turn leaves is the one a live turn leaves, so the steps
        # given it find their records too.
        return AgentInvocationOutcome(
            status="ok", result=result, session_id=self._session_id(conversation)
        )

    def _session_id(self, conversation: Any) -> str:
        return conversation.external_session_id or (
            f"{self.workflow_id}:{conversation.conversation_id}"
        )

    async def _tools_still_answer(
        self,
        calls: Any,
        *,
        task: TaskDefinition,
        task_id: str,
        conversation: ConversationRecord,
        input_value: Any,
    ) -> TurnJournal | None:
        """Execute a recorded turn's Tool calls again and compare the answers.

        Each call runs in its recorded order on a scratch journal, so a Tool
        that counts earlier calls sees the same ones; nothing is written.
        It holds only when every call is still allowed in the task, its Tool
        is a ``pure_read``, and it gives the recorded receipt and answer.
        """

        if self.journal is None or self.tool_factory is None or not isinstance(calls, list):
            return None
        conversation_id = conversation.conversation_id
        turn = self.journal.begin_turn(
            conversation_id,
            forked_from=conversation.forked_from,
            scope=current_scope(),
            budget=turn_budget(task, input_value),
            scratch=True,
        )
        adapters: dict[str, Any] = {}
        for call in calls:
            if not isinstance(call, Mapping):
                return None
            tool_id = str(call.get("tool") or "")
            if tool_id not in task.tools:
                return None
            definition = self.definitions.require(DefinitionKind.TOOL, tool_id)
            if (
                not isinstance(definition, ToolDefinition)
                or definition.side_effect != REPLAYABLE_SIDE_EFFECT
            ):
                return None
            adapter = adapters.get(tool_id)
            if adapter is None:
                adapter = adapters[tool_id] = self.tool_factory(definition)
            arguments = call.get("arguments")
            if not isinstance(arguments, Mapping):
                return None
            before = len(turn.entries)

            async def invoke(
                adapter: Any = adapter, arguments: Mapping[str, Any] = arguments
            ) -> Any:
                return await adapter.invoke(
                    dict(arguments), task_id=f"{task_id}@{conversation_id}"
                )

            try:
                await turn.call(definition, arguments, invoke)
            except Exception:  # noqa: BLE001 - compared below like any answer
                pass
            if len(turn.entries) != before + 1:
                return None
            entry = turn.entries[-1]
            if (entry["receipt"], entry["result_sha"]) != (
                call.get("receipt"),
                call.get("result_sha"),
            ):
                return None
        return turn

    def _remember(
        self,
        memo_key: str,
        *,
        result: Any,
        before: list[dict[str, Any]],
        loop: AgentSessionLoop,
        detail: Mapping[str, Any],
    ) -> None:
        messages = getattr(loop, "conversation_messages", None)
        if not callable(messages):
            return
        self.memo.save(
            memo_key,
            result=_json_value(result),
            before=before,
            after=messages(),
            detail=detail,
        )

    async def _reuse(
        self,
        completed: Mapping[str, Any],
        output_contract: ContractAdapter,
        task: TaskDefinition,
        recovery: AgentRecoveryDriver | None,
        conversation: ConversationRecord,
    ) -> AgentInvocationOutcome:
        result = _json_value(output_contract.validate(completed["result"]))

        async def reuse(_directive: Any) -> AgentInvocationOutcome:
            return AgentInvocationOutcome(
                status="ok",
                result=result,
                session_id=conversation.external_session_id,
            )

        async def stop(directive: Any) -> AgentInvocationOutcome:
            return AgentInvocationOutcome(
                status="incomplete",
                session_id=conversation.external_session_id,
                error=getattr(directive, "reason", None)
                or "completed result recovery stopped",
            )

        if recovery is None:
            return await reuse(None)
        return await self.execution.recover_completed_result(
            recovery=recovery,
            detail={"task_id": task.id, "source": "persisted_result"},
            reuse_result=reuse,
            stop=stop,
        )

    def _tools(
        self,
        *,
        agent: AgentDefinition,
        task: TaskDefinition,
        task_id: str,
        attempt_id: str,
        runtime_id: str,
        session_id: str,
        conversation_id: str,
        input_value: Any,
        output_contract: ContractAdapter,
        recovery: AgentRecoveryDriver | None,
        reads: _TurnReads | None = None,
        journal: TurnJournal | None = None,
    ) -> ToolRegistry:
        registry = ToolRegistry()
        registry.register(
            SubmitResultTool(
                sender=runtime_id,
                workflow_id=self.workflow_id,
                run_id=self.run_id,
                task_id=task_id,
                task_attempt_id=attempt_id,
                session_id=session_id,
                conversation_id=conversation_id,
                agent_id=agent.id,
                input_value=input_value,
                output_contract_id=task.output_contract,
                output_contract=output_contract,
                generic=_generic(agent, task),
                store_task_id=_store_key(task_id, task),
                store=self.results,
                reads=reads.record if reads is not None else None,
                bus=self.services.bus,
                recovery_callback=(
                    build_tool_recovery_callback(recovery) if recovery is not None else None
                ),
            )
        )
        for tool_id in task.tools:
            definition = self.definitions.require(DefinitionKind.TOOL, tool_id)
            if not isinstance(definition, ToolDefinition):
                raise TypeError(f"definition is not a tool: {tool_id}")
            if self.tool_factory is None:
                raise ValueError(f"no tool implementations are bound for {tool_id}")
            adapter = self.tool_factory(definition)
            if reads is not None:
                adapter = _ReadingAdapter(adapter, definition, reads)
            if journal is not None:
                adapter = _JournalingAdapter(adapter, definition, journal)
            registry.register(
                DefinitionTool(
                    definition,
                    adapter,
                    task_id=f"{task_id}@{conversation_id}",
                )
            )
        return registry

    def _restore(self, conversation: ConversationRecord) -> AgentSessionRestore | None:
        own = self.histories.load(conversation.conversation_id)
        if own is not None:
            return AgentSessionRestore(messages=own)
        source_id = conversation.forked_from
        if source_id is None:
            return None
        source = self.execution.session(self.workflow_id, source_id)
        messages = getattr(source.loop, "conversation_messages", None) if source else None
        if callable(messages):
            return AgentSessionRestore(messages=messages())
        persisted = self.histories.load(source_id)
        if persisted is not None:
            return AgentSessionRestore(messages=persisted)
        return None

    @staticmethod
    def _settle(
        loop: AgentSessionLoop, request: str, merged: Mapping[str, Any] | None = None
    ) -> None:
        """Keep only the accepted answer of the turn that just finished.

        ``merged`` is the accepted answer when it was put together from
        several submissions (a correction merged into the rejected one): the
        accepted call carries it whole, so a later turn of the conversation
        reads all of it.

        The loop says where the turn starts: compaction during the turn
        rewrites the history, so neither the length it had when the turn
        began nor the turn's request (which may have been evicted) locates it.
        """

        messages = getattr(loop, "conversation_messages", None)
        replace = getattr(loop, "replace_conversation", None)
        turn_start_index = getattr(loop, "turn_start_index", None)
        if not callable(messages) or not callable(replace) or not callable(turn_start_index):
            return
        start = turn_start_index()
        if start is None:
            return
        current = messages()
        settled = drop_rejected_attempts(
            current, start, request=request, accepted_arguments=merged
        )
        if len(settled) != len(current) or merged is not None:
            replace(settled)

    @staticmethod
    def _unwind(loop: AgentSessionLoop) -> None:
        """Take a turn that did not finish out of its conversation.

        The task is asked again from where the conversation stood before
        it (a retry, an automatic resume): the failed attempts are not sent
        with it, so they neither steer the new answer nor fill the window.
        """

        messages = getattr(loop, "conversation_messages", None)
        replace = getattr(loop, "replace_conversation", None)
        turn_start_index = getattr(loop, "turn_start_index", None)
        if not callable(messages) or not callable(replace) or not callable(turn_start_index):
            return
        start = turn_start_index()
        current = messages()
        if start is None or start >= len(current):
            return
        try:
            replace(current[:start])
        except RuntimeError:  # the loop is still answering (a cancelled turn): kept as it is
            return

    def _save_history(self, conversation_id: str, loop: AgentSessionLoop) -> None:
        messages = getattr(loop, "conversation_messages", None)
        if callable(messages):
            self.histories.save(conversation_id, messages())

    def _decode(self, result_ref: str, output_contract: ContractAdapter) -> Any:
        payload = self.results.load(result_ref)
        if payload.get("status") != "completed":
            raise ValueError(payload.get("reason") or "Agent result is not completed")
        return _json_value(output_contract.validate(payload.get("result")))

    def _failure_reason(self, conversation_id: str, task_id: str) -> str | None:
        path = self.results.path(conversation_id, task_id)
        if not path.is_file():
            return None
        try:
            payload = self.results.load(str(path))
        except (OSError, ValueError):
            return None
        if payload.get("status") == "completed":
            return None
        return payload.get("reason")

    def _image_reads(self, images: tuple[dict[str, str], ...]) -> list[dict[str, str]]:
        """Each image the request carries: workspace path, media type and content digest.

        The digest is the one the turn memo key (formula 4.2) takes for it.
        """

        return [
            {
                "path": Path(image["path"]).relative_to(self.workspace).as_posix(),
                "media_type": image["media_type"],
                "sha256": file_digest(image["path"]),
            }
            for image in images
        ]

    def _reads_hold(self, reads: Any, image_reads: list[dict[str, str]]) -> bool:
        """Whether what a completed call read is still what it was.

        The call's input is compared before this; here, what the call read
        besides it.  The images its request carried must have the same
        content now.  When it called Tools, which files those read is not
        known, so every file they could read must be as it was when the call
        first used one (``read_basis``).  That basis covers only what a Tool
        declared ``pure_read`` reads; a call that used any other Tool (one
        reading external data, writing, or with the default declaration) read
        something the basis does not cover.  A record that does not say what
        was read, that names such a Tool, or whose basis cannot be had now,
        does not hold.
        """

        if not isinstance(reads, Mapping):
            return False
        if reads.get("images") != image_reads:
            return False
        tools = reads.get("tools")
        if not isinstance(tools, list):
            return False
        if not tools:
            return True
        if reads.get("unverifiable") != []:
            return False
        basis = reads.get("tool_basis")
        if not isinstance(basis, str) or self.read_basis is None:
            return False
        try:
            return self.read_basis() == basis
        except OSError:
            return False

    def _images(self, task: TaskDefinition, input_value: Any) -> tuple[dict[str, str], ...]:
        if task.image is None:
            return ()
        if not isinstance(input_value, Mapping):
            raise ValueError(f"task {task.id} image input requires an object input")
        spec = task.image
        if spec.list_field is None:
            entries: list[Any] = [input_value]
        else:
            listed = input_value.get(spec.list_field) or []
            if not isinstance(listed, list):
                raise ValueError(f"task {task.id} input field {spec.list_field} is not a list")
            entries = listed
        images: list[dict[str, str]] = []
        for entry in entries:
            relative = entry.get(spec.path_field) if isinstance(entry, Mapping) else None
            media_type = entry.get(spec.media_type_field) if isinstance(entry, Mapping) else None
            if not isinstance(relative, str) or not isinstance(media_type, str):
                raise ValueError(f"task {task.id} input has no image path and media type")
            path = (self.workspace / relative).resolve()
            if not path.is_relative_to(self.workspace) or not path.is_file():
                raise ValueError(f"task {task.id} image is not a workspace file: {relative}")
            images.append({"path": str(path), "media_type": media_type})
        return tuple(images)

    @staticmethod
    def _prompt(task: TaskDefinition, input_value: Any, tools: ToolRegistry) -> str:
        remaining = input_value
        blocks: dict[str, str] = {}
        if task.context_fields and isinstance(input_value, Mapping):
            remaining = dict(input_value)
            for field in task.context_fields:
                if field not in remaining:
                    continue
                value = remaining.pop(field)
                text = value if isinstance(value, str) else _compact_json(value)
                blocks[field] = f"<context name=\"{field}\">\n{text.strip()}\n</context>"
        static: list[str] = [f"<task id=\"{task.id}\">\n{task.objective.strip()}\n</task>"]
        if task.constraints:
            static.append(
                "<constraints>\n"
                + "\n".join(f"- {item}" for item in task.constraints)
                + "\n</constraints>"
            )
        other_tools = [name for name in tools.get_all() if name != "submit_result"]
        if other_tools:
            static.append("可用工具：" + "、".join(other_tools) + "。")
        submit = tools.get("submit_result")
        generic = bool(getattr(submit, "generic", False))
        schema: list[str] = []
        if generic:
            # The generic tool declares only "an object"; the task's own schema
            # travels in the message.
            schema.append(
                f"<output_schema contract=\"{task.output_contract}\">\n"
                + json.dumps(
                    submit.output_contract.json_schema(),
                    ensure_ascii=False,
                    separators=(",", ":"),
                )
                + "\n</output_schema>"
            )
        body = f"<input contract=\"{task.input_contract}\">\n" + _compact_json(remaining) + "\n</input>"
        hint = _submit_hint(task, generic) + "资料不足时如实写明，不要编造。"
        if task.static_first:
            # What every request of the batch shares comes first, what varies
            # last, so a request reuses the prefix an earlier one sent.
            shared = [blocks.pop(f) for f in task.shared_fields if f in blocks]
            boundary = [CACHE_BOUNDARY_MARKER] if shared else []
            parts = [*shared, *static, *schema, *boundary, *blocks.values(), body, hint]
        else:
            parts = [*blocks.values(), *static, body, *schema, hint]
        return "\n\n".join(parts)

    @staticmethod
    def _recovery_prompt(
        event: RecoveryEventKind,
        agent: AgentDefinition,
        task: TaskDefinition,
    ) -> str:
        if event is RecoveryEventKind.MAX_TOKENS:
            tag = _MAX_TOKENS_TAG
            body = (
                "上一轮输出达到单次输出上限，任务尚未完成。继续使用当前会话，"
                "不要从头重复已经完成的内容。"
            )
        elif event is RecoveryEventKind.TOOL_SLICE_BOUNDARY:
            tag = _TOOL_SLICE_TAG
            body = (
                "上一轮达到工具执行片段边界，已完成的工具结果都已保留。"
                "只继续尚未完成的部分，不要重跑已完成的工具。"
            )
        else:
            tag = _CORRECTION_TAG
            body = "上一轮只返回了自然语言，没有提交结构化结果。不要重复已经完成的分析。"
        return (
            f"<{tag}>\n{body}\n你仍是 {agent.id}，当前任务是 {task.id}。"
            f"完成后立即{_submit_hint(task, _generic(agent, task))}\n</{tag}>"
        )


def _compact_json(value: Any) -> str:
    """JSON without layout whitespace: the model reads it as well, for fewer tokens."""

    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _store_key(task_id: str, task: TaskDefinition) -> str:
    """Result-store key: the action id, plus the task id when they differ.

    One conversation may run the same action id for different tasks (for
    example two workflows that both name their step ``revise``); keeping the
    task id in the key stops one result file from replacing the other.
    """

    return task_id if task_id == task.id else f"{task_id}--{task.id}"


def _submit_hint(task: TaskDefinition, generic: bool) -> str:
    if generic:
        return (
            "完成后调用 submit_result，参数直接按本任务消息里的 output_schema 填写，"
            "不要包一层。"
        )
    return f"完成后调用 submit_result 提交 {task.output_contract}；参数直接按 schema 填写。"


def _generic(agent: AgentDefinition, task: TaskDefinition) -> bool:
    """An Agent with several contracts gets the generic submit tool."""

    return len(set(agent.produces)) > 1 and task.output_contract in agent.produces


class _ProgressObserver:
    """Report progress when the conversation gained new model or tool events.

    Compaction can evict events made since the last look before the observer
    sees them, so the loop hands the evicted messages over as they go.
    """

    def __init__(self, loop: AgentSessionLoop) -> None:
        self._loop = loop
        self._seen = _event_digests(loop)
        self._evicted: set[str] = set()
        if hasattr(loop, "on_evicted"):
            loop.on_evicted = self._note_evicted

    def _note_evicted(self, messages: list[Any]) -> None:
        self._evicted |= _message_digests(messages)

    def close(self) -> None:
        if getattr(self._loop, "on_evicted", None) == self._note_evicted:
            self._loop.on_evicted = None

    async def __call__(
        self,
        loop: AgentSessionLoop,
        _event_kind: RecoveryEventKind,
        _detail: dict[str, Any],
    ) -> Literal["progressed", "no_progress"]:
        current = _event_digests(loop) | self._evicted
        self._evicted = set()
        progressed = bool(current - self._seen)
        self._seen |= current
        return "progressed" if progressed else "no_progress"


def _event_digests(loop: AgentSessionLoop) -> set[str]:
    messages = getattr(loop, "conversation_messages", None)
    return _message_digests(messages() if callable(messages) else ())


def _message_digests(messages: Any) -> set[str]:
    digests: set[str] = set()
    for message in messages:
        content = str(getattr(message, "content", "") or "")
        if getattr(message, "role", "") == "user" and (
            any(f"<{tag}>" in content for tag in _INTERNAL_TAGS)
            # A handoff summary is written by compaction, not by the model or
            # a tool, so a fresh one does not mean the turn moved forward.
            or _HANDOFF_SUMMARY_MARKER in content
        ):
            continue
        calls = [
            {"name": call.name, "arguments": call.arguments}
            for call in getattr(message, "tool_calls", None) or ()
        ]
        if not content.strip() and not calls:
            continue
        event = json.dumps(
            {"role": getattr(message, "role", ""), "content": content, "calls": calls},
            ensure_ascii=False,
            sort_keys=True,
            default=str,
        )
        digests.add(event)
    return digests


ATTENTION_BUDGET_EXCEEDED = "attention budget exceeded"


# The Tool declaration whose reads the read basis covers: files in the
# workspace, the sources outside it and the frozen inputs, read without
# writing.  What any other Tool reads (external data, or files it writes
# itself) the basis cannot vouch for.
_BASIS_COVERS = "pure_read"


class _TurnReads:
    """What one call read besides its input: its images and its Tool calls.

    The first Tool call takes the read basis before the Tool runs, so a file
    changed after that is seen as changed when the result is checked later.
    A Tool not declared ``pure_read`` is listed as ``unverifiable``: what it
    read cannot be checked, so the result is not taken again.
    """

    def __init__(
        self, images: list[dict[str, str]], read_basis: Callable[[], str] | None
    ) -> None:
        self._images = images
        self._read_basis = read_basis
        self._tools: list[str] = []
        self._unverifiable: list[str] = []
        self._basis: str | None = None

    def tool_called(self, tool_id: str, side_effect: Any) -> None:
        if not self._tools and self._read_basis is not None:
            try:
                self._basis = self._read_basis()
            except OSError:
                self._basis = None
        if tool_id not in self._tools:
            self._tools.append(tool_id)
        if side_effect != _BASIS_COVERS and tool_id not in self._unverifiable:
            self._unverifiable.append(tool_id)

    def record(self) -> dict[str, Any]:
        return {
            "images": list(self._images),
            "tools": list(self._tools),
            "tool_basis": self._basis if self._tools else None,
            "unverifiable": list(self._unverifiable),
        }


class _ReadingAdapter:
    """A Capability Tool adapter that tells the turn's reads when it is called.

    It reports the Tool's id and its declared ``side_effect``.
    """

    def __init__(self, adapter: Any, definition: ToolDefinition, reads: _TurnReads) -> None:
        self._adapter = adapter
        self._definition = definition
        self._reads = reads

    def __getattr__(self, name: str) -> Any:
        return getattr(self._adapter, name)

    async def invoke(self, arguments: Any, *, task_id: str) -> Any:
        self._reads.tool_called(self._definition.id, self._definition.side_effect)
        return await self._adapter.invoke(arguments, task_id=task_id)


class _JournalingAdapter:
    """A Capability Tool adapter whose calls go through the turn's journal."""

    def __init__(self, adapter: Any, definition: ToolDefinition, journal: TurnJournal) -> None:
        self._adapter = adapter
        self._definition = definition
        self._journal = journal

    def __getattr__(self, name: str) -> Any:
        return getattr(self._adapter, name)

    async def invoke(self, arguments: Any, *, task_id: str) -> Any:
        async def run() -> Any:
            return await self._adapter.invoke(arguments, task_id=task_id)

        return await self._journal.call(self._definition, arguments, run)


def _history_of(
    existing: Any, restore: AgentSessionRestore | None
) -> list[dict[str, Any]]:
    """The conversation the next turn starts from, as JSON messages."""

    if existing is not None:
        messages = getattr(existing.loop, "conversation_messages", None)
        if callable(messages):
            return [serialize_message(message) for message in messages()]
        return []
    if restore is None:
        return []
    return [serialize_message(message) for message in restore.messages]


def _json_value(value: Any) -> Any:
    if hasattr(value, "model_dump"):
        value = value.model_dump(mode="json")
    return json.loads(json.dumps(value, ensure_ascii=False, default=str))


__all__ = ["ATTENTION_BUDGET_EXCEEDED", "DefinitionAgentInvoker"]


def turn_budget(task: TaskDefinition, input_value: Any) -> Budget:
    """How many Tool calls one turn of ``task`` may execute, given the turn's input."""

    limit = task.tool_budget
    if isinstance(limit, str):
        given = input_value.get(limit) if isinstance(input_value, Mapping) else None
        if given is not None and (isinstance(given, bool) or not isinstance(given, int)):
            raise ValueError(f"task {task.id} takes its tool budget from input.{limit}, which is not a number: {given!r}")
        limit = given
    return Budget(limit=None if limit is None else max(0, limit), free_rejections=task.free_rejections)
