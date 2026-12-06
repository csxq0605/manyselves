"""Action executor interface and registry."""

from collections.abc import Callable, Collection, Mapping
from copy import deepcopy
from dataclasses import dataclass, field
from inspect import isawaitable
from typing import Any, Protocol, cast

from manyselves.kernel.contracts import ContractAdapter, ContractValidationError
from manyselves.kernel.conversations import (
    ConversationKey,
    ConversationRecord,
    ConversationRegistry,
)
from manyselves.kernel.definitions import (
    AgentDefinition,
    DefinitionKind,
    DefinitionRegistry,
    InteractionDefinition,
    OutputDefinition,
    RecoveryPolicyDefinition,
    TaskDefinition,
    ToolDefinition,
)
from manyselves.kernel.ports.agent import AgentInvocationOutcome
from manyselves.kernel.ports.tool import ToolInvocationOutcome
from manyselves.kernel.workflow import (
    ActionKind,
    AppendVariableAction,
    CreateConversationAction,
    EndWorkflowAction,
    FailWorkflowAction,
    ForkConversationAction,
    InvokeAgentAction,
    InvokeToolAction,
    MergeVariableAction,
    PublishResultAction,
    RecordError,
    RequestInputAction,
    ResetConversationAction,
    ResolveConversationAction,
    ResolvedAction,
    ResolvedPlan,
    SelectRecordsAction,
    SetVariableAction,
    UpsertRecordsAction,
    ValidateContractAction,
    WorkflowState,
    WorkflowStatus,
    select_records,
    upsert_records,
)


class RuntimeExecutionError(RuntimeError):
    """Raised when a resolved action cannot execute in its runtime context."""

    def __init__(self, *args: object, failure: Mapping[str, Any] | None = None) -> None:
        super().__init__(*args)
        # How the action failed, when the adapter reported it.
        self.failure = dict(failure) if failure else None


class PlanToolFactory(Protocol):
    """Build one runtime Tool adapter from a Run-frozen definition."""

    def __call__(
        self,
        definition: ToolDefinition,
        contracts: Mapping[str, ContractAdapter],
    ) -> Any: ...


@dataclass(slots=True)
class RuntimeContext:
    tools: Mapping[str, Callable[[Any], Any]] = field(default_factory=dict)
    contracts: Mapping[str, ContractAdapter] = field(default_factory=dict)
    agents: Mapping[str, Any] = field(default_factory=dict)
    definitions: DefinitionRegistry | None = None
    conversations: ConversationRegistry = field(default_factory=ConversationRegistry)
    subworkflows: Mapping[str, ResolvedPlan] = field(default_factory=dict)
    plan_tool_factory: PlanToolFactory | None = None
    # Action ids the Run was asked to stop before (a partial run), read when
    # each action starts; resuming without them continues from that action.
    stop_before: Callable[[], Collection[str]] | None = None


@dataclass(slots=True)
class ActionEvent:
    """Business-neutral semantic event returned with one Action effect."""

    kind: str
    data: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class ActionResult:
    output: Any = None
    variable_updates: dict[str, Any] = field(default_factory=dict)
    output_updates: dict[str, Any] = field(default_factory=dict)
    conversation_updates: dict[str, ConversationRecord] = field(default_factory=dict)
    parallel_result_updates: dict[str, dict[str, dict[str, Any]]] = field(
        default_factory=dict
    )
    parallel_state_updates: dict[str, dict[str, dict[str, Any]]] = field(
        default_factory=dict
    )
    subworkflow_state_updates: dict[str, dict[str, Any]] = field(default_factory=dict)
    map_state_updates: dict[str, dict[str, dict[str, Any]]] = field(
        default_factory=dict
    )
    next_action_id: str | None = None
    waiting_input: dict[str, Any] | None = None
    clear_waiting_input: bool = False
    workflow_status: WorkflowStatus | None = None
    events: tuple[ActionEvent, ...] = ()


class ActionExecutor(Protocol):
    kind: ActionKind

    async def execute(
        self,
        action: ResolvedAction,
        state: WorkflowState,
        context: RuntimeContext,
    ) -> ActionResult: ...


