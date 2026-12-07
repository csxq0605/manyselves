"""A compiled pack in the runtime: its definitions, Tool implementations and start.

- ``PackCapabilitySource``: loads (compiles) the pack, again only when one of
  its files changed, so a Run picks up edited prompts the same way an
  edited YAML file is picked up;
- ``implementations``: every ``@step``, ``@tool`` and generated rule step
  as the ``dict -> value`` callable the Tool adapter calls;
- ``build_runtime_binding``: the generic binding with these, the start and
  rerun projection of ``Pack.start``, and the method map frozen per version.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Awaitable, Callable, Mapping
from contextlib import contextmanager, nullcontext
from functools import lru_cache
from inspect import isawaitable
from pathlib import Path
from typing import Any

from pydantic import BaseModel, TypeAdapter

from manyselves.kernel.definitions import CapabilityDefinition, DefinitionRegistry
from manyselves.runtime.generic_binding import run_version
from manyselves.runtime.run_store import RunStore, StoredRef, is_ref
from manyselves.runtime.tool_journal import current_scope, current_tool_call

from . import rules as rule_steps
from .compiler import METHOD_MAP_FILE, CompiledPack, build
from .compiler.contracts import _pydantic_safe, unwrap_optional
from .context import (
    RuleContext,
    RunFrame,
    StepContext,
    ToolContext,
    current_frame,
    read_stored,
    run_frame,
)
from .errors import PackRuntimeError
from .pack import Pack, RerunContext, StartContext
from .step import Step
from .tool import Tool
from .types import BusinessError, Stored, is_legacy, is_stored

_WATCHED = {".py", ".md", ".yaml", ".yml", ".json"}


class PackCapabilitySource:
    """Where a pack's definitions come from (instead of a capability.yaml)."""

    def __init__(self, pack: Pack, *, strategies: Mapping[str, str] | None = None) -> None:
        self.pack = pack
        self.id = pack.id
        self.strategies = dict(strategies or {})
        self._key: str | None = None
        self._compiled: CompiledPack | None = None

    @property
    def origin(self) -> Path:
        return self.pack.root / "pack.py"

    def _files_key(self) -> str:
        digest = hashlib.sha256()
        for path in sorted(self.pack.root.rglob("*")):
            if path.suffix in _WATCHED and "__pycache__" not in path.parts:
                stat = path.stat()
                digest.update(f"{path}:{stat.st_mtime_ns}:{stat.st_size}\n".encode())
        return digest.hexdigest()

    def compiled(self) -> CompiledPack:
        key = self._files_key()
        if self._compiled is None or key != self._key:
            self._compiled = build(self.pack, strategies=self.strategies)
            self._key = key
        return self._compiled

    def load(self) -> tuple[CapabilityDefinition, DefinitionRegistry]:
        compiled = self.compiled()
        return compiled.capability, compiled.registry


# -- values -----------------------------------------------------------------------------


@lru_cache(maxsize=None)
def _adapter(annotation: Any) -> TypeAdapter[Any]:
    return TypeAdapter(annotation)


def _arg(annotation: Any, value: Any) -> Any:
    if annotation is Any or annotation is object or is_legacy(annotation) or value is None:
        return value
    if isinstance(annotation, type) and isinstance(value, annotation):
        return value
    # A legacy contract inside the type (``Keyed[LegacySchema(...)]``, optional ones) is the kernel's to check.
    return _adapter(_pydantic_safe(annotation)).validate_python(value)


