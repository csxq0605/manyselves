"""File-backed binding for durable workflows."""
from __future__ import annotations

import asyncio
import inspect
import json
import os
import shutil
import time
from collections.abc import Awaitable, Callable, Mapping, Sequence
from contextlib import nullcontext
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import UUID

from pydantic import BaseModel

from manyselves.kernel import durable as kernel
from manyselves.kernel.contracts import ContractValidationError, JsonSchemaContractAdapter
from manyselves.kernel.contracts.adapters import PydanticJsonContractAdapter
from manyselves.kernel.definitions import ContractDefinition, DefinitionKind, TaskDefinition

from . import durable
from .agent_execution import AgentExecutionService
from .capability_binding import (
    CapabilityRunInputError,
    CapabilityRunNotFoundError,
    CapabilityRunStateError,
)
from .contract_factory import build_contract_adapter
from .definition_agent import DefinitionAgentInvoker
from .retrievals import RetrievalLog
from .run_lifecycle import DetachedRunTaskOwner
from .run_store import ENTRIES_FILE, STORE_DIR
from .tool_adapter import CapabilityToolAdapterFactory
from .tool_journal import ToolJournal, current_tool_call
from .tools.result_memory import RunToolResultIndex
from .usage_ledger import UsageLedger


def _write_atomically(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(text, encoding="utf-8")
    os.replace(temporary, path)


class FileDurableStateStore:
    def __init__(self, workspace: Path) -> None:
        self.workspace = workspace.resolve()
        self._started_callbacks: dict[str, Callable[[kernel.RunState], None]] = {}

    def run_dir(self, run_id: str) -> Path:
        if not run_id or run_id == ".." or Path(run_id).name != run_id:
            raise CapabilityRunNotFoundError(run_id)
        return self.workspace / "Work" / "runs" / run_id

    def events_path(self, run_id: str) -> Path:
        return self.run_dir(run_id) / "workflow-events.jsonl"

    def register_started(self, run_id: str, callback: Callable[[kernel.RunState], None]) -> None:
        self._started_callbacks[run_id] = callback

    def unregister_started(self, run_id: str) -> None:
        self._started_callbacks.pop(run_id, None)

    def save(self, state: kernel.RunState) -> None:
        payload = state.to_runtime_dict()
        payload.update(durable=True, published={k: v.model_dump(mode="json") for k, v in state.published.items()})
        text = json.dumps(payload, ensure_ascii=False)
        for attempt in range(4):
            try:
                _write_atomically(self.run_dir(state.run_id) / "runtime-state.json", text)
                break
            except PermissionError as exc:
                if getattr(exc, "winerror", None) not in (5, 32) or attempt == 3:
                    raise
                time.sleep(0.01 * (attempt + 1))
        callback = self._started_callbacks.pop(state.run_id, None)
        if callback:
            callback(state)

    def read_payload(self, run_id: str) -> dict[str, Any]:
        return json.loads((self.run_dir(run_id) / "runtime-state.json").read_text(encoding="utf-8"))

    def load(self, run_id: str) -> kernel.RunState:
        payload = self.read_payload(run_id)
        if "actions" in payload and "steps" not in payload:
            raise CapabilityRunStateError("Legacy runs are read-only")
        if not payload.get("published"):
            payload["published"] = {k: dict(name=k, contract="", value=v) for k, v in payload.get("published_results", {}).items()}
        payload.setdefault("error_step", payload.get("error_action_id"))
        return kernel.RunState.model_validate({k: payload[k] for k in kernel.RunState.model_fields if k in payload})

    def exists(self, run_id: str) -> bool:
        return (self.run_dir(run_id) / "runtime-state.json").is_file()

    def append_event(self, run_id: str, workflow_id: str, kind: str, *, action_id=None, error=None, data=None) -> None:
        event = dict(ts=datetime.now(UTC).isoformat(), kind=kind, run_id=run_id, workflow_id=workflow_id,
                     action_id=action_id, error=error, data=dict(data or {}))
        path = self.events_path(run_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(event, ensure_ascii=False) + "\n")

    def apply(self, state: kernel.RunState, event: kernel.RunEvent) -> kernel.RunState:
        updated, effects = kernel.reduce_run_event(state, event)
        for effect in effects:
            if isinstance(effect, kernel.PersistState):
                self.save(effect.state)
            elif isinstance(effect, kernel.EmitEvent):
                self.append_event(state.run_id, state.workflow_id, effect.kind, action_id=effect.action_id,
                                  error=effect.error, data=effect.data)
        return updated


class _RunDriver:
    def __init__(self, binding: DurableCapabilityBinding, state: kernel.RunState) -> None:
        self.binding = binding
        self.pack = binding.pack
        self.workspace = binding.workspace
        self.services = binding.services
        self.store = binding.state_store
        self.state = state
        self.run_id = state.run_id
        self.run_dir = self.store.run_dir(self.run_id)
        _, self.registry = self.pack.load()
        self.contracts = {c.id: build_contract_adapter(c) for c in self.registry.all(DefinitionKind.CONTRACT)}
        self.invoker: DefinitionAgentInvoker | None = None
        self.tool_factory: CapabilityToolAdapterFactory

    def apply(self, event: kernel.RunEvent) -> kernel.RunState:
        self.state = self.store.apply(self.state, event)
        return self.state

    def emit_raw(self, kind: str, action_id: str | None = None, data: Mapping[str, Any] | None = None) -> None:
        self.store.append_event(self.run_id, self.state.workflow_id, kind, action_id=action_id, data=data)

    def _ensure_contract(self, cid: str, schema: dict[str, Any] | None = None, *, model: type[BaseModel] | None = None) -> None:
        if cid not in self.contracts:
            raw_schema = model.model_json_schema() if model is not None else (schema or {})
            contract = ContractDefinition(id=cid, version='1.0.0', description=cid, adapter='json_schema', schema=raw_schema)
            self.registry.register(contract)
            self.contracts[cid] = PydanticJsonContractAdapter(model) if model is not None else build_contract_adapter(contract)

    def register_task_and_contract(self, task: TaskDefinition, output_model: type[BaseModel]) -> None:
        self._ensure_contract(task.input_contract)
        self._ensure_contract(task.output_contract, model=output_model)
        if self.registry.get(DefinitionKind.TASK, task.id) is None:
            self.registry.register(task)
        if self.invoker is None:
            if self.services is None:
                raise CapabilityRunStateError(f"{self.pack.id} needs model services to run its Agents")
            builder = self.binding._loop_builder
            self.invoker = DefinitionAgentInvoker(
                self.services, workflow_id=f"{self.pack.id}:{self.run_id}", run_id=self.run_id,
                definitions=self.registry, contracts=self.contracts, tool_factory=self.tool_factory.build,
                execution=self.binding.execution, version=self.state.version,
                retrievals=RetrievalLog(self.store, run_id=self.run_id, workflow_id=self.state.workflow_id, version=self.state.version),
                journal=ToolJournal(self.run_dir, self.run_id) if self.pack.journal_tools else None,
                **({"loop_builder": builder} if builder is not None else {}),
            )


class DurableCapabilityBinding:
    def __init__(self, pack: durable.DurablePack, *, workspace: Path, services: Any,
                 loop_builder: Any = None, execution: AgentExecutionService | None = None) -> None:
        self.pack = pack
        self.capability_id = pack.id
        self._flow_map = pack.flow_map()
        self.entrypoints = tuple(self._flow_map)
        self.workspace = Path(workspace).resolve()
        self.services = services
        self._loop_builder = loop_builder
        self._output_files = dict(pack.output_files or {})
        self._kept_on_rerun = {"agent-memo", "versions", "start-input.json", STORE_DIR,
                               *pack.kept_on_rerun, *pack.frozen_inputs}
        self.state_store = FileDurableStateStore(self.workspace)
        self._detached = DetachedRunTaskOwner()
        self._settled_listeners: list[tuple[Callable[[str], Any], bool]] = []
        self.execution = execution or (AgentExecutionService(services.bus) if services is not None else None)

    @property
    def active(self) -> bool:
        return self._detached.active

    def add_settled_listener(self, listener: Callable[[str], Any], *, every_run: bool = False) -> None:
        self._settled_listeners.append((listener, every_run))

    async def _settled(self, run_id: str, workflow_id: str) -> None:
        for listener, every_run in tuple(self._settled_listeners):
            if not every_run and workflow_id in self.pack.unreported:
                continue
            try:
                result = listener(run_id)
                if inspect.isawaitable(result):
                    await result
            except Exception:
                continue

    def run_id_for(self, command_id: UUID, workflow_id: str) -> str:
        return f"{workflow_id}-{command_id.hex}"

    def _load_state(self, run_id: str) -> kernel.RunState:
        try:
            state = self.state_store.load(run_id)
            if state.workflow_id not in self._flow_map:
                raise CapabilityRunNotFoundError(run_id)
            return state
        except FileNotFoundError as exc:
            raise CapabilityRunNotFoundError(run_id) from exc

    async def start(self, command_id: UUID, workflow_id: str, values: Any) -> dict[str, Any]:
        if workflow_id not in self._flow_map:
            raise ValueError(f"workflow is not runnable: {workflow_id}")
        run_id = self.run_id_for(command_id, workflow_id)
        if self.state_store.exists(run_id):
            return {"run_id": run_id, "task_id": None}
        try:
            model = self._flow_map[workflow_id].input_model
            initial = model.model_validate(values) if model else values
            if self.pack.start:
                run_dir = self.state_store.run_dir(run_id)
                ctx = durable.StartContext(self.workspace, run_id, workflow_id, again=False,
                                           run_dir=run_dir, run_status_fn=lambda rid: self.state_store.load(rid).status.value if self.state_store.exists(rid) else None)
                prepared = self.pack.start(ctx, initial)
                if ctx.used_runs:
                    sources = {rid: self.state_store.load(rid).version for rid in ctx.used_runs if self.state_store.exists(rid)}
                    _write_atomically(run_dir / "sources.json", json.dumps(sources))
                if prepared is not None:
                    initial = prepared
        except ValueError as exc:
            raise CapabilityRunInputError(str(exc)) from exc
        initial_json = durable._to_json(initial)
        if not isinstance(initial_json, dict):
            initial_json = {"value": initial_json}
        _write_atomically(self.state_store.run_dir(run_id) / "start-input.json", json.dumps(initial_json, ensure_ascii=False))
        state = kernel.RunState.initial(run_id, workflow_id, initial_json, version=1)
        return await self._execute(run_id, self.state_store.apply(state, kernel.RunStarted(input_values=initial_json)))

    async def _detach(self, run_id: str, operation: Callable[[], Awaitable[dict[str, Any]]]) -> dict[str, Any]:
        if self._detached.is_active(run_id):
            return {"run_id": run_id, "task_id": None}
        return await self._detached.accept_after_persisted_state(
            run_id=run_id, state_store=self.state_store, operation=operation(),
        )

    async def start_detached(self, command_id: UUID, workflow_id: str, values: Any) -> dict[str, Any]:
        return await self._detach(self.run_id_for(command_id, workflow_id), lambda: self.start(command_id, workflow_id, values))

    async def provide_input(self, command_id: UUID, run_id: str, *, input_id: str | None, values: Any) -> dict[str, Any]:
        if input_id is None:
            raise CapabilityRunInputError(f"{self.capability_id} has no unnamed input")
        state = self._load_state(run_id)
        if state.status is not kernel.RunStatus.WAITING_INPUT or state.waiting_input is None:
            raise CapabilityRunStateError(f"run {run_id} is not waiting for input")
        if state.waiting_input.input_id != input_id:
            raise CapabilityRunInputError(f"unexpected input_id: {input_id}")
        if state.waiting_input.schema_json:
            try:
                values = JsonSchemaContractAdapter(state.waiting_input.schema_json).validate(values)
            except ContractValidationError as exc:
                raise CapabilityRunInputError(str(exc)) from exc
        event = kernel.InputProvided(input_id=input_id, step_key=state.waiting_input.step_key, value=durable._to_json(values))
        return await self._detach(run_id, lambda: self._execute(run_id, state, event))

    async def resume(self, command_id: UUID, run_id: str) -> dict[str, Any]:
        state = self._load_state(run_id)
        if state.status is kernel.RunStatus.WAITING_INPUT:
            raise CapabilityRunStateError("run is waiting for input; resume it through the input endpoint")
        if state.status is kernel.RunStatus.COMPLETED:
            return {"run_id": run_id, "task_id": None}
        state = state.model_copy(update={"status": kernel.RunStatus.RUNNING, "error": None, "error_step": None})
        return await self._detach(run_id, lambda: self._execute(run_id, state, resume=True))

    async def rerun(self, command_id: UUID, run_id: str, values: Any = None, *,
                    reason: str = "rerun", fresh: Sequence[str] | str = ()) -> dict[str, Any]:
        state = self._load_state(run_id)
        if self._detached.is_active(run_id):
            raise CapabilityRunStateError(f"run {run_id} is currently active")
        if values is not None and self.pack.rerun is None:
            raise CapabilityRunInputError(f"{self.capability_id} does not accept rerun values")

        run_dir = self.state_store.run_dir(run_id)
        start = run_dir / "start-input.json"
        previous = json.loads(start.read_text(encoding="utf-8")) if start.is_file() else state.input_values
        archive_dir = run_dir / "versions" / f"v{state.version}"
        archive_dir.mkdir(parents=True)
        moved = []
        try:
            paths = [p for p in run_dir.iterdir() if p.name not in self._kept_on_rerun]
            entries = run_dir / STORE_DIR / ENTRIES_FILE
            if entries.is_file():
                (archive_dir / STORE_DIR).mkdir()
                paths.append(entries)
            for path in paths:
                moved.append((path.rename(archive_dir / path.relative_to(run_dir)), path))
            if start.is_file():
                shutil.copy2(start, archive_dir / start.name)
            (archive_dir / "version.json").write_text(json.dumps({"version": state.version, "reason": reason}, ensure_ascii=False), encoding="utf-8")
            initial = previous
            if self.pack.rerun:
                ctx = durable.RerunContext(workspace=self.workspace, run_id=run_id, entry=state.workflow_id,
                                   previous=previous, archive=archive_dir)
                prepared = self.pack.rerun(ctx, values)
                if prepared is not None or values is not None:
                    initial = values if prepared is None else prepared
            elif self.pack.start:
                model = self._flow_map[state.workflow_id].input_model
                initial = model.model_validate(previous) if model else previous
                if self.pack.start:
                    run_ctx = durable.StartContext(self.workspace, run_id, state.workflow_id, again=True,
                                                   run_dir=run_dir, run_status_fn=lambda rid: self.state_store.load(rid).status.value if self.state_store.exists(rid) else None)
                    prepared = self.pack.start(run_ctx, initial)
                    if run_ctx.used_runs:
                        sources = {rid: self.state_store.load(rid).version for rid in run_ctx.used_runs if self.state_store.exists(rid)}
                        _write_atomically(run_dir / "sources.json", json.dumps(sources))
                    if prepared is not None:
                        initial = prepared
            initial_json = durable._to_json(initial)
            if not isinstance(initial_json, dict):
                initial_json = {"value": initial_json}
            _write_atomically(run_dir / "start-input.json", json.dumps(initial_json, ensure_ascii=False))
            updated = kernel.RunState.initial(run_id, state.workflow_id, initial_json, version=state.version + 1)
            updated = self.state_store.apply(updated, kernel.RunStarted(input_values=initial_json))
        except Exception as exc:
            for source, target in reversed(moved):
                if target.is_dir():
                    shutil.rmtree(target)
                source.replace(target)
            archived = archive_dir / start.name
            if archived.is_file() and (not start.is_file() or archived.read_bytes() != start.read_bytes()):
                archived.replace(start)
            shutil.rmtree(archive_dir)
            if isinstance(exc, ValueError):
                raise CapabilityRunInputError(str(exc)) from exc
            raise
        return await self._detach(run_id, lambda: self._execute(run_id, updated, resume=True))

    def versions(self, run_id: str) -> list[dict[str, Any]]:
        root = self.state_store.run_dir(run_id) / "versions"
        versions = [{"dir": str(p.parent), **json.loads(p.read_text(encoding="utf-8"))}
                    for p in root.glob("v*/version.json")]
        return sorted(versions, key=lambda row: int(row["version"]))

    def current_version(self, run_id: str) -> int:
        return self._load_state(run_id).version

    def cancel(self, run_id: str) -> Awaitable[Any] | None:
        self._load_state(run_id)
        return self._detached.cancel(run_id)

    def get_run(self, run_id: str) -> dict[str, Any]:
        try:
            state = self.state_store.read_payload(run_id)
        except FileNotFoundError as exc:
            raise CapabilityRunNotFoundError(run_id) from exc
        if state.get("workflow_id") not in self._flow_map:
            raise CapabilityRunNotFoundError(run_id)
        waiting = state.get("waiting_input")
        state.pop("published", None)
        state.pop("durable", None)
        return {
            "run": {"run_id": run_id, "capability_id": self.capability_id, "workflow_id": state["workflow_id"],
                    "status": state["status"], "active": self._detached.is_active(run_id), "task_id": None},
            "state": state,
            "waiting_input": [waiting] if waiting else [],
        }

    def get_outputs(self, run_id: str) -> dict[str, Any]:
        state = self._load_state(run_id)
        outputs = []
        named = self._output_files.get(state.workflow_id)
        for output_id, published in state.published.items():
            value = published.value
            outputs.append({"id": output_id, "kind": "value", "value": value})
            if isinstance(value, Mapping):
                if named and value.get(named):
                    target = self.workspace / str(value[named])
                    exists = target.is_file()
                    outputs.append({"id": str(value[named]), "kind": "artifact", "path": str(value[named]), "exists": exists, "size": target.stat().st_size if exists else 0})
                for artifact in value.get("output_artifacts") or ():
                    if isinstance(artifact, Mapping) and artifact.get("path"):
                        target = self.workspace / str(artifact["path"])
                        exists = target.is_file()
                        outputs.append({"id": str(artifact["path"]), "kind": "artifact", "path": str(artifact["path"]), "exists": exists, "size": target.stat().st_size if exists else 0})
        return {"run_id": run_id, "outputs": outputs}

    def get_cost(self, run_id: str) -> dict[str, Any]:
        self._load_state(run_id)
        return {"run_id": run_id, "usage": UsageLedger(self.workspace, run_id).summarize(group_by="stage")}

    async def close(self) -> None:
        await self._detached.close()

    async def _execute(self, run_id: str, state: kernel.RunState, event: kernel.RunEvent | None = None, *, resume: bool = False) -> dict[str, Any]:
        if resume:
            self.state_store.save(state)
        elif event is not None:
            state = self.state_store.apply(state, event)
        driver = _RunDriver(self, state)
        run_dir = driver.run_dir

        def _make_tool_fn(tool: durable.ToolSpec) -> Callable[[Any], Awaitable[Any]]:
            needs_ctx = "ctx" in inspect.signature(tool.fn).parameters

            async def invoke(value: Any) -> Any:
                call_ctx = current_tool_call()
                ctx = durable.ToolContext(
                    workspace=self.workspace, run_dir=run_dir, run_id=run_id,
                    scope=getattr(call_ctx, "scope", ""), conversation_id=getattr(call_ctx, "conversation_id", ""),
                    receipt=getattr(call_ctx, "receipt", ""), budget=getattr(call_ctx, "budget", None),
                    _call=call_ctx, _store_map=driver.state.store,
                    knowledge_root=getattr(driver.services, "global_knowledge_root", None),
                )
                argument = tool.input_model.model_validate(value) if tool.input_model else value
                result = tool.fn(argument, ctx=ctx) if needs_ctx else tool.fn(argument)
                return durable._to_json(await result if inspect.isawaitable(result) else result)

            return invoke

        try:
            driver.tool_factory = CapabilityToolAdapterFactory(
                self.capability_id, {t.id: _make_tool_fn(t) for t in self.pack.tools},
                driver.contracts, RunToolResultIndex(self.workspace, run_id),
            )
            scope = self.pack.run_context
            if scope and list(inspect.signature(scope).parameters) == ["workspace"]:
                scope = scope(self.workspace)
            flow = self._flow_map[state.workflow_id]
            with scope(run_id) if scope else nullcontext():
                data = flow.input_model.model_validate(state.input_values) if flow.input_model else state.input_values
                result = await flow.fn(data, durable.RunContext(driver))
            driver.apply(kernel.RunCompleted(result=durable._to_json(result)))
        except durable._SuspendForInput:
            pass
        except asyncio.CancelledError:
            driver.apply(kernel.RunCancelled())
            raise
        except Exception as exc:
            driver.apply(kernel.RunFailed(error=str(exc), error_step=driver.state.current_step))
            raise
        finally:
            if driver.invoker is not None:
                await driver.invoker.close()
            await self._settled(run_id, state.workflow_id)
        return {"run_id": run_id, "task_id": None}
