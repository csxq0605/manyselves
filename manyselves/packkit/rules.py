"""``@rule``: a requirement the program checks, written once.

A rule has an id, the text the model is shown and a function that finds
where a value breaks it.  A model step with ``rules=`` is checked after its
turn; with ``fix_rounds`` it is sent back to fix what a hard rule found, in
the same conversation, and the version with the fewest hard problems is
kept.  The compiler generates the check, fix, pick and settle steps; this
module holds what they execute.
"""

from __future__ import annotations

import inspect
import re
import typing
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Literal

from pydantic import BaseModel, Field, TypeAdapter

from .context import RuleContext
from .errors import PackDefinitionError, PackRuntimeError, Site, site_of
from .types import Checked, Problem

# At least two letters first: a bracket with one letter and a number (〔K-0031〕〔V-0012〕) is how a
# report prompt shows a placeholder or a record, not a rule.
RULE_ID = re.compile(r"^[A-Z]{2,}[A-Z0-9]*(-[A-Z0-9]+)+$")


@dataclass(frozen=True)
class Rule:
    id: str
    text: str
    severity: Literal["hard", "soft"]
    fn: Callable[[Any, RuleContext], Iterable[Problem | str]] = field(repr=False)
    site: Site = field(compare=False, repr=False)

    @property
    def value_type(self) -> Any:
        parameters = list(inspect.signature(self.fn).parameters)
        if not parameters:
            raise PackDefinitionError("PK002", f"规则 {self.id} 的函数没有参数", self.site)
        hints = typing.get_type_hints(self.fn)
        if parameters[0] not in hints:
            raise PackDefinitionError("PK002", f"规则 {self.id} 的第一个参数没有类型注解", self.site)
        return hints[parameters[0]]

    def __call__(self, value: Any, ctx: RuleContext | None = None) -> list[Problem]:
        return apply([self], value, ctx)


def rule(id: str, *, text: str, severity: Literal["hard", "soft"] = "hard") -> Callable[[Callable[..., Any]], Rule]:  # noqa: A002
    if not RULE_ID.match(id):
        raise PackDefinitionError(
            "PK005", f"规则编号 {id} 不合格式：大写字母、数字和连字符，至少两段，开头至少两个字母", None,
            "例如 DX-CLUE、CR-CITE。",
        )

    def wrap(fn: Callable[..., Any]) -> Rule:
        return Rule(id, inspect.cleandoc(text), severity, fn, site_of(fn))

    return wrap


def apply(rules: Sequence[Rule], value: Any, ctx: RuleContext | None) -> list[Problem]:
    """Run the rules in order; a string a rule gives becomes a Problem of that rule."""

    found: list[Problem] = []
    for item in rules:
        for entry in item.fn(value, ctx) or ():
            if isinstance(entry, str):
                entry = Problem(rule=item.id, severity=item.severity, message=entry)
            elif isinstance(entry, Mapping):
                entry = Problem.model_validate({"rule": item.id, "severity": item.severity, **entry})
            elif entry.rule != item.id:
                raise PackRuntimeError(f"规则 {item.id} 交了别的编号 {entry.rule}")
            found.append(entry)
    return found


class RuleText(BaseModel):
    id: str
    text: str


class FixRequest(BaseModel):
    """What the model is asked to fix in one round."""

    key: str
    problems: list[Problem]
    soft: list[Problem] = Field(default_factory=list)
    rules: list[RuleText] = Field(default_factory=list)
    tool_budget: int | None = None


class CheckReport(BaseModel):
    problems: list[Problem]
    hard: int
    requests: list[FixRequest] = Field(default_factory=list)


class RoundResult(BaseModel):
    value: Any
    check: CheckReport


def rules_text(rules: Sequence[Rule]) -> list[str]:
    """The constraint lines ``{{rules}}`` expands to."""

    return [
        f"〔{item.id}〕" + ("（只提示）" if item.severity == "soft" else "") + item.text
        for item in rules
    ]


# -- what the generated steps execute ------------------------------------------------


def _typed(annotation: Any, value: Any) -> Any:
    if annotation is None or annotation is Any:
        return value
    try:
        return TypeAdapter(annotation).validate_python(value)
    except Exception:  # noqa: BLE001 - a rule gets the plain value then
        return value