def _plain(value: Any) -> Any:
    if isinstance(value, BaseModel):
        return value.model_dump(mode="json")
    if isinstance(value, Mapping):
        return {key: _plain(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(item) for item in value]
    return value


# -- implementations ----------------------------------------------------------------------


def _payload(value: Any) -> Mapping[str, Any]:
    if isinstance(value, BaseModel):
        return value.model_dump(mode="python")
    return value if isinstance(value, Mapping) else {}


def _type_name(value: Any) -> str:
    kind = type(value)
    return f"{kind.__module__}:{kind.__qualname__}"


def _step_arg(frame: RunFrame, annotation: Any, value: Any) -> Any:
    """A step's argument; a Stored one is read back from the Run's store by its reference."""

    inner, _optional = unwrap_optional(annotation)
    if is_stored(inner) and is_ref(value):
        return read_stored(frame.run_dir, value, inner)
    return _arg(annotation, value)


def _step_result(step: Step, frame: RunFrame, value: Any) -> Any:
    """What the flow keeps of a step's result: a Stored one goes to the store, its reference stays."""

    store = RunStore(frame.run_dir)
    ref: StoredRef | None = None
    if isinstance(value, Stored):
        ref = store.put(value.model_dump(mode="json"), type_name=_type_name(value))
        result: Any = ref.as_json()
    elif is_legacy(step.returns):
        # Migration phase M: a value of a YAML contract goes to the kernel as the implementation
        # returned it, as the YAML Tool's did; the kernel checks it (and does not check a model again).
        result = value
    else:
        result = _plain(value)
    if step.publishes:
        scope = current_scope()
        if scope:
            raise PackRuntimeError(f"{step.id} 在 {scope} 里发布 {step.publishes}：具名条目整个运行只有一份，"
                                   "不能在 each 的某一项里发布")
        if ref is None:
            ref = store.put(_plain(result), type_name=_type_name(value))
        store.publish(step.publishes, ref, by=step.id, scope=scope, version=frame.version())
    return result


def _step(step: Step) -> Callable[[Any], Any]:
    params = dict(step.params)

    def call(payload: Any) -> Any:
        frame = current_frame()
        values = _payload(payload)
        args = {name: _step_arg(frame, annotation, values.get(name)) for name, annotation in params.items()}
        context = None
        if step.wants_ctx:
            context = StepContext(frame, current_scope(), legacy_files=step.legacy_files, reads=step.reads)
            args["ctx"] = context
        value = step.fn(**args)
        if isawaitable(value):  # an ``async def`` step: the kernel awaits it, in the Run's frame
            return _finish_async(step, frame, context, value)
        if context is not None:
            context.artifacts.settle()
        return _step_result(step, frame, value)

    call.__wrapped__ = step.fn  # type: ignore[attr-defined] - the step's code, for the step memo
    call.__name__ = step.fn.__name__
    # What the step memo keys a step on besides its code and arguments (``runtime.step_memo``).
    call.store_reads = step.reads  # type: ignore[attr-defined]
    call.store_step = step.id  # type: ignore[attr-defined]
    if not step.legacy_files or step.files:
        call.pure_step = {"id": step.id, "version": step.version, "reads": list(step.reads),  # type: ignore[attr-defined]
                          **({"files": list(step.files)} if step.files else {})}
    return call


async def _finish_async(step: Step, frame: RunFrame, context: StepContext | None, value: Awaitable[Any]) -> Any:
    result = await value
    if context is not None:
        context.artifacts.settle()
    return _step_result(step, frame, result)


def _tool(tool: Tool, workspace: Path) -> Callable[[Any], Any]:
    request = tool.request_type

    def call(payload: Any) -> Any:
        args: list[Any] = [_arg(request, payload)]
        kwargs = {"ctx": _tool_context(workspace, tool.reads)} if tool.wants_ctx else {}
        return _plain(tool.fn(*args, **kwargs))

    call.__wrapped__ = tool.fn  # type: ignore[attr-defined]
    call.__name__ = tool.fn.__name__
    return call


def _tool_context(workspace: Path, reads: tuple[str, ...] = ()) -> ToolContext:
    """The context of a Tool call a model makes.

    The model's turn runs in the agent's own task, outside the Run's frame:
    the Run is the one of the journaled call the Tool serves.
    """

    call = current_tool_call()
    try:
        frame = current_frame()
    except PackRuntimeError:
        if call is None:
            raise
        run_dir = workspace / "Work" / "runs" / call.run_id
        frame = RunFrame(call.run_id, workspace, version=lambda: run_version(run_dir))
    return ToolContext(frame, call.scope if call is not None else current_scope(), call, reads)


def _rule_steps(compiled: CompiledPack) -> dict[str, Callable[[Any], Any]]:
    found: dict[str, Callable[[Any], Any]] = {}
    for step in compiled.models.values():
        if not step.rules:
            continue

        def context(inputs: Mapping[str, Any], conversation_id: str | None, reads=step.reads) -> RuleContext:
            return RuleContext(current_frame(), current_scope(), inputs=inputs, conversation_id=conversation_id,
                               reads=reads)

        def checked(payload: Any, step=step, context=context) -> Any:
            return rule_steps.check(step, _payload(payload), context)

        def settled(payload: Any, step=step) -> Any:
            return rule_steps.settle(step, _payload(payload))

        def picked(payload: Any, step=step) -> Any:
            return rule_steps.pick(step, _payload(payload))

        def applied(payload: Any, step=step) -> Any:
            return rule_steps.apply_patch(step, _payload(payload))

        checked.__wrapped__ = step.rules[0].fn  # type: ignore[attr-defined]
        if step.reads or step.files:
            # Its rules read only the store, or name the Run files they read: the check is replayed by content
            # (``runtime.step_memo``).
            checked.store_reads = step.reads  # type: ignore[attr-defined]
            checked.pure_step = {"id": f"{step.id}--check", "version": None, "reads": list(step.reads),  # type: ignore[attr-defined]
                                 **({"files": list(step.files)} if step.files else {})}
        found[f"{step.id}--check"] = checked
        # Settling, picking a draft and applying a patch read only their payload and the step's options.
        options = {"keep_draft": step.keep_draft, "returns": repr(step.hints.get("return")),
                   "fix_output": repr(step.fix_output)}
        settled.__wrapped__ = rule_steps.settle  # type: ignore[attr-defined]
        settled.pure_step = {"id": f"{step.id}--settle", "version": None, "reads": [], "options": options}  # type: ignore[attr-defined]
        picked.__wrapped__ = rule_steps.pick  # type: ignore[attr-defined]
        picked.pure_step = {"id": f"{step.id}--pick", "version": None, "reads": [], "options": options}  # type: ignore[attr-defined]
        found[f"{step.id}--settle"] = settled
        found[f"{step.id}--pick"] = picked
        if step.apply_fix is not None:
            applied.__wrapped__ = step.apply_fix  # type: ignore[attr-defined]
            applied.pure_step = {"id": f"{step.id}--apply", "version": None, "reads": [], "options": options}  # type: ignore[attr-defined]
            found[f"{step.id}--apply"] = applied
    return found


def implementations(source: PackCapabilitySource, workspace: Path, services: Any = None) -> Mapping[str, Callable[[Any], Any]]:
    """The Tool implementations of the pack: legacy ones first, generated ones over them."""

    return _Implementations(source, Path(workspace), services)


class _Implementations(Mapping[str, Callable[[Any], Any]]):
    """Resolved per lookup, so a recompiled pack's new steps are found."""

    def __init__(self, source: PackCapabilitySource, workspace: Path, services: Any = None) -> None:
        self._source = source
        self._workspace = workspace
        self._services = services
        self._legacy: Mapping[str, Callable[[Any], Any]] | None = None
        self._built: tuple[int, dict[str, Callable[[Any], Any]]] | None = None

    def _all(self) -> dict[str, Callable[[Any], Any]]:
        compiled = self._source.compiled()
        if self._built is None or self._built[0] != id(compiled):
            found: dict[str, Callable[[Any], Any]] = {}
            legacy = self._source.pack.legacy
            if legacy is not None and legacy.tool_implementations is not None:
                if self._legacy is None:
                    self._legacy = legacy.tool_implementations(self._workspace, self._services)
                found.update(self._legacy)
            found.update({step_id: _step(step) for step_id, step in compiled.steps.items()})
            found.update({tool_id: _tool(tool, self._workspace) for tool_id, tool in compiled.tools.items()})
            found.update(_rule_steps(compiled))
            self._built = (id(compiled), found)
        return self._built[1]

    def __getitem__(self, key: str) -> Callable[[Any], Any]:
        return self._all()[key]

    def __iter__(self):
        return iter(self._all())

    def __len__(self) -> int:
        return len(self._all())


# -- start and rerun ----------------------------------------------------------------------


def _write_method_map(source: PackCapabilitySource, workspace: Path, run_id: str, workflow_id: str) -> None:
    maps = source.compiled().method_maps
    if workflow_id not in maps:
        return
    path = workspace / "Work" / "runs" / run_id / METHOD_MAP_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(maps[workflow_id], ensure_ascii=False, indent=1), encoding="utf-8")


