"""Agent conditions of the decision-authority comparison on job-shop scheduling.

Runs the policies of ``decision.py`` that call a model on the classic JSSP
instances (default: the 18 instances of size 10x10), with a cap on model calls
per episode and an optional cap on total reported cost. Each model call is one
``claude -p`` or ``codex exec`` run with no tools; its usage and reported cost
go to a JSON-lines ledger. Rows already in the output CSV are skipped, so an
interrupted run can be started again with the same command.

With ``--agent file`` the model is not called by this script: each prompt is
written to the ``--exchange`` directory and the reply is read back from there
(see ``file_turn.py``), so a model session running elsewhere can make the
decisions. The script writes ``DONE`` there when it has finished.

Stub agents (``random``, ``first``) call no model and are used for testing and
as no-cost floors.

    python scripts/cli_runtime/jobshop_agents.py --data benchmark_instances.json \
        --agent claude --model claude-sonnet-5-5 --instances ft10 la16 la18 orb01 orb05 abz5 \
        --reps 1 --max-calls 30 --max-cost-usd 15 --out pilot.csv --ledger pilot_calls.jsonl
"""
from __future__ import annotations

import argparse
import csv
import statistics
import sys
import time
from collections import defaultdict
from collections.abc import Callable
from pathlib import Path
from typing import Any

from manyselves.runtime.cli_agents.adapters import ClaudeCodeAdapter, CodexExecAdapter
from manyselves.runtime.cli_agents.decision import (
    Agent,
    EpisodeResult,
    PromptAgent,
    agent_only,
    agent_with_ranking,
    bounded,
    cascade,
    fixed_handoff,
    guarded,
    progress_gated,
)
from manyselves.runtime.cli_agents.decision_cli import (
    CappedAgent,
    CliCompleter,
    FileCompleter,
    FirstCandidateAgent,
    RandomAgent,
    ReplyTimeoutError,
    SpendingCapReachedError,
)
from manyselves.runtime.cli_agents.decision_jssp import (
    JobShopEnv,
    frontier_score,
    load_instances,
    summary,
)

TEN_BY_TEN = ["abz5", "abz6", "ft10", "la16", "la17", "la18", "la19", "la20",
              "orb01", "orb02", "orb03", "orb04", "orb05", "orb06", "orb07", "orb08", "orb09", "orb10"]

PREAMBLE = """You are improving a job-shop schedule. Each machine processes its operations in the listed order; \
jXoY is operation Y of job X, and a job's operations must run in order. The makespan is the finish time of the \
last operation; lower is better, and the task is solved when it is at or below the target. A move swaps two \
adjacent operations on one machine inside the critical path, written like m3:j2o4<>j7o4; only the listed legal \
moves are allowed. Each move uses one step, and the final schedule is what counts, so stop (action null) when you \
expect no further move to help. Think briefly, then end your reply with one JSON line."""

GUARDED_PREAMBLE = """You are improving a job-shop schedule together with a checker. Each machine processes its operations in \
the listed order; jXoY is operation Y of job X, and a job's operations must run in order. The makespan is the finish \
time of the last operation; lower is better. A move swaps two adjacent operations on one machine inside the critical \
path, written like m3:j2o4<>j7o4; only the listed legal moves are allowed. Each turn you propose a few moves, best \
first; the checker evaluates each one, applies the best that is not forbidden, and keeps the best schedule found so \
far, which is the result. A worse schedule can be applied when every proposal is worse, which can help escape a \
local optimum. Think briefly, then end your reply with one JSON line."""

SYSTEM = "You choose one move at a time in a scheduling task. End every reply with one JSON line as instructed."

