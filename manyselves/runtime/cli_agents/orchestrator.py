"""The workflow runtime: it organizes, schedules and checks; workers do the task.

Off-the-shelf coding-agent CLIs are used as the workers, because they already
plan, edit and run tools.  The runtime plays the part a lead agent would: it
decides how the work is split, what each worker sees, when a hand-off is good
enough, how many attempts each part gets, whether to repair or stop, and how
the pieces come together.  It never writes task content.  Its decisions come
from four recorded sources:

1. **Declared structure.**  Parts, constraints and checks are declared with the
   task (or produced by a planning CLI step and validated against a schema);
   ``plan_authority`` turns them into an assignment deterministically.
2. **Program results.**  Whether a hand-off passes, and how well an assembled
   design scores, is what the task's check and assembly programs report, never
   the orchestrator's opinion.
3. **The budget ledger.**  Whether to start, repair or stop depends on what the
   shared ledger says is left.
4. **Fixed policy parameters.**  The organization, rounds, attempts, repair
   limits and tolerance are fixed before the run so that runs can be compared.

Because the orchestrator is deterministic given these inputs and the journaled
step results, a run can be resumed or replayed without repeating agent work.
The organizations it can run are described in ``organization``; they share the
runtime, the tools and the ledger limits, so they are compared under one budget.
"""
from __future__ import annotations

import json
import shutil
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from manyselves.runtime.cli_agents.adapters import CliAdapter
from manyselves.runtime.cli_agents.authority import AuthorityPlan, Constraint, Part, plan_authority
from manyselves.runtime.cli_agents.budget import BudgetLedger, summary
from manyselves.runtime.cli_agents.checks import Check, CheckResult, feedback
from manyselves.runtime.cli_agents.gateway import GatewayTool
from manyselves.runtime.cli_agents.organization import (
    Contribution,
    Organization,
    Selection,
    allocate,
    measure_contributions,
    revise_plan,
    score_of,
)
from manyselves.runtime.cli_agents.step import CliStepResult, _dir_name, check_step, cli_step
from manyselves.runtime.cli_agents.workspace import digest, inputs_manifest, seed
from manyselves.runtime.subprocesses import run_captured, safe_child_env

Condition = Organization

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
    base_files: dict[str, str] = Field(default_factory=dict)
    assembler: Check | None = None
    score_key: str = "score"
    rounds: int = 2
    attempts_per_round: int | None = None
    tolerance: float = 0.0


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


class RoundRecord(BaseModel):
    """One round of the adaptive organization: who did what, what was measured, what changed."""

    round: int
    assignment: dict[str, list[str]]
    attempts: dict[str, int]
    measured: Contribution | None = None
    keep: list[str] = Field(default_factory=list)
    reverted: list[str] = Field(default_factory=list)
    coupled: list[str] = Field(default_factory=list)
    reasons: list[str] = Field(default_factory=list)
    accepted_score: float | None = None


class Report(BaseModel):
    condition: Condition
    deliverable: str | None
    passed: bool
    score: float | None = None
    plan: AuthorityPlan | None = None
    steps: list[StepSummary] = Field(default_factory=list)
    gates: dict[str, list[CheckResult]] = Field(default_factory=dict)
    final: list[CheckResult] = Field(default_factory=list)
    rounds: list[RoundRecord] = Field(default_factory=list)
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


def _base(spec: TaskSpec) -> dict[str, Path]:
    return {rel: Path(src) for rel, src in spec.base_files.items()}


def _unit_files(spec: TaskSpec, parts: Sequence[str], result: CliStepResult) -> dict[str, Path]:
    """The files a worker is answerable for: its declared files, else what it added or changed."""
    declared = [f for p in parts for f in spec.part_files.get(p, [])]
    names = declared or (result.changes.get("added", []) + result.changes.get("modified", []))
    return {rel: result.path(rel) for rel in names if rel in result.manifest}


def _short_of_tokens(spec: TaskSpec, ledger: BudgetLedger) -> bool:
    left = ledger.remaining("tokens")
    return left is not None and left < spec.token_reserve