class ExecutorRegistry:
    """Map each resolved action kind to one business-neutral executor."""

    def __init__(self) -> None:
        self._executors: dict[ActionKind, ActionExecutor] = {}

    def register(self, executor: ActionExecutor) -> None:
        self._executors[executor.kind] = executor

    def has(self, kind: ActionKind | str) -> bool:
        return ActionKind(kind) in self._executors

    def require(self, kind: ActionKind | str) -> ActionExecutor:
        normalized = ActionKind(kind)
        try:
            return self._executors[normalized]
        except KeyError as exc:
            raise RuntimeExecutionError(f"missing executor: {normalized}") from exc


class SetVariableExecutor:
    kind = ActionKind.SET_VARIABLE

    async def execute(
        self,
        action: ResolvedAction,
        state: WorkflowState,
        context: RuntimeContext,
    ) -> ActionResult:
        resolved = cast(SetVariableAction, action)
        value = resolved.value
        if resolved.value_variable is not None:
            value = deepcopy(state.variables[resolved.value_variable])
            if resolved.field is not None:
                value = _required_field(value, resolved.field, resolved.id)
        elif resolved.value_variables:
            value = {
                key: deepcopy(state.variables[variable])
                for key, variable in resolved.value_variables.items()
            }
        return ActionResult(
            output=value,
            variable_updates={resolved.variable: value},
        )


class AppendVariableExecutor:
    kind = ActionKind.APPEND_VARIABLE

    async def execute(
        self,
        action: ResolvedAction,
        state: WorkflowState,
        context: RuntimeContext,
    ) -> ActionResult:
        resolved = cast(AppendVariableAction, action)
        current = state.variables[resolved.variable]
        if not isinstance(current, list):
            raise RuntimeExecutionError(
                f"append_variable {resolved.id} requires a list: {resolved.variable}"
            )
        value = (
            state.variables[resolved.value_variable]
            if resolved.value_variable is not None
            else resolved.value
        )
        updated = [*deepcopy(current), deepcopy(value)]
        return ActionResult(output=updated, variable_updates={resolved.variable: updated})


class MergeVariableExecutor:
    kind = ActionKind.MERGE_VARIABLE

    async def execute(
        self,
        action: ResolvedAction,
        state: WorkflowState,
        context: RuntimeContext,
    ) -> ActionResult:
        resolved = cast(MergeVariableAction, action)
        current = state.variables[resolved.variable]
        value = (
            state.variables[resolved.value_variable]
            if resolved.value_variable is not None
            else resolved.value
        )
        if not isinstance(current, Mapping) or not isinstance(value, Mapping):
            raise RuntimeExecutionError(
                f"merge_variable {resolved.id} requires object values: {resolved.variable}"
            )
        updated = {**deepcopy(dict(current)), **deepcopy(dict(value))}
        return ActionResult(output=updated, variable_updates={resolved.variable: updated})


class InvokeToolExecutor:
    kind = ActionKind.INVOKE_TOOL

    async def execute(
        self,
        action: ResolvedAction,
        state: WorkflowState,
        context: RuntimeContext,
    ) -> ActionResult:
        resolved = cast(InvokeToolAction, action)
        try:
            tool = context.tools[resolved.tool]
        except KeyError as exc:
            raise RuntimeExecutionError(f"missing tool adapter: {resolved.tool}") from exc
        arguments = deepcopy(
            state.variables[resolved.input_variable]
            if resolved.input_variable is not None
            else {
                name: state.variables[variable]
                for name, variable in resolved.input_variables.items()
            }
        )
        invoke = getattr(tool, "invoke", None)
        if callable(invoke):
            outcome = invoke(arguments, task_id=resolved.id)
            if isawaitable(outcome):
                outcome = await outcome
            if not isinstance(outcome, ToolInvocationOutcome):
                raise RuntimeExecutionError(
                    f"tool adapter returned an invalid outcome: {resolved.tool}"
                )
        else:
            output = tool(arguments)
            if isawaitable(output):
                output = await output
            outcome = ToolInvocationOutcome(result=output)
        if outcome.status != "ok":
            raise RuntimeExecutionError(
                outcome.error or f"tool {resolved.tool} returned {outcome.status}"
            )
        return ActionResult(
            output=outcome.model_dump(mode="json"),
            variable_updates={resolved.output_variable: outcome.result},
            events=(
                ActionEvent(
                    kind="tool.invoked",
                    data={"tool_id": resolved.tool, "reused": outcome.reused},
                ),
            ),
        )


