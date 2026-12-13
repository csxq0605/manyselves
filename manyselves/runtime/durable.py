"""Durable workflow runtime: specs, context, and runtime helpers."""
from __future__ import annotations

import asyncio
import inspect
import shutil
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Literal, TypeVar

from pydantic import BaseModel, ConfigDict, Field

from manyselves.kernel.conversations import (
    ConversationKey,
    ConversationMode,
    ConversationRecord,
)
from manyselves.kernel.definitions import (
    AgentDefinition,
    CapabilityDefinition,
    ContractDefinition,
    DefinitionKind,
    DefinitionRegistry,
    RecoveryPolicyDefinition,
    RecoveryRule,
    TaskDefinition,
    ToolDefinition,
    WorkflowDefinition,
)
from manyselves.kernel.durable import (
    ConversationOpened,
    InputRequested,
    OutputPublished,
    PublishedOutput,
    StepCompleted,
    StepFailed,
    StepStarted,
    StorePut,
    WaitingInputRecord,
)
from manyselves.runtime.input_snapshot import RunInputSnapshot, RunInputSnapshotStore
from manyselves.runtime.prefix_lead import watching_first_response
from manyselves.runtime.run_store import RunStore, delivered
from manyselves.runtime.tool_journal import RejectedCall as RejectedCall
from manyselves.runtime.tool_journal import ToolJournal
from manyselves.runtime.tool_journal import scope as tool_scope

T = TypeVar("T")


class BusinessError(ValueError):
    pass


class Problem(BaseModel):
    rule: str
    message: str
    severity: Literal["hard", "soft"] = "hard"
    where: str | None = None


def rule(id: str, *, text: str = "", severity: Literal["hard", "soft"] = "hard"):
    def decorate(fn):
        fn.id = id
        fn.text = text
        fn.severity = severity
        return fn
    return decorate


class JournalEntry(BaseModel):
    model_config = ConfigDict(extra="allow")

    receipt: str = ""
    seq: int = 0
    tool: str = ""
    arguments: dict[str, Any] = Field(default_factory=dict)
    state: str = ""
    result: Any = None
    free: bool = False
    conversation_id: str = ""
    scope: str = ""
    detail: Any = None

    @classmethod
    def from_row(cls, row: dict[str, Any]) -> JournalEntry:
        return cls.model_validate({
            **row,
            "receipt": str(row.get("receipt") or f"R{row.get('number', 0)}"),
            "seq": int(row.get("number") or 0),
            "tool": str(row.get("tool") or ""),
            "arguments": row.get("arguments") or {},
            "state": str(row.get("state") or ""),
        })


def _to_json(val: Any) -> Any:
    if isinstance(val, BaseModel):
        return val.model_dump(mode="json")
    if isinstance(val, Mapping):
        return {k: _to_json(v) for k, v in val.items()}
    if isinstance(val, (list, tuple)):
        return [_to_json(v) for v in val]
    if isinstance(val, Path):
        return str(val)
    return val


def _hydrate(val: Any, model: type[BaseModel] | None) -> Any:
    if model is not None and issubclass(model, BaseModel) and not isinstance(val, model):
        return model.model_validate(val)
    return val


def _validate_store(val: Any, type_: type[T]) -> T:
    if isinstance(type_, type) and issubclass(type_, BaseModel) and not isinstance(val, type_):
        return type_.model_validate(val)  # type: ignore[return-value]
    return val  # type: ignore[return-value]


DEFAULT_RECOVERY_RULES: dict[str, RecoveryRule] = {
    "natural_language_without_submission": RecoveryRule(action="correct", max_attempts=2),
    "invalid_structured_output": RecoveryRule(action="correct"),
    "max_tokens": RecoveryRule(action="continue"),
    "tool_slice_boundary": RecoveryRule(action="continue"),
    "no_progress": RecoveryRule(action="stop"),
    "completed_tool_result": RecoveryRule(action="reuse_result"),
}


