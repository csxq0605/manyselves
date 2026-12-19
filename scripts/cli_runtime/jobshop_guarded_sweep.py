"""No-cost bars for the ``guarded`` policy on job-shop scheduling.

Runs the program-only and stub-agent forms of ``guarded`` (and the reference
``tabu_search``) over instances, solver-call budgets and seeds, and writes one
CSV row per episode. The stubs propose without a model, so these rows are the
floors a model-backed agent has to clear under the same mechanism.

    python scripts/cli_runtime/jobshop_guarded_sweep.py --data benchmark_instances.json \
        --budgets 100 300 1000 --seeds 0 1 2 3 4 --out guarded_sweep.csv
"""

from __future__ import annotations

import argparse
import csv
import itertools
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from manyselves.runtime.cli_agents.decision import guarded
from manyselves.runtime.cli_agents.decision_cli import (
    CappedAgent,
    FirstCandidateAgent,
    NoisyOracleAgent,
    RandomAgent,
)
from manyselves.runtime.cli_agents.decision_jssp import (
    JobShopEnv,
    frontier_score,
    load_instances,
    tabu_search,
)

TEN_BY_TEN = [
    "abz5",
    "abz6",
    "ft10",
    "la16",
    "la17",
    "la18",
    "la19",
    "la20",
    "orb01",
    "orb02",
    "orb03",
    "orb04",
    "orb05",
    "orb06",
    "orb07",
    "orb08",
    "orb09",
    "orb10",
]
FIELDS = [
    "instance",
    "neighbourhood",
    "condition",
    "budget",
    "seed",
    "lead",
    "patience",
    "turn",
    "k",
    "score",
    "makespan",
    "solver_calls",
    "agent_calls",
    "agent_iterations",
    "steps",
    "agent_cap",
    "mean_width",
]


def run_one(job: tuple[str, str, str, str, int, int, int, int, int, int]) -> dict:
    data, hood, name, cond, budget, seed, patience, turn, k, cap = job
    inst = load_instances(data, [name])[0]
    if cond == "tabu_search":
        res = tabu_search(JobShopEnv(inst), budget=budget)
        return {
            "instance": name,
            "neighbourhood": "swap",
            "condition": cond,
            "budget": budget,
            "seed": "",
            "lead": "program",
            "patience": "",
            "turn": "",
            "k": "",
            "score": frontier_score(inst.target, res.makespan),
            "makespan": res.makespan,
            "solver_calls": res.evaluations,
            "agent_calls": 0,
            "agent_iterations": 0,
            "steps": res.iterations,
            "agent_cap": "",
        }
    env = JobShopEnv(inst, max_steps=10**6, neighbourhood=hood)
    adapt = "+adapt" in cond
    share = 0.25 if "+cover" in cond else None
    cond_core = cond.replace("+adapt", "").replace("+cover", "")
    lead, _, stub = cond_core.partition(
        "-"
    )  # e.g. "program", "program-random", "agent-first", "agent-oracle30"
    agent = None
    if stub == "random":
        agent = CappedAgent(RandomAgent(seed), cap)
    elif stub == "first":
        agent = CappedAgent(FirstCandidateAgent(), cap)
    elif stub.startswith("oracle"):
        agent = CappedAgent(NoisyOracleAgent(env, float(stub[len("oracle") :]), seed), cap)
    res = guarded(
        env,
        agent,
        budget=budget,
        lead=lead,
        patience=patience,
        turn=turn,
        k=k,
        seed=seed,
        adapt=adapt,
        scan_share=share,
    )
    makespan = env.timing(res.final_state).makespan
    return {
        "instance": name,
        "neighbourhood": hood,
        "condition": cond,
        "budget": budget,
        "seed": seed,
        "lead": lead,
        "patience": patience,
        "turn": turn,
        "k": k,
        "score": frontier_score(inst.target, makespan),
        "makespan": makespan,
        "mean_width": res.settings.get("mean_width"),
        "solver_calls": res.solver_calls,
        "agent_calls": res.agent_calls,
        "agent_iterations": res.settings["agent_iterations"],
        "steps": res.maneuvers,
        "agent_cap": cap,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--data", required=True)
    parser.add_argument("--instances", nargs="+", default=TEN_BY_TEN)
    parser.add_argument(
        "--conditions",
        nargs="+",
        default=["tabu_search", "program", "program-random", "agent-random", "agent-first"],
    )
    parser.add_argument("--budgets", nargs="+", type=int, default=[100, 300, 1000])
    parser.add_argument("--seeds", nargs="+", type=int, default=[0, 1, 2, 3, 4])
    parser.add_argument("--patience", nargs="+", type=int, default=[10])
    parser.add_argument("--turn", nargs="+", type=int, default=[3])
    parser.add_argument("--k", nargs="+", type=int, default=[3])
    parser.add_argument("--neighbourhood", choices=["swap", "insert"], default="swap")
    parser.add_argument("--agent-cap", type=int, default=30, help="agent calls per episode")
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--out", required=True)
    args = parser.parse_args(argv)
    jobs = []
    for name, cond, budget in itertools.product(args.instances, args.conditions, args.budgets):
        if cond == "tabu_search":
            if args.neighbourhood != "swap":
                continue
            jobs.append((args.data, args.neighbourhood, name, cond, budget, 0, 0, 0, 0, 0))
            continue
        for seed, patience, turn, k in itertools.product(
            args.seeds, args.patience, args.turn, args.k
        ):
            jobs.append(
                (
                    args.data,
                    args.neighbourhood,
                    name,
                    cond,
                    budget,
                    seed,
                    patience,
                    turn,
                    k,
                    args.agent_cap,
                )
            )
    with (
        ProcessPoolExecutor(args.workers) as pool,
        Path(args.out).open("w", newline="", encoding="utf-8") as handle,
    ):
        writer = csv.DictWriter(handle, fieldnames=FIELDS)
        writer.writeheader()
        for row in pool.map(run_one, jobs, chunksize=4):
            writer.writerow(row)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
