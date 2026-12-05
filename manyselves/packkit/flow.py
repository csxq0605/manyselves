"""``@flow`` and what a flow is written with.

A flow function is executed once, by the compiler, with symbolic values
(``Ref``): each step it calls is recorded, not run.  What it may do:

- call steps, model steps and other flows; read fields (``ref.a.b``) and
  items (``ref["Q1"]``) of their results; write literals with ``value``;
- organise the work: ``each`` (one item at a time or at once, by key),
  ``when`` / ``cases`` (branches), ``together`` (independent branches at
  once), ``in_order`` (items one after another, e.g. in one conversation),
  ``repeat`` with ``again`` (go round once more), ``stop`` (end the Run as
  failed);
- open, fork and resume conversations, ask a person, publish a result.

``if`` / ``for`` / ``while`` / ``bool()`` / ``len()`` or arithmetic on a
``Ref`` are refused (PK010): the value only exists when the Run executes.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Generic, Literal, TypeVar

from .declared import Declared
from .errors import PackDefinitionError, TraceError, caller_site

if TYPE_CHECKING:
    from .compiler.trace import Block, WorkflowTrace
    from .pack import Agent, Interaction, Output

T = TypeVar("T")
R = TypeVar("R")

_HINT_BRANCH = "流程里的值要等运行时才有；分支用 when / cases，按项处理用 each / in_order。"


class Flow(Declared):
    kind = "flow"

    def __init__(self, fn: Callable[..., Any], *, id: str | None, description: str | None,  # noqa: A002
                 max_iterations: int | None, input_variable: str | None = None) -> None:
        super().__init__(fn, id=id)
        self._description = description
        self.max_iterations = max_iterations
        # An entry's request is kept in the Run's state under this name (default: its parameter's).
        self.input_variable = input_variable

    @property
    def description(self) -> str:
        return self._description or super().description

    @property
    def run_variables(self) -> dict[str, Any]:
        """An entry's keyword-only parameters: variables of the Run besides its request, None unless
        ``Pack.rerun`` gives them for a version (a revision of the previous one, say)."""

        return {name: self.params[name] for name, parameter in self.signature.parameters.items()
                if parameter.kind is parameter.KEYWORD_ONLY and name != "ctx"}

    def __call__(self, *args: Any, **kwargs: Any) -> Any:
        from .compiler.trace import current_trace

        trace = current_trace()
        if trace is None:
            raise PackDefinitionError("PK010", f"流程 {self.id} 只在编译时追踪执行；测试用 run_flow", self.site)
        return trace.call(self, args, kwargs)


def flow(fn: Callable[..., Any] | None = None, *, id: str | None = None,  # noqa: A002
         description: str | None = None, max_iterations: int | None = None,
         input_variable: str | None = None) -> Any:
    """A flow.  ``input_variable`` names the state variable an entry's request is kept under, when it
    is not the parameter's name: an entry that replaces a YAML one keeps the YAML's name (which need
    not be a Python name), so a Run the YAML started is executed again in place from its saved start
    input."""

    def wrap(target: Callable[..., Any]) -> Flow:
        return Flow(target, id=id, description=description, max_iterations=max_iterations,
                    input_variable=input_variable)

    return wrap(fn) if fn is not None else wrap


class Ref(Generic[T]):
    """A value the Run will have: a flow variable, or a field path inside one."""

    __slots__ = ("_trace", "_var", "_path", "_type", "_site", "_block", "_conversation")

    def __init__(self, trace: WorkflowTrace, var: str, type_: Any, *, path: tuple[str, ...] = (),
                 block: Block | None = None, conversation: dict[str, Any] | None = None) -> None:
        object.__setattr__(self, "_trace", trace)
        object.__setattr__(self, "_var", var)
        object.__setattr__(self, "_path", path)
        object.__setattr__(self, "_type", type_)
        object.__setattr__(self, "_site", caller_site())
        object.__setattr__(self, "_block", block)
        object.__setattr__(self, "_conversation", conversation)

    @property
    def type(self) -> Any:
        return self._type

    def __repr__(self) -> str:
        return f"Ref({'.'.join((self._var, *self._path))})"

    def __getattr__(self, name: str) -> Ref[Any]:
        if name.startswith("_"):
            raise AttributeError(name)
        return self._trace.member(self, name)

    def __setattr__(self, name: str, value: Any) -> None:
        raise TraceError("PK010", "流程里的值不能赋字段；要改值，写一个程序步骤", caller_site())

    def __getitem__(self, key: str) -> Ref[Any]:
        if not isinstance(key, str):
            raise TraceError("PK010", "ref[...] 只能取键表里的一项（键是字符串）", caller_site())
        return self._trace.member(self, key, item=True)

    def __hash__(self) -> int:
        return id(self)

    def _cond(self, operator: str, value: Any) -> Cond:
        if isinstance(value, Ref):
            raise TraceError("PK010", "条件只能和字面量比较；两个运行时的值比较写成程序步骤", caller_site())
        return Cond(self, operator, value)

    def __eq__(self, other: object) -> Cond:  # type: ignore[override]
        return self._cond("eq", other)

    def __ne__(self, other: object) -> Cond:  # type: ignore[override]
        return self._cond("ne", other)

    def __lt__(self, other: Any) -> Cond:
        return self._cond("lt", other)

    def __le__(self, other: Any) -> Cond:
        return self._cond("lte", other)

    def __gt__(self, other: Any) -> Cond:
        return self._cond("gt", other)

    def __ge__(self, other: Any) -> Cond:
        return self._cond("gte", other)

    def in_(self, values: Sequence[Any]) -> Cond:
        return self._cond("in", list(values))

    def not_in(self, values: Sequence[Any]) -> Cond:
        return self._cond("not_in", list(values))

    def truthy(self) -> Cond:
        return Cond(self, "truthy", None)

    def falsy(self) -> Cond:
        return Cond(self, "falsy", None)

    def _refuse(self, *_args: Any, **_kwargs: Any) -> Any:
        raise TraceError("PK010", f"在流程里对 {self!r} 用了 if / for / len / 算术", caller_site(), _HINT_BRANCH)

    __bool__ = _refuse
    __iter__ = _refuse
    __len__ = _refuse
    __contains__ = _refuse
    __add__ = __radd__ = __sub__ = __rsub__ = __mul__ = __rmul__ = _refuse
    __truediv__ = __rtruediv__ = __floordiv__ = __mod__ = __neg__ = __abs__ = _refuse
    __and__ = __or__ = __invert__ = _refuse
    __int__ = __float__ = __index__ = _refuse


@dataclass(frozen=True, eq=False)
class Cond:
    """A condition on one value, as the kernel's ``if`` evaluates it."""

    ref: Ref[Any]
    operator: str
    value: Any

    def __bool__(self) -> bool:
        raise TraceError("PK010", "条件不能直接用 if / and / or / not；分支用 when 或 cases", caller_site(), _HINT_BRANCH)