CONDITIONS: dict[str, Callable[[JobShopEnv, Agent, int], EpisodeResult]] = {
    "agent_only": lambda env, agent, budget: agent_only(env, agent),
    "agent_with_ranking": lambda env, agent, budget: agent_with_ranking(env, agent, k=12),
    "bounded": lambda env, agent, budget: bounded(env, agent, k=3),
    "cascade_restart": lambda env, agent, budget: cascade(env, agent, budget=budget, handoff="restart"),
    "cascade_evidence": lambda env, agent, budget: cascade(env, agent, budget=budget, handoff="evidence"),
    "cascade_full": lambda env, agent, budget: cascade(env, agent, budget=budget, handoff="full"),
    "progress_gated": lambda env, agent, budget: progress_gated(env, agent, patience=0),
    "fixed_handoff": lambda env, agent, budget: fixed_handoff(env, agent, k=4),
    "guarded_agent": lambda env, agent, budget: guarded(env, agent, budget=budget, lead="agent", k=5),
    "guarded_program": lambda env, agent, budget: guarded(env, agent, budget=budget, lead="program", k=5),
    "guarded_agent_k1": lambda env, agent, budget: guarded(env, agent, budget=budget, lead="agent", k=1),
    "guarded_agent_k3": lambda env, agent, budget: guarded(env, agent, budget=budget, lead="agent", k=3),
    "guarded_cover_k3": lambda env, agent, budget: guarded(env, agent, budget=budget, lead="agent", k=3, scan_share=0.25),
}

FIELDS = ["instance", "condition", "rep", "agent", "model", "valid", "makespan", "target", "score", "best_score",
          "solved", "model_calls", "agent_tokens", "solver_calls", "steps", "invalid_actions", "overridden", "agent_share",
          "cost_usd", "seconds"]


def make_completer(args: argparse.Namespace) -> CliCompleter | FileCompleter | None:
    if args.agent == "file":
        return FileCompleter(Path(args.exchange), ledger=Path(args.ledger), timeout=args.timeout)
    if args.agent == "claude":
        extra = ["--tools", "", "--strict-mcp-config", "--no-session-persistence", "--system-prompt", SYSTEM]
        if args.effort:
            extra += ["--effort", args.effort]
        adapter: Any = ClaudeCodeAdapter(model=args.model, executable=tuple(args.executable or ["claude"]), extra_args=tuple(extra))
    elif args.agent == "codex":
        adapter = CodexExecAdapter(model=args.model, executable=tuple(args.executable or ["codex"]),
                                   reasoning_effort=args.effort or "low", sandbox="read-only", subagents=False)
    else:
        return None
    return CliCompleter(adapter, ledger=Path(args.ledger), max_cost_usd=args.max_cost_usd, timeout=args.timeout)


