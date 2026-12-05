"""``@model_step``: one turn a model takes, declared by its signature."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from .declared import Declared
from .errors import PackDefinitionError

if TYPE_CHECKING:
    from manyselves.kernel.definitions import TaskImageInput

    from .pack import Agent
    from .rules import Rule
    from .tool import Tool


@dataclass(frozen=True)
class LegacyTask:
    """Migration phase M: the turn is the existing YAML task ``id``, word for word.

    Its agent, prompt, contracts and Tools stay what the model sees now;
    only how the flow calls it is written in Python.
    """

    id: str


class ModelStep(Declared):
    kind = "model"

    def __init__(self, fn: Callable[..., Any], **options: Any) -> None:
        super().__init__(fn, id=options.pop("id"))
        self.agent: Agent | None = options.pop("agent")
        self.prompt: str | None = options.pop("prompt")
        self.task: LegacyTask | None = options.pop("task")
        self.tools: tuple[Tool, ...] = tuple(options.pop("tools"))
        self.rules: tuple[Rule, ...] = tuple(options.pop("rules"))
        self.fix_rounds: int = options.pop("fix_rounds")
        self.fix_prompt: str | None = options.pop("fix_prompt")
        self.fix_output: Any = options.pop("fix_output")
        self.apply_fix: Callable[[Any, Any], Any] | None = options.pop("apply_fix")
        self.keep_draft: bool = options.pop("keep_draft")
        self.tool_budget = options.pop("tool_budget")
        self.free_rejections = options.pop("free_rejections")
        self.fix_tool_budget = options.pop("fix_tool_budget")
        self.needs_history: bool = options.pop("needs_history")
        self.context_fields = tuple(options.pop("context_fields"))
        self.shared_fields = tuple(options.pop("shared_fields"))
        self.static_first: bool = options.pop("static_first")
        self.attention_budget_tokens: int | None = options.pop("attention_budget_tokens")
        self.image: TaskImageInput | None = options.pop("image")
        self.recovery: str | None = options.pop("recovery")
        # The names its rules read from the Run's store (``ctx.read``).  With them its check is
        # replayed by content, like a step's, and its rules cannot read the run's directory.
        self.reads: tuple[str, ...] = tuple(options.pop("reads"))
        # Migration: the Run's files its rules read through ``ctx.legacy`` (``@step(files=...)``): with them its
        # check is replayed by their content.
        from .step import run_files

        self.files: tuple[str, ...] = run_files(self, options.pop("files"))
        if self.files and self.reads:
            raise PackDefinitionError("PK034", f"模型步骤 {self.id} 同时写了 reads 和 files", self.site,
                                      "规则从仓库读（reads）就不再碰运行目录。")
        if self.task is None and (self.agent is None or self.prompt is None):
            raise PackDefinitionError(
                "PK019", f"模型步骤 {self.id} 要给 agent 和 prompt（迁移期可以用 task=LegacyTask(...)）", self.site
            )
        if (self.free_rejections or self.fix_tool_budget is not None) and not self.tools:
            raise PackDefinitionError(
                "PK017", f"模型步骤 {self.id} 没有工具，却写了 free_rejections / fix_tool_budget", self.site,
            )
        if isinstance(self.tool_budget, int) and self.tool_budget < 0 or (self.fix_tool_budget or 0) < 0 or self.free_rejections < 0:
            raise PackDefinitionError("PK017", f"模型步骤 {self.id} 的工具额度不能是负数", self.site)

    @property
    def task_id(self) -> str:
        return self.task.id if self.task is not None else self.id

    def __call__(self, *args: Any, **kwargs: Any) -> Any:
        from .compiler.trace import current_trace

        trace = current_trace()
        if trace is None:
            raise PackDefinitionError(
                "PK010", f"模型步骤 {self.id} 只能在 @flow 里调用；测试里用 ScriptedModel 跑流程", self.site
            )
        return trace.call(self, args, kwargs)


def model_step(
    fn: Callable[..., Any] | None = None,
    *,
    agent: Agent | None = None,
    prompt: str | None = None,
    task: LegacyTask | None = None,
    id: str | None = None,  # noqa: A002
    tools: Sequence[Tool] = (),
    rules: Sequence[Rule] = (),
    fix_rounds: int = 0,
    fix_prompt: str | None = None,
    fix_output: Any = None,
    apply_fix: Callable[[Any, Any], Any] | None = None,
    fix_tool_budget: int | None = None,
    keep_draft: bool = True,
    tool_budget: int | str | None = None,
    free_rejections: int = 0,
    needs_history: bool = False,
    context_fields: Sequence[str] = (),
    shared_fields: Sequence[str] = (),
    static_first: bool = False,
    attention_budget_tokens: int | None = None,
    image: TaskImageInput | None = None,
    recovery: str | None = None,
    reads: Sequence[str] = (),
    files: Sequence[str] = (),
) -> Any:
    options = dict(
        agent=agent, prompt=prompt, task=task, id=id or (task.id if task is not None else None),
        tools=tools, rules=rules, fix_rounds=fix_rounds, fix_prompt=fix_prompt, fix_output=fix_output,
        apply_fix=apply_fix, fix_tool_budget=fix_tool_budget, keep_draft=keep_draft, tool_budget=tool_budget,
        free_rejections=free_rejections, needs_history=needs_history, context_fields=context_fields,
        shared_fields=shared_fields, static_first=static_first, attention_budget_tokens=attention_budget_tokens,
        image=image, recovery=recovery, reads=reads, files=files,
    )

    def wrap(target: Callable[..., Any]) -> ModelStep:
        return ModelStep(target, **dict(options))

    return wrap(fn) if fn is not None else wrap


__all__ = ["LegacyTask", "ModelStep", "model_step"]