@dataclass(frozen=True)
class ItemField:
    """A field of each item, in ``each(..., where=[field("severity") == "blocking"])``."""

    name: str

    def _cond(self, operator: str, value: Any) -> dict[str, Any]:
        return {"field": self.name, "operator": operator, "value": value}

    def __eq__(self, other: object) -> dict[str, Any]:  # type: ignore[override]
        return self._cond("eq", other)

    def __ne__(self, other: object) -> dict[str, Any]:  # type: ignore[override]
        return self._cond("ne", other)

    def __hash__(self) -> int:
        return hash(self.name)

    def in_(self, values: Sequence[Any]) -> dict[str, Any]:
        return self._cond("in", list(values))

    def not_in(self, values: Sequence[Any]) -> dict[str, Any]:
        return self._cond("not_in", list(values))

    def truthy(self) -> dict[str, Any]:
        return self._cond("truthy", None)

    def falsy(self) -> dict[str, Any]:
        return self._cond("falsy", None)


def field(name: str) -> ItemField:
    return ItemField(name)


@dataclass(frozen=True)
class Each(Generic[R]):
    results: Ref[Any]
    # None when an item's failure fails the flow (``each(..., on_error="fail")``).
    errors: Ref[Any] | None


@dataclass(frozen=True)
class LegacyFlow:
    """Migration phase M: an item workflow still written in YAML, run by ``each`` under its own id.

    ``key`` is the variable the YAML workflow reads its item's key from (its
    ``key_input_variable``); other inputs are passed by the names the YAML
    reads them under (``each(..., look_conversation=c)``).  Each item's
    result has the workflow's output contract.  Written in Python, the same
    work is a ``@flow`` and this goes away.
    """

    id: str
    key: str | None = None

    @property
    def description(self) -> str:
        return f"the YAML workflow {self.id}"


@dataclass(frozen=True)
class Fresh:
    """``in_order(..., conversation=Fresh(agent, key=...))``: a new conversation for every item."""

    agent: Any
    key: str
    mode: Literal["ephemeral", "run", "persistent"] = "run"


class Joined:
    """The results of ``together``, one attribute per branch; passed on whole, all of them by branch name."""

    def __init__(self, ref: Ref[Any], names: Sequence[str]) -> None:
        self._ref = ref
        self._names = tuple(names)

    def __getattr__(self, name: str) -> Ref[Any]:
        if name.startswith("_"):
            raise AttributeError(name)
        if name not in self._names:
            raise TraceError("PK013", f"together 没有叫 {name} 的分支（有：{'、'.join(self._names)}）", caller_site())
        return getattr(self._ref, name)


def _trace(construct: str) -> WorkflowTrace:
    from .compiler.trace import current_trace

    trace = current_trace()
    if trace is None:
        raise TraceError("PK010", f"{construct} 只能写在 @flow 里", caller_site())
    return trace