def make_agent(args: argparse.Namespace, completer: CliCompleter | FileCompleter | None, seed: int,
               preamble: str = PREAMBLE) -> CappedAgent:
    if args.agent == "random":
        inner: Agent = RandomAgent(seed)
    elif args.agent == "first":
        inner = FirstCandidateAgent()
    else:
        assert completer is not None
        inner = PromptAgent(complete=completer, preamble=preamble)
    return CappedAgent(inner, args.max_calls)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--data", required=True)
    parser.add_argument("--instances", nargs="+", default=TEN_BY_TEN)
    parser.add_argument("--conditions", nargs="+", default=list(CONDITIONS), choices=list(CONDITIONS))
    parser.add_argument("--agent", choices=["random", "first", "claude", "codex", "file"], default="random")
    parser.add_argument("--model", default="")
    parser.add_argument("--effort", default="", help="claude --effort / codex reasoning effort")
    parser.add_argument("--executable", nargs="*", default=None, help="argument prefix that starts the CLI")
    parser.add_argument("--reps", type=int, default=1)
    parser.add_argument("--max-calls", type=int, default=30, help="model calls per episode")
    parser.add_argument("--budget", type=int, default=1000, help="solver calls for the cascade's program phase")
    parser.add_argument("--max-steps", type=int, default=200)
    parser.add_argument("--evidence", action="store_true",
                        help="state text adds each critical operation's duration, head and tail, computed by the program")
    parser.add_argument("--neighbourhood", choices=["swap", "insert"], default="swap",
                        help="swap: adjacent critical-block swaps; insert: move a critical operation anywhere on its machine")
    parser.add_argument("--max-cost-usd", type=float, default=None, help="stop once the ledger's reported cost reaches this")
    parser.add_argument("--timeout", type=float, default=300.0)
    parser.add_argument("--ledger", default="agent_calls.jsonl")
    parser.add_argument("--exchange", default="", help="directory for prompt/reply files (--agent file)")
    parser.add_argument("--out", required=True)
    args = parser.parse_args(argv)
    if args.agent in ("claude", "codex", "file") and not args.model:
        parser.error("--model is required for a model-backed agent")
    if args.agent == "file" and not args.exchange:
        parser.error("--exchange is required for --agent file")

    out = Path(args.out)
    done: set[tuple[str, str, str]] = set()
    if out.exists():
        with out.open(encoding="utf-8") as handle:
            done = {(r["instance"], r["condition"], r["rep"]) for r in csv.DictReader(handle)}
    new_file = not out.exists()
    completer = make_completer(args)
    instances = load_instances(args.data, args.instances)
    with out.open("a", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=FIELDS)
        if new_file:
            writer.writeheader()
        try:
            for rep in range(args.reps):
                for inst in instances:
                    for cond in args.conditions:
                        if (inst.name, cond, str(rep)) in done:
                            continue
                        guarded_cond = cond.startswith("guarded")
                        env = JobShopEnv(inst, max_steps=10**6 if guarded_cond else args.max_steps,
                                         neighbourhood=args.neighbourhood, evidence=args.evidence)
                        spent_before = completer.spent_usd if completer else 0.0
                        if completer:
                            completer.tag = {"instance": inst.name, "condition": cond, "rep": rep}
                        started = time.monotonic()
                        agent = make_agent(args, completer, seed=rep,
                                           preamble=GUARDED_PREAMBLE if guarded_cond else PREAMBLE)
                        result = CONDITIONS[cond](env, agent, args.budget)
                        final = summary(env, result.final_state)
                        start_distance = env.judge(env.reset()).distance
                        best = min([start_distance, *(s.distance for s in result.steps)])
                        best_score = frontier_score(inst.target, round(env.threshold + best)) if best > 0 else 100.0
                        row = {"instance": inst.name, "condition": cond, "rep": rep, "agent": args.agent,
                               "model": args.model, "valid": final["valid"], "makespan": final["makespan"],
                               "target": final["target"], "score": final["score"], "best_score": best_score,
                               "solved": result.solved, "model_calls": agent.used, "agent_tokens": result.agent_tokens,
                               "solver_calls": result.solver_calls, "steps": result.maneuvers,
                               "invalid_actions": result.invalid_actions, "overridden": result.overridden,
                               "agent_share": round(result.agent_share, 3),
                               "cost_usd": round((completer.spent_usd if completer else 0.0) - spent_before, 4),
                               "seconds": round(time.monotonic() - started, 2)}
                        writer.writerow(row)
                        handle.flush()
                        if args.agent == "file":
                            (Path(args.exchange) / f"episode_{inst.name}_{cond}_{rep}.done").write_text("", encoding="utf-8")
                        print(f"{inst.name} {cond} rep{rep}: score={row['score']:.2f} calls={row['model_calls']} "
                              f"cost={row['cost_usd']}", file=sys.stderr)
        except (SpendingCapReachedError, ReplyTimeoutError) as stop:
            print(f"stopped: {stop}", file=sys.stderr)

    if args.agent == "file":
        (Path(args.exchange) / "DONE").write_text("", encoding="utf-8")
    with out.open(encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    by: dict[str, list[dict[str, str]]] = defaultdict(list)
    for r in rows:
        by[r["condition"]].append(r)
    print("| 条件 | 局数 | 平均得分（终态） | 平均得分（见过最好） | 平均模型调用 | 平均求解器调用 | 费用（美元） |")
    print("|---|---:|---:|---:|---:|---:|---:|")
    for cond, rs in by.items():
        print(f"| {cond} | {len(rs)} | {statistics.mean(float(r['score']) for r in rs):.2f} | "
              f"{statistics.mean(float(r['best_score']) for r in rs):.2f} | "
              f"{statistics.mean(int(r['model_calls']) for r in rs):.1f} | "
              f"{statistics.mean(int(r['solver_calls']) for r in rs):.0f} | {sum(float(r['cost_usd']) for r in rs):.2f} |")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
