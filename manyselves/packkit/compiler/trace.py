"""Executing a flow function once with symbolic values, recording what it does.

Each workflow being written has a ``WorkflowTrace``: blocks of IR nodes
(one kernel action, or a construct holding nested blocks).  ``lower.py``
flattens the blocks into the action list.  Names follow 03 §5: a call's
id is the callee's id (``-2`` for a second call in one workflow), and every
helper variable or action of the call is ``<call id>--<what>``.
"""

from __future__ import annotations

import re
import typing
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, get_args, get_origin

from pydantic import BaseModel

from ..declared import Declared, missing
from ..errors import PackDefinitionError, Site, TraceError, caller_site
from ..flow import Cond, Each, Flow, Fresh, Joined, LegacyFlow, Ref
from ..model import ModelStep
from ..step import Step
from ..types import Checked, Conversation, LegacySchema, Stored, is_legacy
from .contracts import unwrap_optional

if TYPE_CHECKING:
    from . import Tracer

_TRACE: ContextVar[WorkflowTrace | None] = ContextVar("packkit_trace", default=None)


def current_trace() -> WorkflowTrace | None:
    return _TRACE.get()


# -- IR ---------------------------------------------------------------------------


class Block:
    def __init__(self, parent: Block | None) -> None:
        self.parent = parent
        self.items: list[Any] = []
        self.fields: dict[tuple[str, tuple[str, ...]], str] = {}
        self.ended = False

    def chain(self):
        block: Block | None = self
        while block is not None:
            yield block
            block = block.parent


@dataclass
class Act:
    action: dict[str, Any]
    site: Site
    stage: str | None = None


@dataclass
class Label:
    name: str


@dataclass
class Goto:
    id: str
    label: str
    site: Site
    stage: str | None = None


@dataclass
class Branches:
    id: str
    kind: str  # "if" | "cases"
    conds: list[dict[str, Any]]
    blocks: list[Block]
    outs: list[list[str] | None]
    joins: list[str]
    result: str | None
    site: Site
    stage: str | None = None


@dataclass
class Together:
    id: str
    names: list[str]
    blocks: list[Block]
    outs: list[str]
    concurrency: int | None
    site: Site
    stage: str | None = None


@dataclass
class InOrder:
    id: str
    items: str
    item: str
    body: Block
    site: Site
    stage: str | None = None


@dataclass
class Repeat:
    id: str
    body: Block
    site: Site
    stage: str | None = None


@dataclass
class CallRecord:
    """One call of a step, a model step or a flow, or one construct: a stage of the method map."""

    stage: str
    kind: str
    target: str
    label: str
    site: Site
    workflow: str
    inputs: dict[str, str] = field(default_factory=dict)
    output: str | None = None
    actions: list[str] = field(default_factory=list)
    detail: dict[str, Any] = field(default_factory=dict)


# -- types ------------------------------------------------------------------------


def _is_model(annotation: Any) -> bool:
    return isinstance(annotation, type) and issubclass(annotation, BaseModel)


def _unchecked(annotation: Any) -> bool:
    return (
        annotation is Any
        or annotation is object
        or annotation is dict
        or is_legacy(annotation)
        or (get_origin(annotation) is dict and (get_args(annotation) or (str, Any))[1] is Any)
        or annotation is Conversation
    )


def compatible(actual: Any, expected: Any) -> bool:
    """Whether a value of type ``actual`` may be passed where ``expected`` is declared."""

    if actual is None or _unchecked(actual) or _unchecked(expected):
        return True
    if actual == expected:
        return True
    inner, optional = unwrap_optional(expected)
    if optional:
        return actual is type(None) or compatible(actual, inner)
    actual_inner, actual_optional = unwrap_optional(actual)
    if actual_optional:
        return compatible(actual_inner, expected)
    if isinstance(actual, type) and isinstance(expected, type):
        if issubclass(actual, BaseModel) and issubclass(expected, BaseModel):
            return issubclass(actual, expected)
        if actual is int and expected is float:
            return True
        return issubclass(actual, expected)
    origin_a, origin_e = get_origin(actual), get_origin(expected)
    if origin_a is not None and origin_a == origin_e:
        return all(compatible(a, e) for a, e in zip(get_args(actual), get_args(expected), strict=False))
    if origin_e is typing.Union or str(origin_e) == "<class 'types.UnionType'>":
        return any(compatible(actual, option) for option in get_args(expected))
    if _is_model(expected) and origin_a is dict:
        return True
    return False


def element_type(annotation: Any) -> tuple[Any, str | None]:
    """The item type of a list or keyed table, and which one it is."""

    inner, _optional = unwrap_optional(annotation)
    origin, args = get_origin(inner), get_args(inner)
    if origin in (list, tuple, Sequence):
        return (args[0] if args else Any), "list"
    if origin is dict:
        return (args[1] if len(args) == 2 else Any), "keyed"
    if inner in (list, tuple):
        return Any, "list"
    if inner is dict:
        return Any, "keyed"
    return Any, None


def _member_type(annotation: Any, name: str, *, item: bool, site: Site) -> Any:
    if _unchecked(annotation):
        return Any
    inner, _optional = unwrap_optional(annotation)
    if item:
        found, kind = element_type(inner)
        if kind == "keyed":
            return found
        return Any
    if _is_model(inner):
        fields = inner.model_fields
        if name not in fields:
            raise TraceError(
                "PK013", f"{inner.__name__} 没有字段 {name}", site,
                f"有：{'、'.join(fields) or '（没有字段）'}",
            )
        return fields[name].annotation
    if get_origin(inner) is dict:
        return element_type(inner)[0]
    return Any


_ASSIGNED = re.compile(r"^\s*([A-Za-z_][A-Za-z0-9_]*)\s*(?::[^=]+)?=(?!=)")


def assigned_name(site: Site) -> str | None:
    match = _ASSIGNED.match(site.text)
    return match.group(1).replace("_", "-") if match else None


# -- one workflow -------------------------------------------------------------------


