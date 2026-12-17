"""The runtime as an orchestrator that does no task work itself.

Coding-agent CLIs already plan, edit, run tools and, in some products, start
their own sub-agents.  Here the runtime takes over only the part a lead agent
would play: it decides how the work is split, what each worker sees, when a
hand-off is good enough, whether to repair or stop, and how the pieces come
together.  It never writes task content.  Its decisions come from four sources,
all of which are recorded:

1. **Declared structure.**  Parts, constraints and checks are declared with the
   task (or produced by a planning CLI step and validated against a schema);
   ``plan_authority`` turns them into an assignment deterministically.
2. **Check programs.**  Whether a hand-off passes is the verdict of a check
   program, never the orchestrator's opinion.
3. **The budget ledger.**  Whether to start, repair or stop depends on what the
   shared ledger says is left.
4. **Fixed policy parameters.**  Repair limits, concurrency and the integration
   mode are fixed before the run so that conditions can be compared.

Because the orchestrator is deterministic given these inputs and the journaled
step results, a run can be resumed or replayed without repeating agent work.

Three conditions share the same runtime, the same tools and the same ledger
limits, so they are compared under the same budget:

* ``solo``: one CLI session receives the whole task, with the CLI's own
  sub-agents switched off;
* ``native``: one CLI session receives the whole task with the CLI's own
  sub-agents switched on and is told it may use them;
* ``orchestrated``: the runtime splits, gates and integrates as described above;
  its workers have their own sub-agents switched off, since the runtime is the lead.
"""
from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field

from manyselves.runtime.cli_agents.adapters import CliAdapter
from manyselves.runtime.cli_agents.authority import AuthorityPlan, Constraint, Part, plan_authority
from manyselves.runtime.cli_agents.budget import BudgetLedger, summary
from manyselves.runtime.cli_agents.checks import Check, CheckResult, feedback
from manyselves.runtime.cli_agents.gateway import GatewayTool
from manyselves.runtime.cli_agents.step import CliStepResult, check_step, cli_step

Condition = Literal["solo", "native", "orchestrated"]

NATIVE_NOTE = (
    "\n\nYou may split this work among your own sub-agents if your tool supports it; "
    "you remain responsible for the final deliverable."
)


class TaskSpec(BaseModel):
    """Everything the orchestrator needs to know about one task."""

    brief: str
    deliverable: str
    parts: list[Part] = Field(default_factory=list)
    constraints: list[Constraint] = Field(default_factory=list)
    part_briefs: dict[str, str] = Field(default_factory=dict)
    part_files: dict[str, list[str]] = Field(default_factory=dict)
    checks: dict[str, Check] = Field(default_factory=dict)
    final_checks: list[Check] = Field(default_factory=list)
    tools: list[GatewayTool] = Field(default_factory=list)
    integration_tools: list[str] | None = None
    convention_brief: str = ""
    integration_brief: str = ""
    budgets: dict[str, float] = Field(default_factory=dict)
    max_repairs: int = 1
    token_reserve: float = 0.0
    timeout: float = 1800.0


class Declaration(BaseModel):
    """Schema a planning CLI step must produce in ``plan.json``."""

    parts: list[Part]
    constraints: list[Constraint]
    part_briefs: dict[str, str] = Field(default_factory=dict)
    part_files: dict[str, list[str]] = Field(default_factory=dict)


class StepSummary(BaseModel):
    step: str
    principal: str
    attempt: int
    ok: bool
    seconds: float
    tokens: int
    tool_calls: int
    produced: list[str]


class Report(BaseModel):
    condition: Condition
    deliverable: str | None
    passed: bool
    plan: AuthorityPlan | None = None
    steps: list[StepSummary] = Field(default_factory=list)
    gates: dict[str, list[CheckResult]] = Field(default_factory=dict)
    final: list[CheckResult] = Field(default_factory=list)
    ledger: dict[str, Any] = Field(default_factory=dict)
    stopped: str | None = None


