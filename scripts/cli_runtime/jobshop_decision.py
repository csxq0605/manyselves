"""Program-only baselines for the job-shop decision-authority environment.

Reads the classic JSSP instances from a ``benchmark_instances.json``-style file
(Frontier-Eng vendors one at ``benchmarks/JobShop/data/``) and runs the
program-only policy (beam search over critical-block swaps) and a plain tabu
search over the same swaps at several solver-call budgets. Every final schedule is checked again from scratch and
scored with Frontier-Eng's JobShop formula. No model is called.

    python scripts/cli_runtime/jobshop_decision.py --data benchmark_instances.json \
        --families ft la abz orb swv yn --budgets 100 1000 10000 --out jobshop.csv
"""
from __future__ import annotations

import argparse
import csv
import json
import statistics
import sys
import time
from collections import defaultdict
from pathlib import Path

from manyselves.runtime.cli_agents.decision import program_only
from manyselves.runtime.cli_agents.decision_jssp import (
    JobShopEnv,
    load_instances,
    summary,
    tabu_search,
)


def family(name: str) -> str:
    return name.rstrip("0123456789")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--data", required=True)
    parser.add_argument("--families", nargs="+", default=["ft", "la", "abz", "orb", "swv", "yn"])
    parser.add_argument("--instances", nargs="*", default=None)
    parser.add_argument("--limit", type=int, default=0, help="at most this many instances per family (0 = all)")
    parser.add_argument("--budgets", type=int, nargs="+", default=[100, 1000, 10000])
    parser.add_argument("--width", type=int, default=8)
    parser.add_argument("--max-steps", type=int, default=200)
    parser.add_argument("--conditions", nargs="+", default=["program_only", "tabu"],
                        help="program_only (beam over swaps, judged on its final state) and/or tabu (best seen)")
    parser.add_argument("--out", default="")
    args = parser.parse_args(argv)

    names = args.instances or [n for n in json.loads(Path(args.data).read_text(encoding="utf-8"))
                                if family(n) in args.families]
    if args.limit:
        kept: dict[str, int] = defaultdict(int)
        names = [n for n in names if (kept.__setitem__(family(n), kept[family(n)] + 1) or kept[family(n)] <= args.limit)]
    rows = []
    for inst in load_instances(args.data, names):
        base_env = JobShopEnv(inst, max_steps=args.max_steps)
        start = summary(base_env, base_env.reset())
        rows.append({**start, "family": family(inst.name), "condition": "greedy start", "budget": 0,
                     "solver_calls": 0, "steps": 0, "stopped_early": False, "seconds": 0.0})
        for budget in args.budgets:
            if "tabu" in args.conditions:
                env = JobShopEnv(inst, max_steps=args.max_steps)
                t0 = time.perf_counter()
                found = tabu_search(env, budget=budget)
                final = summary(env, found.best)
                rows.append({**final, "family": family(inst.name), "condition": "tabu", "budget": budget,
                             "solver_calls": found.evaluations, "steps": found.iterations,
                             "stopped_early": found.evaluations < budget,
                             "seconds": round(time.perf_counter() - t0, 3)})
            if "program_only" not in args.conditions:
                continue
            env = JobShopEnv(inst, max_steps=args.max_steps)
            t0 = time.perf_counter()
            result = program_only(env, budget=budget, width=args.width)
            final = summary(env, result.final_state)
            rows.append({**final, "family": family(inst.name), "condition": "program_only", "budget": budget,
                         "solver_calls": result.solver_calls, "steps": result.maneuvers,
                         "stopped_early": result.solver_calls < budget,
                         "seconds": round(time.perf_counter() - t0, 3)})
        print(f"{inst.name} done", file=sys.stderr, flush=True)
    if any(not r["valid"] for r in rows):
        raise SystemExit("an invalid schedule was produced; see rows")

    if args.out:
        with open(args.out, "w", newline="", encoding="utf-8") as fh:
            writer = csv.DictWriter(fh, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)

    groups: dict[tuple[str, str, int], list[dict]] = defaultdict(list)
    for r in rows:
        groups[(r["family"], r["condition"], r["budget"])].append(r)
    print("| 族 | 条件 | 预算 | 题数 | 平均得分 | 达到目标 | 平均求解器调用 | 预算未用完 |")
    print("|---|---|---:|---:|---:|---:|---:|---:|")
    for (fam, cond, budget), items in sorted(groups.items(), key=lambda kv: (args.families.index(kv[0][0]) if kv[0][0] in args.families else 99, kv[0][2])):
        score = statistics.mean(r["score"] for r in items)
        hit = sum(1 for r in items if r["makespan"] <= r["target"])
        calls = statistics.mean(r["solver_calls"] for r in items)
        early = sum(1 for r in items if r["stopped_early"])
        print(f"| {fam} | {cond} | {budget} | {len(items)} | {score:.2f} | {hit} | {calls:.0f} | {early} |")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
