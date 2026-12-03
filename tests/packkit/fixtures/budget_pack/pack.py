from manyselves.packkit import Agent, Checked, Pack, RuleContext, ToolContext, flow, model_step, rule, tool

from .types import Ask, Count, Probe

COUNTER = Agent("counter", instructions="agents/counter.md")


@tool(id="budget-count")
def count(request: Probe, ctx: ToolContext) -> dict:
    """数一个数，答这次的回执和额度还剩几次。"""

    if request.n < 0:
        from manyselves.packkit import RejectedCall

        raise RejectedCall("n 不能是负数", free=True)
    return {"n": request.n, "receipt": ctx.receipt, "left": ctx.budget.left}


@rule("BG-NOTE", text="note 不能空着。")
def note_given(value: Count, ctx: RuleContext):
    if not value.note:
        yield "note 是空的"


@model_step(agent=COUNTER, prompt="prompts/count.md", tools=[count], tool_budget="calls", free_rejections=1,
            rules=[note_given], fix_rounds=1, fix_tool_budget=1)
def count_up(ask: Ask) -> Count:
    """Count with the tool."""


@flow(id="count")
def counting(ask: Ask) -> Checked[Count]:
    """Count once, fixed once if the note is empty."""

    return count_up(ask)


PACK = Pack(id="budget-pack", version="0.1.0", description="Count with a budget", entrypoints=[counting],
            agents=[COUNTER])