class ValidateContractExecutor:
    kind = ActionKind.VALIDATE_CONTRACT

    async def execute(
        self,
        action: ResolvedAction,
        state: WorkflowState,
        context: RuntimeContext,
    ) -> ActionResult:
        resolved = cast(ValidateContractAction, action)
        try:
            contract = context.contracts[resolved.contract]
        except KeyError as exc:
            raise RuntimeExecutionError(f"missing contract adapter: {resolved.contract}") from exc
        output = contract.validate(state.variables[resolved.input_variable])
        return ActionResult(
            output=output,
            variable_updates={resolved.output_variable: output},
            events=(
                ActionEvent(
                    kind="contract.validated",
                    data={"contract_id": resolved.contract},
                ),
            ),
        )


class CreateConversationExecutor:
    kind = ActionKind.CREATE_CONVERSATION

    async def execute(
        self,
        action: ResolvedAction,
        state: WorkflowState,
        context: RuntimeContext,
    ) -> ActionResult:
        resolved = cast(CreateConversationAction, action)
        _restore_conversations(state, context.conversations)
        record = context.conversations.create_or_resolve(
            ConversationKey(
                agent_id=resolved.agent,
                value=_conversation_key_value(resolved, state),
                mode=resolved.mode,
            ),
            run_id=state.run_id,
        )
        return ActionResult(
            output=record,
            variable_updates={resolved.output_variable: record},
            conversation_updates={resolved.output_variable: record},
            events=(
                ActionEvent(
                    kind="conversation.created",
                    data={
                        "agent_id": resolved.agent,
                        "conversation_id": record.conversation_id,
                    },
                ),
            ),
        )


class ResolveConversationExecutor:
    kind = ActionKind.RESOLVE_CONVERSATION

    async def execute(
        self,
        action: ResolvedAction,
        state: WorkflowState,
        context: RuntimeContext,
    ) -> ActionResult:
        resolved = cast(ResolveConversationAction, action)
        _restore_conversations(state, context.conversations)
        record = context.conversations.resolve(
            ConversationKey(
                agent_id=resolved.agent,
                value=_conversation_key_value(resolved, state),
                mode=resolved.mode,
            ),
            run_id=state.run_id,
        )
        if record is None:
            raise RuntimeExecutionError(
                "conversation is not registered: "
                f"{resolved.agent}:{_conversation_key_value(resolved, state)}"
            )
        return ActionResult(
            output=record,
            variable_updates={resolved.output_variable: record},
            conversation_updates={resolved.output_variable: record},
            events=(
                ActionEvent(
                    kind="conversation.resolved",
                    data={
                        "agent_id": resolved.agent,
                        "conversation_id": record.conversation_id,
                    },
                ),
            ),
        )


class ResetConversationExecutor:
    kind = ActionKind.RESET_CONVERSATION

    async def execute(
        self,
        action: ResolvedAction,
        state: WorkflowState,
        context: RuntimeContext,
    ) -> ActionResult:
        resolved = cast(ResetConversationAction, action)
        _restore_conversations(state, context.conversations)
        record = context.conversations.reset(
            ConversationKey(
                agent_id=resolved.agent,
                value=_conversation_key_value(resolved, state),
                mode=resolved.mode,
            ),
            run_id=state.run_id,
        )
        return ActionResult(
            output=record,
            variable_updates={resolved.output_variable: record},
            conversation_updates={resolved.output_variable: record},
            events=(
                ActionEvent(
                    kind="conversation.reset",
                    data={
                        "agent_id": resolved.agent,
                        "conversation_id": record.conversation_id,
                    },
                ),
            ),
        )


class ForkConversationExecutor:
    kind = ActionKind.FORK_CONVERSATION

    async def execute(
        self,
        action: ResolvedAction,
        state: WorkflowState,
        context: RuntimeContext,
    ) -> ActionResult:
        resolved = cast(ForkConversationAction, action)
        _restore_conversations(state, context.conversations)
        source = _conversation_record(state.variables[resolved.source_variable])
        record = context.conversations.fork(
            ConversationKey(
                agent_id=source.key.agent_id,
                value=_conversation_key_value(resolved, state),
                mode=resolved.mode,
            ),
            source=source,
            run_id=state.run_id,
        )
        return ActionResult(
            output=record,
            variable_updates={resolved.output_variable: record},
            conversation_updates={resolved.output_variable: record},
            events=(
                ActionEvent(
                    kind="conversation.forked",
                    data={
                        "agent_id": source.key.agent_id,
                        "conversation_id": record.conversation_id,
                        "forked_from": source.conversation_id,
                    },
                ),
            ),
        )