def default_recovery_policy() -> RecoveryPolicyDefinition:
    return RecoveryPolicyDefinition(
        id="typed-turn-recovery",
        version="1.0.0",
        description="Default recovery for typed Agent turns",
        rules=DEFAULT_RECOVERY_RULES,
    )


@dataclass
class StartContext:
    workspace: Path
    run_id: str
    entry: str
    again: bool = False
    run_status_fn: Callable[[str], str | None] | None = None
    used_runs: list[str] = field(default_factory=list)
    run_dir: Path | None = None

    def use_run(self, run_id: str) -> None:
        if run_id not in self.used_runs:
            self.used_runs.append(run_id)

    def project_file(self, relative: str) -> Path:
        resolved = (self.workspace / relative).resolve()
        try:
            resolved.relative_to(self.workspace.resolve())
        except ValueError:
            raise BusinessError(f"Path {relative!r} escapes workspace")
        if not resolved.exists():
            raise BusinessError(f"File not found: {relative!r}")
        return resolved

    def freeze(self, relative: str, *, into: str) -> Path:
        src = self.project_file(relative)
        dest = self.workspace / "Work" / "runs" / self.run_id / into / src.name
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dest)
        return dest

    def freeze_project(self, *scopes: str) -> RunInputSnapshot:
        return RunInputSnapshotStore(self.workspace).freeze(self.run_id, scopes)

    def run_status(self, run_id: str) -> str | None:
        return self.run_status_fn(run_id) if self.run_status_fn else None


@dataclass
class RerunContext:
    workspace: Path
    run_id: str
    entry: str
    previous: dict[str, Any]
    archive: Path
    _freeze_fn: Callable[..., RunInputSnapshot] | None = None

    def freeze_project(self, *scopes: str) -> RunInputSnapshot:
        if self._freeze_fn is not None:
            return self._freeze_fn(*scopes)
        return StartContext(self.workspace, self.run_id, self.entry, again=True).freeze_project(*scopes)


@dataclass
class ArtifactWriter:
    workspace: Path
    run_dir: Path | None = None

    def path_for(self, relative: str) -> Path:
        resolved = (self.workspace / relative).resolve()
        try:
            resolved.relative_to(self.workspace.resolve())
        except ValueError:
            raise BusinessError(f"Artifact path {relative!r} escapes workspace")
        return resolved

    def write(self, relative: str, data: str | bytes) -> str:
        dest = self.path_for(relative)
        dest.parent.mkdir(parents=True, exist_ok=True)
        content = data.encode() if isinstance(data, str) else data
        dest.write_bytes(content)
        if self.run_dir is not None:
            delivered(RunStore(self.run_dir), relative, content)
        return relative


def _read_md(path: Path) -> str:
    text = path.read_text(encoding="utf-8")
    if text.startswith("---\n"):
        end = text.find("\n---\n", 4)
        if end != -1:
            return text[end + 5:]
    return text


@dataclass
class AgentSpec:
    id: str
    instructions: str
    display_name: str = ""
    description: str = ""
    conversation_mode: str = "run"
    default_tools: tuple[str, ...] = ()
    profile: str | None = None

    def definition(self, pack: DurablePack) -> AgentDefinition:
        path = pack.root_dir / self.instructions
        return AgentDefinition(
            id=self.id, version=pack.version, description=self.description or self.id,
            instructions=_read_md(path) if path.is_file() else self.instructions,
            tools=list(self.default_tools), conversation_mode=self.conversation_mode, profile=self.profile,
        )


@dataclass
class OutputSpec:
    id: str
    type: type
    label: str = ""
    description: str = ""


@dataclass
class ToolSpec:
    id: str
    fn: Callable[..., Any]
    input_model: type[BaseModel] | None = None
    output_model: type[BaseModel] | None = None
    description: str = ""
    instructions: str = ""
    parallel_safe: bool = False
    reuse_result: bool = False
    read_only: bool = True


@dataclass
class FlowSpec:
    id: str
    fn: Callable[..., Any]
    input_model: type[BaseModel] | None = None
    output_model: type[BaseModel] | None = None
    description: str = ""


