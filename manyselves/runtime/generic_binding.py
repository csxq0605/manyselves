"""One Run lifecycle for any file-defined Capability.

A Capability supplies its definition file and the Python implementations of
its Tools.  Everything else is generic: compile an entrypoint workflow, start
or resume the Run on the Runtime Host, invoke every Agent through the
definition-driven invoker, and project state, outputs and cost.

Resume continues an unfinished Run from its saved state: completed steps
are not executed again.

A Run can also be executed again in place, under the same run id: the
previous version's files move to ``versions/v<n>``, with a copy of the start
input that version was executed from, and the current plan is
executed from the start, but every step that did not change is skipped, not
executed: a program step comes back from the step memo with the files it
wrote (see ``step_memo``), and a model turn from the turn memo.  Resume does
this on its own when the definitions or the code of the Run's steps changed
since they ran; a Capability can also ask for it with revised input.

The version executing now is one more than the last archived version.  Every
result an execution takes from a record instead of producing it is written to
the Run's event trace with that version, the version of the record and the
rule that took it (see ``retrievals``).
"""

from __future__ import annotations

import json
import os
import shutil
from collections.abc import Awaitable, Callable, Collection, Mapping, Sequence
from contextlib import AbstractContextManager, nullcontext
from dataclasses import dataclass
from datetime import UTC, datetime
from inspect import isawaitable
from pathlib import Path
from typing import Any, Literal, Protocol
from uuid import UUID

from loguru import logger

from manyselves.kernel.contracts import ContractAdapter, build_contract_adapter
from manyselves.kernel.conversations import ConversationRegistry
from manyselves.kernel.definitions import (
    CapabilityDefinition,
    ContractDefinition,
    DefinitionKind,
    DefinitionRegistry,
    ToolDefinition,
    WorkflowDefinition,
    load_capability,
)
from manyselves.kernel.executors import RuntimeContext, build_builtin_executor_registry
from manyselves.kernel.workflow import (
    ResolvedPlan,
    WorkflowCompiler,
    WorkflowState,
    WorkflowStatus,
    restore_plan_definition_registry,
    resume_waiting_input,
)

from .agent_execution import AgentExecutionService, AgentSessionLoop
from .capability_binding import (
    CapabilityRunInputError,
    CapabilityRunNotFoundError,
    CapabilityRunStateError,
)
from .conversation_store import FileConversationStore
from .definition_agent import DefinitionAgentInvoker
from .retrievals import RetrievalLog
from .run_failure import describe_failure
from .run_lifecycle import DetachedRunTaskOwner, StartAwareFileWorkflowStateStore
from .run_store import ENTRIES_FILE, STORE_DIR
from .step_memo import MEMO_DIR, MemoizedTool, RunStepMemo, code_digest, package_data_digest
from .tool_adapter import CapabilityToolAdapter, CapabilityToolAdapterFactory
from .tool_journal import ToolJournal
from .tools.result_memory import RunToolResultIndex
from .usage_ledger import UsageLedger
from .workflow_host import FileWorkflowEventSink, WorkflowRuntimeHost

ToolImplementations = Mapping[str, Callable[[Any], Any]]
StartInput = Callable[[str, str, Any], dict[str, Any]]
# Called with the run id after an execution of a root workflow stops.
SettledListener = Callable[[str], Awaitable[None] | None]
# (run_id, workflow_id, revision values or None, previous start input,
#  archived version directory) -> initial variables of the new version.
RerunInput = Callable[[str, str, Any, dict[str, Any], Path], dict[str, Any]]

START_INPUT_FILE = "start-input.json"
# {"stop_before": [action ids]}: a partial run stops before these steps.
RUN_OPTIONS_FILE = "run-options.json"
# The code of the steps as the Run last executed them.
STEP_CODE_FILE = "step-code.json"
# Run-directory entries that stay in place when a version is archived.  The
# start input stays too, for the next version to start from; the archive
# keeps a copy of it, so each version keeps the start input it ran from.
# The Run's store keeps its objects for every version; its names are archived with the version.
_KEPT_ON_RERUN = frozenset({"agent-memo", MEMO_DIR, "versions", START_INPUT_FILE, STORE_DIR})