class WorkflowTrace:
    """The workflow a flow (or a generated child) is being written into."""

    def __init__(self, tracer: Tracer, workflow_id: str, *, stage: str, kind: str,
                 flow: Flow | None = None, key_var: str | None = None) -> None:
        self.tracer = tracer
        self.id = workflow_id
        self.stage = stage
        self.kind = kind  # entry | subflow | each | round
        self.flow = flow
        self.key_var = key_var
        self.root = Block(None)
        self.block = self.root
        self.names: set[str] = set()
        self.counters: Counter[str] = Counter()
        self.called: Counter[str] = Counter()
        self.state: dict[str, Any] = {}
        self.var_block: dict[str, Block] = {}
        self.var_types: dict[str, Any] = {}
        self.var_stage: dict[str, str] = {}
        self.input_variable: str | None = None
        # An entry's keyword-only parameters: the Run's variables besides its request (``Pack.rerun``).
        self.run_variables: list[str] = []
        self.input_type: Any = None
        self.output_type: Any = None
        self.description = flow.description if flow is not None else ""
        self.max_iterations = flow.max_iterations if flow is not None else None
        self.tasks: list[str] = []
        self.recovery: list[str] = []
        self.interactions: list[str] = []
        self.outputs: list[str] = []
        self.repeats: list[str] = []
        self.records: list[CallRecord] = []

    # names ---------------------------------------------------------------------
    def name(self, base: str) -> str:
        candidate, number = base, 1
        while candidate in self.names:
            number += 1
            candidate = f"{base}-{number}"
        self.names.add(candidate)
        return candidate

    def counted(self, prefix: str) -> str:
        self.counters[prefix] += 1
        return self.name(f"{prefix}-{self.counters[prefix]}")

    def call_name(self, target_id: str, call_id: str | None) -> str:
        if call_id:
            if call_id in self.names:
                raise PackDefinitionError("PK003", f"调用 id {call_id} 在流程 {self.id} 里重复", caller_site())
            self.names.add(call_id)
            return call_id
        self.called[target_id] += 1
        return self.name(target_id)

    # variables -----------------------------------------------------------------
    def declare(self, var: str, type_: Any, *, block: Block | None = None, state: bool = False,
                stage: str | None = None) -> Ref[Any]:
        self.names.add(var)
        if state:
            self.state.setdefault(var, None)
        target = block or self.block
        self.var_block[var] = target
        self.var_types[var] = type_
        if stage:
            self.var_stage[var] = stage
        return Ref(self, var, type_, block=target)

    def emit(self, action: dict[str, Any], *, stage: str | None = None, site: Site | None = None) -> None:
        if self.block.ended:
            raise TraceError("PK011", "stop / again 之后的代码执行不到", site or caller_site())
        self.block.items.append(Act(action, site or caller_site(), stage))

    def materialize(self, ref: Ref[Any]) -> str:
        if ref._trace is not self:
            raise TraceError("PK011", f"{ref!r} 是别的流程里的值；要传进来，写成参数", caller_site())
        var_block = self.var_block.get(ref._var)
        if var_block is not None and var_block not in list(self.block.chain()):
            raise TraceError(
                "PK032", f"{ref._var} 在 when / together / in_order / repeat 的一个分支里产生，分支外用不到",
                caller_site(), "从分支里把它返回出来。",
            )
        if not ref._path:
            return ref._var
        key = (ref._var, ref._path)
        for block in self.block.chain():
            if key in block.fields:
                return block.fields[key]
        var = self.name(f"{ref._var}--{'-'.join(_slug(part) for part in ref._path)}")
        self.emit(
            {"id": var, "kind": "set_variable", "variable": var, "value_variable": ref._var,
             "field": ".".join(ref._path)},
            stage=self.var_stage.get(ref._var), site=ref._site,
        )
        self.block.fields[key] = var
        self.var_block[var] = self.block
        self.var_types[var] = ref._type
        if ref._var in self.var_stage:
            self.var_stage[var] = self.var_stage[ref._var]
        return var

    def member(self, ref: Ref[Any], name: str, *, item: bool = False) -> Ref[Any]:
        site = caller_site()
        type_ = _member_type(ref._type, name, item=item, site=site)
        return Ref(self, ref._var, type_, path=(*ref._path, name), block=ref._block)

    def operand(self, value: Any, *, name: str | None = None) -> tuple[str, Any]:
        """A variable holding ``value``: a Ref's variable, or a literal written now."""

        if isinstance(value, Ref):
            return self.materialize(value), value._type
        if isinstance(value, Joined):  # every branch's result, by branch name
            return self.materialize(value._ref._ref), dict
        if isinstance(value, (Cond, Each, Declared)):
            raise TraceError("PK011", f"{value!r} 不能当值传", caller_site())
        ref = self.literal(value, None, name=name)
        return ref._var, ref._type

    def literal(self, x: Any, type_: Any, *, name: str | None = None) -> Ref[Any]:
        import json

        if _holds_ref(x):
            return self.record(x, type_, name=name)
        try:
            json.dumps(x)
        except TypeError as exc:
            raise TraceError("PK011", f"字面量要能转成 JSON：{x!r}", caller_site()) from exc
        var = self.counted("lit") if name is None else self.name(name)
        self.emit({"id": var, "kind": "set_variable", "variable": var, "value": x})
        return self.declare(var, type_ if type_ is not None else (type(x) if x is not None else type(None)))

    def record(self, x: Any, type_: Any, *, name: str | None = None) -> Ref[Any]:
        """A dictionary holding flow values: the kernel's ``set_variable`` with ``value_variables``, inner ones first."""

        if not isinstance(x, Mapping) or not all(isinstance(field_, str) for field_ in x):
            raise TraceError("PK011", "流程里的值只能放进键是字符串的字典（列表里不能放）", caller_site())
        variables: dict[str, str] = {}
        for field_, item in x.items():
            if isinstance(item, (Cond, Each, Joined, Declared)):
                raise TraceError("PK011", f"{item!r} 不能当值放进字典", caller_site())
            variables[field_] = self.operand(item)[0]
        var = self.counted("rec") if name is None else self.name(name)
        self.emit({"id": var, "kind": "set_variable", "variable": var, "value_variables": variables})
        return self.declare(var, type_ if type_ is not None else dict[str, Any])

    # calls ---------------------------------------------------------------------
    def bind(self, target: Declared, args: tuple[Any, ...], kwargs: dict[str, Any]) -> dict[str, Any]:
        params = list(target.params)
        if len(args) > len(params):
            raise TraceError("PK011", f"{target.id} 只有 {len(params)} 个参数，给了 {len(args)} 个", caller_site())
        bound = dict(zip(params, args, strict=False))
        for name, value in kwargs.items():
            if name not in target.params:
                raise TraceError("PK011", f"{target.id} 没有参数 {name}（有：{'、'.join(params)}）", caller_site())
            if name in bound:
                raise TraceError("PK011", f"{target.id} 的参数 {name} 给了两次", caller_site())
            bound[name] = value
        defaults = target.defaults()
        for name in params:
            if name not in bound:
                if name in defaults:
                    bound[name] = defaults[name]
                else:
                    raise TraceError("PK011", f"调用 {target.id} 缺参数 {name}", caller_site())
        return {name: bound[name] for name in params}

    def _arguments(self, target: Declared, bound: Mapping[str, Any], call: str) -> dict[str, str]:
        variables: dict[str, str] = {}
        for name, actual in bound.items():
            expected = target.params[name]
            var, type_ = self.operand(actual, name=None)
            if not compatible(type_, expected):
                raise TraceError(
                    "PK012", f"{target.id} 的参数 {name} 要 {_show(expected)}，传进来的是 {_show(type_)}",
                    caller_site(),
                )
            variables[name] = var
        return variables

    def call(self, target: Declared, args: tuple[Any, ...], kwargs: dict[str, Any]) -> Any:
        kwargs = dict(kwargs)
        call_id = kwargs.pop("call_id", None)
        conversation = kwargs.pop("conversation", None) if isinstance(target, ModelStep) else None
        self.tracer.used(target)
        site = caller_site()
        bound = self.bind(target, args, kwargs)
        if isinstance(target, Flow):
            return self._call_flow(target, bound, call_id, site)
        call = self.call_name(target.id, call_id)
        stage = f"{self.stage}/{call}"
        variables = self._arguments(target, bound, call)
        if isinstance(target, Step):
            return self._call_step(target, variables, call, stage, site)
        assert isinstance(target, ModelStep)
        return self._call_model(target, variables, conversation, call, stage, site)

    def _record(self, record: CallRecord, at: int | None = None) -> CallRecord:
        """Add a stage; a construct's stage goes before the stages of the calls inside it (``at``)."""

        self.records.insert(len(self.records) if at is None else at, record)
        return record

    def _call_step(self, step: Step, variables: dict[str, str], call: str, stage: str, site: Site) -> Ref[Any]:
        returns = step.returns
        if missing(returns):
            raise PackDefinitionError("PK001", f"程序步骤 {step.id} 没有返回值注解", step.site,
                                      "写上返回类型；只写交付物的写 -> None。")
        if variables:
            binding: dict[str, Any] = {"input_variables": dict(variables)}
        else:  # a step that reads only its Run: the kernel still wants an input
            binding = {"input_variable": self.literal({}, dict, name=f"{call}--input")._var}
        self.emit({"id": call, "kind": "invoke_tool", "tool": step.id, **binding, "output_variable": call},
                  stage=stage, site=site)
        self._record(CallRecord(stage, "step", step.id, step.description, site, self.id,
                                inputs=self._sources(variables), output=call,
                                detail={"legacy_files": step.legacy_files}))
        self.tracer.step_results.setdefault(step.id, []).append((self, call))
        return self.declare(call, returns, stage=stage)

    def _call_model(self, step: ModelStep, variables: dict[str, str], conversation: Any, call: str,
                    stage: str, site: Site) -> Ref[Any]:
        spec = self.tracer.model_spec(step)
        if conversation is None:
            conversation_var = self.name(f"{call}--conversation")
            self.emit({"id": conversation_var, "kind": "create_conversation", "agent": spec.agent,
                       "conversation_key": call, **({"key_variable": self.key_var} if self.key_var else {}),
                       "mode": "run", "output_variable": conversation_var}, stage=stage, site=site)
            self.declare(conversation_var, Conversation)
        elif isinstance(conversation, Ref):
            conversation_var = self.materialize(conversation)
        else:
            raise TraceError("PK011", f"{step.id} 的 conversation= 要给对话（conversation / fork 的结果）", site)
        if spec.single_input:
            (input_var,) = variables.values()
        else:
            input_var = self.name(f"{call}--input")
            self.emit({"id": input_var, "kind": "set_variable", "variable": input_var,
                       "value_variables": dict(variables)}, stage=stage, site=site)
            self.declare(input_var, dict)
        self._use_task(spec.task_id, spec.recovery)
        output = call if not step.rules else self.name(f"{call}--draft")
        self.emit({"id": call, "kind": "invoke_agent", "agent": spec.agent, "task": spec.task_id,
                   "conversation_variable": conversation_var, "input_variable": input_var,
                   "output_variable": output}, stage=stage, site=site)
        self._record(CallRecord(stage, "model", step.id, step.description, site, self.id,
                                         inputs=self._sources(variables), output=call,
                                         detail={"agent": spec.agent, "conversation": conversation_var,
                                                 "rules": [rule.id for rule in step.rules],
                                                 "fix_rounds": step.fix_rounds}))
        if not step.rules:
            return self.declare(call, spec.output, stage=stage)
        self.declare(output, spec.output, stage=stage)
        self._lower_rules(step, spec, call, output, input_var, conversation_var, stage, site)
        return self.declare(call, Checked[spec.output], stage=stage)  # type: ignore[valid-type]

    def _lower_rules(self, step: ModelStep, spec: Any, call: str, draft: str, input_var: str,
                     conversation_var: str, stage: str, site: Site) -> None:
        """The check, fix rounds and settle of a model step with rules (02 §4)."""

        # fix_rounds=0: the rules only check, and settle keeps the draft with its problems.
        round_workflow = self.tracer.round_workflow(step, spec) if step.fix_rounds else None
        zero = self.literal(0, int, name=f"{call}--round0")._var
        check = self.name(f"{call}--check")
        self.emit({"id": check, "kind": "invoke_tool", "tool": f"{step.id}--check",
                   "input_variables": {"value": draft, "input": input_var, "round": zero,
                                       "conversation": conversation_var},
                   "output_variable": check}, stage=stage, site=site)
        current_draft, current_check = draft, check
        settle_inputs = {"draft": draft, "draft_check": check}
        rounds = step.fix_rounds
        for number in range(1, rounds + 1):
            suffix = "" if rounds == 1 else f"-{number}"
            requests = self.name(f"{call}--requests{suffix}")
            self.emit({"id": requests, "kind": "set_variable", "variable": requests,
                       "value_variable": current_check, "field": "requests"}, stage=stage, site=site)
            round_var = self.literal(number, int, name=f"{call}--round{number}")._var
            results, errors = self.name(f"{call}--rounds{suffix}"), self.name(f"{call}--round-errors{suffix}")
            self.emit({"id": self.name(f"{call}--fix{suffix}"), "kind": "map", "items_variable": requests,
                       "key_field": "key", "workflow": round_workflow,
                       "input_variables": {"conversation": conversation_var, "draft": current_draft,
                                           "input": input_var, "round": round_var},
                       "output_variable": results, "errors_variable": errors, "max_concurrency": 1},
                      stage=stage, site=site)
            settle_inputs[f"rounds{suffix}"] = results
            settle_inputs[f"round_errors{suffix}"] = errors
            if number < rounds:
                picked = self.name(f"{call}--pick-{number}")
                self.emit({"id": picked, "kind": "invoke_tool", "tool": f"{step.id}--pick",
                           "input_variables": {"draft": current_draft, "draft_check": current_check,
                                               "rounds": results},
                           "output_variable": picked}, stage=stage, site=site)
                current_draft = self.name(f"{picked}--value")
                self.emit({"id": current_draft, "kind": "set_variable", "variable": current_draft,
                           "value_variable": picked, "field": "value"}, stage=stage, site=site)
                current_check = self.name(f"{picked}--check")
                self.emit({"id": current_check, "kind": "set_variable", "variable": current_check,
                           "value_variable": picked, "field": "check"}, stage=stage, site=site)
        self.emit({"id": f"{call}--settle", "kind": "invoke_tool", "tool": f"{step.id}--settle",
                   "input_variables": settle_inputs, "output_variable": call}, stage=stage, site=site)
        self.names.add(f"{call}--settle")

    def _call_flow(self, flow: Flow, bound: Mapping[str, Any], call_id: str | None, site: Site) -> Ref[Any]:
        workflow_id = self.tracer.subflow(flow, stage=f"{self.stage}/{call_id or flow.id}")
        call = self.call_name(flow.id, call_id)
        stage = f"{self.stage}/{call}"
        variables = self._arguments(flow, bound, call)
        if id(flow) in self.tracer.called_flows and flow.input_variable:
            # A flow the YAML calls by id reads its one parameter where the YAML puts it.
            variables = {flow.input_variable: var for var in variables.values()}
        self.emit({"id": call, "kind": "subworkflow", "workflow": workflow_id,
                   "input_variables": dict(variables), "output_variable": call}, stage=stage, site=site)
        self._record(CallRecord(stage, "flow", flow.id, flow.description, site, self.id,
                                inputs=self._sources(variables), output=call,
                                detail={"workflow": workflow_id}))
        returns = flow.returns
        return self.declare(call, Any if missing(returns) else returns, stage=stage)

    def choose(self, choice: Any, args: tuple[Any, ...], kwargs: dict[str, Any]) -> Any:
        selected = self.tracer.choice(choice)
        kwargs = dict(kwargs)
        kwargs.setdefault("call_id", choice.id)
        return self.call(choice.options[selected], args, kwargs)

    def _sources(self, variables: Mapping[str, str]) -> dict[str, str]:
        return {name: self.var_stage.get(var, var) for name, var in variables.items()}

    def _use_task(self, task_id: str, recovery: str | None) -> None:
        if task_id not in self.tasks:
            self.tasks.append(task_id)
        if recovery and recovery not in self.recovery:
            self.recovery.append(recovery)

    # constructs ----------------------------------------------------------------
    def _cond(self, cond: Cond) -> dict[str, Any]:
        if not isinstance(cond, Cond):
            raise TraceError("PK010", "when / cases 的条件要写成 ref == 值、ref.truthy() 这样", caller_site())
        return {"variable": self.materialize(cond.ref), "operator": cond.operator, "value": cond.value}

    def _in_block(self, fn: Callable[[], Any], block: Block) -> Any:
        outer = self.block
        self.block = block
        try:
            return fn()
        finally:
            self.block = outer

    def _branch_values(self, result: Any, block: Block) -> list[str] | None:
        if block.ended:
            return None
        outer = self.block
        self.block = block
        try:
            if result is None:
                return []
            values = list(result) if isinstance(result, tuple) else [result]
            return [self.operand(item)[0] for item in values]
        finally:
            self.block = outer

    def branch(self, kind: str, conds: Sequence[Cond], fns: Sequence[Callable[[], Any]], call_id: str | None) -> Any:
        site = caller_site()
        materialized = [self._cond(cond) for cond in conds]
        node_id = self.call_name("when" if kind == "if" else "cases", call_id) if call_id else self.counted(
            "when" if kind == "if" else "cases")
        blocks, outs, raw = [], [], []
        first_record = len(self.records)
        for fn in fns:
            block = Block(self.block)
            result = self._in_block(fn, block)
            blocks.append(block)
            raw.append(result)
            outs.append(self._branch_values(result, block))
        shapes = {len(values) for values in outs if values is not None}
        if len(shapes) > 1:
            raise TraceError("PK014", "when / cases 的各支返回的结构不同（个数不一样）", site,
                             "各支都返回 None，或都返回一个值，或都返回同样长的元组。")
        width = shapes.pop() if shapes else 0
        joins = [self.name(f"{node_id}--out-{index}") for index in range(width)]
        types_ = [_join_type([self.var_types.get(values[index]) for values in outs if values is not None])
                  for index in range(width)]
        for index, type_ in enumerate(types_):
            if type_ is _CLASH:
                raise TraceError("PK014", f"when / cases 各支第 {index + 1} 个返回值的类型不同", site)
        tuple_result = any(isinstance(item, tuple) for item in raw)
        result_var = node_id if width and not tuple_result else None
        stage = f"{self.stage}/{node_id}"
        self.block.items.append(Branches(node_id, kind, materialized, blocks, outs, joins, result_var, site, stage))
        label = " / ".join(_condition_text(cond) for cond in materialized)
        self._record(CallRecord(stage, "when" if kind == "if" else "cases", node_id, label, site, self.id,
                                inputs={str(index): cond["variable"] for index, cond in enumerate(materialized)},
                                output=result_var,
                                detail={"branches": ["then", "else"] if kind == "if" else
                                        [*(f"case-{index + 1}" for index in range(len(conds))), "default"]}),
                     at=first_record)
        if all(values is None for values in outs):
            self.block.ended = True
            return None
        for join, type_ in zip(joins, types_, strict=True):
            self.declare(join, type_)
        if not width:
            return None
        if tuple_result:
            return tuple(Ref(self, join, type_, block=self.block) for join, type_ in zip(joins, types_, strict=True))
        return self.declare(result_var, types_[0])

    def together(self, branches: Mapping[str, Callable[[], Any]], *, call_id: str | None, concurrency: int | None) -> Joined:
        site = caller_site()
        node_id = self.call_name("together", call_id) if call_id else self.counted("together")
        names, blocks, outs, types_ = [], [], [], {}
        first_record = len(self.records)
        for name, fn in branches.items():
            block = Block(self.block)
            result = self._in_block(fn, block)
            if block.ended:
                raise TraceError("PK011", f"together 的分支 {name} 不能 stop / again", site)
            if isinstance(result, tuple):
                raise TraceError("PK014", f"together 的分支 {name} 只能返回一个值", site)
            outer = self.block
            self.block = block
            try:
                var = self.operand(result, name=f"{node_id}--{_slug(name)}")[0] if result is not None else \
                    self.literal(None, type(None), name=f"{node_id}--{_slug(name)}")._var
            finally:
                self.block = outer
            names.append(name)
            blocks.append(block)
            outs.append(var)
            types_[name] = self.var_types.get(var, Any)
        stage = f"{self.stage}/{node_id}"
        self.block.items.append(Together(node_id, names, blocks, outs, concurrency, site, stage))
        self._record(CallRecord(stage, "together", node_id, "together: " + ", ".join(names), site, self.id,
                                output=node_id, detail={"branches": list(names)}), at=first_record)
        ref = self.declare(node_id, dict)
        return Joined(_TypedJoin(ref, types_), names)

    def each(self, items: Ref[Any], fn: Declared | LegacyFlow, *, key: str | None, where: Sequence[dict[str, Any]],
             concurrency: int | None, lead_seconds: float | None, fork_from: Ref[Any] | None,
             fork_key: str | None, collect: bool, call_id: str | None, inputs: dict[str, Any]) -> Each[Any]:
        site = caller_site()
        if not isinstance(items, Ref):
            raise TraceError("PK011", "each 的第一个参数要是流程里的值", site)
        if isinstance(fn, LegacyFlow):
            if fork_from is not None:
                raise TraceError("PK011", f"each 调旧流程 {fn.id} 时不能给 fork_from：旧流程自己分叉", site)
            return self._each_legacy(items, fn, key=key, where=where, concurrency=concurrency,
                                     lead_seconds=lead_seconds, collect=collect, call_id=call_id, inputs=inputs,
                                     site=site)
        if not isinstance(fn, (Step, ModelStep, Flow)):
            raise TraceError("PK011", "each 的第二个参数要是 @step、@model_step、@flow 或 LegacyFlow", site)
        if isinstance(fn, Flow) and id(fn) in self.tracer.called_flows:
            if fork_from is not None:
                raise TraceError("PK011", f"each 调 YAML 也调的流程 {fn.id} 时不能给 fork_from", site)
            return self._each_called(items, fn, key=key, where=where, concurrency=concurrency,
                                     lead_seconds=lead_seconds, collect=collect, call_id=call_id, inputs=inputs,
                                     site=site)
        self.tracer.used(fn)
        item_type, shape = element_type(items._type)
        if shape == "list" and not key:
            raise TraceError("PK015", "each 遍历的是列表，要用 key= 指定哪个字段当键", site,
                             "例如 each(plan.questions, investigate, key=\"key\")。")
        items_var = self.materialize(items)
        call = self.call_name(fn.id, call_id)
        stage = f"{self.stage}/{call}"
        child_id = self.tracer.workflow_id(f"{self.id.split('/')[-1]}--{call}")
        params = list(fn.params)
        if not params:
            raise TraceError("PK011", f"each 的 {fn.id} 至少要有一个参数接收这一项", site)
        wants_key = "key" in fn.params or fork_from is not None or (
            isinstance(fn, ModelStep) and fork_from is None and "conversation" not in inputs)
        child = WorkflowTrace(self.tracer, child_id, stage=f"{stage}[*]", kind="each", flow=None,
                              key_var="key" if wants_key else None)
        child.description = f"each item of {items_var}: {fn.id}"
        child.max_iterations = fn.max_iterations if isinstance(fn, Flow) else None
        input_variables: dict[str, str] = {}
        bound: dict[str, Any] = {params[0]: child.declare("item", item_type, state=True)}
        if wants_key:
            key_ref = child.declare("key", str, state=True)
            if "key" in fn.params:
                bound["key"] = key_ref
        conversation_param = "conversation" if (
            isinstance(fn, ModelStep) or (isinstance(fn, Flow) and "conversation" in fn.params)) else None
        if fork_from is not None:
            input_variables["fork_from"] = self.materialize(fork_from)
            source = child.declare("fork_from", Conversation, state=True)
            if conversation_param is None:
                raise TraceError("PK011", f"each 给了 fork_from，但 {fn.id} 不接收对话", site)
            conversation_var = child.name("conversation")
            child.emit({"id": conversation_var, "kind": "fork_conversation", "source_variable": source._var,
                        "conversation_key": fork_key or fn.id, "key_variable": "key", "mode": "run",
                        "output_variable": conversation_var}, stage=f"{stage}[*]", site=site)
            bound[conversation_param] = child.declare(conversation_var, Conversation)
        for name, actual in inputs.items():
            if name in bound or name == "item":
                raise TraceError("PK011", f"each 的输入 {name} 和这一项或键重名", site)
            if name != conversation_param and name not in fn.params:
                raise TraceError("PK011", f"{fn.id} 没有参数 {name}", site)
            if name == "key":
                raise TraceError("PK011", "each 的输入不能叫 key", site)
            if isinstance(actual, Ref):
                parent_var = self.materialize(actual)
                type_ = actual._type
            else:
                literal = self.literal(actual, None)
                parent_var, type_ = literal._var, literal._type
            input_variables[name] = parent_var
            bound[name] = child.declare(name, type_, state=True)
        token = _TRACE.set(child)
        try:
            if isinstance(fn, Flow):
                self.tracer.enter(fn)
                try:
                    missing_params = [p for p in params if p not in bound and p not in fn.defaults()]
                    if missing_params:
                        raise TraceError("PK011", f"each 的 {fn.id} 缺参数：{'、'.join(missing_params)}（用 each(..., 名字=值) 传进去）", site)
                    result = fn.fn(**{name: value for name, value in bound.items() if name in fn.params})
                finally:
                    self.tracer.leave(fn)
                result_type = fn.returns if not missing(fn.returns) else Any
            else:
                kwargs = {name: value for name, value in bound.items() if name != conversation_param}
                if conversation_param and conversation_param in bound:
                    kwargs["conversation"] = bound[conversation_param]
                kwargs["call_id"] = fn.id
                result = child.call(fn, (), kwargs)
                result_type = result._type if isinstance(result, Ref) else Any
            child.finish(result, site)
            # Each item's result is checked against its type when the item ends, as a YAML item workflow's
            # output_contract is.
            if result_type is not Any and result_type is not None:
                child.output_type = result_type
        finally:
            _TRACE.reset(token)
        self.tracer.add_workflow(child)
        action: dict[str, Any] = {"id": call, "kind": "map", "items_variable": items_var}
        if key:
            action["key_field"] = key
        if where:
            action["where"] = [dict(condition) for condition in where]
        action.update({"workflow": child_id, "item_input_variable": "item"})
        if wants_key:
            action["key_input_variable"] = "key"
        action.update({"input_variables": input_variables, "output_variable": call})
        return self._emit_map(action, fn, items_var, child_id, input_variables, result_type, key=key,
                              concurrency=concurrency, lead_seconds=lead_seconds, collect=collect, call=call,
                              stage=stage, site=site)

    def _emit_map(self, action: dict[str, Any], fn: Declared | LegacyFlow, items_var: str, workflow: str,
                  input_variables: dict[str, str], result_type: Any, *, key: str | None, concurrency: int | None,
                  lead_seconds: float | None, collect: bool, call: str, stage: str, site: Site) -> Each[Any]:
        if collect:
            action["errors_variable"] = self.name(f"{call}--errors")
        if concurrency is not None:
            action["max_concurrency"] = concurrency
        if lead_seconds is not None:
            action["lead_seconds"] = lead_seconds
        self.emit(action, stage=stage, site=site)
        self._record(CallRecord(stage, "each", fn.id, f"each {fn.description}", site, self.id,
                                inputs={"items": self.var_stage.get(items_var, items_var),
                                        **self._sources(input_variables)},
                                output=call, detail={"workflow": workflow, "key": key, "concurrency": concurrency,
                                                     "items": items_var}))
        results = self.declare(call, dict[str, result_type], stage=stage)
        errors = self.declare(f"{call}--errors", dict[str, str], stage=stage) if collect else None
        return Each(results, errors)

    def _each_legacy(self, items: Ref[Any], fn: LegacyFlow, *, key: str | None, where: Sequence[dict[str, Any]],
                     concurrency: int | None, lead_seconds: float | None, collect: bool, call_id: str | None,
                     inputs: dict[str, Any], site: Site) -> Each[Any]:
        """A map over a YAML item workflow, by its id: what the YAML map wrote."""

        from manyselves.kernel.definitions import DefinitionKind

        definition = self.tracer.base.get(DefinitionKind.WORKFLOW, fn.id)
        if definition is None:
            raise PackDefinitionError("PK030", f"旧流程 {fn.id} 不在旧 YAML 定义里", site)
        _item_type, shape = element_type(items._type)
        if shape == "list" and not key:
            raise TraceError("PK015", "each 遍历的是列表，要用 key= 指定哪个字段当键", site)
        items_var = self.materialize(items)
        call = self.call_name(fn.id, call_id)
        stage = f"{self.stage}/{call}"
        input_variables = {name: self.operand(actual)[0] for name, actual in inputs.items()}
        action: dict[str, Any] = {"id": call, "kind": "map", "items_variable": items_var}
        if key:
            action["key_field"] = key
        if where:
            action["where"] = [dict(condition) for condition in where]
        action.update({"workflow": fn.id, "item_input_variable": "item"})
        if fn.key:
            action["key_input_variable"] = fn.key
        action.update({"input_variables": input_variables, "output_variable": call})
        result_type = LegacySchema(definition.output_contract) if definition.output_contract else Any
        return self._emit_map(action, fn, items_var, fn.id, input_variables, result_type, key=key,
                              concurrency=concurrency, lead_seconds=lead_seconds, collect=collect, call=call,
                              stage=stage, site=site)

    def _each_called(self, items: Ref[Any], fn: Flow, *, key: str | None, where: Sequence[dict[str, Any]],
                     concurrency: int | None, lead_seconds: float | None, collect: bool, call_id: str | None,
                     inputs: dict[str, Any], site: Site) -> Each[Any]:
        """A map over a flow the YAML also calls by id (``LegacyYaml.called``): that one workflow, not a copy.

        The flow keeps its workflow id, which the run page and the recordings know it by; it reads the
        item under its first parameter, the key under ``item_key`` (or ``key``) when it takes one, and
        every other input under the parameter of its name, as it does when the YAML calls it.
        """

        self.tracer.used(fn)
        _item_type, shape = element_type(items._type)
        if shape == "list" and not key:
            raise TraceError("PK015", "each 遍历的是列表，要用 key= 指定哪个字段当键", site)
        params = list(fn.params)
        if not params:
            raise TraceError("PK011", f"each 的 {fn.id} 至少要有一个参数接收这一项", site)
        item_param = fn.input_variable if len(params) == 1 and fn.input_variable else params[0]
        key_param = next((name for name in ("item_key", "key") if name in fn.params), None)
        for name in inputs:
            if name not in fn.params or name in (params[0], key_param):
                raise TraceError("PK011", f"{fn.id} 没有可另给的参数 {name}", site)
        missing_params = [p for p in params[1:] if p not in inputs and p != key_param and p not in fn.defaults()]
        if missing_params:
            raise TraceError("PK011", f"each 的 {fn.id} 缺参数：{'、'.join(missing_params)}（用 each(..., 名字=值) 传进去）",
                             site)
        items_var = self.materialize(items)
        call = self.call_name(fn.id, call_id)
        stage = f"{self.stage}/{call}"
        input_variables = {name: self.operand(actual)[0] for name, actual in inputs.items()}
        workflow_id = self.tracer.subflows[id(fn)]
        action: dict[str, Any] = {"id": call, "kind": "map", "items_variable": items_var}
        if key:
            action["key_field"] = key
        if where:
            action["where"] = [dict(condition) for condition in where]
        action.update({"workflow": workflow_id, "item_input_variable": item_param})
        if key_param:
            action["key_input_variable"] = key_param
        action.update({"input_variables": input_variables, "output_variable": call})
        result_type = Any if missing(fn.returns) or fn.returns is None else fn.returns
        return self._emit_map(action, fn, items_var, workflow_id, input_variables, result_type, key=key,
                              concurrency=concurrency, lead_seconds=lead_seconds, collect=collect, call=call,
                              stage=stage, site=site)

    def in_order(self, items: Ref[Any], fn: Declared, *, conversation: Any, fresh: bool, start: Any,
                 call_id: str | None, inputs: dict[str, Any]) -> Ref[Any]:
        site = caller_site()
        self.tracer.used(fn)
        item_type, _shape = element_type(items._type)
        items_var = self.materialize(items)
        call = self.call_name(fn.id, call_id)
        stage = f"{self.stage}/{call}"
        if start is None:
            self.emit({"id": f"{call}--start", "kind": "set_variable", "variable": call, "value": []},
                      stage=stage, site=site)
        else:
            self.emit({"id": f"{call}--start", "kind": "set_variable", "variable": call,
                       "value_variable": self.operand(start)[0]}, stage=stage, site=site)
        self.names.update({call, f"{call}--start"})
        item_var = self.name(f"{call}--item")
        body = Block(self.block)
        outer = self.block
        self.block = body
        try:
            item_ref = self.declare(item_var, item_type)
            conversation_ref = None
            if isinstance(conversation, Fresh) or (fresh and isinstance(conversation, Ref)):
                if isinstance(conversation, Fresh):
                    agent, key, mode = self.tracer.agent_id(conversation.agent), conversation.key, conversation.mode
                    out_var = self.name(f"{call}--conversation")
                else:
                    spec = conversation._conversation
                    if not spec:
                        raise TraceError("PK011", "fresh=True 的 conversation 要是 conversation(...) 新建的对话", site)
                    agent, key, mode = spec["agent"], spec["key"], spec["mode"]
                    out_var = self.materialize(conversation)
                self.emit({"id": self.name(f"{call}--fresh"), "kind": "reset_conversation", "agent": agent,
                           "conversation_key": key, **({"key_variable": self.key_var} if self.key_var else {}),
                           "mode": mode, "output_variable": out_var}, stage=stage, site=site)
                conversation_ref = self.declare(out_var, Conversation)
            elif isinstance(conversation, Ref):
                conversation_ref = conversation
            kwargs = dict(inputs)
            params = list(fn.params)
            takes_conversation = isinstance(fn, ModelStep) or (isinstance(fn, Flow) and "conversation" in fn.params)
            if conversation_ref is not None and takes_conversation:
                kwargs["conversation"] = conversation_ref
            if isinstance(fn, Flow):
                self.tracer.enter(fn)
                try:
                    bound = {params[0]: item_ref, **{k: v for k, v in kwargs.items() if k in fn.params}}
                    for name in params:
                        if name not in bound and name not in fn.defaults():
                            raise TraceError("PK011", f"in_order 的 {fn.id} 缺参数 {name}", site)
                    result = fn.fn(**bound)
                finally:
                    self.tracer.leave(fn)
            else:
                result = self.call(fn, (item_ref,), {**kwargs, "call_id": f"{call}--{fn.id}"})
            value_var = self.operand(result)[0] if result is not None else self.literal(None, type(None))._var
            self.emit({"id": self.name(f"{call}--append"), "kind": "append_variable", "variable": call,
                       "value_variable": value_var}, stage=stage, site=site)
            result_type = self.var_types.get(value_var, Any)
        finally:
            self.block = outer
        self.block.items.append(InOrder(call, items_var, item_var, body, site, stage))
        self._record(CallRecord(stage, "in_order", fn.id, f"in order: {fn.description}", site, self.id,
                                inputs={"items": self.var_stage.get(items_var, items_var)}, output=call,
                                detail={"items": items_var}))
        return self.declare(call, list[result_type], stage=stage)

    def repeat(self, body_fn: Callable[[Ref[Any]], Any], *, start: Any, call_id: str | None) -> Ref[Any]:
        site = caller_site()
        node_id = self.call_name("repeat", call_id) if call_id else self.counted("repeat")
        carried = self.name(f"{node_id}--carried")
        start_var, start_type = self.operand(start)
        stage = f"{self.stage}/{node_id}"
        self.emit({"id": f"{node_id}--start", "kind": "set_variable", "variable": carried,
                   "value_variable": start_var}, site=site, stage=stage)
        self.names.add(f"{node_id}--start")
        self.declare(carried, start_type)
        body = Block(self.block)
        outer = self.block
        self.block = body
        self.repeats.append(node_id)
        first_record = len(self.records)
        try:
            result = body_fn(Ref(self, carried, start_type, block=outer))
            value_var = None
            if not body.ended:
                value_var = self.operand(result)[0] if result is not None else self.literal(None, type(None))._var
                self.emit({"id": f"{node_id}--result", "kind": "set_variable", "variable": node_id,
                           "value_variable": value_var}, site=site, stage=stage)
        finally:
            self.repeats.pop()
            self.block = outer
        self.names.update({node_id, f"{node_id}--result"})
        self.block.items.append(Repeat(node_id, body, site, stage))
        self._record(CallRecord(stage, "repeat", node_id, "repeat", site, self.id,
                                inputs={"start": start_var}, output=node_id), at=first_record)
        return self.declare(node_id, self.var_types.get(value_var, Any) if value_var else Any)

    def again(self, next_value: Any) -> None:
        site = caller_site()
        if not self.repeats:
            raise TraceError("PK011", "again 只能写在 repeat 的循环体里", site)
        node_id = self.repeats[-1]
        var, _type = self.operand(next_value)
        stage = f"{self.stage}/{node_id}"
        self.emit({"id": self.name(f"{node_id}--again"), "kind": "set_variable",
                   "variable": f"{node_id}--carried", "value_variable": var}, site=site, stage=stage)
        self.block.items.append(Goto(self.name(f"{node_id}--loop"), f"{node_id}::top", site, stage))
        self.block.ended = True

    def stop(self, message: str) -> None:
        site = caller_site()
        if not isinstance(message, str) or not message:
            raise TraceError("PK011", "stop 要给一句说明（字符串）", site)
        node_id = self.counted("stop")
        stage = f"{self.stage}/{node_id}"
        self.emit({"id": node_id, "kind": "fail_workflow", "message": message}, site=site, stage=stage)
        self._record(CallRecord(stage, "stop", node_id, message, site, self.id))
        self.block.ended = True

    def conversation(self, op: str, target: Any, *, key: str, mode: str, item_key: Ref[Any] | None) -> Ref[Any]:
        site = caller_site()
        name = self.name(assigned_name(site) or f"{op}-{key}")
        action: dict[str, Any] = {"id": name}
        if op == "fork":
            if not isinstance(target, Ref):
                raise TraceError("PK011", "fork 的第一个参数要是一个对话", site)
            action.update({"kind": "fork_conversation", "source_variable": self.materialize(target)})
            agent = (target._conversation or {}).get("agent")
        else:
            agent = self.tracer.agent_id(target)
            action.update({"kind": "create_conversation" if op == "create" else "resolve_conversation",
                           "agent": agent})
        action["conversation_key"] = key
        key_var = self.materialize(item_key) if item_key is not None else self.key_var
        if key_var:
            action["key_variable"] = key_var
        action.update({"mode": mode, "output_variable": name})
        self.emit(action, stage=f"{self.stage}/{name}", site=site)
        ref = self.declare(name, Conversation)
        object.__setattr__(ref, "_conversation", {"agent": agent, "key": key, "mode": mode})
        return ref

    def ask(self, interaction: Any, call_id: str | None = None) -> Ref[Any]:
        site = caller_site()
        if self.kind == "each":
            raise TraceError("PK018", "ask 不能写在 each 里：一项不能停下来等人", site,
                             "把要人定的事放到 each 前后。")
        self.tracer.used(interaction)
        name = self.call_name(interaction.id, call_id) if call_id else self.name(f"ask-{interaction.id}")
        self.emit({"id": name, "kind": "request_input", "interaction": interaction.id, "output_variable": name},
                  stage=f"{self.stage}/{name}", site=site)
        if interaction.id not in self.interactions:
            self.interactions.append(interaction.id)
        self._record(CallRecord(f"{self.stage}/{name}", "ask", interaction.id, interaction.title, site, self.id,
                                output=name))
        return self.declare(name, interaction.type, stage=f"{self.stage}/{name}")

    def publish(self, output: Any, ref: Any, name: str | None, call_id: str | None = None) -> None:
        site = caller_site()
        self.tracer.used(output)
        var, type_ = self.operand(ref)
        if output.type is not None and not compatible(type_, output.type):
            raise TraceError("PK012", f"发布 {output.id} 要 {_show(output.type)}，给的是 {_show(type_)}", site)
        action_id = self.call_name(output.id, call_id) if call_id else self.name(f"publish-{output.id}")
        self.emit({"id": action_id, "kind": "publish_result", "output": output.id, "input_variable": var,
                   "output_name": name or output.id}, stage=f"{self.stage}/{action_id}", site=site)
        if output.id not in self.outputs:
            self.outputs.append(output.id)
        self._record(CallRecord(f"{self.stage}/{action_id}", "publish", output.id, output.label, site, self.id,
                                inputs={"value": self.var_stage.get(var, var)}))

    def finish(self, result: Any, site: Site) -> str:
        if self.block is not self.root:
            raise TraceError("PK011", "流程在分支里返回了", site)
        if self.root.ended:
            return ""
        if isinstance(result, tuple):
            raise TraceError("PK014", "流程只能返回一个值（要返回几样，用一个类型装起来）", site)
        var = self.operand(result)[0] if result is not None else self.literal(None, type(None), name="result")._var
        end = self.name("finish")
        self.emit({"id": end, "kind": "end_workflow", "output_variable": var, "output_name": "result"}, site=site)
        return var