def durable_flow(
    id: str,
    *,
    input_model: type[BaseModel] | None = None,
    output_model: type[BaseModel] | None = None,
    description: str = "",
) -> Callable[[Callable[..., Any]], FlowSpec]:
    def decorator(fn: Callable[..., Any]) -> FlowSpec:
        return FlowSpec(id=id, fn=fn, input_model=input_model, output_model=output_model, description=description)
    return decorator


@dataclass
class DurablePack:
    id: str
    version: str
    description: str
    root_dir: Path
    entrypoints: Sequence[FlowSpec]
    agents: Sequence[AgentSpec] = field(default_factory=tuple)
    outputs: Sequence[OutputSpec] = field(default_factory=tuple)
    tools: Sequence[ToolSpec] = field(default_factory=tuple)
    start: Callable[..., Any] | None = None
    rerun: Callable[..., Any] | None = None
    run_context: Callable[..., Any] | None = None
    frozen_inputs: Sequence[str] = field(default_factory=tuple)
    kept_on_rerun: Sequence[str] = field(default_factory=tuple)
    map_failures: str = "legacy"
    unreported: Sequence[str] = field(default_factory=tuple)
    output_files: Mapping[str, str] | None = None
    journal_tools: bool = False
    runtime_ref: str | None = None

    def flow_map(self) -> dict[str, FlowSpec]:
        return {f.id: f for f in self.entrypoints}

    def load(self) -> tuple[CapabilityDefinition, DefinitionRegistry]:
        reg = DefinitionRegistry()
        for flow in self.entrypoints:
            in_schema = flow.input_model.model_json_schema() if flow.input_model else {"type": "object"}
            out_schema = flow.output_model.model_json_schema() if flow.output_model else {}
            reg.register(ContractDefinition(
                id=f"{flow.id}.input", version=self.version,
                description=f"{flow.id} input", adapter="json_schema", schema=in_schema,
            ))
            reg.register(ContractDefinition(
                id=f"{flow.id}.output", version=self.version,
                description=f"{flow.id} output", adapter="json_schema", schema=out_schema,
            ))
            reg.register(WorkflowDefinition(
                id=flow.id, version=self.version,
                description=flow.description or self.description,
                input_contract=f"{flow.id}.input",
                output_contract=f"{flow.id}.output",
            ))
        for spec in self.outputs:
            if isinstance(spec.type, type) and issubclass(spec.type, BaseModel):
                reg.register(ContractDefinition(
                    id=spec.id, version=self.version,
                    description=spec.label or spec.id, adapter="json_schema",
                    schema=spec.type.model_json_schema(),
                ))
        for agent in self.agents:
            reg.register(agent.definition(self))
        for tool in self.tools:
            in_schema = tool.input_model.model_json_schema() if tool.input_model else {"type": "object"}
            out_schema = tool.output_model.model_json_schema() if tool.output_model else {}
            reg.register(ContractDefinition(
                id=f"{tool.id}.input", version=self.version,
                description=f"{tool.id} input", adapter="json_schema", schema=in_schema,
            ))
            reg.register(ContractDefinition(
                id=f"{tool.id}.output", version=self.version,
                description=f"{tool.id} output", adapter="json_schema", schema=out_schema,
            ))
            reg.register(ToolDefinition(
                id=tool.id, version=self.version,
                description=tool.description or tool.id,
                implementation=f"capability:{self.id}:{tool.id}",
                input_contract=f"{tool.id}.input",
                output_contract=f"{tool.id}.output",
                side_effect="pure_read" if tool.read_only else "run_local_write",
                parallel_safe=tool.parallel_safe,
                reuse_result=tool.reuse_result,
                instructions=tool.instructions or None,
            ))
        reg.register(default_recovery_policy())
        cap = CapabilityDefinition(
            id=self.id, version=self.version, description=self.description,
            entrypoints=[f.id for f in self.entrypoints],
            runtime=self.runtime_ref,
        )
        return cap, reg

    def __call__(self, *, workspace: Path, services: Any, loop_builder: Any = None) -> Any:
        return self.bind(workspace=workspace, services=services, loop_builder=loop_builder)

    def bind(self, *, workspace: Path, services: Any, loop_builder: Any = None) -> Any:
        from manyselves.runtime.durable_binding import DurableCapabilityBinding
        return DurableCapabilityBinding(self, workspace=workspace, services=services, loop_builder=loop_builder)