async def declare_with_cli(ctx: Any, adapter: CliAdapter, brief: str, *, ledger: BudgetLedger | None = None) -> Declaration:
    """Ask a CLI to write ``plan.json`` and validate it; the orchestrator only checks the schema."""
    prompt = (brief + "\n\nDo not solve the task. Write plan.json describing its parts and the constraints between them, "
              "matching this JSON schema:\n" + json.dumps(Declaration.model_json_schema()))
    result = await cli_step(ctx, "declare", adapter, prompt, ledger=ledger)
    return Declaration.model_validate_json(result.path("plan.json").read_text(encoding="utf-8"))


async def _gate(ctx: Any, name: str, checks: Sequence[Check], subject: Path) -> list[CheckResult]:
    return await check_step(ctx, name, checks, subject) if checks else []


async def assemble(ctx: Any, name: str, spec: TaskSpec, files: Mapping[str, Path]) -> tuple[Path, dict[str, Any]]:
    """Put ``files`` in a fresh directory and run the task's assembly program there, as one journaled step.

    The assembler is a program, not an agent: for a gearbox it would build the
    parts, place them and write the deliverable.  Without one the files are only
    collected.  The step is keyed on the files' content, so an unchanged
    selection is not assembled twice.
    """
    named = {k: Path(v) for k, v in files.items()}
    target = Path(ctx.run_dir) / "assembled" / _dir_name(ctx.step_key(name))
    code_digest = digest({"inputs": inputs_manifest(named), "assembler": spec.assembler.model_dump() if spec.assembler else None})

    async def build() -> dict[str, Any]:
        if target.exists():
            shutil.rmtree(target)
        seed(target, named)
        if spec.assembler is None:
            return {"dir": str(target), "returncode": 0, "timed_out": False, "tail": ""}
        run = await run_captured(spec.assembler.argv, cwd=target, env=safe_child_env(spec.assembler.env_keys),
                                 timeout=spec.assembler.timeout)
        tail = (run.stdout + run.stderr).decode("utf-8", errors="replace")[-2000:]
        return {"dir": str(target), "returncode": run.returncode, "timed_out": run.timed_out, "tail": tail}

    row = await ctx.step(name, build, code_digest=code_digest)
    return Path(row["dir"]), row


async def evaluate_files(ctx: Any, name: str, spec: TaskSpec, files: Mapping[str, Path]) -> tuple[float, Path, list[CheckResult]]:
    """Assemble ``files`` and score the result with the task's final checks."""
    where, row = await assemble(ctx, f"{name}/assemble", spec, files)
    if row["returncode"] != 0 or row["timed_out"] or not (where / spec.deliverable).exists():
        return 0.0, where, []
    results = await _gate(ctx, f"{name}/checks", spec.final_checks, where)
    return score_of(results, spec.score_key), where, results


async def _author(
    sub: Any,
    spec: TaskSpec,
    adapter: CliAdapter,
    ledger: BudgetLedger,
    plan: AuthorityPlan,
    agent: str,
    parts: Sequence[str],
    inputs: Mapping[str, Path],
    *,
    attempts: int,
    note: str = "",
    prefix: str = "",
) -> tuple[list[CliStepResult], list[CheckResult]]:
    """One worker builds its parts; each failed gate is fed back for a repair while attempts last."""
    files = [f for p in parts for f in spec.part_files.get(p, [])]
    own = "\n".join(f"- {p}: {spec.part_briefs.get(p, '')}" for p in parts)
    base = (spec.brief + f"\n\nYour assignment: build ONLY these parts and leave the rest to others.\n{own}\n"
            f"Deliver these files: {', '.join(files) or '(as described)'}." + note)
    checks = [spec.checks[c] for p in parts for c in plan.prechecks.get(p, []) if c in spec.checks]
    prompt, current = base, dict(inputs)
    results: list[CliStepResult] = []
    gates: list[CheckResult] = []
    for round_ in range(max(attempts, 1)):
        name = f"{prefix}author" if round_ == 0 else f"{prefix}repair{round_}"
        r = await cli_step(sub, name, adapter, prompt + _tool_note(spec.tools, ledger), inputs=current, tools=spec.tools,
                           ledger=ledger, principal=agent, token_reserve=spec.token_reserve, timeout=spec.timeout,
                           require_success=False)
        results.append(r)
        missing = [f for f in files if f not in r.manifest]
        gates = await _gate(sub, f"{prefix}gate{round_}", checks, Path(r.files)) if not missing else []
        if not missing and all(g.passed for g in gates):
            break
        if _short_of_tokens(spec, ledger):
            break
        problems = (f"Missing files: {', '.join(missing)}\n" if missing else "") + feedback(gates)
        prompt = base + "\n\nYour previous attempt is in this directory. Fix these problems and keep everything else:\n" + problems
        current = {rel: Path(r.files) / rel for rel in r.manifest}
    return results, gates


