"""Pure stateless event-sourced durable kernel for workflow run state.

No I/O, no asyncio, no wall-clock, no random — only pure data transformations.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from copy import deepcopy
from dataclasses import dataclass, field
from enum import Enum
from typing import Annotated, Any, Literal, Union

from pydantic import BaseModel, ConfigDict, Field

from manyselves.kernel.conversations import ConversationRecord

__all__ = [
    "RunStatus",
    "StepStatus",
    "StepRecord",
    "WaitingInputRecord",
    "PublishedOutput",
    "RunState",
    # events
    "RunStarted",
    "StepStarted",
    "StepCompleted",
    "StepFailed",
    "StorePut",
    "ConversationOpened",
    "InputRequested",
    "InputProvided",
    "OutputPublished",
    "RunCompleted",
    "RunFailed",
    "RunCancelled",
    "RunEvent",
    # effects
    "PersistState",
    "EmitEvent",
    "SuspendForInput",
    "NotifySettled",
    "Effect",
    # functions
    "reduce_run_event",
    "replay_events",
    "gather_by_key",
]


# ---------------------------------------------------------------------------
# Enums
# ---------------------------------------------------------------------------


class RunStatus(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    WAITING_INPUT = "waiting_input"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class StepStatus(str, Enum):
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    WAITING = "waiting"


# ---------------------------------------------------------------------------
# State models
# ---------------------------------------------------------------------------

_STEP_KIND = Literal["step", "ask", "map", "parallel", "wait_input", "publish"]


class StepRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")

    key: str
    kind: _STEP_KIND
    name: str
    status: StepStatus
    value: Any = None
    error: str | None = None
    code_digest: str | None = None
    meta: dict[str, Any] = Field(default_factory=dict)


class WaitingInputRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")

    input_id: str
    step_key: str
    prompt: str
    contract: str | None = None
    schema_json: dict[str, Any] = Field(default_factory=dict)


class PublishedOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    contract: str
    value: Any


class RunState(BaseModel):
    model_config = ConfigDict(extra="forbid")

    run_id: str
    workflow_id: str
    status: RunStatus = RunStatus.PENDING
    input_values: dict[str, Any] = Field(default_factory=dict)
    steps: dict[str, StepRecord] = Field(default_factory=dict)
    step_order: list[str] = Field(default_factory=list)
    store: dict[str, Any] = Field(default_factory=dict)
    conversations: dict[str, ConversationRecord] = Field(default_factory=dict)
    waiting_input: WaitingInputRecord | None = None
    provided_inputs: dict[str, Any] = Field(default_factory=dict)
    published: dict[str, PublishedOutput] = Field(default_factory=dict)
    result: Any = None
    error: str | None = None
    error_step: str | None = None
    current_step: str | None = None
    version: int = 1

    @classmethod
    def initial(
        cls,
        run_id: str,
        workflow_id: str,
        input_values: Mapping[str, Any] | None = None,
        *,
        version: int = 1,
    ) -> RunState:
        return cls(
            run_id=run_id,
            workflow_id=workflow_id,
            input_values=dict(input_values) if input_values else {},
            version=version,
        )

    def completed_value(
        self,
        step_key: str,
        *,
        expected_digest: str | None = None,
    ) -> tuple[bool, Any]:
        record = self.steps.get(step_key)
        if record is None or record.status is not StepStatus.COMPLETED:
            return (False, None)
        if (
            expected_digest is not None
            and record.code_digest is not None
            and record.code_digest != expected_digest
        ):
            return (False, None)
        return (True, record.value)

    def to_runtime_dict(self) -> dict[str, Any]:
        return {
            "run_id": self.run_id,
            "workflow_id": self.workflow_id,
            "status": self.status.value,
            "current_step": self.current_step,
            "next_action_id": self.current_step,
            "error": self.error,
            "error_action_id": self.error_step,
            "waiting_input": (
                self.waiting_input.model_dump(mode="json")
                if self.waiting_input
                else None
            ),
            "published_results": {k: v.value for k, v in self.published.items()},
            "result": self.result,
            "steps": {k: v.model_dump(mode="json") for k, v in self.steps.items()},
            "step_order": list(self.step_order),
            "store": deepcopy(self.store),
            "conversations": {
                k: v.model_dump(mode="json") for k, v in self.conversations.items()
            },
            "provided_inputs": deepcopy(self.provided_inputs),
            "input_values": deepcopy(self.input_values),
            "version": self.version,
        }


# ---------------------------------------------------------------------------
# Pure Kernel Events
# ---------------------------------------------------------------------------


class RunStarted(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["workflow.started"] = "workflow.started"
    input_values: dict[str, Any] = Field(default_factory=dict)


class StepStarted(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["step.started"] = "step.started"
    step_key: str
    step_kind: _STEP_KIND
    name: str
    meta: dict[str, Any] = Field(default_factory=dict)


class StepCompleted(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["step.completed"] = "step.completed"
    step_key: str
    step_kind: _STEP_KIND
    name: str
    value: Any = None
    code_digest: str | None = None
    meta: dict[str, Any] = Field(default_factory=dict)


class StepFailed(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["step.failed"] = "step.failed"
    step_key: str
    step_kind: _STEP_KIND
    name: str
    error: str
    meta: dict[str, Any] = Field(default_factory=dict)


class StorePut(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["store.put"] = "store.put"
    name: str
    value: Any


class ConversationOpened(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["conversation.opened"] = "conversation.opened"
    record: ConversationRecord


class InputRequested(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["workflow.waiting"] = "workflow.waiting"
    waiting: WaitingInputRecord


class InputProvided(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["input.provided"] = "input.provided"
    input_id: str
    step_key: str
    value: Any


class OutputPublished(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["output.published"] = "output.published"
    output: PublishedOutput


class RunCompleted(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["workflow.completed"] = "workflow.completed"
    result: Any = None


class RunFailed(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["workflow.failed"] = "workflow.failed"
    error: str
    error_step: str | None = None


class RunCancelled(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["workflow.cancelled"] = "workflow.cancelled"
    reason: str = "run cancelled by user"


RunEvent = Annotated[
    Union[
        RunStarted,
        StepStarted,
        StepCompleted,
        StepFailed,
        StorePut,
        ConversationOpened,
        InputRequested,
        InputProvided,
        OutputPublished,
        RunCompleted,
        RunFailed,
        RunCancelled,
    ],
    Field(discriminator="kind"),
]


# ---------------------------------------------------------------------------
# Pure Kernel Effects
# ---------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class PersistState:
    state: RunState


@dataclass(frozen=True, slots=True)
class EmitEvent:
    kind: str
    action_id: str | None = None
    error: str | None = None
    data: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class SuspendForInput:
    waiting: WaitingInputRecord


@dataclass(frozen=True, slots=True)
class NotifySettled:
    status: RunStatus


Effect = PersistState | EmitEvent | SuspendForInput | NotifySettled


# ---------------------------------------------------------------------------
# Pure Transition Function
# ---------------------------------------------------------------------------


def reduce_run_event(
    state: RunState,
    event: RunEvent,
) -> tuple[RunState, tuple[Effect, ...]]:
    """Return (new_state, effects) without mutating *state*."""

    if isinstance(event, RunStarted):
        if state.status not in (RunStatus.PENDING, RunStatus.RUNNING):
            raise ValueError(
                f"Cannot start run from status {state.status!r}"
            )
        new_state = state.model_copy(
            update={
                "status": RunStatus.RUNNING,
                "input_values": {**state.input_values, **event.input_values},
            }
        )
        return new_state, (
            PersistState(new_state),
            EmitEvent(kind="workflow.started"),
        )

    if isinstance(event, StepStarted):
        new_steps = dict(state.steps)
        new_order = list(state.step_order)
        new_steps[event.step_key] = StepRecord(
            key=event.step_key,
            kind=event.step_kind,
            name=event.name,
            status=StepStatus.RUNNING,
            meta=event.meta,
        )
        if event.step_key not in state.steps:
            new_order.append(event.step_key)
        new_state = state.model_copy(
            update={
                "steps": new_steps,
                "step_order": new_order,
                "current_step": event.step_key,
            }
        )
        return new_state, (
            PersistState(new_state),
            EmitEvent(kind="step.started", action_id=event.step_key),
        )

    if isinstance(event, StepCompleted):
        new_steps = dict(state.steps)
        new_order = list(state.step_order)
        new_steps[event.step_key] = StepRecord(
            key=event.step_key,
            kind=event.step_kind,
            name=event.name,
            status=StepStatus.COMPLETED,
            value=event.value,
            code_digest=event.code_digest,
            meta=event.meta,
        )
        if event.step_key not in state.steps:
            new_order.append(event.step_key)
        new_state = state.model_copy(
            update={
                "steps": new_steps,
                "step_order": new_order,
                "current_step": (
                    None
                    if state.current_step == event.step_key
                    else state.current_step
                ),
            }
        )
        return new_state, (
            PersistState(new_state),
            EmitEvent(kind="step.completed", action_id=event.step_key),
        )

    if isinstance(event, StepFailed):
        new_steps = dict(state.steps)
        new_order = list(state.step_order)
        new_steps[event.step_key] = StepRecord(
            key=event.step_key,
            kind=event.step_kind,
            name=event.name,
            status=StepStatus.FAILED,
            error=event.error,
            meta=event.meta,
        )
        if event.step_key not in state.steps:
            new_order.append(event.step_key)
        new_state = state.model_copy(
            update={
                "steps": new_steps,
                "step_order": new_order,
                "current_step": (
                    None
                    if state.current_step == event.step_key
                    else state.current_step
                ),
            }
        )
        return new_state, (
            PersistState(new_state),
            EmitEvent(kind="step.failed", action_id=event.step_key, error=event.error),
        )

    if isinstance(event, StorePut):
        new_state = state.model_copy(
            update={"store": {**state.store, event.name: event.value}}
        )
        return new_state, (
            PersistState(new_state),
            EmitEvent(kind="store.put"),
        )

    if isinstance(event, ConversationOpened):
        cid = event.record.conversation_id
        existing = state.conversations.get(cid)
        if existing is not None and existing != event.record:
            raise ValueError(
                f"Conflicting conversation record for id {cid!r}"
            )
        new_state = state.model_copy(
            update={"conversations": {**state.conversations, cid: event.record}}
        )
        return new_state, (
            PersistState(new_state),
            EmitEvent(kind="conversation.opened"),
        )

    if isinstance(event, InputRequested):
        new_state = state.model_copy(
            update={
                "status": RunStatus.WAITING_INPUT,
                "waiting_input": event.waiting,
            }
        )
        return new_state, (
            PersistState(new_state),
            EmitEvent(kind="workflow.waiting"),
            SuspendForInput(event.waiting),
        )

    if isinstance(event, InputProvided):
        if state.status is not RunStatus.WAITING_INPUT:
            raise ValueError(
                f"Cannot provide input in status {state.status!r}"
            )
        if state.waiting_input is None or state.waiting_input.input_id != event.input_id:
            expected = state.waiting_input.input_id if state.waiting_input else None
            raise ValueError(
                f"Input ID mismatch: expected {expected!r}, got {event.input_id!r}"
            )
        existing_step = state.steps.get(event.step_key)
        new_steps = dict(state.steps)
        new_order = list(state.step_order)
        new_steps[event.step_key] = StepRecord(
            key=event.step_key,
            kind=existing_step.kind if existing_step else "wait_input",
            name=existing_step.name if existing_step else event.step_key,
            status=StepStatus.COMPLETED,
            value=event.value,
            meta=existing_step.meta if existing_step else {},
        )
        if event.step_key not in state.steps:
            new_order.append(event.step_key)
        new_state = state.model_copy(
            update={
                "status": RunStatus.RUNNING,
                "waiting_input": None,
                "steps": new_steps,
                "step_order": new_order,
                "provided_inputs": {**state.provided_inputs, event.step_key: event.value},
                "current_step": (
                    None
                    if state.current_step == event.step_key
                    else state.current_step
                ),
            }
        )
        return new_state, (
            PersistState(new_state),
            EmitEvent(kind="input.provided", action_id=event.step_key),
        )

    if isinstance(event, OutputPublished):
        new_state = state.model_copy(
            update={
                "published": {
                    **state.published,
                    event.output.name: event.output,
                }
            }
        )
        return new_state, (
            PersistState(new_state),
            EmitEvent(kind="output.published"),
        )

    if isinstance(event, RunCompleted):
        new_state = state.model_copy(
            update={
                "status": RunStatus.COMPLETED,
                "result": event.result,
                "current_step": None,
            }
        )
        return new_state, (
            PersistState(new_state),
            EmitEvent(kind="workflow.completed"),
            NotifySettled(RunStatus.COMPLETED),
        )

    if isinstance(event, RunFailed):
        new_state = state.model_copy(
            update={
                "status": RunStatus.FAILED,
                "error": event.error,
                "error_step": event.error_step,
                "current_step": None,
            }
        )
        return new_state, (
            PersistState(new_state),
            EmitEvent(kind="workflow.failed", error=event.error),
            NotifySettled(RunStatus.FAILED),
        )

    if isinstance(event, RunCancelled):
        new_state = state.model_copy(
            update={
                "status": RunStatus.CANCELLED,
                "current_step": None,
            }
        )
        return new_state, (
            PersistState(new_state),
            EmitEvent(kind="workflow.cancelled"),
            NotifySettled(RunStatus.CANCELLED),
        )

    raise ValueError(f"Unknown event type: {type(event).__name__}")  # pragma: no cover


# ---------------------------------------------------------------------------
# Replay
# ---------------------------------------------------------------------------


def replay_events(
    initial: RunState,
    events: Sequence[RunEvent],
) -> RunState:
    """Fold reduce_run_event over events, discarding effects."""
    state = initial
    for event in events:
        state, _ = reduce_run_event(state, event)
    return state


def gather_by_key(
    sources: Mapping[str, Mapping[str, Any] | None],
) -> dict[str, dict[str, Any]]:
    """Several record tables keyed alike, gathered per key.

    ``sources`` maps a source name (for example one reviewer) to its table
    (record id -> value).  The result maps each record id to the values the
    sources gave it, by source, in the sources' order; nothing is merged
    away, so a caller decides how values for one record combine.
    """

    gathered: dict[str, dict[str, Any]] = {}
    for source, table in sources.items():
        for key, value in (table or {}).items():
            gathered.setdefault(str(key), {})[source] = deepcopy(value)
    return gathered