class CapabilitySource(Protocol):
    """Where a Capability's definitions come from: a capability.yaml, or a pack."""

    id: str

    @property
    def origin(self) -> Path: ...

    def load(self) -> tuple[CapabilityDefinition, DefinitionRegistry]: ...


@dataclass(frozen=True)
class YamlCapabilitySource:
    """A Capability written as YAML files, loaded again on every compile."""

    capability_file: Path

    @property
    def origin(self) -> Path:
        return self.capability_file

    def load(self) -> tuple[CapabilityDefinition, DefinitionRegistry]:
        return load_capability(self.capability_file)


class GenericCapabilityRuntimeBinding:
    """Run any entrypoint of one Capability through the generic Runtime."""

    def __init__(
        self,
        *,
        capability_file: Path | None = None,
        capability_source: CapabilitySource | None = None,
        workspace: Path,
        services: Any,
        tool_implementations: ToolImplementations,
        loop_builder: Callable[..., AgentSessionLoop] | None = None,
        start_input: StartInput | None = None,
        execution: AgentExecutionService | None = None,
        rerun_input: RerunInput | None = None,
        kept_on_rerun: tuple[str, ...] = (),
        frozen_inputs: tuple[str, ...] = (),
        run_context: Callable[[str], AbstractContextManager[Any]] | None = None,
        map_failures: Literal["legacy", "strict"] = "legacy",
        journal_tools: bool = False,
        unreported: Collection[str] = (),
        output_files: Mapping[str, str] | None = None,
    ) -> None:
        if (capability_file is None) == (capability_source is None):
            raise TypeError("give either capability_file or capability_source")
        self.source: CapabilitySource = capability_source or YamlCapabilitySource(Path(capability_file))
        capability, _registry = self.source.load()
        self.capability_id = capability.id
        self.entrypoints = tuple(capability.entrypoints)
        self.capability_file = Path(self.source.origin)
        self.workspace = Path(workspace).resolve()
        self.services = services
        self.tool_implementations = tool_implementations
        self._loop_builder = loop_builder
        self._start_input = start_input
        self._rerun_input = rerun_input
        # Entered around every execution of a Run, e.g. to make the Run's own
        # data readable to steps that run outside a Tool call.
        self._run_context = run_context or (lambda _run_id: nullcontext())
        # What a Map does with an item whose step raised; see WorkflowRuntimeHost.
        self._map_failures = map_failures
        # Record the Tool calls of model turns, so a re-executed turn that
        # called Tools can be replayed (see ``tool_journal``).
        self._journal_tools = journal_tools
        # Entries whose stopped Runs only a listener of every Run is told about.
        self._unreported = frozenset(unreported)
        # Per entry, the field of its result that names a file listed among the outputs.
        self._output_files = dict(output_files or {})
        self._settled_listeners: list[tuple[SettledListener, bool]] = []
        # Run entries written once when the Run starts and only read by its
        # steps.  They are kept on a rerun, and their content is an input of
        # every step.
        self._frozen_inputs = frozenset(frozen_inputs)
        self._kept_on_rerun = _KEPT_ON_RERUN | set(kept_on_rerun) | self._frozen_inputs
        self._store = StartAwareFileWorkflowStateStore(self.workspace)
        self._executors = build_builtin_executor_registry()
        self._detached = DetachedRunTaskOwner()
        # Runs whose next execution replays unchanged steps (a rerun in place).
        self._replay: set[str] = set()
        # Program steps a rerun executes even where a record would replay them.
        self._fresh: dict[str, frozenset[str] | str] = {}
        self._execution = execution or (
            AgentExecutionService(services.bus) if services is not None else None
        )

    @property
    def active(self) -> bool:
        return self._detached.active

    @property
    def execution(self) -> AgentExecutionService | None:
        return self._execution

    @property
    def state_store(self) -> StartAwareFileWorkflowStateStore:
        return self._store

    def add_settled_listener(self, listener: SettledListener, *, every_run: bool = False) -> None:
        """Be told when an execution stops: completed, waiting or failed.

        A Run of an entry the Capability does not report (``unreported``) is
        told only to a listener of ``every_run`` (a test waiting for it, say).
        """

        self._settled_listeners.append((listener, every_run))

    async def _settled(self, run_id: str) -> None:
        reported = not self._unreported or self._workflow_id(run_id) not in self._unreported
        for listener, every_run in tuple(self._settled_listeners):
            if not (reported or every_run):
                continue
            try:
                result = listener(run_id)
                if isawaitable(result):
                    await result
            except Exception:  # noqa: BLE001 - a listener never fails the Run
                logger.exception("settled listener failed for run {}", run_id)

    def run_id_for(self, command_id: UUID, workflow_id: str) -> str:
        return f"{workflow_id}-{command_id.hex}"

    async def start(
        self,
        command_id: UUID,
        workflow_id: str,
        values: Any,
        *,
        stop_before: Sequence[str] = (),
    ) -> dict[str, Any]:
        registry, plan = self._compile(workflow_id)
        contracts = _contracts(registry)
        run_id = self.run_id_for(command_id, workflow_id)
        if stop_before:
            self.set_stop_before(run_id, stop_before)
        # Resolve every Tool the plan reaches before any Run state exists.
        self._tools(plan, contracts, None)
        try:
            state = self._store.load(run_id)
        except FileNotFoundError:
            initial: dict[str, Any] = {}
            if self._start_input is not None:
                # The Capability projects its public input into initial variables.
                try:
                    initial = self._start_input(run_id, workflow_id, values)
                except ValueError as exc:
                    raise CapabilityRunInputError(str(exc)) from exc
            elif plan.input_variable is not None:
                if plan.input_contract is None:
                    raise TypeError(f"workflow {workflow_id} input has no contract")
                try:
                    initial[plan.input_variable] = contracts[plan.input_contract].validate(
                        values
                    )
                except ValueError as exc:
                    raise CapabilityRunInputError(str(exc)) from exc
            state = WorkflowState.for_plan(run_id, plan, initial_variables=initial)
            self._store.save_plan(run_id, plan)
            self._save_start_input(run_id, initial)
        await self._execute(plan, state, registry)
        return {"run_id": run_id, "task_id": None}

    async def start_detached(
        self,
        command_id: UUID,
        workflow_id: str,
        values: Any,
    ) -> dict[str, Any]:
        self._compile(workflow_id)
        run_id = self.run_id_for(command_id, workflow_id)
        return await self._detached.accept_after_persisted_state(
            run_id=run_id,
            state_store=self._store,
            operation=self.start(command_id, workflow_id, values),
        )

    async def provide_input(
        self,
        command_id: UUID,
        run_id: str,
        *,
        input_id: str | None,
        values: Any,
    ) -> dict[str, Any]:
        del command_id
        if input_id is None:
            raise CapabilityRunInputError(f"{self.capability_id} has no unnamed input")
        state = self._load_state(run_id)
        plan = self._load_plan(run_id)
        registry = restore_plan_definition_registry(plan)
        resumed = resume_waiting_input(
            plan,
            state,
            input_id=input_id,
            values=values,
            contracts=_contracts(registry),
        )
        return await self._detached.accept_after_persisted_state(
            run_id=run_id,
            state_store=self._store,
            operation=self._accepted(run_id, self._execute(plan, resumed, registry)),
        )

    async def resume(self, command_id: UUID, run_id: str) -> dict[str, Any]:
        """Continue an unfinished Run.

        It continues from its next action, reading the state and files the
        Run saved.  When the definitions or the code of its steps changed
        since they ran, it is executed again in place instead (see
        ``rerun``), so that no step keeps a result the current code would
        not give.
        """

        state = self._load_state(run_id)
        if state.status is WorkflowStatus.COMPLETED or self._detached.is_active(run_id):
            return {"run_id": run_id, "task_id": None}
        plan = self._load_plan(run_id)
        failure = describe_failure(plan, state.model_dump(mode="json"))
        if failure is not None and failure.category == "stopped":
            # A partial run that stopped where asked continues to the end.
            self.set_stop_before(run_id, ())
        _registry, current = self._compile(state.workflow_id)
        if _plan_data(current) != _plan_data(plan):
            return await self.rerun(command_id, run_id, reason="definitions changed")
        if self._code_changed(run_id, plan):
            return await self.rerun(command_id, run_id, reason="code changed")
        if state.status is WorkflowStatus.WAITING:
            raise CapabilityRunStateError(
                "run is waiting for input; resume it through the input endpoint"
            )
        registry = restore_plan_definition_registry(plan)
        return await self._detached.accept_after_persisted_state(
            run_id=run_id,
            state_store=self._store,
            operation=self._accepted(run_id, self._execute(plan, state, registry)),
        )

    async def rerun(
        self,
        command_id: UUID,
        run_id: str,
        values: Any = None,
        *,
        reason: str = "rerun",
        fresh: Sequence[str] | str = (),
    ) -> dict[str, Any]:
        """Execute the Run again in place, as a new version under the same id.

        ``values`` carries a revision for the Capability's ``rerun_input``;
        without one the Run starts again from its saved start input.  Model
        turns whose context did not change are replayed from the turn memo.
        ``fresh`` names program steps executed even where a record would
        replay them (``"all"``: every program step).
        """

        del command_id
        state = self._load_state(run_id)
        if self._detached.is_active(run_id):
            raise CapabilityRunStateError("run is still executing")
        if values is not None and self._rerun_input is None:
            raise CapabilityRunInputError(f"{self.capability_id} takes no revision input")
        registry, plan = self._compile(state.workflow_id)
        contracts = _contracts(registry)
        self._tools(plan, contracts, None)
        previous = self._previous_start_input(run_id, state)
        archive = self._archive_version(run_id, state, reason=reason)
        try:
            if self._rerun_input is not None:
                initial = self._rerun_input(
                    run_id, state.workflow_id, values, previous, archive
                )
            else:
                initial = previous
        except ValueError as exc:
            self._restore_version(run_id, archive)
            raise CapabilityRunInputError(str(exc)) from exc
        except BaseException:
            self._restore_version(run_id, archive)
            raise
        restart = WorkflowState.for_plan(run_id, plan, initial_variables=initial)
        self._store.save_plan(run_id, plan)
        self._save_start_input(run_id, initial)
        self._replay.add(run_id)
        if fresh:
            self._fresh[run_id] = fresh if fresh == "all" else frozenset(fresh)
        return await self._detached.accept_after_persisted_state(
            run_id=run_id,
            state_store=self._store,
            operation=self._accepted(run_id, self._execute(plan, restart, registry)),
        )

    def set_stop_before(self, run_id: str, steps: Sequence[str]) -> None:
        """Make the Run stop before these steps (none: run to the end)."""

        path = self._run_dir(run_id) / RUN_OPTIONS_FILE
        if not steps:
            path.unlink(missing_ok=True)
            return
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps({"stop_before": list(dict.fromkeys(steps))}, ensure_ascii=False),
            encoding="utf-8",
        )

    def _stop_before(self, run_id: str) -> frozenset[str]:
        path = self._run_dir(run_id) / RUN_OPTIONS_FILE
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return frozenset()
        return frozenset(str(step) for step in data.get("stop_before") or ())

    def versions(self, run_id: str) -> list[dict[str, Any]]:
        """Archived versions of one Run, oldest first."""

        self._load_state(run_id)
        root = self._run_dir(run_id) / "versions"
        rows: list[dict[str, Any]] = []
        for path in sorted(root.glob("v*/version.json"), key=_version_order):
            try:
                rows.append(json.loads(path.read_text(encoding="utf-8")))
            except (OSError, ValueError):
                continue
        return rows

    def current_version(self, run_id: str) -> int:
        """The version of the Run executing now: one after the last archived."""

        return run_version(self._run_dir(run_id))

    def _run_dir(self, run_id: str) -> Path:
        if not run_id or Path(run_id).name != run_id:
            raise CapabilityRunNotFoundError(run_id)
        return self.workspace / "Work" / "runs" / run_id

    def _save_start_input(self, run_id: str, initial: Mapping[str, Any]) -> None:
        path = self._run_dir(run_id) / START_INPUT_FILE
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix(".json.tmp")
        temporary.write_text(
            json.dumps(_json_value(dict(initial)), ensure_ascii=False, indent=1),
            encoding="utf-8",
        )
        os.replace(temporary, path)

    def _previous_start_input(self, run_id: str, state: WorkflowState) -> dict[str, Any]:
        path = self._run_dir(run_id) / START_INPUT_FILE
        if path.is_file():
            value = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(value, dict):
                return value
        if self._rerun_input is None:
            raise CapabilityRunStateError(
                f"run {run_id} has no saved start input to run again from"
            )
        # A Run started before start input was saved: the Capability picks
        # its start input out of the last state's variables.
        return _json_value(state.variables)

    def _archive_version(self, run_id: str, state: WorkflowState, *, reason: str) -> Path:
        run_dir = self._run_dir(run_id)
        number = self.current_version(run_id)
        target = run_dir / "versions" / f"v{number}"
        target.mkdir(parents=True)
        for entry in sorted(run_dir.iterdir()):
            if entry.name in self._kept_on_rerun:
                continue
            shutil.move(str(entry), str(target / entry.name))
        entries = run_dir / STORE_DIR / ENTRIES_FILE
        if entries.is_file():
            # The names this version published; the next one publishes its own.
            (target / STORE_DIR).mkdir()
            shutil.move(str(entries), str(target / STORE_DIR / ENTRIES_FILE))
        start_input = run_dir / START_INPUT_FILE
        if start_input.is_file():
            # The new version writes its own start input over this one.
            shutil.copy2(start_input, target / START_INPUT_FILE)
        (target / "version.json").write_text(
            json.dumps(
                {
                    "version": number,
                    "workflow_id": state.workflow_id,
                    "status": state.status.value,
                    "archived_at": datetime.now(UTC).isoformat(),
                    "reason": reason,
                },
                ensure_ascii=False,
                indent=1,
            ),
            encoding="utf-8",
        )
        return target

    def _restore_version(self, run_id: str, archive: Path) -> None:
        run_dir = self._run_dir(run_id)
        for entry in sorted(archive.iterdir()):
            # The start input never left the run directory: its copy in the
            # archive goes with the archive.
            if entry.name in {"version.json", START_INPUT_FILE}:
                continue
            if entry.name == STORE_DIR:
                # Only the store's names were archived; its objects never left.
                (run_dir / STORE_DIR).mkdir(exist_ok=True)
                shutil.move(str(entry / ENTRIES_FILE), str(run_dir / STORE_DIR / ENTRIES_FILE))
                continue
            destination = run_dir / entry.name
            if destination.exists():
                if destination.is_dir():
                    shutil.rmtree(destination)
                else:
                    destination.unlink()
            shutil.move(str(entry), str(destination))
        shutil.rmtree(archive)

    def cancel(self, run_id: str) -> Awaitable[Any] | None:
        self._load_state(run_id)
        return self._detached.cancel(run_id)

    def get_run(self, run_id: str) -> dict[str, Any]:
        state = self._load_state(run_id)
        waiting_input = [state.waiting_input] if state.waiting_input is not None else []
        return {
            "run": {
                "run_id": run_id,
                "capability_id": self.capability_id,
                "workflow_id": state.workflow_id,
                "status": state.status.value,
                "active": self._detached.is_active(run_id),
                "task_id": None,
            },
            "state": state.model_dump(mode="json"),
            "waiting_input": waiting_input,
        }

    def get_outputs(self, run_id: str) -> dict[str, Any]:
        state = self._load_state(run_id)
        outputs: list[dict[str, Any]] = []
        named = self._output_files.get(state.workflow_id)
        for output_id, stored in state.outputs.items():
            value = stored.model_dump(mode="json") if hasattr(stored, "model_dump") else stored
            outputs.append({"id": output_id, "kind": "value", "value": value})
            if named and isinstance(value, Mapping) and value.get(named):
                outputs.append(self._artifact_output(str(value[named])))
            artifacts = value.get("output_artifacts") if isinstance(value, Mapping) else None
            for artifact in artifacts if isinstance(artifacts, list) else ():
                path = str(artifact.get("path", "")) if isinstance(artifact, Mapping) else ""
                if path:
                    outputs.append(self._artifact_output(path))
        return {"run_id": run_id, "outputs": outputs}

    def _artifact_output(self, path: str) -> dict[str, Any]:
        target = Path(path)
        target = target if target.is_absolute() else self.workspace / target
        exists = target.is_file()
        return {
            "id": path,
            "kind": "artifact",
            "path": path,
            "exists": exists,
            "size": target.stat().st_size if exists else 0,
        }

    def get_cost(self, run_id: str) -> dict[str, Any]:
        self._load_state(run_id)
        return {
            "run_id": run_id,
            "usage": UsageLedger(self.workspace, run_id).summarize(group_by="stage"),
        }

    async def close(self) -> None:
        await self._detached.close()

    def _compile(self, workflow_id: str) -> tuple[DefinitionRegistry, ResolvedPlan]:
        if workflow_id not in self.entrypoints:
            raise ValueError(f"workflow is not runnable: {workflow_id}")
        _capability, registry = self.source.load()
        workflow = registry.require(DefinitionKind.WORKFLOW, workflow_id)
        if not isinstance(workflow, WorkflowDefinition):
            raise TypeError(f"definition is not a workflow: {workflow_id}")
        return registry, WorkflowCompiler(self._executors).compile(workflow, registry)

    async def _execute(
        self,
        plan: ResolvedPlan,
        state: WorkflowState,
        registry: DefinitionRegistry,
    ) -> WorkflowState:
        contracts = _contracts(registry)
        run_id = state.run_id
        version = self.current_version(run_id)
        events = FileWorkflowEventSink(self.workspace)
        retrievals = RetrievalLog(
            events, run_id=run_id, workflow_id=state.workflow_id, version=version
        )
        memo = RunStepMemo(
            self.workspace,
            run_id,
            replay=run_id in self._replay,
            kept=self._kept_on_rerun,
            frozen_inputs=self._frozen_inputs,
            source_roots=self._source_roots(),
            version=version,
            retrievals=retrievals,
            fresh=self._fresh.pop(run_id, ()),
        )
        self._replay.discard(run_id)
        tools = self._tools(plan, contracts, run_id)
        self._save_step_code(run_id, tools)
        memoized = {tool_id: MemoizedTool(tool, memo) for tool_id, tool in tools.items()}
        factory = self._tool_factory(contracts, run_id)
        agent_ids = _agent_ids(plan)
        invoker = None
        if agent_ids:
            if self.services is None or self._execution is None:
                raise CapabilityRunStateError(
                    f"{self.capability_id} needs model services to run its Agents"
                )
            invoker = DefinitionAgentInvoker(
                self.services,
                workflow_id=f"{self.capability_id}:{run_id}",
                run_id=run_id,
                definitions=registry,
                contracts=contracts,
                tool_factory=factory.build,
                execution=self._execution,
                version=version,
                retrievals=retrievals,
                read_basis=memo.read_basis,
                journal=(
                    ToolJournal(self._run_dir(run_id), run_id)
                    if self._journal_tools
                    else None
                ),
                **(
                    {"loop_builder": self._loop_builder}
                    if self._loop_builder is not None
                    else {}
                ),
            )
        try:
            with self._run_context(run_id):
                return await WorkflowRuntimeHost(
                    self._executors,
                    self._store,
                    events,
                    save_sparingly=lambda: memo.replaying,
                    map_failures=self._map_failures,
                ).execute(
                    plan,
                    state,
                    RuntimeContext(
                        tools=memoized,
                        contracts=contracts,
                        agents={agent_id: invoker for agent_id in agent_ids},
                        definitions=registry,
                        conversations=ConversationRegistry(
                            FileConversationStore(self.workspace)
                        ),
                        plan_tool_factory=lambda definition, plan_contracts: MemoizedTool(
                            self._tool_factory(plan_contracts, run_id).build(definition), memo
                        ),
                        stop_before=lambda: self._stop_before(run_id),
                    ),
                )
        finally:
            memo.report()
            if invoker is not None:
                await invoker.close()
            await self._settled(run_id)

    @staticmethod
    async def _accepted(run_id: str, execution: Awaitable[Any]) -> dict[str, Any]:
        await execution
        return {"run_id": run_id, "task_id": None}

    def _tool_factory(
        self,
        contracts: Mapping[str, ContractAdapter],
        run_id: str | None,
    ) -> CapabilityToolAdapterFactory:
        return CapabilityToolAdapterFactory(
            self.capability_id,
            self.tool_implementations,
            contracts,
            RunToolResultIndex(self.workspace, run_id) if run_id is not None else None,
        )

    def _tools(
        self,
        plan: ResolvedPlan,
        contracts: Mapping[str, ContractAdapter],
        run_id: str | None,
    ) -> dict[str, CapabilityToolAdapter]:
        """Bind exactly the Tools the frozen plan and its children reference."""

        registry = restore_plan_definition_registry(plan)
        factory = self._tool_factory(contracts, run_id)
        tools: dict[str, CapabilityToolAdapter] = {}
        for tool_id in _plan_tool_ids(plan):
            definition = registry.require(DefinitionKind.TOOL, tool_id)
            if isinstance(definition, ToolDefinition):
                tools[tool_id] = factory.build(definition)
        return tools

    def _source_roots(self) -> list[Path]:
        """Sources outside the workspace that steps may read."""

        root = getattr(self.services, "global_knowledge_root", None)
        return [Path(root)] if root else []

    def _step_code(self, tools: Mapping[str, CapabilityToolAdapter]) -> dict[str, Any]:
        return {
            "data": package_data_digest(),
            "tools": {
                tool_id: code_digest(getattr(tool.tool, "_implementation", tool.tool))
                for tool_id, tool in sorted(tools.items())
            },
        }

    def _save_step_code(
        self, run_id: str, tools: Mapping[str, CapabilityToolAdapter]
    ) -> None:
        path = self._run_dir(run_id) / STEP_CODE_FILE
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(self._step_code(tools), indent=1), encoding="utf-8")

    def _code_changed(self, run_id: str, plan: ResolvedPlan) -> bool:
        path = self._run_dir(run_id) / STEP_CODE_FILE
        try:
            saved = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            # A Run executed before step code was saved keeps continuing.
            return False
        tools = self._tools(plan, _contracts(restore_plan_definition_registry(plan)), None)
        return saved != self._step_code(tools)

    def _workflow_id(self, run_id: str) -> str | None:
        try:
            return self._store.load(run_id).workflow_id
        except (FileNotFoundError, KeyError, ValueError):
            return None

    def _load_state(self, run_id: str) -> WorkflowState:
        try:
            state = self._store.load(run_id)
        except FileNotFoundError as exc:
            raise CapabilityRunNotFoundError(run_id) from exc
        if state.workflow_id not in self.entrypoints:
            raise CapabilityRunNotFoundError(run_id)
        return state

    def _load_plan(self, run_id: str) -> ResolvedPlan:
        try:
            return self._store.load_plan(run_id)
        except FileNotFoundError as exc:
            raise CapabilityRunNotFoundError(run_id) from exc