async def _conventions(ctx: Any, spec: TaskSpec, adapter: CliAdapter, ledger: BudgetLedger, plan: AuthorityPlan,
                       report: Report) -> tuple[dict[str, Path], str] | None:
    """Have one worker fix the shared values before parallel work starts; None if it did not."""
    if not plan.conventions:
        return {}, ""
    names = ", ".join(plan.conventions)
    prompt = (spec.brief + f"\n\nDo not build the parts. Fix the shared values for these constraints: {names}. "
              "Write them to conventions.json with a short reason for each.\n" + spec.convention_brief)
    r = await cli_step(ctx, "conventions", adapter, prompt, inputs=_base(spec), ledger=ledger, principal="conventions",
                       token_reserve=spec.token_reserve, timeout=spec.timeout)
    report.steps.append(_summary(r))
    if "conventions.json" not in r.manifest:
        return None
    text = "\n\nShared conventions (fixed before you started, do not change them):\n" + r.path("conventions.json").read_text(encoding="utf-8")
    return {"conventions.json": r.path("conventions.json")}, text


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
    """Run ``spec`` under the organization ``condition`` inside a durable flow and report what happened."""
    if condition in ("solo", "native"):
        return await _single(ctx, condition, spec, adapter, ledger, native_adapter)
    worker = adapter.with_subagents(False)
    if condition in ("staged", "orchestrated"):
        return await _staged(ctx, condition, spec, worker, ledger, agents)
    if condition == "adaptive":
        return await _adaptive(ctx, spec, worker, ledger, agents)
    return await _assembled(ctx, condition, spec, worker, ledger, agents)


async def _single(ctx: Any, condition: Condition, spec: TaskSpec, adapter: CliAdapter, ledger: BudgetLedger,
                  native_adapter: CliAdapter | None) -> Report:
    prompt = spec.brief + (NATIVE_NOTE if condition == "native" else "") + _tool_note(spec.tools, ledger)
    worker = (native_adapter or adapter).with_subagents(True) if condition == "native" else adapter.with_subagents(False)
    r = await cli_step(ctx, condition, worker, prompt, inputs=_base(spec), tools=spec.tools, ledger=ledger, principal=condition,
                       token_reserve=spec.token_reserve, timeout=spec.timeout, require_success=False)
    final = await _gate(ctx, "final_checks", spec.final_checks, r.path(spec.deliverable)) if spec.deliverable in r.manifest else []
    delivered = spec.deliverable in r.manifest
    return Report(condition=condition, deliverable=str(r.path(spec.deliverable)) if delivered else None,
                  passed=delivered and all(c.passed for c in final), score=score_of(final, spec.score_key) if delivered else 0.0,
                  steps=[_summary(r)], final=final, ledger=summary(ledger), stopped=None if delivered else "no deliverable")


def _close(report: Report, ledger: BudgetLedger, stopped: str) -> Report:
    report.stopped = stopped
    report.ledger = summary(ledger)
    return report