class _TypedJoin:
    """Field access on a ``together`` result, typed per branch."""

    def __init__(self, ref: Ref[Any], types_: Mapping[str, Any]) -> None:
        self._ref = ref
        self._types = dict(types_)

    def __getattr__(self, name: str) -> Ref[Any]:
        ref = self._ref
        return Ref(ref._trace, ref._var, self._types.get(name, Any), path=(name,), block=ref._block)


_CLASH = object()


def _join_type(types_: list[Any]) -> Any:
    present = [type_ for type_ in types_ if type_ is not None]
    if not present:
        return Any
    concrete = [type_ for type_ in present if type_ is not type(None)]
    if not concrete:
        return type(None)
    first = concrete[0]
    for other in concrete[1:]:
        if not (compatible(other, first) or compatible(first, other)):
            return _CLASH
    if len(concrete) < len(present):
        return first | None
    return first


def _slug(part: str) -> str:
    return re.sub(r"[^A-Za-z0-9]+", "-", part).strip("-").lower() or "x"


_OPERATORS = {"eq": "==", "ne": "!=", "lt": "<", "lte": "<=", "gt": ">", "gte": ">="}


def _condition_text(cond: Mapping[str, Any]) -> str:
    """``request--mode eq 'quick'`` -> ``request.mode == 'quick'``."""

    variable = cond["variable"].replace("--", ".")
    operator = cond["operator"]
    if operator in ("truthy", "falsy"):
        return f"{variable}.{operator}()"
    return f"{variable} {_OPERATORS.get(operator, operator)} {cond.get('value')!r}"


def _show(type_: Any) -> str:
    if isinstance(type_, type):
        return type_.__name__
    return str(type_).replace("typing.", "")


__all__ = ["Block", "CallRecord", "WorkflowTrace", "compatible", "current_trace", "element_type"]


# Re-exported for the compiler package.
def _holds_ref(x: Any) -> bool:
    if isinstance(x, Ref):
        return True
    if isinstance(x, Mapping):
        return any(_holds_ref(item) for item in x.values())
    if isinstance(x, (list, tuple)):
        return any(_holds_ref(item) for item in x)
    return False


_ = (LegacySchema, Stored, Fresh)