class UpsertRecordsExecutor:
    kind = ActionKind.UPSERT_RECORDS

    async def execute(
        self,
        action: ResolvedAction,
        state: WorkflowState,
        context: RuntimeContext,
    ) -> ActionResult:
        resolved = cast(UpsertRecordsAction, action)
        records = state.variables[resolved.records_variable]
        if resolved.record_contract is not None:
            try:
                contract = context.contracts[resolved.record_contract]
            except KeyError as exc:
                raise RuntimeExecutionError(
                    f"missing record contract adapter: {resolved.record_contract}"
                ) from exc
            records = _validate_each(records, contract)
        try:
            table = upsert_records(
                state.variables[resolved.table_variable],
                records,
                key_field=resolved.key_field,
                merge=resolved.merge,
                owner=resolved.id,
            )
        except RecordError as exc:
            raise RuntimeExecutionError(str(exc)) from exc
        target = resolved.output_variable or resolved.table_variable
        return ActionResult(output=table, variable_updates={target: table})


class SelectRecordsExecutor:
    kind = ActionKind.SELECT_RECORDS

    async def execute(
        self,
        action: ResolvedAction,
        state: WorkflowState,
        context: RuntimeContext,
    ) -> ActionResult:
        del context
        resolved = cast(SelectRecordsAction, action)
        try:
            selected = select_records(
                state.variables[resolved.table_variable],
                where=resolved.where,
                output=resolved.output,
                owner=resolved.id,
            )
        except RecordError as exc:
            raise RuntimeExecutionError(str(exc)) from exc
        return ActionResult(
            output=selected,
            variable_updates={resolved.output_variable: selected},
        )


class InvokeAgentExecutor:
    kind = ActionKind.INVOKE_AGENT

    async def execute(
        self,
        action: ResolvedAction,
        state: WorkflowState,
        context: RuntimeContext,
    ) -> ActionResult:
        resolved = cast(InvokeAgentAction, action)
        if context.definitions is None:
            raise RuntimeExecutionError("agent execution requires definitions")
        agent = context.definitions.require(DefinitionKind.AGENT, resolved.agent)
        task = context.definitions.require(DefinitionKind.TASK, resolved.task)
        if not isinstance(agent, AgentDefinition) or not isinstance(task, TaskDefinition):
            raise RuntimeExecutionError("agent action resolved invalid definitions")
        recovery_policy = None
        if task.recovery is not None:
            recovery = context.definitions.require(
                DefinitionKind.RECOVERY,
                task.recovery,
            )
            if not isinstance(recovery, RecoveryPolicyDefinition):
                raise RuntimeExecutionError(
                    f"definition is not a recovery policy: {task.recovery}"
                )
            recovery_policy = recovery
        try:
            invoker = context.agents[agent.id]
        except KeyError as exc:
            raise RuntimeExecutionError(f"missing agent adapter: {agent.id}") from exc
        conversation = state.variables[resolved.conversation_variable]
        if not isinstance(conversation, ConversationRecord):
            conversation = ConversationRecord.model_validate(conversation)
        if conversation.key.agent_id != agent.id:
            raise RuntimeExecutionError(
                f"conversation belongs to agent {conversation.key.agent_id}, not {agent.id}"
            )
        value = state.variables[resolved.input_variable]
        try:
            input_contract = context.contracts[task.input_contract]
            output_contract = context.contracts[task.output_contract]
        except KeyError as exc:
            raise RuntimeExecutionError(f"missing agent contract adapter: {exc.args[0]}") from exc
        validated_input = deepcopy(input_contract.validate(value))
        recovery_invoke = getattr(invoker, "invoke_with_recovery", None)
        if recovery_policy is not None:
            if not callable(recovery_invoke):
                raise RuntimeExecutionError(
                    f"agent adapter does not support declared recovery: {agent.id}"
                )
            outcome = recovery_invoke(
                agent,
                task,
                validated_input,
                conversation,
                task_id=resolved.id,
                recovery_policy=recovery_policy,
            )
        else:
            outcome = invoker.invoke(
                agent,
                task,
                validated_input,
                conversation,
                task_id=resolved.id,
            )
        if isawaitable(outcome):
            outcome = await outcome
        if not isinstance(outcome, AgentInvocationOutcome):
            raise RuntimeExecutionError(f"agent adapter returned an invalid outcome: {agent.id}")
        if outcome.status != "ok":
            raise RuntimeExecutionError(
                outcome.error or f"agent {agent.id} returned {outcome.status}",
                failure=outcome.failure,
            )
        validated_output = output_contract.validate(outcome.result)
        if outcome.session_id is not None:
            conversation.external_session_id = outcome.session_id
        context.conversations.remember(conversation)
        return ActionResult(
            output=outcome.model_dump(mode="json"),
            variable_updates={
                resolved.conversation_variable: conversation,
                resolved.output_variable: validated_output,
            },
            conversation_updates={resolved.conversation_variable: conversation},
            events=(
                ActionEvent(
                    kind="agent.invoked",
                    data={
                        "agent_id": agent.id,
                        "task_id": task.id,
                        "conversation_id": conversation.conversation_id,
                    },
                ),
            ),
        )