async def _assembled(ctx: Any, condition: Condition, spec: TaskSpec, adapter: CliAdapter, ledger: BudgetLedger,
                     agents: Sequence[str]) -> Report:
    """``parallel`` and ``sequential``: workers own disjoint parts and a program assembles them."""
    report = Report(condition=condition, deliverable=None, passed=False)
    plan = plan_authority(spec.parts, spec.constraints, agents)
    report.plan = plan
    shared = await _conventions(ctx, spec, adapter, ledger, plan, report)
    if shared is None:
        return _close(report, ledger, "conventions.json missing")
    handoffs, note = shared
    files: dict[str, Path] = {**_base(spec), **handoffs}
    attempts = spec.max_repairs + 1
    if condition == "parallel":
        async def item(row: Mapping[str, Any], sub: Any) -> dict[str, Any]:
            results, gates = await _author(sub, spec, adapter, ledger, plan, row["key"], row["parts"], files,
                                           attempts=attempts, note=note)
            return {"results": [x.model_dump() for x in results], "gates": [g.model_dump() for g in gates]}
        out = await ctx.map("authors", [{"key": a, "parts": ps} for a, ps in plan.assignment.items()], item,
                            concurrency=len(plan.assignment), on_error="fail")
        rows = {a: ([CliStepResult.model_validate(x) for x in v["results"]], [CheckResult.model_validate(g) for g in v["gates"]])
                for a, v in out.results.items()}
        for agent in plan.assignment:
            results, gates = rows[agent]
            report.steps.extend(_summary(x) for x in results)
            report.gates[agent] = gates
            files.update(_unit_files(spec, plan.assignment[agent], results[-1]))
    else:
        for agent, parts in plan.assignment.items():
            results, gates = await _author(ctx, spec, adapter, ledger, plan, agent, parts, files, attempts=attempts,
                                           note=note + "\n\nWork delivered by the engineers before you is in this directory; "
                                           "build on it and do not change it.", prefix=f"{agent}-")
            report.steps.extend(_summary(x) for x in results)
            report.gates[agent] = gates
            files.update(_unit_files(spec, parts, results[-1]))
    score, where, final = await evaluate_files(ctx, "final", spec, files)
    report.final, report.score = final, score
    if (where / spec.deliverable).exists():
        report.deliverable = str(where / spec.deliverable)
    report.passed = bool(final) and all(c.passed for c in final)
    report.ledger = summary(ledger)
    return report


async def _staged(ctx: Any, condition: Condition, spec: TaskSpec, adapter: CliAdapter, ledger: BudgetLedger,
                  agents: Sequence[str]) -> Report:
    """Parallel authors, then one integrating worker adjusts the assembled design."""
    report = Report(condition=condition, deliverable=None, passed=False)
    plan = plan_authority(spec.parts, spec.constraints, agents)
    report.plan = plan
    shared = await _conventions(ctx, spec, adapter, ledger, plan, report)
    if shared is None:
        return _close(report, ledger, "conventions.json missing")
    handoffs, note = shared
    inputs = {**_base(spec), **handoffs}

    async def item(row: Mapping[str, Any], sub: Any) -> dict[str, Any]:
        results, gates = await _author(sub, spec, adapter, ledger, plan, row["key"], row["parts"], inputs,
                                       attempts=spec.max_repairs + 1, note=note)
        return {"results": [x.model_dump() for x in results], "gates": [g.model_dump() for g in gates]}

    out = await ctx.map("authors", [{"key": a, "parts": ps} for a, ps in plan.assignment.items()], item,
                        concurrency=len(plan.assignment), on_error="fail")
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
            return _close(report, ledger, "integrator left no deliverable")
        final_path = r.path(spec.deliverable)
    report.final = await _gate(ctx, "final_checks", spec.final_checks, final_path)
    report.deliverable = str(final_path)
    report.passed = all(c.passed for c in report.final)
    report.score = score_of(report.final, spec.score_key)
    report.ledger = summary(ledger)
    return report


def _measurement_note(measured: Contribution, units: Sequence[str], reasons: Sequence[str]) -> str:
    lines = [f"\n\nMeasured on the assembled design after the last round (base {measured.base:.4g}, "
             f"all changes {measured.joint:.4g}):"]
    for u in units:
        lines.append(f"- {u}'s change alone {measured.alone[u]:.4g}; all changes except {u}'s {measured.without[u]:.4g}")
    lines.extend(f"- {r}" for r in reasons)
    lines.append("The directory holds the best design measured so far. Improve on it.")
    return "\n".join(lines)


