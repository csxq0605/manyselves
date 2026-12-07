"""Running a pack's entry in a test: a scripted model, a Run, and the Run again in place (04 §6).

- ``ScriptedModel({step: answer})`` answers each model turn by the step it
  is for (``"<step>--fix"`` for a fix round); an answer is ``Submit``,
  ``Say``, ``UseTools`` or ``Fail``, a list of them used in turn, or a
  function of the ``ModelCall``;
- ``run_flow`` starts the entry and runs it to its end (answering ``ask``
  interactions from ``answers_for_ask``);
- ``rerun_flow`` executes the same Run again in place, after ``change``;
  without a model, any turn that is not replayed fails the test.

``FlowRun`` is what a test asserts on: status, failure, result, published
outputs, the state, the failed items of an ``each``, the tool receipts of a
scope and the steps and turns this execution took from records.
"""

from __future__ import annotations

import asyncio
import json
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal
from uuid import UUID, uuid5

from pydantic import BaseModel

from manyselves.kernel.workflow.models import WorkflowState

from .pack import Pack
from .tool import Tool
from .types import JournalEntry

_TASK = re.compile(r'<task id="([^"]+)">')
_INPUT = re.compile(r'<input contract="[^"]+">\n(.*?)\n</input>', re.S)
_NAMESPACE = UUID("6f1b2c9e-2d3a-4c8e-9a51-7a0d5c3e4b21")


# -- answers ------------------------------------------------------------------------------------


@dataclass
class Submit:
    """Give the result (a model or a dict)."""

    value: Any


@dataclass
class Say:
    """Give no result and end the turn; the recovery asks again, then the step fails."""

    text: str = ""


@dataclass
class UseTools:
    """Call tools as the model would, then answer from their results (``then`` gives a ``Submit``)."""

    calls: list[tuple[Tool | str, dict[str, Any]]]
    then: Callable[[list[Any]], Submit]


@dataclass
class Fail:
    """The request to the model fails the way an outage does (``connection``, ``rate_limit``...)."""

    category: str = "connection"


Answer = Submit | Say | UseTools | Fail


@dataclass
class ModelCall:
    """One turn the scripted model is asked."""

    step: str
    scope: str
    input: Any
    origin_input: Any
    history: list[dict[str, Any]]


def _plain(value: Any) -> Any:
    if isinstance(value, BaseModel):
        return value.model_dump(mode="json")
    return value


class ScriptedModel:
    """Answer each model turn from a table keyed by step (task) id."""

    def __init__(self, answers: Mapping[str, Answer | Callable[[ModelCall], Answer] | Sequence[Answer]]) -> None:
        self.answers = {key: (list(value) if isinstance(value, (list, tuple)) else value)
                        for key, value in answers.items()}
        self.calls: list[ModelCall] = []
        # What the script raised (an assertion in an answer): run_flow raises the first one.
        self.raised: list[BaseException] = []

    def asked(self, step: str | None = None) -> list[ModelCall]:
        return [call for call in self.calls if step is None or call.step == step]

    def answer(self, call: ModelCall) -> Answer:
        if call.step not in self.answers:
            raise AssertionError(f"ScriptedModel has no answer for {call.step}")
        found = self.answers[call.step]
        if isinstance(found, list):
            if not found:
                raise AssertionError(f"ScriptedModel ran out of answers for {call.step}")
            return found.pop(0)
        if callable(found) and not isinstance(found, (Submit, Say, UseTools, Fail)):
            return found(call)
        return found

    def loop_builder(self, bus: Any) -> Callable[..., Any]:
        from manyselves.runtime.testing.scripted_loop import ScriptedLoop

        def build(**kwargs: Any) -> Any:
            turn = _Turns(self, kwargs)
            loop = ScriptedLoop(bus, turn, kwargs)
            turn.loop = loop
            return loop

        return build


class _Turns:
    """The script of one session: what its turns were asked, answered from the model's table."""

    def __init__(self, model: ScriptedModel, kwargs: Mapping[str, Any]) -> None:
        self.model = model
        self.scope = str(kwargs.get("usage_task_id") or kwargs.get("agent_type") or "")
        self.loop: Any = None
        self.origin: Any = None

    def __call__(self, message: Any) -> tuple[Any, ...]:
        content = str(getattr(message, "content", ""))
        task = _TASK.search(content)
        if task is None:
            # A correction within the turn: the scripted answer was already given.
            return ("say", "")
        found = _INPUT.search(content)
        value = json.loads(found.group(1)) if found else None
        step = task.group(1)
        if not step.endswith("--fix"):
            self.origin = value
        history = [{"role": item.role, "content": item.content}
                   for item in (self.loop.history if self.loop is not None else [])]
        call = ModelCall(step=step, scope=self.scope, input=value,
                         origin_input=self.origin if step.endswith("--fix") else value, history=history)
        self.model.calls.append(call)
        try:
            return _step(self.model.answer(call), self.model)
        except BaseException as exc:
            self.model.raised.append(exc)
            raise