def _summary(r: CliStepResult) -> StepSummary:
    return StepSummary(step=r.step, principal=r.principal, attempt=r.attempt, ok=r.ok, seconds=r.seconds,
                       tokens=r.usage.total_tokens, tool_calls=len(r.tool_calls), produced=sorted(r.manifest))


def _tools(spec: TaskSpec, names: Sequence[str] | None) -> list[GatewayTool]:
    return spec.tools if names is None else [t for t in spec.tools if t.name in names]


def _tool_note(tools: Sequence[GatewayTool], ledger: BudgetLedger) -> str:
    lines = []
    for t in tools:
        left = ledger.remaining(t.resource)
        lines.append(f"- `{t.name}`: metered by the run's {t.resource} budget" + ("" if left is None else f" ({left:g} left now, shared with others)"))
    return ("\n\nTools you may run:\n" + "\n".join(lines)) if lines else ""


async def declare_with_cli(ctx: Any, adapter: CliAdapter, brief: str, *, ledger: BudgetLedger | None = None) -> Declaration:
    """Ask a CLI to write ``plan.json`` and validate it; the orchestrator only checks the schema."""
    prompt = (brief + "\n\nDo not solve the task. Write plan.json describing its parts and the constraints between them, "
              "matching this JSON schema:\n" + json.dumps(Declaration.model_json_schema()))
    result = await cli_step(ctx, "declare", adapter, prompt, ledger=ledger)
    return Declaration.model_validate_json(result.path("plan.json").read_text(encoding="utf-8"))


async def _gate(ctx: Any, name: str, checks: Sequence[Check], subject: Path) -> list[CheckResult]:
    return await check_step(ctx, name, checks, subject) if checks else []


async def run_condition(
    ctx: Any,
    condition: Condition,
    spec: TaskSpec,
    adapter: CliAdapter,
    ledger: BudgetLedger,
    *,
    agents: Sequence[str] = ("a1", "a2"),
    native_adapter: CliAdapter | None = None,
) -> Report:
    """Run ``spec`` under ``condition`` inside a durable flow and report what happened."""
    if condition in ("solo", "native"):
        prompt = spec.brief + (NATIVE_NOTE if condition == "native" else "") + _tool_note(spec.tools, ledger)
        worker = (native_adapter or adapter).with_subagents(True) if condition == "native" else adapter.with_subagents(False)
        r = await cli_step(ctx, condition, worker, prompt, tools=spec.tools, ledger=ledger, principal=condition,
                           token_reserve=spec.token_reserve, timeout=spec.timeout, require_success=False)
        final = await _gate(ctx, "final_checks", spec.final_checks, r.path(spec.deliverable)) if spec.deliverable in r.manifest else []
        delivered = spec.deliverable in r.manifest
        return Report(condition=condition, deliverable=str(r.path(spec.deliverable)) if delivered else None,
                      passed=delivered and all(c.passed for c in final), steps=[_summary(r)], final=final,
                      ledger=summary(ledger), stopped=None if delivered else "no deliverable")
    return await _orchestrate(ctx, spec, adapter.with_subagents(False), ledger, agents)