def _answers_this_ask(state: WorkflowState, action_id: str, interaction_id: str) -> bool:
    """Whether the ask's variable holds the answer to this asking of it.

    It does when the ask waited and the person's answer was put there to
    resume it (the ask's last output is its own request), or when the ask has
    not run (the variable came with the Run).  An ask the flow comes back to,
    in a loop, holds the answer to its last asking: it asks again.
    """

    last = state.actions.get(action_id)
    if last is None or last.output is None:
        return True
    request = last.output
    return (
        isinstance(request, dict)
        and request.get("input_id") == action_id
        and request.get("interaction_id") == interaction_id
        and "schema" in request
    )


class RequestInputExecutor:
    kind = ActionKind.REQUEST_INPUT

    async def execute(
        self,
        action: ResolvedAction,
        state: WorkflowState,
        context: RuntimeContext,
    ) -> ActionResult:
        resolved = cast(RequestInputAction, action)
        if context.definitions is None:
            raise RuntimeExecutionError("input execution requires definitions")
        interaction = context.definitions.require(
            DefinitionKind.INTERACTION,
            resolved.interaction,
        )
        if not isinstance(interaction, InteractionDefinition):
            raise RuntimeExecutionError(
                f"definition is not an interaction: {resolved.interaction}"
            )
        try:
            contract = context.contracts[interaction.input_contract]
        except KeyError as exc:
            raise RuntimeExecutionError(
                f"missing interaction contract adapter: {interaction.input_contract}"
            ) from exc
        if resolved.output_variable in state.variables and _answers_this_ask(
            state, resolved.id, interaction.id
        ):
            value = contract.validate(state.variables[resolved.output_variable])
            return ActionResult(
                output=value,
                variable_updates={resolved.output_variable: value},
                clear_waiting_input=True,
            )
        waiting = {
            "input_id": resolved.id,
            "interaction_id": interaction.id,
            "interaction_type": interaction.interaction_type,
            "contract_id": interaction.input_contract,
            "title": interaction.title,
            "description": interaction.description,
            "submit_label": interaction.submit_label,
            "schema": contract.json_schema(),
        }
        return ActionResult(
            output=waiting,
            waiting_input=waiting,
            workflow_status=WorkflowStatus.WAITING,
        )


class WaitInputExecutor(RequestInputExecutor):
    """Explicit wait spelling with the same persisted interaction protocol."""

    kind = ActionKind.WAIT_INPUT


class FailWorkflowExecutor:
    kind = ActionKind.FAIL_WORKFLOW

    async def execute(
        self,
        action: ResolvedAction,
        state: WorkflowState,
        context: RuntimeContext,
    ) -> ActionResult:
        resolved = cast(FailWorkflowAction, action)
        message = (
            str(state.variables[resolved.error_variable])
            if resolved.error_variable is not None
            else resolved.message
        )
        raise RuntimeExecutionError(message or f"workflow failed at {resolved.id}")