@dataclass
class MapOutcome:
    results: dict[str, Any]
    errors: dict[str, str]


@dataclass
class CheckedOutcome:
    value: Any
    draft: Any = None
    fix_error: str | None = None


@dataclass
class ConversationHandle:
    agent_id: str
    key: str
    conversation_id: str
    record: ConversationRecord


class _SuspendForInput(BaseException):
    def __init__(self, waiting: WaitingInputRecord) -> None:
        super().__init__()
        self.waiting = waiting


LEAD_CACHE_SETTLE_SECONDS = 3.0


@dataclass
class ToolContext:
    workspace: Path
    run_dir: Path
    run_id: str
    scope: str
    conversation_id: str = ""
    receipt: str = ""
    budget: Any = None
    _call: Any = None
    _store_map: Mapping[str, Any] | None = None

    def _get(self, name: str) -> Any:
        if self._store_map and name in self._store_map:
            return self._store_map[name]
        return None

    def read(self, name: str, type_: type[T]) -> T:
        val = self._get(name)
        if val is None:
            raise KeyError(f"store has no entry: {name!r}")
        return _validate_store(val, type_)

    def find(self, name: str, type_: type[T]) -> T | None:
        val = self._get(name)
        if val is None:
            return None
        return _validate_store(val, type_)

    def folder(self, files: Mapping[str, str]) -> Path:
        return RunStore(self.run_dir).folder(files)

    @property
    def history(self) -> list[JournalEntry]:
        return [JournalEntry.from_row(row) for row in self._call.history()] if self._call else []

    def keep(self, detail: Any) -> None:
        if self._call is not None:
            self._call.keep(detail)


