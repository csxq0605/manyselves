import json
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from pathlib import Path
from typing import Any
from uuid import UUID

from manyselves.capabilities import load_installed_capability_catalog
from manyselves.core.mimo_pricing import calculate_mimo_run_cost, format_mimo_cost
from manyselves.kernel.definitions import (
    CapabilityCatalog,
    CapabilityCatalogError,
    ContractDefinition,
    DefinitionKind,
    LoadedCapability,
    WorkflowDefinition,
)
from manyselves.runtime.agent_memo import FileAgentTurnMemo
from manyselves.runtime.capability_binding import (
    CapabilityRunNotFoundError,
    RuntimeBindingCatalog,
    load_runtime_bindings,
)
from manyselves.runtime.contract_factory import build_contract_adapter
from manyselves.runtime.run_failure import RunFailure, describe_failure

from .run_progress import RunProgressReader
from .run_supervisor import RunSupervisor

Admission = Callable[..., AbstractAsyncContextManager[None]]


class WorkflowProjectionNotFoundError(LookupError):
    """Raised when a requested Capability, Workflow, or Run is unavailable."""


class WorkflowNotRunnableError(ValueError):
    """Raised when an indexed subworkflow is not a public run entry point."""


class WorkflowInputError(ValueError):
    """Raised when a Capability adapter cannot interpret supplied run input."""


_RUN_STATE_FIELDS = ("run_id", "workflow_id", "status", "error_action_id", "next_action_index", "next_action_id", "control_steps", "activity", "stage", "phase")
_RUN_STATE_ERROR_FIELDS = ("error", "error_message", "message")


def _bounded_run_state(state: Any) -> dict[str, Any]:

    if not isinstance(state, Mapping):
        return {}
    projected: dict[str, Any] = {}
    for key in _RUN_STATE_FIELDS:
        value = state.get(key)
        if isinstance(value, (str, int, float, bool)) or value is None:
            if value is not None:
                projected[key] = value
    for key in _RUN_STATE_ERROR_FIELDS:
        value = state.get(key)
        if isinstance(value, str) and value:
            projected[key] = value
    failure = describe_failure(state)
    if failure:
        projected.setdefault("error", failure.error)
        if failure.path:
            projected["error_action_id"] = failure.path[-1]
    return projected