def _step(answer: Answer, model: ScriptedModel) -> tuple[Any, ...]:
    if isinstance(answer, Submit):
        return ("submit", [_plain(answer.value)])
    if isinstance(answer, Say):
        return ("say", answer.text)
    if isinstance(answer, Fail):
        return ("error", f"scripted {answer.category}", {"category": answer.category, "retryable": True})
    if isinstance(answer, UseTools):
        calls = [(tool.id if isinstance(tool, Tool) else str(tool), dict(arguments)) for tool, arguments in answer.calls]

        def then(results: list[Any]) -> list[Any]:
            try:
                given = answer.then(results)
                if not isinstance(given, Submit):
                    raise AssertionError("UseTools.then must give Submit(...)")
            except BaseException as exc:
                model.raised.append(exc)
                raise
            return [_plain(given.value)]

        return ("tools_then_submit", calls, then)
    raise TypeError(f"not an answer: {answer!r}")


# -- runs ---------------------------------------------------------------------------------------


@dataclass
class FlowRun:
    # The pack, or another capability's runtime binding factory (a YAML capability's, to compare).
    pack: Pack | Callable[..., Any]
    entry: str
    workspace: Path
    run_id: str
    status: Literal["completed", "failed", "waiting", "running", "pending"]
    failure: Any
    result: Any
    outputs: dict[str, Any]
    state: WorkflowState
    version: int
    model: ScriptedModel | None = None
    _events: list[dict[str, Any]] = field(default_factory=list, repr=False)

    @property
    def run_dir(self) -> Path:
        return self.workspace / "Work" / "runs" / self.run_id

    def errors(self, call_id: str) -> dict[str, str]:
        """The items of an ``each`` (by its call id) that failed for a business reason."""

        return dict(self.state.variables.get(f"{call_id}--errors") or {})

    def journal(self, scope: str | None = None) -> list[JournalEntry]:
        from manyselves.runtime.tool_journal import read_entries

        return [JournalEntry.model_validate(entry) for entry in read_entries(self.run_dir)
                if scope is None or entry.get("scope") == scope]

    def replayed(self) -> list[str]:
        """The steps and model turns this execution took from records (``workflow#action``)."""

        return [
            f"{event.get('workflow_id')}#{event.get('action_id')}"
            for event in self._events
            if event.get("kind") == "result.retrieved" and (event.get("data") or {}).get("version") == self.version
        ]


async def _with_binding(pack: Pack | Callable[..., Any], workspace: Path, model: Any, act: Callable[[Any], Any]) -> Any:
    from manyselves.config.schema import AgentDefaults
    from manyselves.runtime.loops.bus import MessageBus
    from manyselves.runtime.services import RuntimeServicesView

    bus = MessageBus()
    services = RuntimeServicesView(workspace=workspace, bus=bus, active_provider=object(),
                                   agent_defaults=AgentDefaults(), global_knowledge_root=None)
    binding = pack(workspace=workspace, services=services, loop_builder=model.loop_builder(bus))
    task = asyncio.create_task(bus.process_queue())
    try:
        return await act(binding)
    finally:
        await binding.close()
        bus.shutdown()
        await task


async def _settle(binding: Any, run_id: str, execution: Callable[[], Any], answers: Mapping[str, Any]) -> None:
    """Run ``execution`` to its end; while the Run waits for input ``answers`` has, give it and go on.

    ``start`` executes before it returns; ``rerun``, ``resume`` and ``provide_input``
    accept the Run and execute it in the background, so this waits until it settles.
    """

    settled = asyncio.Event()
    binding.add_settled_listener(lambda settled_id: settled.set() if settled_id == run_id else None, every_run=True)

    async def execute(call: Callable[[], Any]) -> None:
        settled.clear()
        try:
            await call()
        except Exception as error:
            try:
                status = binding.get_run(run_id)["run"]["status"]
            except Exception:
                status = None  # The start turned the request away: there is no Run.
            if status != "failed":
                raise error
            # The Run failed; the test reads why from the state.
        if binding.get_run(run_id)["run"]["active"]:
            await settled.wait()

    await execute(execution)
    while True:
        state = binding.get_run(run_id)
        waiting = state["waiting_input"][0] if state["waiting_input"] else None
        if state["run"]["status"] != "waiting" or waiting is None or waiting["interaction_id"] not in answers:
            return
        command = uuid5(_NAMESPACE, f"{run_id}:{waiting['input_id']}:{binding.current_version(run_id)}")
        await execute(lambda: binding.provide_input(command, run_id, input_id=waiting["input_id"],
                                                    values=_plain(answers[waiting["interaction_id"]])))


