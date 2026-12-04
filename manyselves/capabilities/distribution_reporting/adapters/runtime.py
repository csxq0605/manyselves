"""Application runtime binding owned by Distribution Reporting.

full-report runs on its own binding (the YAML of ``legacy.yaml``, with its
preparation's input and content snapshots and its section tree);
render-existing, extract-template-skills and triage-writing-lessons run on
the pack's (``pack.py``).  This router sends each entrypoint and each Run
to its binding.
"""

from __future__ import annotations

from collections.abc import Awaitable, Mapping
from functools import partial
from pathlib import Path
from typing import Any
from uuid import UUID

from manyselves.capabilities.distribution_reporting.runtime.content_snapshot import (
    snapshot_content,
)
from manyselves.capabilities.distribution_reporting.runtime.input_snapshot import (
    RunInputSnapshotStore,
)
from manyselves.capabilities.distribution_reporting.runtime.ledger_report import (
    build_ledger_report_binding,
)
from manyselves.runtime.agent_execution import AgentExecutionService
from manyselves.runtime.artifacts.content_store import ContentAddressedStore
from manyselves.runtime.capability_binding import (
    CapabilityRunNotFoundError,
    CapabilityRunStateError,
)
from manyselves.runtime.run_lifecycle import (
    DetachedRunTaskOwner,
    DetachedRuntime,
    StartAwareFileWorkflowStateStore,
)
from manyselves.runtime.services import RuntimeServicesView
from manyselves.runtime.state_store import FileWorkflowStateStore

from ..pack import PACK

# The pack's entrypoint whose settled Runs are not reported to the listeners (as before the pack).
_UNREPORTED = frozenset({"render-existing"})