def check(step: Any, payload: Mapping[str, Any], ctx_factory: Callable[[Mapping[str, Any], str | None], RuleContext]) -> dict[str, Any]:
    """``<s>--check``: run the step's rules on a version; ask for a fix while rounds are left."""

    output = step.hints.get("return")
    value = _typed(output, payload.get("value"))
    inputs = payload.get("input")
    conversation = payload.get("conversation") or {}
    # The kernel hands the conversation over as its record; a plain value in tests.
    conversation_id = (conversation.get("conversation_id") if isinstance(conversation, Mapping)
                       else getattr(conversation, "conversation_id", None))
    ctx = ctx_factory(_input_view(step, inputs), conversation_id)
    problems = apply(step.rules, value, ctx)
    hard = [problem for problem in problems if problem.severity == "hard"]
    soft = [problem for problem in problems if problem.severity == "soft"]
    round_number = int(payload.get("round") or 0)
    requests: list[FixRequest] = []
    if hard and round_number < step.fix_rounds:
        seen = {problem.rule for problem in problems}
        requests.append(
            FixRequest(
                key=f"fix-{round_number + 1}",
                problems=hard,
                soft=soft,
                rules=[RuleText(id=item.id, text=item.text) for item in step.rules if item.id in seen],
                tool_budget=_fix_budget(step, inputs, ctx, round_number + 1),
            )
        )
    return CheckReport(problems=problems, hard=len(hard), requests=requests).model_dump(mode="json")


# A call that counts against a turn's budget, as the runtime counts it (``TurnJournal``).
def _counted(entry: Any) -> bool:
    return entry.state in {"ok", "failed"} or (entry.state == "rejected" and not entry.free)


def _fix_budget(step: Any, inputs: Any, ctx: RuleContext, round_number: int) -> int | None:
    """Tool calls fix round ``round_number`` may make: what the draft's budget left, and ``fix_tool_budget`` a round.

    The calls are counted in the step's own conversation only (not in the one
    it was forked from), over its draft and the rounds before.  No budget on
    the draft: none on its fixes either.
    """

    if not step.tools:
        return None
    limit = step.tool_budget
    if isinstance(limit, str):
        limit = inputs.get(limit) if isinstance(inputs, Mapping) else None
    if limit is None:
        return None
    used = sum(1 for entry in ctx.receipts
               if getattr(entry, "conversation_id", None) == ctx.conversation_id and _counted(entry))
    return max(0, int(limit) + (step.fix_tool_budget or 0) * round_number - used)


def _input_view(step: Any, inputs: Any) -> Mapping[str, Any]:
    """The step's input by parameter name, each as its declared type."""

    params = step.params
    if len(params) == 1:
        (name, annotation), = params.items()
        if isinstance(inputs, Mapping) and name in inputs and not _is_model(annotation):
            return {name: _typed(annotation, inputs[name])}
        return {name: _typed(annotation, inputs)}
    source = inputs if isinstance(inputs, Mapping) else {}
    return {name: _typed(annotation, source.get(name)) for name, annotation in params.items()}


def _is_model(annotation: Any) -> bool:
    return isinstance(annotation, type) and issubclass(annotation, BaseModel)


def apply_patch(step: Any, payload: Mapping[str, Any]) -> Any:
    """``<s>--apply``: the version a fix gives when the model sent a patch."""

    output = step.hints.get("return")
    draft = _typed(output, payload.get("draft"))
    patch = _typed(step.fix_output, payload.get("patch"))
    merged = step.apply_fix(draft, patch)
    return merged.model_dump(mode="json") if isinstance(merged, BaseModel) else merged


def _candidates(payload: Mapping[str, Any]) -> list[tuple[int, Any, CheckReport]]:
    found = [(0, payload.get("draft"), CheckReport.model_validate(payload["draft_check"]))]
    rounds = sorted(name for name in payload if name.startswith("rounds"))
    for name in rounds:
        for result in (payload.get(name) or {}).values():
            parsed = RoundResult.model_validate(result)
            found.append((len(found), parsed.value, parsed.check))
    return found


def _best(candidates: list[tuple[int, Any, CheckReport]], keep_draft: bool) -> tuple[int, Any, CheckReport]:
    clean = [candidate for candidate in candidates if candidate[2].hard == 0]
    if clean:
        return clean[-1]
    if keep_draft:
        return min(candidates, key=lambda candidate: (candidate[2].hard, candidate[0]))
    return candidates[-1]


def pick(step: Any, payload: Mapping[str, Any]) -> dict[str, Any]:
    """``<s>--pick-<k>``: the best version so far, the draft of the next round."""

    _index, value, report = _best(_candidates(payload), step.keep_draft)
    return {"value": value, "check": report.model_dump(mode="json")}


def settle(step: Any, payload: Mapping[str, Any]) -> dict[str, Any]:
    """``<s>--settle``: which version the step gives, with the problems still on it."""

    candidates = _candidates(payload)
    index, value, report = _best(candidates, step.keep_draft)
    errors = [
        str(reason)
        for name in sorted(name for name in payload if name.startswith("round_errors"))
        for reason in (payload.get(name) or {}).values()
    ]
    return Checked[Any](
        value=value,
        draft=payload.get("draft") if len(candidates) > 1 else None,
        problems=report.problems,
        fixed=index > 0,
        fix_error=errors[0] if errors else None,
    ).model_dump(mode="json")


__all__ = [
    "CheckReport",
    "FixRequest",
    "Rule",
    "RuleContext",
    "RuleText",
    "RoundResult",
    "apply",
    "rule",
    "rules_text",
]