def _flow_run(pack: Pack | Callable[..., Any], entry: str, workspace: Path, binding: Any, run_id: str, model: Any) -> FlowRun:
    from manyselves.runtime.run_failure import describe_failure

    run = binding.get_run(run_id)
    state = WorkflowState.model_validate(run["state"])
    outputs = {item["id"]: item.get("value", item) for item in binding.get_outputs(run_id)["outputs"]}
    failure = None
    if state.status.value == "failed":
        failure = describe_failure(binding._load_plan(run_id), run["state"])
    events_file = workspace / "Work" / "runs" / run_id / "workflow-events.jsonl"
    events = [json.loads(line) for line in events_file.read_text(encoding="utf-8").splitlines() if line.strip()] \
        if events_file.is_file() else []
    return FlowRun(pack=pack, entry=entry, workspace=workspace, run_id=run_id, status=state.status.value,
                   failure=failure, result=outputs.get("result"), outputs=outputs, state=state,
                   version=binding.current_version(run_id), model=model if isinstance(model, ScriptedModel) else None,
                   _events=events)


async def run_flow(pack: Pack | Callable[..., Any], entry: str, request: Any, *, model: ScriptedModel, workspace: Path,
                   files: Mapping[str, bytes | str] | None = None,
                   answers_for_ask: Mapping[str, Any] | None = None) -> FlowRun:
    """Start ``entry`` with ``request`` and run it until it ends or waits for input nobody gave."""

    workspace = Path(workspace)
    for relative, content in (files or {}).items():
        target = workspace / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(content, bytes):
            target.write_bytes(content)
        else:
            target.write_text(content, encoding="utf-8")
    owner = pack.id if isinstance(pack, Pack) else f"{pack.__module__}.{pack.__qualname__}"
    command = uuid5(_NAMESPACE, f"{owner}:{entry}:{json.dumps(_plain(request), sort_keys=True, default=str)}")

    async def act(binding: Any) -> FlowRun:
        run_id = binding.run_id_for(command, entry)
        await _settle(binding, run_id, lambda: binding.start(command, entry, _plain(request)), answers_for_ask or {})
        return _flow_run(pack, entry, workspace, binding, run_id, model)

    run = await _with_binding(pack, workspace, model, act)
    if model.raised:
        raise model.raised[0]
    return run


async def resume_flow(previous: FlowRun, *, model: ScriptedModel | None = None) -> FlowRun:
    """Continue a Run that stopped (an outage), the way the supervisor does."""

    asker: Any = model if model is not None else _Guard()
    command = uuid5(_NAMESPACE, f"{previous.run_id}:resume:{previous.version}")

    async def act(binding: Any) -> FlowRun:
        await _settle(binding, previous.run_id, lambda: binding.resume(command, previous.run_id), {})
        return _flow_run(previous.pack, previous.entry, previous.workspace, binding, previous.run_id, model)

    run = await _with_binding(previous.pack, previous.workspace, asker, act)
    if isinstance(asker, _Guard) and asker.guard.asked:
        raise AssertionError(f"resumed without a model, these turns were asked: {asker.guard.asked}")
    return run


class _Guard:
    """No model: every turn asked is remembered and given no result."""

    def __init__(self) -> None:
        from .testing import ModelGuard

        self.guard = ModelGuard()

    def loop_builder(self, bus: Any) -> Callable[..., Any]:
        return self.guard.loop_builder(bus)


async def rerun_flow(previous: FlowRun, *, model: ScriptedModel | None = None,
                     change: Callable[[Path], None] | None = None,
                     answers_for_ask: Mapping[str, Any] | None = None, values: Any = None) -> FlowRun:
    """Execute the Run of ``previous`` again in place, after ``change(workspace)``; ``values`` go to
    ``Pack.rerun`` (what this version changes).

    Without ``model``, a model turn that is not replayed from its record fails the test.
    """

    if change is not None:
        change(previous.workspace)
    asker: Any = model if model is not None else _Guard()
    command = uuid5(_NAMESPACE, f"{previous.run_id}:again:{previous.version}")

    async def act(binding: Any) -> FlowRun:
        await _settle(binding, previous.run_id, lambda: binding.rerun(command, previous.run_id, values),
                      answers_for_ask or {})
        return _flow_run(previous.pack, previous.entry, previous.workspace, binding, previous.run_id, model)

    run = await _with_binding(previous.pack, previous.workspace, asker, act)
    if isinstance(asker, _Guard) and asker.guard.asked:
        raise AssertionError(f"executed again without a model, these turns were asked: {asker.guard.asked}")
    return run


__all__ = ["Fail", "FlowRun", "ModelCall", "Say", "ScriptedModel", "Submit", "UseTools", "rerun_flow", "resume_flow",
           "run_flow"]