class DistributionReportingRuntimeBinding:
    """Route public Reporting roots to their Capability-owned Generic Hosts."""

    capability_id = "distribution-reporting"

    def __init__(
        self,
        workspace: Path,
        services: RuntimeServicesView,
        *,
        loop_builder: Any | None = None,
    ) -> None:
        # ``loop_builder`` stands in for the model (a replay or a test).
        self.workspace = Path(workspace).resolve()
        self.services = services
        self._execution = AgentExecutionService(services.bus)
        self._detached_runs = DetachedRunTaskOwner()
        snapshot_store = RunInputSnapshotStore(self.workspace)
        content_store = ContentAddressedStore(self.workspace)
        ledger_report = build_ledger_report_binding(
            self.workspace,
            services,
            input_snapshot=snapshot_store.load,
            snapshot_content=partial(snapshot_content, self.workspace, content_store),
            loop_builder=loop_builder,
            execution=self._execution,
        )
        # The method curator's tasks call no Tool, so its turns have no Tool calls to journal.
        methods = PACK(
            workspace=self.workspace,
            services=services,
            loop_builder=loop_builder,
            execution=self._execution,
            journal_tools=False,
        )
        self._ledger_report = ledger_report
        self._methods = methods
        self._bindings = (ledger_report, methods)
        self._runtimes: dict[str, DetachedRuntime] = {
            "full-report": ledger_report,
            "extract-template-skills": methods,
            "triage-writing-lessons": methods,
            "render-existing": methods,
        }
        self._start_stores = {
            workflow_id: runtime.state_store for workflow_id, runtime in self._runtimes.items()
        }

    async def start(
        self,
        command_id: UUID,
        workflow_id: str,
        values: Any,
    ) -> dict[str, Any]:
        try:
            runtime = self._runtimes[workflow_id]
        except KeyError as exc:
            raise ValueError(f"workflow is not runnable: {workflow_id}") from exc
        return await runtime.start(command_id, workflow_id, values)

    async def start_detached(
        self,
        command_id: UUID,
        workflow_id: str,
        values: Any,
    ) -> dict[str, Any]:
        """Accept a Run after its Host has persisted the initial state."""

        try:
            runtime = self._runtimes[workflow_id]
        except KeyError as exc:
            raise ValueError(f"workflow is not runnable: {workflow_id}") from exc
        store = self._start_stores[workflow_id]
        run_id = runtime.run_id_for(command_id, workflow_id)
        return await self._detached_runs.accept_after_persisted_state(
            run_id=run_id,
            state_store=store,
            operation=runtime.start(command_id, workflow_id, values),
        )

    @property
    def active(self) -> bool:
        # A resume, input or rerun executes in the generic binding's own task.
        return self._detached_runs.active or any(
            bool(getattr(binding, "active", False)) for binding in self._bindings
        )

    async def provide_input(
        self,
        command_id: UUID,
        run_id: str,
        *,
        input_id: str | None,
        values: Any,
    ) -> dict[str, Any]:
        """Accept a continuation after the Host persists its next state."""

        runtime, store = self._runtime_and_store_for_run(run_id)
        return await self._detached_runs.accept_after_persisted_state(
            run_id=run_id,
            state_store=store,
            operation=runtime.provide_input(
                command_id,
                run_id,
                input_id=input_id,
                values=values,
            ),
        )

    async def resume(
        self,
        command_id: UUID,
        run_id: str,
    ) -> dict[str, Any]:
        """Resume a persisted Run after an in-process task disappeared."""

        if self._detached_runs.is_active(run_id):
            return {"run_id": run_id, "task_id": None}
        runtime, store = self._runtime_and_store_for_run(run_id)
        return await self._detached_runs.accept_after_persisted_state(
            run_id=run_id,
            state_store=store,
            operation=runtime.resume(command_id, run_id),
        )

    async def rerun(
        self,
        command_id: UUID,
        run_id: str,
        values: Any = None,
        **options: Any,
    ) -> dict[str, Any]:
        """Run a report again in place as its next version (same run id).

        ``options`` (``reason``, ``fresh``) go to the Run's own binding.
        """

        runtime, _store = self._runtime_and_store_for_run(run_id)
        # A start or resume accepted here executes in this binding's own task,
        # which the Capability binding's own check does not see.
        if self._detached_runs.is_active(run_id):
            raise CapabilityRunStateError("run is still executing")
        rerun = getattr(runtime, "rerun", None)
        if not callable(rerun):
            raise ValueError(f"run {run_id} cannot be run again in place")
        return await rerun(command_id, run_id, values, **options)

    def versions(self, run_id: str) -> list[dict[str, Any]]:
        runtime, _store = self._runtime_and_store_for_run(run_id)
        versions = getattr(runtime, "versions", None)
        return list(versions(run_id)) if callable(versions) else []

    def current_version(self, run_id: str) -> int:
        """The version of the Run executing now: one after the last archived."""

        return self._runtime_for_run(run_id).current_version(run_id)

    def add_settled_listener(self, listener: Any) -> None:
        self._ledger_report.add_settled_listener(listener)

        def reported(run_id: str) -> Any:
            if self._workflow_id(run_id) in _UNREPORTED:
                return None
            return listener(run_id)

        self._methods.add_settled_listener(reported)

    def cancel(self, run_id: str) -> Awaitable[Any] | None:
        """Request a stop of this process's in-flight execution of one Run."""

        runtime = self._runtime_for_run(run_id)
        settled = self._detached_runs.cancel(run_id)
        if settled is None:
            # The execution a resume, input or rerun started belongs to the
            # generic binding itself.
            cancel = getattr(runtime, "cancel", None)
            settled = cancel(run_id) if callable(cancel) else None
        return settled

    def get_run(self, run_id: str) -> dict[str, Any]:
        projection = self._runtime_for_run(run_id).get_run(run_id)
        run = projection.get("run")
        if isinstance(run, dict):
            run["active"] = self._detached_runs.is_active(run_id) or bool(
                run.get("active")
            )
        return projection

    def get_outputs(self, run_id: str) -> dict[str, Any]:
        runtime = self._runtime_for_run(run_id)
        projected = runtime.get_outputs(run_id)
        if self._workflow_id(run_id) != "render-existing":
            return projected
        # A render's result names its Word file in ``output_ref``; the outputs list that file.
        outputs: list[dict[str, Any]] = []
        for output in projected["outputs"]:
            outputs.append(output)
            value = output.get("value")
            if output.get("kind") == "value" and isinstance(value, Mapping) and value.get("output_ref"):
                outputs.append(runtime._artifact_output(str(value["output_ref"])))
        return {**projected, "outputs": outputs}

    def get_cost(self, run_id: str) -> dict[str, Any]:
        return self._runtime_for_run(run_id).get_cost(run_id)

    async def close(self) -> None:
        """Close the Agent sessions owned by this account binding."""

        await self._detached_runs.close()
        for binding in reversed(self._bindings):
            await binding.close()

    def _workflow_id(self, run_id: str) -> str | None:
        try:
            return FileWorkflowStateStore(self.workspace).load(run_id).workflow_id
        except (FileNotFoundError, KeyError, ValueError):
            return None

    def _runtime_for_run(self, run_id: str) -> Any:
        runtime, _store = self._runtime_and_store_for_run(run_id)
        return runtime

    def _runtime_and_store_for_run(
        self,
        run_id: str,
    ) -> tuple[DetachedRuntime, StartAwareFileWorkflowStateStore]:
        try:
            state = FileWorkflowStateStore(self.workspace).load(run_id)
            return self._runtimes[state.workflow_id], self._start_stores[state.workflow_id]
        except (FileNotFoundError, KeyError) as exc:
            raise CapabilityRunNotFoundError(run_id) from exc


def build_runtime_binding(
    *,
    workspace: Path,
    services: RuntimeServicesView,
    loop_builder: Any | None = None,
) -> DistributionReportingRuntimeBinding:
    return DistributionReportingRuntimeBinding(workspace, services, loop_builder=loop_builder)


__all__ = ["DistributionReportingRuntimeBinding", "build_runtime_binding"]