def start_input(source: PackCapabilitySource, workspace: Path) -> Callable[[str, str, Any], dict[str, Any]]:
    pack = source.pack
    legacy = pack.legacy.start_input(workspace) if pack.legacy and pack.legacy.start_input else None
    entries = {flow.id for flow in pack.entrypoints}

    def project(run_id: str, workflow_id: str, values: Any, *, again: bool = False) -> dict[str, Any]:
        if workflow_id not in entries:
            if legacy is None:
                return {}
            return legacy(run_id, workflow_id, values)
        trace = source.compiled().workflows[workflow_id]
        # A legacy request contract is the kernel's to check, as before.
        request = values if is_legacy(trace.input_type) else _adapter(trace.input_type).validate_python(values)
        if pack.start is not None:
            context = StartContext(run_id=run_id, entry=workflow_id, workspace=workspace,
                                   run_dir=workspace / "Work" / "runs" / run_id, again=again)
            try:
                started = pack.start(context, request)
            except BusinessError as exc:
                raise ValueError(str(exc)) from exc
            # What start returns is the request the flow reads.
            if started is not None:
                request = started
        _write_method_map(source, workspace, run_id, workflow_id)
        return {trace.input_variable: _plain(request)}

    return project


def rerun_input(source: PackCapabilitySource, workspace: Path) -> Callable[..., dict[str, Any]]:
    pack = source.pack
    legacy = pack.legacy.rerun_input(workspace) if pack.legacy and pack.legacy.rerun_input else None
    entries = {flow.id for flow in pack.entrypoints}
    project = start_input(source, workspace)

    def again(run_id: str, workflow_id: str, values: Any, previous: dict[str, Any], archive: Path) -> dict[str, Any]:
        if workflow_id not in entries:
            if legacy is not None:
                return legacy(run_id, workflow_id, values, previous, archive)
            if values is not None:
                raise ValueError(f"{pack.id} takes no revision input")
            return previous
        trace = source.compiled().workflows[workflow_id]
        # Only an entry with run variables takes what a version changes, through Pack.rerun.
        revisable = pack.rerun is not None and bool(trace.run_variables)
        if values is not None and not revisable:
            raise ValueError(f"{pack.id} takes no revision input")
        started = project(run_id, workflow_id, previous.get(trace.input_variable), again=True)
        # The previous version's run variables; a Run started before its entry was a pack's may hold
        # variables the entry does not have, which the new version leaves out.
        kept = {name: previous[name] for name in trace.run_variables if name in previous}
        if not revisable:
            return {**started, **kept}
        context = RerunContext(run_id=run_id, entry=workflow_id, workspace=workspace,
                               run_dir=workspace / "Work" / "runs" / run_id, archive=archive, previous=kept,
                               request=started[trace.input_variable])
        try:
            given = dict(pack.rerun(context, values) or {})
        except BusinessError as exc:
            raise ValueError(str(exc)) from exc
        unknown = set(given) - set(trace.run_variables)
        if unknown:
            raise PackRuntimeError(f"{workflow_id} 没有运行变量 {'、'.join(sorted(unknown))}"
                                   f"（有：{'、'.join(trace.run_variables) or '没有'}）")
        return {**started, **{name: _plain(given.get(name)) for name in trace.run_variables}}

    return again