class WorkflowProjectionFacade:
    def __init__(self, workspace: Path, runtime_services: Any, *, catalog: CapabilityCatalog | None = None, runtime_bindings: RuntimeBindingCatalog | None = None, supervise: bool = True, admission: Admission | None = None) -> None:
        self.workspace = Path(workspace)
        # Admits every Run start; the runtime facade's run admission in a server.
        self._admission = admission
        self.runtime_services = runtime_services
        self._catalog = catalog or load_installed_capability_catalog()
        self._runtime_bindings = runtime_bindings or load_runtime_bindings(self._catalog, workspace=self.workspace, services=runtime_services)
        self._progress = RunProgressReader(self.workspace)
        self.supervisor: RunSupervisor | None = None
        if supervise:
            self.supervisor = RunSupervisor(self, _main_notifier(runtime_services, self.admission))
            self._runtime_bindings.add_settled_listener(self.supervisor.on_settled)

    def list_capabilities(self) -> list[dict[str, Any]]:
        return [
            {"id": capability.id, "version": capability.version, "description": capability.description, "workflow_ids": sorted(definition.id for definition in registry.all(DefinitionKind.WORKFLOW))}
            for loaded in self._catalog.all()
            for capability, registry in [(loaded.definition, loaded.registry)]
        ]

    async def close(self) -> None:

        if self.supervisor is not None:
            await self.supervisor.close()
        await self._runtime_bindings.close()

    def list_workflows(self) -> list[dict[str, Any]]:
        return [
            {
                "id": definition.id,
                "capability_id": capability.id,
                "version": definition.version,
                "description": definition.description,
                "input_contract": definition.input_contract,
                "output_contract": definition.output_contract,
                "runnable": (definition.id in capability.entrypoints and self._runtime_bindings.has(capability.id)),
            }
            for loaded in self._catalog.all()
            for capability, registry in [(loaded.definition, loaded.registry)]
            for definition in sorted(registry.all(DefinitionKind.WORKFLOW), key=lambda item: item.id)
            if isinstance(definition, WorkflowDefinition)
        ]

    def get_input_schema(self, workflow_id: str) -> dict[str, Any]:
        loaded, workflow = self._find_workflow(workflow_id)
        registry = loaded.registry
        if workflow.input_contract is None:
            schema: dict[str, Any] = {}
            contract_id = None
        else:
            contract = registry.get(DefinitionKind.CONTRACT, workflow.input_contract)
            if not isinstance(contract, ContractDefinition):
                raise WorkflowProjectionNotFoundError(workflow.input_contract)
            contract_id = contract.id
            schema = build_contract_adapter(contract).json_schema()
        return {"workflow_id": workflow.id, "contract_id": contract_id, "schema": schema}

    input_schema = get_input_schema

    async def start(self, command_id: UUID, workflow_id: str, values: Any) -> dict[str, Any]:
        loaded, _workflow = self._find_workflow(workflow_id)
        capability = loaded.definition
        if workflow_id not in capability.entrypoints:
            raise WorkflowNotRunnableError(workflow_id)
        binding = self._runtime_bindings.require(capability.id)
        async with self.admission():
            accepted = await binding.start_detached(command_id, workflow_id, values)
        return self._accepted(accepted, capability.id, workflow_id)

    @property
    def active(self) -> bool:
        return self._runtime_bindings.active or (self.supervisor is not None and self.supervisor.has_pending)

    @asynccontextmanager
    async def admission(self, *, wait: bool = False) -> AsyncIterator[None]:
        if self._admission is None:
            yield
            return
        async with self._admission(wait=wait):
            yield

    async def provide_input(self, command_id: UUID, run_id: str, *, input_id: str | None, values: Any) -> dict[str, Any]:
        binding, projection = self._locate_run(run_id)
        async with self.admission():
            accepted = await binding.provide_input(command_id, run_id, input_id=input_id, values=values)
        current = projection["run"]
        return self._accepted(accepted, current["capability_id"], current["workflow_id"])

    async def resume(self, command_id: UUID, run_id: str, *, automatic: bool = False, recompute: bool = False) -> dict[str, Any]:

        async with self.admission(wait=automatic):
            memo = FileAgentTurnMemo(self.workspace, run_id)
            if recompute:
                self._locate_run(run_id)
                memo.set_current_model_only(True)
                try:
                    return await self.rerun(command_id, run_id)
                except BaseException:
                    memo.set_current_model_only(False)
                    raise
            binding, projection = self._locate_run(run_id)
            if not automatic:
                # The user chose to continue; an automatic resume keeps the
                # choice the user made last.
                memo.set_current_model_only(False)
            if not automatic and self.supervisor is not None:
                self.supervisor.reset(run_id)
            accepted = await binding.resume(command_id, run_id)
        current = projection["run"]
        return self._accepted(accepted, current["capability_id"], current["workflow_id"])

    async def rerun(self, command_id: UUID, run_id: str, values: Any = None) -> dict[str, Any]:

        binding, projection = self._locate_run(run_id)
        rerun = getattr(binding, "rerun", None)
        if not callable(rerun):
            raise WorkflowNotRunnableError(run_id)
        async with self.admission():
            if self.supervisor is not None:
                self.supervisor.reset(run_id)
            accepted = await rerun(command_id, run_id, values)
        current = projection["run"]
        return self._accepted(accepted, current["capability_id"], current["workflow_id"])

    def versions(self, run_id: str) -> list[dict[str, Any]]:
        binding, _projection = self._locate_run(run_id)
        versions = getattr(binding, "versions", None)
        return list(versions(run_id)) if callable(versions) else []

    def describe_failure(self, run_id: str) -> RunFailure | None:

        _, projection = self._locate_run(run_id)
        return describe_failure(state=projection["state"])

    def request_cancel(self, run_id: str) -> Awaitable[Any] | None:

        binding, _projection = self._locate_run(run_id)
        if self.supervisor is not None:
            # A stop also covers an automatic resume scheduled after a failure.
            self.supervisor.stopped(run_id)
        return binding.cancel(run_id)

    def get_run(self, run_id: str) -> dict[str, Any]:
        _binding, projection = self._locate_run(run_id)
        run = dict(projection["run"])
        state = _bounded_run_state(projection.get("state"))
        if run["status"] == "waiting_input":
            run["status"] = state["status"] = "waiting"
            projection = {**projection, "waiting_input": [
                {**item, "schema": item.get("schema_json", {}), "description": item.get("prompt")}
                for item in projection["waiting_input"]
            ]}
        return {**projection, "run": run, "state": state}

    def list_runs(self) -> list[dict[str, Any]]:

        paths = (self.workspace / "Work" / "runs").glob("*/runtime-state.json")
        ordered = sorted(paths, key=lambda path: (path.stat().st_mtime_ns, path.parent.name), reverse=True)
        projections: list[dict[str, Any]] = []
        for path in ordered:
            run_id = path.parent.name
            try:
                projections.append(self.get_run(run_id))
            except WorkflowProjectionNotFoundError:
                continue
        return projections

    def get_outputs(self, run_id: str) -> dict[str, Any]:
        binding, _projection = self._locate_run(run_id)
        return binding.get_outputs(run_id)

    def get_cost(self, run_id: str) -> dict[str, Any]:
        binding, _projection = self._locate_run(run_id)
        payload = binding.get_cost(run_id)
        # Provider pricing belongs to the application projection, not the
        # business-neutral usage ledger or a particular Capability's workflow.
        pricing = calculate_mimo_run_cost(self.workspace, run_id)
        if pricing is None:
            return payload
        usage = dict(payload.get("usage", {}))
        usage["pricing"] = pricing
        usage["pricing_summary"] = "按已配置版本估算，非实际账单。\n" + format_mimo_cost(pricing)
        usage["totals"] = {
            **usage.get("totals", {}),
            "pricing_status": "partial" if pricing["unpriced_attempts"] else "estimated",
            "pricing_table_version": pricing["pricing_version"],
            "pricing_currency": pricing["currency"],
            # Subscription allocation and API equivalent are separate in
            # pricing; neither is the customer's actual charge.
        }
        return {**payload, "usage": usage}

    def get_events(self, run_id: str) -> dict[str, Any]:

        self._locate_run(run_id)
        path = self.workspace / "Work" / "runs" / run_id / "workflow-events.jsonl"
        if not path.exists():
            return {"run_id": run_id, "events": []}
        events = []
        for line in path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            event = json.loads(line)
            if event.get("run_id") == run_id:
                events.append(event)
        return {"run_id": run_id, "events": events}

    def get_progress(self, run_id: str) -> dict[str, Any]:

        self._locate_run(run_id)
        try:
            return self._progress.read(run_id)
        except FileNotFoundError:
            run = self.get_run(run_id)["run"]
            return {"run_id": run_id, "workflow_id": str(run.get("workflow_id") or ""), "status": str(run.get("status") or ""), "root": None, "events": [], "spans": {}}

    def _find_workflow(self, workflow_id: str) -> tuple[LoadedCapability, WorkflowDefinition]:
        try:
            return self._catalog.require_workflow(workflow_id)
        except CapabilityCatalogError as exc:
            raise WorkflowProjectionNotFoundError(workflow_id) from exc

    def _locate_run(self, run_id: str):
        try:
            return self._runtime_bindings.locate_run(run_id)
        except CapabilityRunNotFoundError as exc:
            raise WorkflowProjectionNotFoundError(run_id) from exc

    def _accepted(self, payload: dict[str, Any], capability_id: str, workflow_id: str) -> dict[str, Any]:
        return {"status": "accepted", "run_id": payload["run_id"], "task_id": payload.get("task_id"), "capability_id": capability_id, "workflow_id": workflow_id}


def _main_notifier(runtime_services: Any, admission: Callable[..., Any]):

    bus = getattr(runtime_services, "bus", None)
    if bus is None:
        return None

    async def notify(text: str) -> None:
        from manyselves.interfaces.types import UserMessage

        async with admission(wait=True):
            await bus.publish(UserMessage(content=text, agent_type="main", source="system"))

    return notify