def _contracts(registry: DefinitionRegistry) -> dict[str, ContractAdapter]:
    return {
        definition.id: build_contract_adapter(definition)
        for definition in registry.all(DefinitionKind.CONTRACT)
        if isinstance(definition, ContractDefinition)
    }


def _plan_data(plan: ResolvedPlan) -> Any:
    return plan.model_dump(mode="json")


def run_version(run_dir: Path) -> int:
    """The version of the Run in ``run_dir`` as it stands: one after the last archived."""

    return 1 + max((_version_order(path) for path in (Path(run_dir) / "versions").glob("v*")), default=0)


def _version_order(path: Path) -> int:
    for name in (path.name, path.parent.name):
        if name.startswith("v") and name[1:].isdigit():
            return int(name[1:])
    return 0


def _json_value(value: Any) -> Any:
    if hasattr(value, "model_dump"):
        value = value.model_dump(mode="json")
    elif isinstance(value, Mapping):
        value = {key: _json_value(item) for key, item in value.items()}
    return json.loads(json.dumps(value, ensure_ascii=False, default=str))


def _plan_tool_ids(plan: ResolvedPlan) -> list[str]:
    tool_ids: list[str] = []
    for candidate in (plan, *plan.subworkflow_plans.values()):
        for tool_id in candidate.tool_ids:
            if tool_id not in tool_ids:
                tool_ids.append(tool_id)
    return tool_ids


def _agent_ids(plan: ResolvedPlan) -> list[str]:
    agent_ids: list[str] = []
    pending = [plan]
    while pending:
        current = pending.pop()
        for agent_id in current.agent_ids:
            if agent_id not in agent_ids:
                agent_ids.append(agent_id)
        pending.extend(current.subworkflow_plans.values())
    return agent_ids


__all__ = [
    "GenericCapabilityRuntimeBinding",
    "RerunInput",
    "SettledListener",
    "StartInput",
    "ToolImplementations",
    "run_version",
]