def value(x: Any, *, type: Any = None) -> Ref[Any]:  # noqa: A002
    """A literal, or a dictionary made of flow values (``value({"correction": {"check": check}})``)."""

    return _trace("value").literal(x, type)


def when(cond: Cond, *, then: Callable[[], R], otherwise: Callable[[], R], call_id: str | None = None) -> R:
    return _trace("when").branch("if", [cond], [then, otherwise], call_id)


def cases(*branches: tuple[Cond, Callable[[], R]], default: Callable[[], R], call_id: str | None = None) -> R:
    if not branches:
        raise TraceError("PK011", "cases 至少要有一个 (条件, 分支)", caller_site())
    return _trace("cases").branch("cases", [cond for cond, _fn in branches], [fn for _c, fn in branches] + [default], call_id)


def each(items: Ref[Any], fn: Declared | LegacyFlow, /, *, key: str | None = None, where: Sequence[dict[str, Any]] = (),
         concurrency: int | None = None, lead_seconds: float | None = None, fork_from: Ref[Any] | None = None,
         fork_key: str | None = None, on_error: Literal["collect", "fail"] = "collect", call_id: str | None = None,
         **inputs: Any) -> Each[Any]:
    """Run ``fn`` for every item.  An item that fails is kept in ``errors`` and the others go on;
    with ``on_error="fail"`` it fails the flow instead (when nothing after could run without it)."""

    if on_error not in ("collect", "fail"):
        raise TraceError("PK011", f"each 的 on_error 只能是 collect 或 fail，给的是 {on_error!r}", caller_site())
    return _trace("each").each(items, fn, key=key, where=where, concurrency=concurrency, lead_seconds=lead_seconds,
                               fork_from=fork_from, fork_key=fork_key, collect=on_error == "collect", call_id=call_id,
                               inputs=inputs)


def together(*, call_id: str | None = None, concurrency: int | None = None, **branches: Callable[[], Any]) -> Joined:
    if len(branches) < 2:
        raise TraceError("PK011", "together 至少要两个分支", caller_site())
    return _trace("together").together(branches, call_id=call_id, concurrency=concurrency)


def in_order(items: Ref[Any], fn: Declared, /, *, conversation: Ref[Any] | Fresh | None = None, fresh: bool = False,
             start: Ref[Any] | None = None, call_id: str | None = None, **inputs: Any) -> Ref[Any]:
    return _trace("in_order").in_order(items, fn, conversation=conversation, fresh=fresh, start=start,
                                       call_id=call_id, inputs=inputs)


def repeat(body: Callable[[Ref[Any]], Any], *, start: Any, call_id: str | None = None) -> Ref[Any]:
    """Run ``body`` on ``start``; a branch of it that calls ``again(x)`` runs it once more on ``x``.

    The loop needs a way out: a ``when`` in the body whose other branch does not
    call ``again``, or ``@flow(max_iterations=...)`` (the kernel counts control steps).
    """

    return _trace("repeat").repeat(body, start=start, call_id=call_id)


def again(next_value: Any) -> None:
    return _trace("again").again(next_value)


def stop(message: str) -> None:
    return _trace("stop").stop(message)


def conversation(agent: Agent | str, *, key: str, mode: Literal["ephemeral", "run", "persistent"] = "run",
                 item_key: Ref[Any] | None = None) -> Ref[Any]:
    return _trace("conversation").conversation("create", agent, key=key, mode=mode, item_key=item_key)


def fork(source: Ref[Any], *, key: str, mode: Literal["ephemeral", "run", "persistent"] = "run",
         item_key: Ref[Any] | None = None) -> Ref[Any]:
    return _trace("fork").conversation("fork", source, key=key, mode=mode, item_key=item_key)


def resume_conversation(agent: Agent | str, *, key: str, item_key: Ref[Any] | None = None,
                        mode: Literal["run", "persistent"] = "run") -> Ref[Any]:
    return _trace("resume_conversation").conversation("resolve", agent, key=key, mode=mode, item_key=item_key)


def ask(interaction: Interaction, *, call_id: str | None = None) -> Ref[Any]:
    """Wait for a person's input; ``call_id`` names the wait (the Run's ``input_id``), ``ask-<interaction>`` by default."""

    return _trace("ask").ask(interaction, call_id)


def publish(output: Output, ref: Any, *, name: str | None = None, call_id: str | None = None) -> None:
    _trace("publish").publish(output, ref, name, call_id)


__all__ = [
    "Cond",
    "Each",
    "Flow",
    "Fresh",
    "ItemField",
    "Joined",
    "Ref",
    "again",
    "ask",
    "cases",
    "conversation",
    "each",
    "field",
    "flow",
    "fork",
    "in_order",
    "publish",
    "repeat",
    "resume_conversation",
    "stop",
    "together",
    "value",
    "when",
]