async def _adaptive(ctx: Any, spec: TaskSpec, adapter: CliAdapter, ledger: BudgetLedger, agents: Sequence[str]) -> Report:
    """Rounds of parallel authors; boundaries and attempts are revised from measurements between rounds."""
    report = Report(condition="adaptive", deliverable=None, passed=False)
    plan = plan_authority(spec.parts, spec.constraints, agents)
    report.plan = plan
    shared = await _conventions(ctx, spec, adapter, ledger, plan, report)
    if shared is None:
        return _close(report, ledger, "conventions.json missing")
    handoffs, note = shared
    accepted: dict[str, Path] = {**_base(spec), **handoffs}
    total = spec.attempts_per_round or len(plan.assignment) * (spec.max_repairs + 1)
    attempts = allocate(total, list(plan.assignment), {})
    notes: dict[str, str] = {}
    accepted_score: float | None = None

    for round_ in range(spec.rounds):
        if _short_of_tokens(spec, ledger):
            report.stopped = f"token reserve reached before round {round_}"
            break
        record = RoundRecord(round=round_, assignment=dict(plan.assignment), attempts=dict(attempts))
        current = dict(accepted)
        round_plan = plan

        async def item(row: Mapping[str, Any], sub: Any, current: dict[str, Path] = current,
                       round_plan: AuthorityPlan = round_plan) -> dict[str, Any]:
            results, gates = await _author(sub, spec, adapter, ledger, round_plan, row["key"], row["parts"], current,
                                           attempts=row["attempts"], note=note + row["note"])
            return {"results": [x.model_dump() for x in results], "gates": [g.model_dump() for g in gates]}

        rows = [{"key": a, "parts": ps, "attempts": attempts[a], "note": notes.get(a, "")}
                for a, ps in plan.assignment.items() if attempts.get(a, 0) > 0]
        out = await ctx.map(f"round{round_}", rows, item, concurrency=max(len(rows), 1), on_error="fail")
        units: dict[str, dict[str, Path]] = {}
        for row in rows:
            agent = row["key"]
            results = [CliStepResult.model_validate(x) for x in out.results[agent]["results"]]
            report.steps.extend(_summary(x) for x in results)
            report.gates[f"{round_}:{agent}"] = [CheckResult.model_validate(g) for g in out.results[agent]["gates"]]
            units[agent] = _unit_files(spec, row["parts"], results[-1])

        def merged(selection: Selection, units: dict[str, dict[str, Path]] = units, current: dict[str, Path] = current) -> dict[str, Path]:
            files = dict(current)
            for u in sorted(selection):
                files.update(units[u])
            return files

        async def evaluate(selection: Selection, round_: int = round_, merged: Any = merged) -> float:
            score, _, _ = await evaluate_files(ctx, f"eval{round_}:{'+'.join(sorted(selection)) or 'base'}", spec, merged(selection))
            return score

        measured = await measure_contributions(evaluate, list(units))
        revision = revise_plan(spec.parts, spec.constraints, agents, {a: plan.assignment[a] for a in units}, measured,
                               tolerance=spec.tolerance)
        keep = frozenset(revision.keep)
        accepted = merged(keep)
        accepted_score = measured.scores["+".join(sorted(keep)) or "-"]
        record.measured, record.keep, record.reverted = measured, revision.keep, revision.reverted
        record.coupled, record.reasons, record.accepted_score = revision.coupled, revision.reasons, accepted_score
        report.rounds.append(record)

        owner_of = {p: a for a, ps in revision.plan.assignment.items() for p in ps}
        gains: dict[str, float] = {}
        new_notes: dict[str, list[str]] = {}
        for u in units:
            for p in plan.assignment[u]:
                target = owner_of[p]
                new_notes.setdefault(target, [])
                if u not in new_notes[target]:
                    new_notes[target].append(u)
            if u in keep:
                gains[owner_of[plan.assignment[u][0]]] = gains.get(owner_of[plan.assignment[u][0]], 0.0) + measured.in_context(u)
        plan = revision.plan
        attempts = allocate(total, list(plan.assignment), gains)
        notes = {a: _measurement_note(measured, us, revision.reasons) for a, us in new_notes.items()}

    score, where, final = await evaluate_files(ctx, "final", spec, accepted)
    report.final, report.score = final, score
    if (where / spec.deliverable).exists():
        report.deliverable = str(where / spec.deliverable)
    report.passed = bool(final) and all(c.passed for c in final)
    report.ledger = summary(ledger)
    return report