def build_runtime_binding(pack: Pack, *, workspace: Path, services: Any, **options: Any):
    from manyselves.runtime.generic_binding import GenericCapabilityRuntimeBinding

    workspace = Path(workspace).resolve()
    source = PackCapabilitySource(pack, strategies=options.pop("strategies", None))
    holder: dict[str, Any] = {}

    knowledge_root = getattr(services, "global_knowledge_root", None)
    run_context = pack.run_context(workspace) if pack.run_context is not None else None

    @contextmanager
    def frame(run_id: str):
        binding = holder["binding"]
        with run_frame(RunFrame(run_id, workspace, version=lambda: binding.current_version(run_id),
                                knowledge_root=Path(knowledge_root) if knowledge_root else None)) as found:
            with run_context(run_id) if run_context is not None else nullcontext():
                yield found

    frozen = tuple(dict.fromkeys((*pack.frozen_inputs, *(pack.legacy.frozen_inputs if pack.legacy else ()))))
    options.setdefault("journal_tools", pack.journal_tools)
    options.setdefault("unreported", tuple(pack.unreported))
    options.setdefault("output_files", dict(pack.output_files))
    options.setdefault("map_failures", pack.map_failures or ("legacy" if pack.legacy is not None else "strict"))
    binding = GenericCapabilityRuntimeBinding(
        capability_source=source,
        workspace=workspace,
        services=services,
        tool_implementations=implementations(source, workspace, services),
        start_input=start_input(source, workspace),
        rerun_input=rerun_input(source, workspace),
        frozen_inputs=frozen,
        run_context=frame,
        **options,
    )
    holder["binding"] = binding
    return binding


__all__ = ["PackCapabilitySource", "build_runtime_binding", "implementations", "rerun_input", "start_input"]