class RunContext:
    def __init__(self, driver: Any, *, scope: str = "") -> None:
        self._driver = driver
        self.scope = scope
        self._artifacts: ArtifactWriter | None = None
        self.conversation_id: str | None = None
        self.fork_conversation: ConversationHandle | None = None

    def child(self, sub_scope: str) -> RunContext:
        new_scope = f"{self.scope}/{sub_scope}" if self.scope else sub_scope
        return RunContext(self._driver, scope=new_scope)

    def step_key(self, name: str) -> str:
        return f"{self.scope}/{name}" if self.scope else name

    @property
    def run_id(self) -> str:
        return self._driver.run_id

    @property
    def workspace(self) -> Path:
        return self._driver.workspace

    @property
    def run_dir(self) -> Path:
        return self._driver.run_dir

    @property
    def knowledge_root(self) -> Path | None:
        return getattr(self._driver.services, "global_knowledge_root", None)

    @property
    def artifacts(self) -> ArtifactWriter:
        if self._artifacts is None:
            self._artifacts = ArtifactWriter(workspace=self._driver.workspace, run_dir=self._driver.run_dir)
        return self._artifacts

    def journal(self, conversation_id: str | None = None) -> list[JournalEntry]:
        rows = ToolJournal(self.run_dir, self.run_id).entries(conversation_id)
        return [JournalEntry.from_row(row) for row in rows]

    def keep_files(self, files: Mapping[str, Path]) -> dict[str, str]:
        return RunStore(self._driver.run_dir).keep_files(files)

    def folder(self, files: Mapping[str, str]) -> Path:
        return RunStore(self._driver.run_dir).folder(files)

    def read(self, name: str, type_: type[T]) -> T:
        val = self._driver.state.store.get(name)
        if val is None:
            raise KeyError(f"store has no entry: {name!r}")
        return _validate_store(val, type_)

    def find(self, name: str, type_: type[T]) -> T | None:
        val = self._driver.state.store.get(name)
        if val is None:
            return None
        return _validate_store(val, type_)

    def store_set(self, name: str, value: Any) -> None:
        self._driver.apply(StorePut(name=name, value=_to_json(value)))

    def store_get(self, name: str, type_: type | None = None, default: Any = None) -> Any:
        val = self._driver.state.store.get(name, default)
        if val is not None and type_ is not None and isinstance(type_, type) and issubclass(type_, BaseModel) and not isinstance(val, type_):
            return type_.model_validate(val)
        return val

    def _open_conversation(self, agent_id: str, full_key: str, parent_id: str | None = None) -> ConversationHandle:
        state = self._driver.state
        conv_id = f"{self._driver.run_id}:{agent_id}:{full_key}"
        if conv_id in state.conversations:
            record = state.conversations[conv_id]
            return ConversationHandle(agent_id=agent_id, key=full_key, conversation_id=conv_id, record=record)
        record = ConversationRecord(
            conversation_id=conv_id,
            key=ConversationKey(agent_id=agent_id, value=full_key, mode=ConversationMode.RUN),
            run_id=self._driver.run_id,
            forked_from=parent_id,
        )
        self._driver.apply(ConversationOpened(record=record))
        return ConversationHandle(agent_id=agent_id, key=full_key, conversation_id=conv_id, record=record)

    def conversation(self, agent: AgentSpec | str, *, key: str, item_key: str | None = None) -> ConversationHandle:
        agent_id = agent.id if isinstance(agent, AgentSpec) else agent
        full_key = f"{key}:{item_key}" if item_key else key
        return self._open_conversation(agent_id, full_key)

    def fork(self, parent: ConversationHandle, *, key: str, item_key: str | None = None) -> ConversationHandle:
        full_key = f"{key}:{item_key}" if item_key else key
        return self._open_conversation(parent.agent_id, full_key, parent_id=parent.conversation_id)

    async def step(
        self,
        name: str,
        fn: Callable[..., Any],
        *args: Any,
        key: str | None = None,
        code_digest: str | None = None,
        output_model: type[BaseModel] | None = None,
        **kwargs: Any,
    ) -> Any:
        skey = key or self.step_key(name)
        done, cached = self._driver.state.completed_value(skey, expected_digest=code_digest)
        if done:
            if output_model is not None and issubclass(output_model, BaseModel) and not isinstance(cached, output_model):
                return output_model.model_validate(cached)
            return cached
        self._driver.apply(StepStarted(step_key=skey, step_kind="step", name=name))
        try:
            result = fn(*args, **kwargs)
            if asyncio.iscoroutine(result):
                result = await result
        except Exception as exc:
            self._driver.apply(StepFailed(step_key=skey, step_kind="step", name=name, error=str(exc)))
            raise
        self._driver.apply(StepCompleted(step_key=skey, step_kind="step", name=name, value=_to_json(result), code_digest=code_digest))
        return result

    async def ask(
        self,
        task_id: str,
        payload: Any,
        *,
        agent: AgentSpec | str,
        conversation: ConversationHandle,
        prompt: str | Path,
        output_model: type[BaseModel],
        tools: Sequence[ToolSpec | str] = (),
        tool_budget: int | str | None = None,
        reasoning_effort: str | None = None,
        static_first: bool = False,
        shared_fields: Sequence[str] = (),
        context_fields: Sequence[str] = (),
        needs_history: bool = False,
        attention_budget_tokens: int | None = None,
        image: Any | None = None,
        recovery: str | None = "typed-turn-recovery",
        rules: Callable[..., list[Any]] | Sequence[Callable[..., list[Any]]] | None = None,
        fix_rounds: int = 0,
        fix_prompt: str | Path | None = None,
        fix_output: type[BaseModel] | None = None,
        apply_fix: Callable[..., Any] | None = None,
        fix_tool_budget: int | str | None = None,
        fix_extra_calls: int = 0,
        keep_draft: bool = True,
        free_rejections: int = 0,
        step_key: str | None = None,
    ) -> Any:
        skey = step_key or self.step_key(task_id)
        done, cached = self._driver.state.completed_value(skey)
        if done:
            if rules is not None and isinstance(cached, dict) and "__checked__" in cached:
                return CheckedOutcome(
                    value=_hydrate(cached["value"], output_model),
                    draft=_hydrate(cached.get("draft"), output_model) if cached.get("draft") is not None else None,
                    fix_error=cached.get("fix_error"),
                )
            return _hydrate(cached, output_model)

        pack = self._driver.pack
        prompt_path = pack.root_dir / prompt if isinstance(prompt, str) else prompt
        prompt_text = _read_md(prompt_path)
        tool_ids = [t.id if isinstance(t, ToolSpec) else t for t in tools]
        completion: dict[str, Any] = {}
        if reasoning_effort is not None:
            completion["reasoning_effort"] = reasoning_effort

        agent_def = agent.definition(pack) if isinstance(agent, AgentSpec) else self._driver.registry.require(DefinitionKind.AGENT, agent)
        task = TaskDefinition(
            id=task_id, version="1.0.0", description=task_id,
            agent=agent_def.id,
            objective=prompt_text,
            input_contract=f"{task_id}.input",
            output_contract=f"{task_id}.output",
            tools=tool_ids, tool_budget=tool_budget,
            attention_budget_tokens=attention_budget_tokens, image=image,
            completion=completion,
            shared_fields=list(shared_fields),
            context_fields=list(context_fields),
            needs_history=needs_history,
            static_first=static_first,
            recovery=recovery,
            free_rejections=free_rejections,
        )

        self._driver.register_task_and_contract(task, output_model)

        recovery_def: RecoveryPolicyDefinition | None = None
        if recovery:
            found = self._driver.registry.get(DefinitionKind.RECOVERY, recovery)
            recovery_def = found if isinstance(found, RecoveryPolicyDefinition) else None

        self._driver.apply(StepStarted(step_key=skey, step_kind="ask", name=task_id))

        failure_meta = {}

        async def _invoke(t: TaskDefinition, inv_payload: Any = payload) -> Any:
            inv_payload = _to_json(inv_payload)
            with tool_scope(self.scope):
                if recovery_def is not None:
                    outcome = await self._driver.invoker.invoke_with_recovery(
                        agent_def, t, inv_payload, conversation.record,
                        task_id=t.id, recovery_policy=recovery_def,
                    )
                else:
                    outcome = await self._driver.invoker.invoke(
                        agent_def, t, inv_payload, conversation.record, task_id=t.id,
                    )
            if outcome.status != "ok":
                if outcome.failure is not None:
                    failure_meta["failure"] = outcome.failure
                raise RuntimeError(outcome.error or f"agent task {t.id} failed with status {outcome.status}")
            return outcome.result

        try:
            raw_val = await _invoke(task)
        except Exception as exc:
            self._driver.apply(StepFailed(step_key=skey, step_kind="ask", name=task_id, error=str(exc), meta=failure_meta))
            raise

        val = _hydrate(raw_val, output_model)

        if rules is not None:
            rules_list: list[Callable[..., Any]] = list(rules) if isinstance(rules, Sequence) and not callable(rules) else [rules]  # type: ignore[arg-type]
            initial_draft = val
            had_fix = False

            def _eval_rules(v: Any) -> list[Problem]:
                previous = self.conversation_id
                self.conversation_id = conversation.conversation_id
                try:
                    return _collect(v)
                finally:
                    self.conversation_id = previous

            def _collect(v: Any) -> list[Problem]:
                all_problems: list[Problem] = []
                for rule in rules_list:
                    n_params = len(inspect.signature(rule).parameters)
                    if n_params >= 3:
                        raw = rule(v, payload, self)
                    elif n_params == 2:
                        raw = rule(v, payload)
                    else:
                        raw = rule(v)
                    for item in raw or []:
                        if isinstance(item, Problem):
                            all_problems.append(item)
                        elif isinstance(item, str):
                            rule_id = getattr(rule, "id", getattr(rule, "__name__", "rule"))
                            severity = getattr(rule, "severity", "hard")
                            all_problems.append(Problem(rule=rule_id, message=item, severity=severity))
                return all_problems

            problems = _eval_rules(val)
            fix_err: str | None = None

            for _r in range(fix_rounds):
                hard = [p for p in problems if p.severity == "hard"]
                if not hard:
                    break
                if fix_prompt is None:
                    fix_err = "; ".join(p.message for p in hard)
                    break
                fp = pack.root_dir / fix_prompt if isinstance(fix_prompt, str) else fix_prompt
                fix_text = _read_md(fp)
                fix_tid = f"{task_id}--fix" if _r == 0 else f"{task_id}--fix-{_r + 1}"
                fix_out = fix_output or output_model
                fix_task = TaskDefinition(
                    id=fix_tid, version="1.0.0", description=fix_tid,
                    agent=agent_def.id,
                    objective=fix_text,
                    input_contract=f"{fix_tid}.input",
                    output_contract=f"{fix_tid}.output",
                    tools=tool_ids,
                    needs_history=True,
                    tool_budget=fix_tool_budget if fix_tool_budget is not None else tool_budget,
                    completion=completion,
                    free_rejections=free_rejections,
                )
                soft = [p for p in problems if p.severity == "soft"]
                seen_rules = {p.rule for p in problems}
                fix_payload = {
                    "key": f"fix-{_r + 1}",
                    "problems": [p.model_dump() for p in hard],
                    "soft": [p.model_dump() for p in soft],
                    "rules": [
                        {"id": getattr(r, "id", getattr(r, "__name__", "rule")), "text": getattr(r, "text", "")}
                        for r in rules_list
                        if getattr(r, "id", getattr(r, "__name__", "rule")) in seen_rules
                    ],
                    "draft": _to_json(val),
                }
                # A payload-defined allowance carries its unused calls into the correction.
                if tool_ids and isinstance(tool_budget, str) and isinstance(fix_task.tool_budget, str):
                    limit = _to_json(payload).get(tool_budget)
                    used = sum(
                        entry.state in {"ok", "failed"} or (entry.state == "rejected" and not entry.free)
                        for entry in self.journal(conversation.conversation_id)
                        if entry.conversation_id == conversation.conversation_id
                    )
                    if limit is not None:
                        fix_payload[fix_task.tool_budget] = max(0, limit + fix_extra_calls * (_r + 1) - used)
                self._driver.register_task_and_contract(fix_task, fix_out)
                prev_val = val
                old_hard_count = len(hard)
                try:
                    fix_raw = await _invoke(fix_task, fix_payload)
                except Exception as exc:
                    fix_err = str(exc)
                    break
                fix_val = _hydrate(fix_raw, fix_out)
                if apply_fix is not None:
                    fix_params = len(inspect.signature(apply_fix).parameters)
                    fix_val = apply_fix(val, fix_val) if fix_params >= 2 else apply_fix(fix_val)
                new_problems = _eval_rules(fix_val)
                new_hard_count = len([p for p in new_problems if p.severity == "hard"])
                had_fix = True
                if keep_draft and new_hard_count >= old_hard_count:
                    val = prev_val
                else:
                    val = fix_val
                    problems = new_problems

            if fix_err is None:
                remaining = [p for p in problems if p.severity == "hard"]
                if remaining:
                    fix_err = "; ".join(p.message for p in remaining)

            draft = initial_draft if had_fix else None
            stored = {"__checked__": True, "value": _to_json(val), "draft": _to_json(draft) if draft is not None else None, "fix_error": fix_err}
            self._driver.apply(StepCompleted(step_key=skey, step_kind="ask", name=task_id, value=stored))
            return CheckedOutcome(value=val, draft=draft, fix_error=fix_err)

        self._driver.apply(StepCompleted(step_key=skey, step_kind="ask", name=task_id, value=_to_json(val)))
        return val

    async def map(
        self,
        name: str,
        items: Sequence[Any],
        fn: Callable[..., Awaitable[Any]],
        *,
        key: str | Callable[[Any], str] = "key",
        concurrency: int = 16,
        lead_seconds: float = 0,
        on_error: Literal["legacy", "strict", "fail"] | None = None,
        fork_from: ConversationHandle | None = None,
        fork_key: str | None = None,
    ) -> MapOutcome:
        sem = asyncio.Semaphore(max(1, concurrency))
        results: dict[str, Any] = {}
        errors: dict[str, str] = {}
        effective_on_error = on_error or self._driver.pack.map_failures
        fail_fast = effective_on_error in ("strict", "fail")

        def _item_key(item: Any, idx: int) -> str:
            if callable(key):
                return str(key(item))
            if isinstance(item, dict):
                return str(item.get(key, idx))
            return str(getattr(item, key, idx))

        lead_ready = asyncio.Event()

        async def run_item(item: Any, item_key: str, idx: int) -> None:
            sub_ctx = self.child(f"{name}:{item_key}")
            done, cached = self._driver.state.completed_value(sub_ctx.scope)
            if done:
                results[item_key] = cached
                if idx == 0:
                    lead_ready.set()
                return
            if lead_seconds > 0 and idx:
                try:
                    await asyncio.wait_for(lead_ready.wait(), timeout=lead_seconds)
                except TimeoutError:
                    pass
            async with sem:
                if fail_fast and errors:
                    return
                if fork_from is not None:
                    fork_handle = self.fork(fork_from, key=fork_key or name, item_key=item_key)
                    sub_ctx.fork_conversation = fork_handle
                try:
                    if lead_seconds > 0 and idx == 0:
                        loop = asyncio.get_running_loop()

                        def responded() -> None:
                            loop.call_later(LEAD_CACHE_SETTLE_SECONDS, lead_ready.set)

                        try:
                            with watching_first_response(responded):
                                result = await fn(item, sub_ctx)
                        finally:
                            lead_ready.set()
                    else:
                        result = await fn(item, sub_ctx)
                    self._driver.apply(StepCompleted(
                        step_key=sub_ctx.scope, step_kind="map", name=name, value=_to_json(result),
                    ))
                    results[item_key] = result
                    self._driver.emit_raw("map.item.completed", f"{name}:{item_key}", {"key": item_key})
                except Exception as exc:
                    errors[item_key] = str(exc)
                    self._driver.emit_raw("map.item.failed", f"{name}:{item_key}", {"key": item_key, "error": str(exc)})
                    if fail_fast:
                        raise

        tasks = [
            asyncio.create_task(run_item(item, _item_key(item, idx), idx))
            for idx, item in enumerate(items)
        ]
        try:
            await asyncio.gather(*tasks)
        except BaseException:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            raise
        return MapOutcome(results=results, errors=errors)

    async def parallel(self, **coros: Awaitable[Any]) -> SimpleNamespace:
        keys = list(coros.keys())
        values = await asyncio.gather(*coros.values())
        return SimpleNamespace(**dict(zip(keys, values)))

    async def wait_input(
        self,
        key: str,
        *,
        prompt: str,
        contract: str | None = None,
        schema: dict[str, Any] | None = None,
    ) -> Any:
        skey = self.step_key(key)
        done, cached = self._driver.state.completed_value(skey)
        if done:
            return cached
        provided = self._driver.state.provided_inputs
        if skey in provided:
            return provided[skey]
        waiting = WaitingInputRecord(
            input_id=skey, step_key=skey, prompt=prompt,
            contract=contract, schema_json=schema or {},
        )
        self._driver.apply(InputRequested(waiting=waiting))
        raise _SuspendForInput(waiting)

    def publish(self, name: str, value: Any, *, contract: str = "") -> None:
        self._driver.apply(OutputPublished(
            output=PublishedOutput(name=name, contract=contract, value=_to_json(value)),
        ))