async def _orchestrate(ctx: Any, spec: TaskSpec, adapter: CliAdapter, ledger: BudgetLedger, agents: Sequence[str]) -> Report:
    report = Report(condition="orchestrated", deliverable=None, passed=False)
    plan = plan_authority(spec.parts, spec.constraints, agents)
    report.plan = plan
    handoffs: dict[str, Path] = {}

    conventions_text = ""
    if plan.conventions:
        names = ", ".join(plan.conventions)
        prompt = (spec.brief + f"\n\nDo not build the parts. Fix the shared values for these constraints: {names}. "
                  "Write them to conventions.json with a short reason for each.\n" + spec.convention_brief)
        r = await cli_step(ctx, "conventions", adapter, prompt, ledger=ledger, principal="conventions",
                           token_reserve=spec.token_reserve, timeout=spec.timeout)
        report.steps.append(_summary(r))
        if "conventions.json" not in r.manifest:
            report.stopped = "conventions.json missing"
            report.ledger = summary(ledger)
            return report
        handoffs["conventions.json"] = r.path("conventions.json")
        conventions_text = "\n\nShared conventions (fixed before you started, do not change them):\n" + r.path("conventions.json").read_text(encoding="utf-8")

    async def author(item: Mapping[str, Any], sub: Any) -> dict[str, Any]:
        agent, parts = item["key"], item["parts"]
        files = [f for p in parts for f in spec.part_files.get(p, [])]
        own = "\n".join(f"- {p}: {spec.part_briefs.get(p, '')}" for p in parts)
        base = (spec.brief + f"\n\nYour assignment: build ONLY these parts and leave the rest to others.\n{own}\n"
                f"Deliver these files: {', '.join(files) or '(as described)'}." + conventions_text)
        checks = [spec.checks[c] for p in parts for c in plan.prechecks.get(p, []) if c in spec.checks]
        inputs = dict(handoffs)
        prompt, results, gates = base, [], []
        for round_ in range(spec.max_repairs + 1):
            name = "author" if round_ == 0 else f"repair{round_}"
            r = await cli_step(sub, name, adapter, prompt + _tool_note(spec.tools, ledger), inputs=inputs, tools=spec.tools,
                               ledger=ledger, principal=agent, token_reserve=spec.token_reserve, timeout=spec.timeout,
                               require_success=False)
            results.append(r)
            missing = [f for f in files if f not in r.manifest]
            gates = await _gate(sub, f"gate{round_}", checks, Path(r.files)) if not missing else []
            if not missing and all(g.passed for g in gates):
                break
            left = ledger.remaining("tokens")
            if left is not None and left < spec.token_reserve:
                break
            problems = (f"Missing files: {', '.join(missing)}\n" if missing else "") + feedback(gates)
            prompt = base + "\n\nYour previous attempt is in this directory. Fix these problems and keep everything else:\n" + problems
            inputs = {rel: Path(r.files) / rel for rel in r.manifest}
        return {"results": [x.model_dump() for x in results], "gates": [g.model_dump() for g in gates]}

    items = [{"key": a, "parts": ps} for a, ps in plan.assignment.items()]
    out = await ctx.map("authors", items, author, concurrency=len(items), on_error="fail")
    produced: dict[str, Path] = {}
    for agent, row in out.results.items():
        results = [CliStepResult.model_validate(x) for x in row["results"]]
        report.steps.extend(_summary(x) for x in results)
        report.gates[agent] = [CheckResult.model_validate(g) for g in row["gates"]]
        last = results[-1]
        produced.update({rel: Path(last.files) / rel for rel in last.manifest})

    if len(plan.assignment) == 1 and spec.deliverable in produced:
        final_path = produced[spec.deliverable]
    else:
        listing = "\n".join(f"- {rel}" for rel in sorted(produced))
        crossing = ", ".join(plan.integration_checks) or "none"
        prompt = (spec.brief + "\n\nOther engineers built the parts below, already in this directory. Integrate them into "
                  f"{spec.deliverable}; reuse what works and say what you changed. Constraints that cross their boundaries: {crossing}.\n"
                  f"{listing}\n" + spec.integration_brief)
        tools = _tools(spec, spec.integration_tools)
        r = await cli_step(ctx, "integrate", adapter, prompt + _tool_note(tools, ledger), inputs=produced, tools=tools,
                           ledger=ledger, principal="integrator", token_reserve=spec.token_reserve, timeout=spec.timeout,
                           require_success=False)
        report.steps.append(_summary(r))
        if spec.deliverable not in r.manifest:
            report.stopped = "integrator left no deliverable"
            report.ledger = summary(ledger)
            return report
        final_path = r.path(spec.deliverable)
    report.final = await _gate(ctx, "final_checks", spec.final_checks, final_path)
    report.deliverable = str(final_path)
    report.passed = all(c.passed for c in report.final)
    report.ledger = summary(ledger)
    return report