class PublishResultExecutor:
    kind = ActionKind.PUBLISH_RESULT

    async def execute(
        self,
        action: ResolvedAction,
        state: WorkflowState,
        context: RuntimeContext,
    ) -> ActionResult:
        resolved = cast(PublishResultAction, action)
        if context.definitions is None:
            raise RuntimeExecutionError("output execution requires definitions")
        definition = context.definitions.require(
            DefinitionKind.OUTPUT,
            resolved.output,
        )
        if not isinstance(definition, OutputDefinition):
            raise RuntimeExecutionError(
                f"definition is not an output: {resolved.output}"
            )
        value = state.variables[resolved.input_variable]
        if definition.contract is not None:
            try:
                value = context.contracts[definition.contract].validate(value)
            except KeyError as exc:
                raise RuntimeExecutionError(
                    f"missing output contract adapter: {definition.contract}"
                ) from exc
        return ActionResult(
            output=value,
            output_updates={resolved.output_name: value},
        )


class EndWorkflowExecutor:
    kind = ActionKind.END_WORKFLOW

    async def execute(
        self,
        action: ResolvedAction,
        state: WorkflowState,
        context: RuntimeContext,
    ) -> ActionResult:
        resolved = cast(EndWorkflowAction, action)
        output = state.variables[resolved.output_variable]
        if resolved.output_contract is not None:
            try:
                output = context.contracts[resolved.output_contract].validate(output)
            except KeyError as exc:
                raise RuntimeExecutionError(
                    f"missing final output contract adapter: {resolved.output_contract}"
                ) from exc
            except ContractValidationError as exc:
                raise RuntimeExecutionError(
                    f"final output contract {resolved.output_contract} rejected the result"
                ) from exc
        return ActionResult(
            output=output,
            output_updates={resolved.output_name: output},
            workflow_status=WorkflowStatus.COMPLETED,
        )


def _required_field(value: Any, field: str, owner: str) -> Any:
    current = value
    for part in field.split("."):
        if not isinstance(current, Mapping) or part not in current:
            raise RuntimeExecutionError(f"action {owner} reads missing field: {field}")
        current = current[part]
    return current


def _conversation_key_value(
    action: CreateConversationAction
    | ResolveConversationAction
    | ResetConversationAction
    | ForkConversationAction,
    state: WorkflowState,
) -> str:
    """Return the declared key, suffixed by a key variable for per-item identity."""

    if action.key_variable is None:
        return action.conversation_key
    suffix = state.variables[action.key_variable]
    if suffix is None or suffix == "":
        raise RuntimeExecutionError(
            f"action {action.id} conversation key variable is empty: "
            f"{action.key_variable}"
        )
    return f"{action.conversation_key}:{suffix}"


def _conversation_record(value: Any) -> ConversationRecord:
    if isinstance(value, ConversationRecord):
        return value
    return ConversationRecord.model_validate(value)


def _validate_each(records: Any, contract: ContractAdapter) -> Any:
    try:
        if isinstance(records, Mapping):
            return {key: contract.validate(value) for key, value in records.items()}
        if isinstance(records, (list, tuple)):
            return [contract.validate(value) for value in records]
    except ContractValidationError as exc:
        raise RuntimeExecutionError(str(exc)) from exc
    raise RuntimeExecutionError("records must be a list or an object")


def _restore_conversations(
    state: WorkflowState,
    registry: ConversationRegistry,
) -> None:
    for value in state.conversations.values():
        record = (
            value
            if isinstance(value, ConversationRecord)
            else ConversationRecord.model_validate(value)
        )
        registry.remember(record)


def build_builtin_executor_registry() -> ExecutorRegistry:
    registry = ExecutorRegistry()
    registry.register(SetVariableExecutor())
    registry.register(AppendVariableExecutor())
    registry.register(MergeVariableExecutor())
    registry.register(InvokeToolExecutor())
    registry.register(CreateConversationExecutor())
    registry.register(ResolveConversationExecutor())
    registry.register(ResetConversationExecutor())
    registry.register(ForkConversationExecutor())
    registry.register(UpsertRecordsExecutor())
    registry.register(SelectRecordsExecutor())
    registry.register(InvokeAgentExecutor())
    registry.register(ValidateContractExecutor())
    registry.register(RequestInputExecutor())
    registry.register(WaitInputExecutor())
    registry.register(PublishResultExecutor())
    registry.register(FailWorkflowExecutor())
    registry.register(EndWorkflowExecutor())
    return registry
